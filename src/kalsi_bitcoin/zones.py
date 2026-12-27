"""Do prices really finish in the ranges the dashboard shows?"""
from datetime import datetime, timezone

from kalsi_bitcoin.backtest import TIMES, load_hour
from kalsi_bitcoin.diagnose import record
from kalsi_bitcoin.score import recover_ticks
from kalsi_bitcoin.versus import their_sigma

START = datetime(2026, 12, 5, tzinfo=timezone.utc)
END = datetime(2026, 12, 25, tzinfo=timezone.utc)


def main():
    miss, previous = {t: [] for t in TIMES}, load_hour(int(START.timestamp()))
    for close in range(int(START.timestamp()) + 3600, int(END.timestamp()) + 1, 3600):
        current = load_hour(close)
        avg = {**previous, **current}
        for c in range(close - 2700, close + 1, 900):
            for t in TIMES:
                try:
                    r, now = record(avg, c, t), c - t
                    ticks = recover_ticks({s: avg[s] for s in range(now - 3600, now + 1)})
                    # miss, measured in the typical moves shown on the dashboard
                    miss[t].append(r["miss"] * r["long"] / their_sigma(ticks, now))
                except KeyError:
                    pass
        previous = current
    print("seconds left  windows  dark (50%)  middle (80%)  light (95%)  finished above the guess")
    for t in TIMES:
        m = miss[t]
        inside = [sum(abs(v) <= k for v in m) / len(m) for k in (0.67, 1.28, 1.96)]
        print(f"{t:>12} {len(m):>8} {inside[0]:>11.1%} {inside[1]:>13.1%} {inside[2]:>12.1%}"
              f" {sum(v > 0 for v in m) / len(m):>18.1%}")


if __name__ == "__main__":
    main()
