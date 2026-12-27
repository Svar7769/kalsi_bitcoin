import math
from datetime import datetime, timezone

from kalsi_bitcoin.backtest import TIMES, load_hour
from kalsi_bitcoin.compare import blend, load_quotes, logit
from kalsi_bitcoin.diagnose import prob, record

START = datetime(2026, 10, 27, tzinfo=timezone.utc)
END = datetime(2026, 12, 25, tzinfo=timezone.utc)      # Dec 26 onward is the new test
CUTS = (datetime(2026, 11, 16, tzinfo=timezone.utc).timestamp(),
        datetime(2026, 12, 5, tzinfo=timezone.utc).timestamp())
V2 = dict(scale=1.1, w=0.5, df=8)


def fee(price):
    return 0.07 * price * (1 - price)                  # taker fee per contract


# ---------- 1. One row per window ----------

def collect():
    found, previous = {}, {}
    for close in range(int(START.timestamp()) + 3600, int(END.timestamp()) + 1, 3600):
        current = load_hour(close)
        avg = {**previous, **current}
        for c in range(close - 2700, close + 1, 900):
            try:
                K, p, move = round(avg[c - 901], 2), {}, {}
                for t in TIMES:
                    r = record(avg, c, t)
                    p[t] = prob(r, **V2)
                    S = K + r["gap"]
                    # price now against its last-minute average, in typical moves
                    move[t] = (S - avg[c - t]) / (S * r["long"] * math.sqrt(20))
                found[c] = dict(close=c, yes=r["yes"], p=p, move=move)
            except KeyError:
                pass
        previous = current
    quotes, rows = load_quotes(list(found)), []
    for c, w in found.items():
        q = quotes[c]
        if all(t in q and q[t][1] > q[t][0] for t in TIMES):
            w["bid"] = {t: q[t][0] for t in TIMES}
            w["ask"] = {t: q[t][1] for t in TIMES}
            w["mid"] = {t: sum(q[t]) / 2 for t in TIMES}
            w["period"] = sum(c > cut for cut in CUTS)
            rows.append(w)
    return rows


def add_blend(rows):
    """q for each period uses weights fitted on the other two periods only."""
    for period in range(3):
        others = [(w["yes"], w["p"], w["mid"]) for w in rows if w["period"] != period]
        for t in TIMES:
            a, b, _, _ = blend(others, t)
            for w in rows:
                if w["period"] == period:
                    x = a * logit(w["mid"][t]) + b * logit(w["p"][t])
                    w.setdefault("q", {})[t] = 1 / (1 + math.exp(-x))


# ---------- 2. Trades and statistics ----------

def buy(w, t, side):
    """(cost including fee, profit) for one contract held to the end."""
    price = w["ask"][t] if side == "YES" else 1 - w["bid"][t]
    cost = price + fee(price)
    return cost, (1.0 if w["yes"] == (side == "YES") else 0.0) - cost


def signal(w, t, q, margin):
    """Profit of the better side if its expected edge beats the margin, else None."""
    best = None
    for side, chance in (("YES", q), ("NO", 1 - q)):
        cost, profit = buy(w, t, side)
        edge = chance - cost
        if cost < 1 and edge > margin and (best is None or edge > best[0]):
            best = (edge, profit)
    return best and best[1]


def show(label, trades):
    """trades = [(window, value)]. Prints cents per contract, grouped by window."""
    if len(trades) < 30:
        print(f"{label:<34}{len(trades):>7}   too few")
        return
    n, mean = len(trades), sum(v for _, v in trades) / len(trades)
    by_window = {}
    for w, v in trades:
        by_window[w["close"]] = by_window.get(w["close"], 0) + v - mean
    se = math.sqrt(sum(d * d for d in by_window.values())) / n
    parts = []
    for k in range(3):
        g = [v for w, v in trades if w["period"] == k]
        parts.append(sum(g) / len(g) * 100 if g else float("nan"))
    good = mean > 2 * se and all(x > 0 for x in parts)
    print(f"{label:<34}{n:>7}{mean * 100:>9.2f}{se * 100:>8.2f}  "
          + "".join(f"{x:>8.2f}" for x in parts) + ("   CANDIDATE" if good else ""))


HEAD = f"{'':<34}{'trades':>7}{'profit':>9}{'error':>8}  {'part 1':>8}{'part 2':>8}{'part 3':>8}"


def main():
    print("reading saved data", flush=True)
    rows = collect()
    add_blend(rows)
    print(f"{len(rows)} windows. All profits are cents per contract, after the fee.")

    print("\nA. TRADING RULES\n" + HEAD)
    rules = (("model alone, margin 3c", "p", 0.03), ("blend, margin 0c", "q", 0.0),
             ("blend, margin 1c", "q", 0.01))
    for name, key, margin in rules:
        for t in TIMES:
            r = [(w, signal(w, t, w[key][t], margin)) for w in rows]
            show(f"{name}, {t}s", [(w, v) for w, v in r if v is not None])

    print("\nB. AFTER A SUDDEN MOVE (follow it: buy YES after a rise, NO after a fall)\n" + HEAD)
    for size in (2, 3):
        for t in TIMES:
            show(f"move over {size} typical, {t}s",
                 [(w, buy(w, t, "YES" if w["move"][t] > 0 else "NO")[1])
                  for w in rows if abs(w["move"][t]) > size])

    print("\nC. BET AGAINST THE SUDDEN MOVE\n" + HEAD)
    for t in TIMES:
        show(f"move over 2 typical, {t}s",
             [(w, buy(w, t, "NO" if w["move"][t] > 0 else "YES")[1])
              for w in rows if abs(w["move"][t]) > 2])

    print("\nD. ALWAYS BUY CONTRACTS IN A PRICE RANGE (all four times)\n" + HEAD)
    for lo, hi in ((.01, .10), (.10, .30), (.30, .50), (.50, .70), (.70, .90), (.90, .99)):
        trades = []
        for w in rows:
            for t in TIMES:
                for side in ("YES", "NO"):
                    price = w["ask"][t] if side == "YES" else 1 - w["bid"][t]
                    if lo <= price < hi:
                        trades.append((w, buy(w, t, side)[1]))
        show(f"price {lo:.2f} to {hi:.2f}", trades)


if __name__ == "__main__":
    main()
