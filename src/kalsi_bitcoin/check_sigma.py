import math
from statistics import NormalDist

from kalsi_bitcoin.score import (get_averages, get_market, recover_ticks,
                                 score, unix)


def sigma_overlap(ticks, now, lookback, step):
    """Volatility per second from every `step`-second return in the lookback."""
    r2 = [math.log(ticks[s] / ticks[s - step]) ** 2
          for s in range(now - lookback + step, now + 1)]
    return math.sqrt(sum(r2) / len(r2) / step)


def main():
    mkt = get_market()
    ticks = recover_ticks(get_averages(mkt["event_ticker"]))
    now = max(ticks)
    S, K = ticks[now], float(mkt["floor_strike"])
    tau = unix(mkt["close_time"]) - 1 - now
    if tau < 60:
        raise SystemExit("less than a minute left, run again in the next window")
    bid, ask = float(mkt["yes_bid_dollars"]), float(mkt["yes_ask_dollars"])
    mid = (bid + ask) / 2

    print(f"{mkt['ticker']}  S-K = {S - K:.2f}  seconds left = {tau}")
    print(f"Kalshi bid {bid:.3f}  ask {ask:.3f}  mid {mid:.3f}")
    print("step   sigma(15 min)  p      sigma(60 min)  p")
    for step in (1, 5, 15, 30, 60):
        a = sigma_overlap(ticks, now, 900, step)
        b = sigma_overlap(ticks, now, 3600, step)
        print(f"{step:>3}s   {a:.3e}      {score(S, K, tau, a)[1]:.3f}  "
              f"{b:.3e}      {score(S, K, tau, b)[1]:.3f}")

    z_mid = NormalDist().inv_cdf(mid) if 0 < mid < 1 else 0
    implied = score(S, K, tau, 1.0)[0] / z_mid if z_mid else -1
    if implied > 0:
        print(f"sigma that would give Kalshi's mid: {implied:.3e}")
    else:
        print("no sigma gives Kalshi's mid (it is on the other side of 50%)")


if __name__ == "__main__":
    main()
