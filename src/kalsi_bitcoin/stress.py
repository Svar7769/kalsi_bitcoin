import time
from datetime import datetime
from zoneinfo import ZoneInfo

from kalsi_bitcoin.backtest import load_hour
from kalsi_bitcoin.check_history import try_get
from kalsi_bitcoin.check_quotes import get_quotes
from kalsi_bitcoin.compare import blend
from kalsi_bitcoin.diagnose import prob, record
from kalsi_bitcoin.edges import (END, HEAD, START, V2, add_blend, buy, collect,
                                 show, signal)
from kalsi_bitcoin.score import get_averages

T, MARGIN = 60, 0.01                      # the one candidate: blend, 1c, 60 seconds


def late_model(rows, delay):
    """Replace p at 60 s with p from index data that is `delay` seconds old."""
    wanted = {w["close"]: w for w in rows}
    previous = {}
    for close in range(int(START.timestamp()) + 3600, int(END.timestamp()) + 1, 3600):
        current = load_hour(close)
        avg = {**previous, **current}
        for c in range(close - 2700, close + 1, 900):
            if c in wanted:
                try:
                    p = prob(record(avg, c, T + delay), **V2)
                    wanted[c]["p"] = {**wanted[c]["p"], T: p}
                except KeyError:
                    pass
        previous = current


def trades(rows, worse=0.0):
    out = []
    for w in rows:
        v = signal(w, T, w["q"][T], MARGIN)
        if v is not None:
            out.append((w, v - worse))
    return out


def main():
    print("reading saved data", flush=True)
    rows = collect()
    a, b, sa, sb = blend([(w["yes"], w["p"], w["mid"]) for w in rows], T)
    print(f"\nA. WEIGHTS FOR THE LOCKED RULE (all {len(rows)} windows, {T} seconds left)")
    print(f"Kalshi {a:.3f} (error {sa:.3f}), model {b:.3f} (error {sb:.3f})")

    print("\nB. DOES THE CANDIDATE SURVIVE REAL TRADING CONDITIONS?\n" + HEAD)
    add_blend(rows)
    base = trades(rows)
    show("as tested", base)
    show("price 0.5c worse", trades(rows, 0.005))
    show("price 1c worse", trades(rows, 0.01))
    for delay in (2, 5):
        late_model(rows, delay)
        add_blend(rows)
        show(f"index data {delay}s late", trades(rows))
        show(f"index data {delay}s late, 1c worse", trades(rows, 0.01))

    print("\nC. HOW FAR BACK DOES UNTOUCHED DATA GO?")
    print("days ago  market                     averages  ends at close  quote minutes")
    last = int(time.time()) // 3600 * 3600
    for days in (65, 75, 90, 120, 150, 180, 240, 300, 365):
        close = last - days * 86400
        et = datetime.fromtimestamp(close, ZoneInfo("America/New_York"))
        event = "KXBTC15M-" + et.strftime("%y%b%d%H%M").upper()
        ticker = event + et.strftime("-%M")
        avg, why = try_get(get_averages, event)
        quotes, _ = get_quotes(ticker, close)
        ends = "yes" if avg and abs(max(avg) - close) <= 1 else (why or "no")
        print(f"{days:>8}  {ticker:<25} {len(avg or {}):>9}  {ends:<13} {len(quotes):>14}")
        time.sleep(0.3)


if __name__ == "__main__":
    main()
