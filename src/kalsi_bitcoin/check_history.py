import time
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

from kalsi_bitcoin.score import get, get_averages


def try_get(fn, *args):
    """Return (result, None) or (None, reason) instead of stopping."""
    try:
        return fn(*args), None
    except requests.HTTPError as e:
        return None, f"HTTP {e.response.status_code}"
    except (KeyError, TypeError) as e:
        return None, f"unexpected format ({type(e).__name__}: {e})"


def main():
    last_close = int(time.time()) // 900 * 900
    print("age     event                 averages  covers (s from close)  avg at close-1  settled at  result")
    for label, windows in (("30 min", 2), ("2 h", 8), ("6 h", 24), ("1 day", 96),
                           ("3 days", 288), ("7 days", 672), ("30 days", 2880),
                           ("60 days", 5760)):
        close = last_close - windows * 900
        et = datetime.fromtimestamp(close, ZoneInfo("America/New_York"))
        event = "KXBTC15M-" + et.strftime("%y%b%d%H%M").upper()
        ticker = event + et.strftime("-%M")

        mkt, why = try_get(get, "/markets/" + ticker)
        if mkt is None:                   # older markets move to this route
            mkt, why = try_get(get, "/historical/markets/" + ticker)
        m = mkt["market"] if mkt else {}

        avg, why_avg = try_get(get_averages, event)
        if avg:
            span = f"{min(avg) - close} to {max(avg) - close}"
            at_close = avg.get(close - 1)
            at_close = f"{at_close:.2f}" if at_close else "missing"
        else:
            span, at_close = why_avg or "empty", "-"
        print(f"{label:<7} {event:<21} {len(avg or {}):>8}  {span:<21}  "
              f"{at_close:>14}  {m.get('expiration_value') or why or '-':>10}  "
              f"{m.get('result') or '-'}")
        time.sleep(0.3)


if __name__ == "__main__":
    main()
