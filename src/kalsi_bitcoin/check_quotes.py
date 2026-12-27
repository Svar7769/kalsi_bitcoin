import time
from datetime import datetime
from zoneinfo import ZoneInfo

from kalsi_bitcoin.check_history import try_get
from kalsi_bitcoin.score import get


def get_quotes(ticker, close):
    """Kalshi's one-minute quotes as {minute_end: (yes_bid, yes_ask)}."""
    params = dict(start_ts=close - 840, end_ts=close, period_interval=1)
    routes = (f"/series/KXBTC15M/markets/{ticker}/candlesticks",
              f"/historical/markets/{ticker}/candlesticks")   # older markets
    why = "empty"
    for route in routes:
        data, error = try_get(lambda: get(route, **params))
        why = error or why
        quotes = {}
        for c in (data or {}).get("candlesticks", []):
            bid, ask = c.get("yes_bid") or {}, c.get("yes_ask") or {}
            b = bid.get("close_dollars") or bid.get("close")
            a = ask.get("close_dollars") or ask.get("close")
            if b is not None and a is not None:
                quotes[c["end_period_ts"]] = (float(b), float(a))
        if quotes:
            return quotes, route.split("/")[1]
    return {}, why


def main():
    last_close = int(time.time()) // 900 * 900
    print("age     market                    route       minutes  bid/ask at 600s  at 300s        at 60s")
    for label, windows in (("30 min", 2), ("1 day", 96), ("7 days", 672),
                           ("20 days", 1920), ("40 days", 3840), ("59 days", 5664)):
        close = last_close - windows * 900
        et = datetime.fromtimestamp(close, ZoneInfo("America/New_York"))
        ticker = "KXBTC15M-" + et.strftime("%y%b%d%H%M").upper() + et.strftime("-%M")
        q, source = get_quotes(ticker, close)
        cells = []
        for left in (600, 300, 60):
            x = q.get(close - left)
            cells.append(f"{x[0]:.3f}/{x[1]:.3f}" if x else "missing")
        print(f"{label:<7} {ticker:<25} {source:<11} {len(q):>7}  "
              f"{cells[0]:<15}  {cells[1]:<13}  {cells[2]}")
        time.sleep(0.3)


if __name__ == "__main__":
    main()
