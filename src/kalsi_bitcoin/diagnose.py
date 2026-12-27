import math
from datetime import datetime, timezone
from statistics import median
from zoneinfo import ZoneInfo

from kalsi_bitcoin.backtest import END, START, TIMES, load_hour, log_loss
from kalsi_bitcoin.check_sigma import sigma_overlap
from kalsi_bitcoin.compare import mean_se
from kalsi_bitcoin.score import recover_ticks

SPLIT = datetime(2026, 11, 21, tzinfo=timezone.utc).timestamp()  # fit before, check after


# ---------- 1. Collect one record per window and time ----------

def record(avg, close, left):
    now = close - left
    K, final = round(avg[close - 901], 2), avg[close - 1]
    ticks = recover_ticks({s: avg[s] for s in range(now - 3600, now + 1)})
    S, tau = ticks[now], left - 1
    m = min(tau, 60)
    done = [ticks[s] for s in range(close - 60, now + 1)]
    E = (sum(done) + m * S) / 60 if done else S
    V = (tau - m) + m * (m + 1) * (2 * m + 1) / 21600
    long = sigma_overlap(ticks, now, 3600, 30)     # version 1 uses this one
    short = sigma_overlap(ticks, now, 300, 1)      # last 5 minutes only
    unit = S * math.sqrt(V)
    r = dict(close=close, left=left, yes=round(final, 2) >= K, gap=E - K, unit=unit,
             long=long, short=short, miss=(final - E) / (unit * long))
    if left == 120:                                # look ahead, for diagnosis only
        later = recover_ticks({s: avg[s] for s in range(close - 3601, close)})
        r["jump"] = max(abs(later[s] - later[s - 10]) for s in range(now + 10, close)) \
            / (S * long * math.sqrt(10))
    return r


def collect():
    windows, previous = [], {}
    for close in range(int(START.timestamp()) + 3600, int(END.timestamp()) + 1, 3600):
        current = load_hour(close)
        avg = {**previous, **current}
        for c in range(close - 2700, close + 1, 900):
            try:
                windows.append({t: record(avg, c, t) for t in TIMES})
            except KeyError:
                pass
        previous = current
    return windows


# ---------- 2. Probability with adjustable sigma and tails ----------

def cdf(z, df):
    """Normal if df is 0, otherwise Student t (whole df) scaled to variance 1."""
    if df == 0:
        return 0.5 * (1 + math.erf(z / math.sqrt(2)))
    th = math.atan(z * math.sqrt(df / (df - 2)) / math.sqrt(df))
    s, c = math.sin(th), math.cos(th)
    if df % 2:
        term, total = c, c
        for k in range(3, df - 1, 2):
            term *= c * c * (k - 1) / k
            total += term
        return 0.5 + (th + s * total) / math.pi
    term, total = 1.0, 1.0
    for k in range(2, df - 1, 2):
        term *= c * c * (k - 1) / k
        total += term
    return 0.5 + s * total / 2


def prob(r, scale=1.0, w=0.0, df=0):
    """w = weight on the last 5 minutes, scale = multiplier on sigma."""
    sigma = scale * math.sqrt(w * r["short"] ** 2 + (1 - w) * r["long"] ** 2)
    return cdf(r["gap"] / (r["unit"] * sigma), df)


def losses(windows, **k):
    return [sum(log_loss(prob(x[t], **k), x[t]["yes"]) for t in TIMES) / len(TIMES)
            for x in windows]


def confident(recs, **k):
    p = [(prob(r, **k), r["yes"]) for r in recs]
    p = [(q, y) for q, y in p if not 0.05 <= q <= 0.95]
    return len(p), sum((q > 0.5) != y for q, y in p), sum(min(q, 1 - q) for q, _ in p)


# ---------- 3. Report ----------

