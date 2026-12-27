"""Would the dashboard's Buy signal have made money? Uses saved data only."""
import math
from datetime import datetime, timezone

from kalsi_bitcoin.backtest import load_hour, log_loss
from kalsi_bitcoin.compare import load_quotes, mean_se
from kalsi_bitcoin.diagnose import prob, record
from kalsi_bitcoin.edges import fee
from kalsi_bitcoin.score import recover_ticks
from kalsi_bitcoin.versus import their_sigma

START = datetime(2026, 7, 1, tzinfo=timezone.utc)
END = datetime(2026, 12, 25, tzinfo=timezone.utc)
TIMES = (600, 300, 120)                    # the signal is off in the final minute
LATE = 2                                   # seconds our public data is behind


def chance(avg, close, left):
    """The dashboard's chance of 'up', using data up to `left` seconds before the close."""
    r, now = record(avg, close, left), close - left
    ticks = recover_ticks({s: avg[s] for s in range(now - 3600, now + 1)})
    return prob({**r, "long": their_sigma(ticks, now)}), r["yes"]


def signal(p, bid, ask, yes):
    """Same rule as the dashboard. Returns the profit of one contract, or None."""
    mid = (bid + ask) / 2
    q = mid + 0.25 * (p - mid)
    price, worth, won = max(((ask, q, yes), (1 - bid, 1 - q, not yes)),
                            key=lambda k: k[1] - k[0] - fee(k[0]))
    if price >= 1 or worth - price - fee(price) <= 0.01:
        return None
    return won - price - fee(price)


def show(label, trades):
    """Average profit in cents. Trades in the same window share one outcome."""
    if len(trades) < 30:
        print(f"{label:<22}{len(trades):>7}   too few")
        return None
    n, mean, group = len(trades), sum(v for _, v in trades) / len(trades), {}
    for c, v in trades:
        group[c] = group.get(c, 0) + v - mean
    se = math.sqrt(sum(d * d for d in group.values())) / n
    print(f"{label:<22}{n:>7}{sum(v > 0 for _, v in trades) / n:>8.0%}{mean * 100:>9.2f}{se * 100:>8.2f}")
    return mean > 2 * se


def main():
    print("reading saved data, several minutes", flush=True)
    found, previous = {}, load_hour(int(START.timestamp()))
    hours = range(int(START.timestamp()) + 3600, int(END.timestamp()) + 1, 3600)
    for i, close in enumerate(hours, 1):
        current = load_hour(close)
        avg = {**previous, **current}
        for c in range(close - 2700, close + 1, 900):
            try:
                found[c] = {t: (*chance(avg, c, t), chance(avg, c, t + LATE)[0]) for t in TIMES}
            except KeyError:
                pass
        previous = current
        if i % 500 == 0 or i == len(hours):
            print(f"{i}/{len(hours)} hours", flush=True)
    quotes = load_quotes(list(found))
    rows = [(c, w, quotes[c]) for c, w in found.items()
            if all(t in quotes[c] and quotes[c][t][1] > quotes[c][t][0] for t in TIMES)]

    print(f"\n{len(rows)} windows, July 1 to December 24. Cents per contract, after the fee.")
    print("                       trades    won   profit   error")
    passed = None
    for name, k in ((f"data {LATE}s late", 2), ("instant data", 0)):
        every = []
        for t in TIMES:
            v = [(c, signal(w[t][k], *q[t], w[t][1])) for c, w, q in rows]
            v = [x for x in v if x[1] is not None]
            show(f"{name}, {t}s", v)
            every += v
        ok = show(f"{name}, ALL", every)
        passed = ok if k == 2 else passed
        print()

    print("ACCURACY, log loss (lower is better)")
    print("seconds left    model   Kalshi     diff    error")
    for t in TIMES:
        m = [log_loss(w[t][0], w[t][1]) for _, w, _ in rows]
        s = [log_loss(sum(q[t]) / 2, w[t][1]) for _, w, q in rows]
        d, se = mean_se([a - b for a, b in zip(m, s)])
        print(f"{t:>12} {sum(m) / len(m):>8.4f} {sum(s) / len(s):>8.4f} {d:>8.4f} {se:>8.4f}")
    print("\nverdict:", "the signal passes" if passed else "remove the Buy signal from the dashboard")


if __name__ == "__main__":
    main()
