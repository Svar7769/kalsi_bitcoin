import math, time
from datetime import datetime

import requests

API = "https://external-api.kalshi.com/trade-api/v2"


# ---------- 1. The model ----------

def sigma_per_second(ticks, now, lookback=900, step=1):
    """Volatility per second from log returns taken every `step` seconds."""
    r2 = []
    for s in range(now - lookback + step, now + 1, step):
        if s in ticks and s - step in ticks:
            r2.append(math.log(ticks[s] / ticks[s - step]) ** 2)
    if len(r2) < 30:
        raise ValueError(f"only {len(r2)} returns, need at least 30")
    return math.sqrt(sum(r2) / len(r2) / step)


def score(S, K, tau, sigma, avg_so_far=None):
    """Return (z, p). tau = seconds left until the last settlement tick."""
    m = min(tau, 60)                      # settlement ticks still to come
    if m == 60:
        E = S
    else:
        E = ((60 - m) * avg_so_far + m * S) / 60
    V = (tau - m) + m * (m + 1) * (2 * m + 1) / 21600
    if V == 0:                            # window is over, outcome is known
        won = round(E, 2) >= K
        return (math.inf, 1.0) if won else (-math.inf, 0.0)
    z = (E - K) / (S * sigma * math.sqrt(V))
    p = 0.5 * (1 + math.erf(z / math.sqrt(2)))
    return z, p


# ---------- 2. Recover the raw price from the rolling average ----------

def recover_ticks(avg):
    """Turn {second: 60-second average} into {second: estimated raw price}."""
    end = max(avg)
    start = end
    while start - 1 in avg:               # latest stretch without a gap
        start -= 1
    A = [avg[s] for s in range(start, end + 1)]
    if len(A) < 600:
        raise ValueError(f"only {len(A)} averages in a row, need at least 600")

    # Moving one second adds the newest price and drops the one from 60 s ago:
    # x[t] = x[t-60] + 60 * (A[t] - A[t-1]). The first 60 prices are unknown.
    x = [A[0]] * 60
    for i in range(1, len(A)):
        x.append(x[i - 1] + 60 * (A[i] - A[i - 1]))

    # A wrong first guess repeats every 60 s, so remove that repeating pattern.
    d = [x[i] - x[i - 1] for i in range(1, len(x))]
    mean = sum(d) / len(d)
    phase = []
    for j in range(60):
        dj = d[j::60]
        phase.append(sum(dj) / len(dj) - mean)
    fix = [0.0]
    for i in range(len(d)):
        fix.append(fix[-1] - phase[i % 60])
    x = [a + b for a, b in zip(x, fix)]

    # Set the level so the last 60 prices average to the last value we saw.
    shift = A[-1] - sum(x[-60:]) / 60
    first = start - 59
    return {first + i: v + shift for i, v in enumerate(x)}


# ---------- 3. Kalshi public API (no key) ----------

def get(path, **params):
    r = requests.get(API + path, params=params, timeout=10)
    r.raise_for_status()
    return r.json()


def get_market():
    """The KXBTC15M market that is open now."""
    found = get("/markets", series_ticker="KXBTC15M", status="open")["markets"]
    live = [m for m in found if m.get("floor_strike")]
    if not live:
        raise RuntimeError("no open KXBTC15M market with a strike yet")
    return min(live, key=lambda m: m["close_time"])


def get_averages(event_ticker):
    """Kalshi's rolling 60-second BRTI average as {unix_second: value}."""
    data = get("/live_data/events/" + event_ticker, range="1h")
    rows = data["live_data"]["details"]["timeseries"]
    return {int(x["t"]) // 1000: float(x["v"]) for x in rows}


def unix(s):
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())


# ---------- 4. Put it together ----------

def main():
    mkt = get_market()
    avg = get_averages(mkt["event_ticker"])
    ticks = recover_ticks(avg)
    now = max(ticks)
    S, K = ticks[now], float(mkt["floor_strike"])
    last = unix(mkt["close_time"]) - 1    # last tick that counts
    tau = last - now
    if tau < 0:
        raise RuntimeError("market already closed, run again")

    done = [ticks[s] for s in range(last - 59, now + 1)]
    so_far = sum(done) / len(done) if done else None
    sigma = sigma_per_second(ticks, now)
    z, p = score(S, K, tau, sigma, so_far)
    bid, ask = float(mkt["yes_bid_dollars"]), float(mkt["yes_ask_dollars"])
    opened = unix(mkt["open_time"])

    print("market       ", mkt["ticker"])
    print("averages     ", len(avg), "values, latest is", int(time.time()) - now, "s old")
    print(f"S (estimated) {S:.2f}")
    print(f"K             {K:.2f}")
    print(f"seconds left  {tau}")
    print(f"sigma         {sigma:.3e} per second")
    print(f"z             {z:.3f}")
    print(f"model p       {p:.3f}")
    print(f"Kalshi mid    {(bid + ask) / 2:.3f}")
    print(f"strike check  K = {K:.2f}, average at open-1 = {avg.get(opened - 1)}, "
          f"at open = {avg.get(opened)}")


if __name__ == "__main__":
    main()