def main():
    print("reading saved averages, about 2 to 3 minutes", flush=True)
    W = collect()
    print(f"{len(W)} windows\n")

    print("1. HOW BIG WERE THE MISSES? (1.00 = as big as the model expected)")
    print("seconds left  typical size  beyond 2 (normal 4.6%)  beyond 3 (normal 0.27%)")
    for t in TIMES:
        z = [x[t]["miss"] for x in W]
        print(f"{t:>12} {math.sqrt(sum(v * v for v in z) / len(z)):>13.2f}"
              f" {sum(abs(v) > 2 for v in z) / len(z):>23.1%}"
              f" {sum(abs(v) > 3 for v in z) / len(z):>24.2%}")

    print("\n2. DOES THE LAST 5 MINUTES WARN US? (120 seconds left)")
    print("recent/hourly sigma  windows  typical miss  confident  wrong  expected")
    R = sorted((x[120] for x in W), key=lambda r: r["short"] / r["long"])
    for i in range(5):
        g = R[i * len(R) // 5:(i + 1) * len(R) // 5]
        lo, hi = g[0]["short"] / g[0]["long"], g[-1]["short"] / g[-1]["long"]
        n, wrong, exp = confident(g)
        size = math.sqrt(sum(r["miss"] ** 2 for r in g) / len(g))
        print(f"{lo:>8.2f} to {hi:<8.2f} {len(g):>8} {size:>13.2f} {n:>10} {wrong:>6} {exp:>9.1f}")

    print("\n3. EVERY WRONG CONFIDENT CALL (120 seconds left)")
    print("closed (ET)       model p  gap $   miss  recent/hourly  biggest 10s move")
    bad = [r for r in (x[120] for x in W)
           if not 0.05 <= prob(r) <= 0.95 and (prob(r) > 0.5) != r["yes"]]
    for r in bad:
        et = datetime.fromtimestamp(r["close"], ZoneInfo("America/New_York"))
        print(f"{et:%a %b %d %H:%M} {prob(r):>9.3f} {r['gap']:>6.0f} {r['miss']:>6.1f}"
              f" {r['short'] / r['long']:>14.2f} {r['jump']:>17.1f}")
    every = [x[120] for x in W]
    print(f"median, wrong calls {'':>19}{median(r['short'] / r['long'] for r in bad):>15.2f}"
          f" {median(r['jump'] for r in bad):>17.1f}" if bad else "none")
    print(f"median, all windows {'':>19}{median(r['short'] / r['long'] for r in every):>15.2f}"
          f" {median(r['jump'] for r in every):>17.1f}")

    fit = [x for x in W if x[120]["close"] <= SPLIT]
    chk = [x for x in W if x[120]["close"] > SPLIT]
    print(f"\n4. FIXES: chosen on {len(fit)} earlier windows, judged on {len(chk)} later ones")
    print("fix            scale  recent weight  tails   later loss    diff  std error"
          "  confident  wrong  expected")
    scales, weights, dfs = (0.9, 1.0, 1.1, 1.2, 1.3), (0, .25, .5, .75, 1), (0, 12, 8, 6, 5, 4, 3)
    options = {"version 1": [(1.0, 0, 0)],
               "wider": [(s, 0, 0) for s in scales],
               "recent": [(s, w, 0) for s in scales for w in weights],
               "fat tails": [(s, 0, d) for s in scales for d in dfs],
               "recent + fat": [(s, w, d) for s in scales for w in weights for d in dfs]}
    cache, base = {}, None
    for name, grid in options.items():
        for g in grid:
            if g not in cache:
                cache[g] = sum(losses(fit, scale=g[0], w=g[1], df=g[2]))
        s, w, d = min(grid, key=cache.get)
        L = losses(chk, scale=s, w=w, df=d)
        base = base or L
        diff, se = mean_se([a - b for a, b in zip(L, base)])
        n, wrong, exp = confident([x[t] for x in chk for t in TIMES], scale=s, w=w, df=d)
        print(f"{name:<13} {s:>6.1f} {w:>14.2f} {('t' + str(d)) if d else 'normal':>7}"
              f" {sum(L) / len(L):>11.4f} {diff:>8.4f} {se:>10.4f} {n:>10} {wrong:>6} {exp:>9.1f}")


if __name__ == "__main__":
    main()
