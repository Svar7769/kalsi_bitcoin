"""Does correcting sigma with the model's own misses in the last hour help?"""
import math
from datetime import datetime, timezone

from kalsi_bitcoin.backtest import TIMES, load_hour, log_loss
from kalsi_bitcoin.compare import mean_se
from kalsi_bitcoin.diagnose import prob, record
from kalsi_bitcoin.score import recover_ticks
from kalsi_bitcoin.versus import CAP, FLOOR, HALF_LIFE

START = datetime(2026, 10, 27, tzinfo=timezone.utc)
SPLIT = datetime(2026, 12, 5, tzinfo=timezone.utc).timestamp()   # choose before, judge after
END = datetime(2026, 12, 25, tzinfo=timezone.utc)
WARM = 600                                 # seconds before sigma is worth checking
OPTIONS = {"current": None, "1 min, half": (60, 0.5), "1 min, full": (60, 1.0),
           "5 min, half": (300, 0.5), "5 min, full": (300, 1.0)}


def sigmas(ticks, now):
    """Current sigma, and one corrected sigma for each option."""
    keep, top, bottom = 0.5 ** (1 / HALF_LIFE), 0.0, 0.0
    logs = [math.log(ticks[s]) for s in range(now - 3600, now + 1)]
    var = [None]
    for i in range(1, 3601):
        top = keep * top + (logs[i] - logs[i - 1]) ** 2
        bottom = keep * bottom + 1
        var.append(top / bottom)
    out = {}
    for name, option in OPTIONS.items():
        ratio = 1.0
        if option:
            step, trust = option
            # real move squared, divided by what sigma expected at that moment
            miss = [(logs[i + step] - logs[i]) ** 2 / (var[i] * step)
                    for i in range(WARM, 3601 - step, 5) if var[i] > 0]
            ratio = 1 + trust * (sum(miss) / len(miss) - 1) if miss else 1.0
        out[name] = min(max(math.sqrt(var[-1] * ratio), FLOOR), CAP)
    return out


def collect():
    rows, previous = [], {}
    for close in range(int(START.timestamp()) + 3600, int(END.timestamp()) + 1, 3600):
        current = load_hour(close)
        avg = {**previous, **current}
        for c in range(close - 2700, close + 1, 900):
            try:
                p, change = {}, {}
                for t in TIMES:
                    r, now = record(avg, c, t), c - t
                    s = sigmas(recover_ticks({k: avg[k] for k in range(now - 3600, now + 1)}), now)
                    p[t] = {n: prob({**r, "long": v}) for n, v in s.items()}
                    change[t] = {n: v / s["current"] for n, v in s.items()}
                rows.append((c, r["yes"], p, change))
            except KeyError:
                pass
        previous = current
    return rows


def losses(rows, name):
    return [sum(log_loss(p[t][name], y) for t in TIMES) / len(TIMES) for _, y, p, _ in rows]


def main():
    print("reading saved data, a few minutes", flush=True)
    rows = collect()
    early = [r for r in rows if r[0] <= SPLIT]
    late = [r for r in rows if r[0] > SPLIT]
    print(f"\n{len(early)} windows to choose from, {len(late)} later windows to judge")
    print("\n               choose     judge   change   error   confident  wrong  expected   sigma change")
    base, table = losses(late, "current"), {}
    for name in OPTIONS:
        first, second = losses(early, name), losses(late, name)
        d, se = mean_se([a - b for a, b in zip(second, base)])
        c = [(p[t][name], y) for _, y, p, _ in late for t in TIMES if not 0.05 <= p[t][name] <= 0.95]
        wrong, expected = sum((q > 0.5) != y for q, y in c), sum(min(q, 1 - q) for q, _ in c)
        k = sorted(x[t][name] for _, _, _, x in late for t in TIMES)
        table[name] = (sum(first) / len(first), d, se)
        print(f"{name:<13}{table[name][0]:>8.4f}{sum(second) / len(second):>10.4f}{d:>9.4f}{se:>8.4f}"
              f"{len(c):>12}{wrong:>7}{expected:>10.1f}      {k[len(k) // 10]:.2f} to {k[9 * len(k) // 10]:.2f}")
    best = min(table, key=lambda n: table[n][0])
    _, d, se = table[best]
    print(f"\nbest on the earlier windows: {best}")
    print("verdict:", "keep the current score" if best == "current" or d > -2 * se
          else f"switch to '{best}'")


if __name__ == "__main__":
    main()
