import gzip, json, math, time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from kalsi_bitcoin.check_sigma import sigma_overlap
from kalsi_bitcoin.score import get_averages, recover_ticks, score

START = datetime(2026, 10, 27, tzinfo=timezone.utc)
END = datetime(2026, 12, 5, tzinfo=timezone.utc)   # Dec 5 to 25 is held out
CACHE = Path("data/averages")
TIMES = (600, 300, 120, 60)                        # seconds left
SIGMAS = {"1s/15min": (1, 900), "1s/60min": (1, 3600),
          "30s/15min": (30, 900), "30s/60min": (30, 3600)}


# ---------- 1. Data: one request per hour, saved so it is only made once ----------

def load_hour(close):
    """Averages for the hour ending at `close`, or {} if unavailable."""
    path = CACHE / f"{close}.json.gz"
    if path.exists():
        with gzip.open(path, "rt") as f:
            return {t: v for t, v in json.load(f)}
    et = datetime.fromtimestamp(close, ZoneInfo("America/New_York"))
    event = "KXBTC15M-" + et.strftime("%y%b%d%H%M").upper()
    avg = {}
    for attempt in range(6):
        try:
            avg = get_averages(event)
            break
        except requests.HTTPError as e:
            if e.response.status_code == 404:
                break
            time.sleep(2 ** attempt)               # rate limit or server error
        except requests.RequestException:
            time.sleep(2 ** attempt)
        except (KeyError, TypeError):
            break
    else:
        raise RuntimeError(f"{event} failed 6 times, run again to continue")
    avg = {t: v for t, v in avg.items() if close - 3600 <= t <= close}
    with gzip.open(path, "wt") as f:
        json.dump(sorted(avg.items()), f)
    time.sleep(0.2)
    return avg


# ---------- 2. Replay each window using only data available at the time ----------

def replay(avg, close):
    """Return (outcome, {(sigma name, seconds left): p}) or None if data is missing."""
    try:
        K = round(avg[close - 901], 2)
        yes = round(avg[close - 1], 2) >= K
        out = {}
        for tau in TIMES:
            now = close - 1 - tau
            past = {s: avg[s] for s in range(now - 3600, now + 1)}
            ticks = recover_ticks(past)
            for name, (step, lookback) in SIGMAS.items():
                sigma = sigma_overlap(ticks, now, lookback, step)
                out[name, tau] = score(ticks[now], K, tau, sigma)[1]
        return yes, out
    except KeyError:
        return None


def log_loss(p, yes):
    p = min(max(p, 0.001), 0.999)
    return -math.log(p if yes else 1 - p)


# ---------- 3. Report ----------

def report(rows):
    n = len(rows)
    print(f"\n{n} windows, YES in {sum(y for y, _ in rows) / n:.1%}\n")
    print("LOG LOSS (lower is better, always saying 50% gives 0.693)")
    print("sigma      " + "".join(f"{t:>8}s" for t in TIMES) + "     mean")
    mean = {}
    for name in SIGMAS:
        L = [sum(log_loss(o[name, t], y) for y, o in rows) / n for t in TIMES]
        mean[name] = sum(L) / len(L)
        print(f"{name:<11}" + "".join(f"{v:>9.4f}" for v in L) + f"{mean[name]:>9.4f}")
    best = min(mean, key=mean.get)

    print(f"\nEXTRA LOG LOSS compared with {best} (mean, standard error)")
    for name in SIGMAS:
        if name != best:
            d = [sum(log_loss(o[name, t], y) - log_loss(o[best, t], y)
                     for t in TIMES) / len(TIMES) for y, o in rows]
            m = sum(d) / n
            se = math.sqrt(sum((v - m) ** 2 for v in d) / (n - 1) / n)
            print(f"{name:<11}{m:>9.4f}{se:>9.4f}")

    print(f"\nCALIBRATION with {best}, 300 seconds left")
    print("p range        windows  mean p  actual YES  std error")
    edges = (0, .05, .1, .2, .3, .4, .5, .6, .7, .8, .9, .95, 1.0001)
    for lo, hi in zip(edges, edges[1:]):
        b = [(o[best, 300], y) for y, o in rows if lo <= o[best, 300] < hi]
        if b:
            mp = sum(p for p, _ in b) / len(b)
            fy = sum(y for _, y in b) / len(b)
            se = math.sqrt(sum(p * (1 - p) for p, _ in b)) / len(b)
            print(f"{lo:.2f} to {min(hi, 1):.2f} {len(b):>9} {mp:>7.3f} {fy:>11.3f} {se:>10.3f}")

    print(f"\nCONFIDENT CALLS with {best} (p above 0.95 or below 0.05)")
    print("seconds left  calls  wrong  model expected  std dev")
    for t in TIMES:
        c = [(o[best, t], y) for y, o in rows if not 0.05 <= o[best, t] <= 0.95]
        wrong = sum((p > 0.5) != y for p, y in c)
        exp = sum(min(p, 1 - p) for p, _ in c)
        sd = math.sqrt(sum(p * (1 - p) for p, _ in c))
        print(f"{t:>12} {len(c):>6} {wrong:>6} {exp:>15.1f} {sd:>8.1f}")


def main():
    CACHE.mkdir(parents=True, exist_ok=True)
    hours = range(int(START.timestamp()) + 3600, int(END.timestamp()) + 1, 3600)
    previous, rows, skipped = {}, [], 0
    for i, close in enumerate(hours, 1):
        current = load_hour(close)
        avg = {**previous, **current}
        for window_close in range(close - 2700, close + 1, 900):
            r = replay(avg, window_close)
            if r:
                rows.append(r)
            else:
                skipped += 1
        previous = current
        if i % 50 == 0 or i == len(hours):
            print(f"{i}/{len(hours)} hours, {len(rows)} windows, {skipped} skipped", flush=True)
    report(rows)


if __name__ == "__main__":
    main()
