"""Check the new range curve on windows that were not used to choose it."""
import math
from datetime import datetime, timezone

from kalsi_bitcoin.backtest import END, START, TIMES, load_hour, log_loss   # Oct 27 to Dec 4
from kalsi_bitcoin.compare import mean_se
from kalsi_bitcoin.diagnose import record
from kalsi_bitcoin.score import recover_ticks
from kalsi_bitcoin.versus import their_sigma


def normal(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def new_curve(z):
    x = z / 0.79                                   # Student t with 6 degrees of freedom
    c = 6 / (6 + x * x)
    return 0.5 + x / math.sqrt(6 + x * x) * (1 + c / 2 + 3 * c * c / 8) / 2


def main():
    miss, loss, previous = {t: [] for t in TIMES}, [], {}
    for close in range(int(START.timestamp()) + 3600, int(END.timestamp()) + 1, 3600):
        current = load_hour(close)
        avg = {**previous, **current}
        for c in range(close - 2700, close + 1, 900):
            try:
                change, found = 0.0, {}
                for t in TIMES:
                    r, now = record(avg, c, t), c - t
                    ticks = recover_ticks({s: avg[s] for s in range(now - 3600, now + 1)})
                    sigma = their_sigma(ticks, now)
                    found[t] = r["miss"] * r["long"] / sigma
                    z = r["gap"] / (r["unit"] * sigma)
                    change += log_loss(new_curve(z), r["yes"]) - log_loss(normal(z), r["yes"])
            except KeyError:
                continue
            loss.append(change / len(TIMES))
            for t in TIMES:
                miss[t].append(found[t])
        previous = current
    print("A. NEW RANGES on October 27 to December 4")
    print("seconds left  windows  dark (50%)  middle (80%)  light (95%)")
    for t in TIMES:
        m = miss[t]
        inside = [sum(abs(v) <= k for v in m) / len(m) for k in (0.57, 1.14, 1.93)]
        print(f"{t:>12} {len(m):>8} {inside[0]:>11.1%} {inside[1]:>13.1%} {inside[2]:>12.1%}")
    d, se = mean_se(loss)
    print("\nB. SHOULD THE CHANCE OF 'UP' USE THIS CURVE TOO?")
    print(f"change in log loss: {d:.4f} (error {se:.4f})")
    print("verdict:", "yes, it is better" if d < -2 * se else "no, keep the current chance")


if __name__ == "__main__":
    main()
