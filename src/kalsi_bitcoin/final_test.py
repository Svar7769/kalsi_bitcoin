import math
from datetime import datetime, timezone

from kalsi_bitcoin.backtest import CACHE, TIMES, load_hour, log_loss
from kalsi_bitcoin.compare import load_quotes, mean_se, report
from kalsi_bitcoin.diagnose import prob, record

START = datetime(2026, 12, 5, tzinfo=timezone.utc)     # the held-out dates
END = datetime(2026, 12, 25, tzinfo=timezone.utc)
V1 = dict(scale=1.0, w=0.0, df=0)
V2 = dict(scale=1.1, w=0.5, df=8)                      # locked, do not change


def collect():
    windows, previous = {}, load_hour(int(START.timestamp()))
    hours = range(int(START.timestamp()) + 3600, int(END.timestamp()) + 1, 3600)
    for i, close in enumerate(hours, 1):
        current = load_hour(close)
        avg = {**previous, **current}
        for c in range(close - 2700, close + 1, 900):
            try:
                windows[c] = {t: record(avg, c, t) for t in TIMES}
            except KeyError:
                pass
        previous = current
        if i % 48 == 0:
            print(f"index data {i}/{len(hours)} hours", flush=True)
    return windows


def main():
    CACHE.mkdir(parents=True, exist_ok=True)
    windows = collect()
    quotes = load_quotes(list(windows))
    rows = []                              # (outcome, version 1, version 2, Kalshi)
    for c, x in windows.items():
        q = quotes[c]
        if all(t in q and q[t][1] > q[t][0] for t in TIMES):
            rows.append((x[60]["yes"], {t: prob(x[t], **V1) for t in TIMES},
                         {t: prob(x[t], **V2) for t in TIMES},
                         {t: sum(q[t]) / 2 for t in TIMES}))
    n = len(rows)
    print(f"\nHELD-OUT TEST: {n} windows used, {len(windows) - n} without quotes, "
          f"YES in {sum(r[0] for r in rows) / n:.1%}")

    names = ("version 1", "version 2", "Kalshi")
    loss = [[sum(log_loss(r[k][t], r[0]) for t in TIMES) / len(TIMES) for r in rows]
            for k in (1, 2, 3)]
    print("\nA. OVERALL (always saying 50%: log loss 0.6931, Brier 0.2500)")
    print("forecast    log loss    Brier")
    for k, name in enumerate(names, 1):
        brier = sum((r[k][t] - r[0]) ** 2 for r in rows for t in TIMES) / n / len(TIMES)
        print(f"{name:<11} {sum(loss[k - 1]) / n:>8.4f} {brier:>8.4f}")
    d, se = mean_se([b - a for a, b in zip(loss[0], loss[1])])
    print(f"version 2 minus version 1: {d:.4f} (std error {se:.4f})")

    print("\nB. CONFIDENT CALLS (p above 0.95 or below 0.05)")
    print("forecast    seconds left  calls  wrong  expected  std dev")
    for k, name in enumerate(names, 1):
        for t in TIMES:
            c = [(r[k][t], r[0]) for r in rows if not 0.05 <= r[k][t] <= 0.95]
            wrong = sum((p > 0.5) != y for p, y in c)
            exp = sum(min(p, 1 - p) for p, _ in c)
            sd = math.sqrt(sum(p * (1 - p) for p, _ in c))
            print(f"{name:<11} {t:>12} {len(c):>6} {wrong:>6} {exp:>9.1f} {sd:>8.1f}")

    print("\nC. CALIBRATION of version 2, 300 seconds left")
    print("p range        windows  mean p  actual YES  std error")
    edges = (0, .05, .2, .35, .5, .65, .8, .95, 1.0001)
    for lo, hi in zip(edges, edges[1:]):
        b = [(r[2][300], r[0]) for r in rows if lo <= r[2][300] < hi]
        if b:
            se = math.sqrt(sum(p * (1 - p) for p, _ in b)) / len(b)
            print(f"{lo:.2f} to {min(hi, 1):.2f} {len(b):>9} {sum(p for p, _ in b) / len(b):>7.3f}"
                  f" {sum(y for _, y in b) / len(b):>11.3f} {se:>10.3f}")

    print("\nD. VERSION 2 AGAINST KALSHI (model = version 2)")
    report([(y, v2, k) for y, _, v2, k in rows])


if __name__ == "__main__":
    main()
