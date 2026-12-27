"""Compare our score with the volatility model used in github.com/milestgg/BTC15min."""
import math
from datetime import datetime, timezone

from kalsi_bitcoin.backtest import TIMES, load_hour, log_loss
from kalsi_bitcoin.compare import mean_se
from kalsi_bitcoin.diagnose import prob, record
from kalsi_bitcoin.final_test import V1, V2
from kalsi_bitcoin.score import recover_ticks

START = datetime(2026, 12, 5, tzinfo=timezone.utc)
END = datetime(2026, 12, 25, tzinfo=timezone.utc)
HALF_LIFE = 300                                    # their setting, in seconds
YEAR = math.sqrt(365 * 24 * 3600)
FLOOR, CAP = 0.15 / YEAR, 3.0 / YEAR


def their_sigma(ticks, now):
    """Recent one-second moves count more; the weight halves every 5 minutes."""
    keep, top, bottom = 0.5 ** (1 / HALF_LIFE), 0.0, 0.0
    for s in range(now - 3599, now + 1):
        top = keep * top + math.log(ticks[s] / ticks[s - 1]) ** 2
        bottom = keep * bottom + 1
    return min(max(math.sqrt(top / bottom), FLOOR), CAP)


def main():
    names = ("version 1", "version 2", "their model")
    rows, previous = [], load_hour(int(START.timestamp()))
    for close in range(int(START.timestamp()) + 3600, int(END.timestamp()) + 1, 3600):
        current = load_hour(close)
        avg = {**previous, **current}
        for c in range(close - 2700, close + 1, 900):
            try:
                p = {}
                for t in TIMES:
                    r, now = record(avg, c, t), c - t
                    ticks = recover_ticks({s: avg[s] for s in range(now - 3600, now + 1)})
                    p[t] = (prob(r, **V1), prob(r, **V2),
                            prob({**r, "long": their_sigma(ticks, now)}))
                rows.append((r["yes"], p))
            except KeyError:
                pass
        previous = current

    print(f"{len(rows)} windows, December 5 to 24. Log loss, lower is better.")
    print("model        " + "".join(f"{t:>8}s" for t in TIMES) + "      all")
    for k, name in enumerate(names):
        L = [sum(log_loss(p[t][k], y) for y, p in rows) / len(rows) for t in TIMES]
        print(f"{name:<13}" + "".join(f"{x:>9.4f}" for x in L) + f"{sum(L) / len(L):>9.4f}")
    d, se = mean_se([sum(log_loss(p[t][1], y) - log_loss(p[t][2], y) for t in TIMES)
                     / len(TIMES) for y, p in rows])
    print(f"\nversion 2 minus their model: {d:.4f} (error {se:.4f})")
    print("below 0 means version 2 is better, if it is more than twice the error")

    print("\nCONFIDENT CALLS (p above 0.95 or below 0.05), all four times")
    for k, name in enumerate(names):
        c = [(p[t][k], y) for y, p in rows for t in TIMES if not 0.05 <= p[t][k] <= 0.95]
        wrong = sum((q > 0.5) != y for q, y in c)
        print(f"{name:<13}{len(c):>6} calls {wrong:>5} wrong {sum(min(q, 1 - q) for q, _ in c):>7.1f} expected")


if __name__ == "__main__":
    main()
