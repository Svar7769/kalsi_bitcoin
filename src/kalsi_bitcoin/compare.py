import json, math, time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from kalsi_bitcoin.backtest import CACHE, END, START, TIMES, load_hour, log_loss
from kalsi_bitcoin.check_sigma import sigma_overlap
from kalsi_bitcoin.score import API, recover_ticks, score

QUOTES = Path("data/quotes.jsonl")
STEP, LOOKBACK = 30, 3600                 # the sigma setting we chose
session = requests.Session()


# ---------- 1. Quotes: one request per window, saved as we go ----------

def call(route, params):
    """GET with retries. Returns {} only if Kalshi says it does not exist."""
    for attempt in range(7):
        try:
            r = session.get(API + route, params=params, timeout=10)
            if r.status_code == 404:
                return {}
            r.raise_for_status()
            return r.json()
        except requests.RequestException:
            time.sleep(2 ** attempt)
    raise RuntimeError("Kalshi did not answer 7 times, run again to continue")


def fetch_quotes(close):
    """{seconds left: [yes_bid, yes_ask]} at the times we test."""
    et = datetime.fromtimestamp(close, ZoneInfo("America/New_York"))
    ticker = "KXBTC15M-" + et.strftime("%y%b%d%H%M").upper() + et.strftime("-%M")
    params = dict(start_ts=close - 840, end_ts=close, period_interval=1)
    for route in (f"/series/KXBTC15M/markets/{ticker}/candlesticks",
                  f"/historical/markets/{ticker}/candlesticks"):
        out = {}
        for c in call(route, params).get("candlesticks") or []:
            bid, ask = c.get("yes_bid") or {}, c.get("yes_ask") or {}
            b = bid.get("close_dollars") or bid.get("close")
            a = ask.get("close_dollars") or ask.get("close")
            left = close - c["end_period_ts"]
            if left in TIMES and b is not None and a is not None:
                out[left] = [float(b), float(a)]
        if out:
            return out
    return {}


def load_quotes(closes):
    saved = {}
    if QUOTES.exists():
        for line in QUOTES.read_text().splitlines():
            try:
                close, q = json.loads(line)
            except ValueError:            # half-written line from a stopped run
                continue
            saved[close] = {int(k): v for k, v in q.items()}
    todo = [c for c in closes if c not in saved]
    with QUOTES.open("a") as f:
        for i, close in enumerate(todo, 1):
            saved[close] = fetch_quotes(close)
            f.write("\n" + json.dumps([close, saved[close]]))
            f.flush()
            time.sleep(0.1)
            if i % 200 == 0 or i == len(todo):
                print(f"quotes {i}/{len(todo)}", flush=True)
    return saved


# ---------- 2. Model p at the same second as each quote ----------

def model_p(avg, close):
    """(outcome, {seconds left: p}) or None if index data is missing."""
    try:
        K = round(avg[close - 901], 2)
        yes = round(avg[close - 1], 2) >= K
        out = {}
        for left in TIMES:
            now = close - left
            ticks = recover_ticks({s: avg[s] for s in range(now - 3600, now + 1)})
            sigma = sigma_overlap(ticks, now, LOOKBACK, STEP)
            done = [ticks[s] for s in range(close - 60, now + 1)]
            so_far = sum(done) / len(done) if done else None
            out[left] = score(ticks[now], K, left - 1, sigma, so_far)[1]
        return yes, out
    except KeyError:
        return None


# ---------- 3. Statistics ----------

def mean_se(x):
    m = sum(x) / len(x)
    return m, math.sqrt(sum((v - m) ** 2 for v in x) / (len(x) - 1) / len(x))


def logit(p):
    p = min(max(p, 0.001), 0.999)
    return math.log(p / (1 - p))


def blend(rows, left):
    """Fit P(YES) = G(a * logit(Kalshi) + b * logit(model)). Returns a, b, errors."""
    X = [(logit(q[left]), logit(p[left]), y) for y, p, q in rows]
    a, b = 1.0, 0.0
    for _ in range(50):
        g1 = g2 = h11 = h12 = h22 = 0.0
        for u, v, y in X:
            f = 1 / (1 + math.exp(-max(min(a * u + b * v, 30), -30)))
            w = f * (1 - f)
            g1 += (y - f) * u
            g2 += (y - f) * v
            h11 += w * u * u
            h12 += w * u * v
            h22 += w * v * v
        det = h11 * h22 - h12 * h12
        da, db = (h22 * g1 - h12 * g2) / det, (h11 * g2 - h12 * g1) / det
        a, b = a + da, b + db
        if abs(da) + abs(db) < 1e-9:
            break
    return a, b, math.sqrt(h22 / det), math.sqrt(h11 / det)


def report(rows):
    n = len(rows)
    print(f"\n{n} windows with both prices\n")
    print("LOG LOSS (lower is better). diff = model - Kalshi, negative means model wins")
    print("seconds left    model   Kalshi     diff  std error")
    for t in TIMES:
        lm = [log_loss(p[t], y) for y, p, q in rows]
        lk = [log_loss(q[t], y) for y, p, q in rows]
        d, se = mean_se([a - b for a, b in zip(lm, lk)])
        print(f"{t:>12} {sum(lm) / n:>8.4f} {sum(lk) / n:>8.4f} {d:>8.4f} {se:>10.4f}")
    d, se = mean_se([sum(log_loss(p[t], y) - log_loss(q[t], y) for t in TIMES)
                     / len(TIMES) for y, p, q in rows])
    print(f"{'all times':>12} {'':>17} {d:>8.4f} {se:>10.4f}   <- main result")

    print("\nBLEND: weight on each price when both are used (std error)")
    print("seconds left        Kalshi             model")
    for t in TIMES:
        a, b, sa, sb = blend(rows, t)
        print(f"{t:>12}   {a:>6.2f} ({sa:.2f})   {b:>6.2f} ({sb:.2f})")

    print("\nWHEN THEY DISAGREE by 0.05 or more")
    print("seconds left  model is  windows  model p  Kalshi  actual YES  std error")
    for t in TIMES:
        for name, sign in (("higher", 1), ("lower", -1)):
            g = [(y, p[t], q[t]) for y, p, q in rows if sign * (p[t] - q[t]) >= 0.05]
            if len(g) > 1:
                act, se = mean_se([float(y) for y, _, _ in g])
                print(f"{t:>12}  {name:<8} {len(g):>8} {sum(x[1] for x in g) / len(g):>8.3f}"
                      f" {sum(x[2] for x in g) / len(g):>7.3f} {act:>11.3f} {se:>10.3f}")


def main():
    CACHE.mkdir(parents=True, exist_ok=True)
    results, previous = {}, {}
    print("computing model p from saved averages", flush=True)
    for close in range(int(START.timestamp()) + 3600, int(END.timestamp()) + 1, 3600):
        current = load_hour(close)
        avg = {**previous, **current}
        for c in range(close - 2700, close + 1, 900):
            r = model_p(avg, c)
            if r:
                results[c] = r
        previous = current
    quotes = load_quotes(list(results))
    rows, missing = [], 0
    for c, (yes, p) in results.items():
        q = quotes[c]
        # An empty side of the book is not a usable price.
        if all(t in q and q[t][1] > q[t][0] for t in TIMES):
            rows.append((yes, p, {t: sum(q[t]) / 2 for t in TIMES}))
        else:
            missing += 1
    print(f"{missing} windows dropped because a quote was missing")
    report(rows)


if __name__ == "__main__":
    main()
