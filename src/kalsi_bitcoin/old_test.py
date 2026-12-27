import math
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from kalsi_bitcoin.backtest import load_hour, log_loss
from kalsi_bitcoin.check_history import try_get
from kalsi_bitcoin.compare import blend, load_quotes, logit, mean_se
from kalsi_bitcoin.diagnose import prob, record
from kalsi_bitcoin.edges import V2, collect, signal
from kalsi_bitcoin.score import get
from kalsi_bitcoin.stress import MARGIN, T, late_model

OLD_START = datetime(2026, 7, 1, tzinfo=timezone.utc)    # never looked at before
OLD_END = datetime(2026, 10, 27, tzinfo=timezone.utc)
LATE = 2                                                 # seconds


def locked_weights():
    """Weights from the design data only (Oct 27 to Dec 24)."""
    rows = collect()
    fresh = blend([(w["yes"], w["p"], w["mid"]) for w in rows], T)[:2]
    late_model(rows, LATE)
    late = blend([(w["yes"], w["p"], w["mid"]) for w in rows], T)[:2]
    return fresh, late


def old_windows():
    found, previous = {}, {}
    hours = range(int(OLD_START.timestamp()) + 3600, int(OLD_END.timestamp()) + 1, 3600)
    for i, close in enumerate(hours, 1):
        current = load_hour(close)
        avg = {**previous, **current}
        for c in range(close - 2700, close + 1, 900):
            try:
                r = record(avg, c, T)
                found[c] = dict(yes=r["yes"], fresh=prob(r, **V2),
                                late=prob(record(avg, c, T + LATE), **V2),
                                strike=round(avg[c - 901], 2), final=round(avg[c - 1], 2))
            except KeyError:
                pass
        previous = current
        if i % 200 == 0 or i == len(hours):
            print(f"index data {i}/{len(hours)} hours", flush=True)
    return found


def check_settlement(found):
    """Were strike, result and timing the same back then? Compare 24 markets."""
    keys = sorted(found)
    good = seen = 0
    for c in keys[::max(1, len(keys) // 24)][:24]:
        et = datetime.fromtimestamp(c, ZoneInfo("America/New_York"))
        ticker = "KXBTC15M-" + et.strftime("%y%b%d%H%M").upper() + et.strftime("-%M")
        data, _ = try_get(get, "/markets/" + ticker)
        if data is None:
            data, _ = try_get(get, "/historical/markets/" + ticker)
        m = (data or {}).get("market") or {}
        if m.get("result") in ("yes", "no") and m.get("floor_strike"):
            seen += 1
            good += (abs(float(m["floor_strike"]) - found[c]["strike"]) < 0.02
                     and (m["result"] == "yes") == found[c]["yes"])
    print(f"settlement check: {good} of {seen} sampled markets match")
    return seen >= 12 and good >= 0.95 * seen


def main():
    print("fitting weights on the design data", flush=True)
    fresh, late = locked_weights()
    print(f"weights (Kalshi, model): fresh {fresh[0]:.3f}, {fresh[1]:.3f}"
          f"   {LATE}s late {late[0]:.3f}, {late[1]:.3f}", flush=True)
    found = old_windows()
    if not check_settlement(found):
        raise SystemExit("rules or timing differed back then, stop and look into it")
    quotes = load_quotes(list(found))
    rows = []
    for c, w in found.items():
        q = quotes[c].get(T)
        if q and q[1] > q[0]:
            w["bid"], w["ask"], w["mid"] = {T: q[0]}, {T: q[1]}, (q[0] + q[1]) / 2
            for name, (a, b) in (("fresh", fresh), ("late", late)):
                x = a * logit(w["mid"]) + b * logit(w[name])
                w["q_" + name] = 1 / (1 + math.exp(-x))
            rows.append(w)

    print(f"\nTEST ON UNTOUCHED DATA: {len(rows)} windows, July 1 to October 26")
    print("\nPROFIT (cents per contract, after the fee)")
    print("version                      trades   profit    error   verdict")
    for label, key, worse in (("1. late data, 1c worse", "q_late", 0.01),
                              ("2. fresh data, exact price", "q_fresh", 0.0)):
        v = [signal(w, T, w[key], MARGIN) for w in rows]
        v = [x - worse for x in v if x is not None]
        if len(v) < 30:
            print(f"{label:<28}{len(v):>7}   too few trades")
            continue
        m, se = mean_se(v)
        print(f"{label:<28}{len(v):>7}{m * 100:>9.2f}{se * 100:>9.2f}   "
              + ("PASS" if m > 2 * se else "FAIL"))

    print("\nLOG LOSS at 60 seconds (diff below 0 beats Kalshi)")
    base = [log_loss(w["mid"], w["yes"]) for w in rows]
    print(f"{'Kalshi':<20}{sum(base) / len(base):.4f}")
    for label, key in (("version 2", "fresh"), ("blend, fresh", "q_fresh"),
                       ("blend, late", "q_late")):
        L = [log_loss(w[key], w["yes"]) for w in rows]
        d, se = mean_se([x - y for x, y in zip(L, base)])
        print(f"{label:<20}{sum(L) / len(L):.4f}   diff {d:.4f} (error {se:.4f})")


if __name__ == "__main__":
    main()
