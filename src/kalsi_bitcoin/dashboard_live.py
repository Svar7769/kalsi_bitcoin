"""Live dashboard using a Kalshi API key. dashboard.py is not changed by this file.

It shows the same page as dashboard.py, but Kalshi sends the Bitcoin index and its
own prices to us as they change. It only reads data and never places orders.
"""
import base64, json, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, padding
from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect

from kalsi_bitcoin.check_quotes import get_quotes
from kalsi_bitcoin.dashboard import PAGE, middle, model, model_at, shown, update_past
from kalsi_bitcoin.edges import fee
from kalsi_bitcoin.live_chart import add_chart
from kalsi_bitcoin.score import get, get_averages, get_market, recover_ticks, unix

PORT = 8051
HOST, PATH = "wss://external-api-ws.kalshi.com", "/trade-api/ws/v2"
lock = threading.Lock()
live = {"ticker": None, "bid": None, "ask": None, "raw": {}, "index_ok": True, "note": "",
        "flow": [], "joined": False}
state = {"status": "starting"}


def say(text):
    print(time.strftime("%H:%M:%S"), text, flush=True)


# ---------- 1. Your key and Kalshi's live feed ----------

def load_settings():
    """Read KALSHI_KEY_ID and KALSHI_KEY_FILE from the .env file in the project folder."""
    env = Path(__file__).resolve().parents[2] / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            name, sign, value = line.partition("=")
            if sign and not name.strip().startswith("#"):
                os.environ.setdefault(name.strip(), value.strip().strip("'\""))
    for name in ("KALSHI_KEY_ID", "KALSHI_KEY_FILE"):
        if not os.environ.get(name) or "your-key-id" in os.environ[name]:
            raise SystemExit(f"{name} is missing. Add it to {env}")
    path = Path(os.environ["KALSHI_KEY_FILE"]).expanduser()
    if not path.exists():
        raise SystemExit(f"There is no key file at {path}")
    if path.stat().st_mode & 0o077:
        path.chmod(0o600)                          # only you can read it
    os.environ["KALSHI_KEY_FILE"] = str(path)
    try:
        login()
    except (ValueError, TypeError) as e:
        raise SystemExit(f"{path} is not a usable private key ({type(e).__name__}). "
                         "It should start with -----BEGIN")


def check_key():
    """Log in once and say what this key can do."""
    try:
        with connect(HOST + PATH, additional_headers=login(), open_timeout=10) as ws:
            print("Key: accepted")
            ws.send(json.dumps({"id": 1, "cmd": "subscribe", "params": {
                "channels": ["cfbenchmarks_value"], "index_ids": ["BRTI"]}}))
            end = time.time() + 10
            while time.time() < end:
                try:
                    m = json.loads(ws.recv(timeout=1))
                except TimeoutError:
                    continue
                if m.get("type") == "error":
                    return print(f"Live Bitcoin index: refused, {m.get('msg')}")
                if m.get("type") == "cfbenchmarks_value":
                    price = float(json.loads(m["msg"]["data"])["value"])
                    return print(f"Live Bitcoin index: working, now ${price:,.2f}")
            print("Live Bitcoin index: no answer in 10 seconds, try again")
    except InvalidStatus as e:
        code = e.response.status_code
        print(f"Key: refused ({code}). Check that the key ID belongs to this key file, "
              "and that your Mac sets its clock automatically.")
    except Exception as e:
        print(f"Could not reach Kalshi: {type(e).__name__}")


def login():
    with open(os.environ["KALSHI_KEY_FILE"], "rb") as f:
        key = serialization.load_pem_private_key(f.read(), password=None)
    stamp = str(int(time.time() * 1000))
    text = (stamp + "GET" + PATH).encode()
    if isinstance(key, ed25519.Ed25519PrivateKey):
        signed = key.sign(text)
    else:
        signed = key.sign(text, padding.PSS(mgf=padding.MGF1(hashes.SHA256()),
                                            salt_length=padding.PSS.DIGEST_LENGTH), hashes.SHA256())
    return {"KALSHI-ACCESS-KEY": os.environ["KALSHI_KEY_ID"], "KALSHI-ACCESS-TIMESTAMP": stamp,
            "KALSHI-ACCESS-SIGNATURE": base64.b64encode(signed).decode()}


def dollars(msg, name):
    if msg.get(name + "_dollars") is not None:
        return float(msg[name + "_dollars"])
    return msg[name] / 100 if msg.get(name) is not None else None


def amount(msg, name):
    value = msg.get(name + "_fp", msg.get(name))
    return None if value is None else float(value)


def add_flow(second, volume, interest):
    """Remember [second, contracts traded so far, open interest]. Call this with the lock held."""
    if volume is None or interest is None:
        return
    flow = live["flow"]
    if flow:
        second, volume = max(second, flow[-1][0]), max(volume, flow[-1][1])
        if second == flow[-1][0]:
            flow.pop()
        elif live["joined"] and second - flow[-1][0] > 1:
            flow.append([second - 1] + flow[-1][1:])   # nothing traded until now
    flow.append([second, volume, interest])


def past_flow(ticker, opened, close):
    """Kalshi's volume per minute for the part of the window we missed."""
    try:
        data = get(f"/series/KXBTC15M/markets/{ticker}/candlesticks",
                   start_ts=opened, end_ts=close, period_interval=1)
        flow, total = [[opened, 0.0, 0.0]], 0.0
        for c in sorted(data.get("candlesticks", []), key=lambda c: c["end_period_ts"]):
            total += amount(c, "volume") or 0
            if opened < c["end_period_ts"] <= time.time():
                flow.append([c["end_period_ts"], total, amount(c, "open_interest") or 0])
        if len(flow) > 1 or time.time() - opened < 90:
            return flow
    except Exception as e:
        say(f"older volume: {type(e).__name__}")
    return []


def handle(m, sids):
    kind, msg = m.get("type"), m.get("msg") or {}
    if kind == "cfbenchmarks_value" and msg.get("index_id") == "BRTI":
        frame = json.loads(msg["data"])
        with lock:
            live["raw"][int(frame["time"]) // 1000] = float(frame["value"])
    elif kind == "ticker":
        with lock:
            if msg.get("market_ticker") == live["ticker"]:
                for side in ("bid", "ask"):
                    value = dollars(msg, "yes_" + side)
                    if value is not None:
                        live[side] = value
                add_flow(int(msg.get("ts_ms") or time.time() * 1000) // 1000,
                         amount(msg, "volume"), amount(msg, "open_interest"))
                live["joined"] = True
    elif kind == "subscribed":
        sids[msg.get("channel")] = msg.get("sid")
    elif kind == "error":
        say(f"Kalshi: {msg}")
        if m.get("id") == 1:                       # the index request was refused
            live["index_ok"] = False
            say("No access to the live index, using the public one every 5 seconds")


def feed():
    """Stay connected, and wait longer after each failure."""
    wait = 1
    while True:
        try:
            with connect(HOST + PATH, additional_headers=login(), open_timeout=10) as ws:
                say("connected to Kalshi")
                live["note"], current, sids, number = "", None, {}, 1
                live["joined"] = False
                if live["index_ok"]:
                    ws.send(json.dumps({"id": 1, "cmd": "subscribe", "params": {
                        "channels": ["cfbenchmarks_value"], "index_ids": ["BRTI"]}}))
                while True:
                    if live["ticker"] != current:  # a new 15-minute window
                        if sids.get("ticker"):
                            number += 1
                            ws.send(json.dumps({"id": number, "cmd": "unsubscribe",
                                                "params": {"sids": [sids.pop("ticker")]}}))
                        current, number = live["ticker"], number + 1
                        ws.send(json.dumps({"id": number, "cmd": "subscribe", "params": {
                            "channels": ["ticker"], "market_tickers": [current],
                            "send_initial_snapshot": True}}))
                    try:
                        handle(json.loads(ws.recv(timeout=0.5)), sids)
                        wait = 1
                    except TimeoutError:
                        pass
        except InvalidStatus as e:
            code = e.response.status_code
            live["note"] = f"Kalshi refused the login ({code})"
            wait = max(wait, 30)
        except Exception as e:                     # network trouble, try again
            live["note"] = f"{type(e).__name__}: {e}"[:150]
        say(f"{live['note'] or 'disconnected'}, trying again in {wait} seconds")
        time.sleep(wait)
        wait = min(wait * 2, 60)


# ---------- 2. Prices ----------

class Prices:
    """One price per second: public history first, then the real index on top."""
    def __init__(self):
        self.ticks, self.avg, self.checked = {}, {}, False

    def load(self, event):
        self.avg = get_averages(event)
        self.ticks = recover_ticks(self.avg)

    def add_live(self):
        """Returns False if too many seconds are missing."""
        with lock:
            raw = dict(live["raw"])
        for s in sorted(raw):
            last = max(self.ticks)
            if s - last > 10:
                return False
            for gap in range(last + 1, s):         # a missed second keeps the last price
                self.ticks[gap] = self.ticks[gap - 1]
            self.ticks[s] = raw[s]
        newest = max(self.ticks)
        self.ticks = {s: v for s, v in self.ticks.items() if s > newest - 3700}
        with lock:
            for s in [s for s in live["raw"] if s < newest - 120]:
                del live["raw"][s]
        return True

    def check(self, event):
        """Once: do the live prices line up with Kalshi's public averages?"""
        with lock:
            raw = dict(live["raw"])
        if self.checked or len(raw) < 90:
            return
        self.checked = True
        avg, best = get_averages(event), []
        for shift in (-1, 0, 1):
            miss = [abs(sum(raw[s - i] for i in range(60)) / 60 - avg[s + shift])
                    for s in raw if s + shift in avg and all(s - i in raw for i in range(60))]
            if miss:
                best.append((sum(miss) / len(miss), shift))
        if best:
            miss, shift = min(best)
            say(f"timing check: average difference ${miss:.3f}, "
                + ("good" if shift == 0 and miss < 0.05 else f"best shift {shift} seconds, please report this"))


# ---------- 3. Put it together ----------

def older_windows():
    """Load finished windows in the background, slowly."""
    pause = 5
    while True:
        if "open" in state:
            try:
                update_past(state["open"])
                pause = 5
            except Exception as e:
                pause = min(max(pause * 2, 30), 300)
                say(f"older windows: {type(e).__name__}: {e}"[:150] + f", trying again in {pause} seconds")
        time.sleep(pause)


def new_window():
    mkt = get_market()
    opened, close = unix(mkt["open_time"]), unix(mkt["close_time"])
    if not opened <= time.time() < close:
        return None
    flow = past_flow(mkt["ticker"], opened, close)
    with lock:
        live["ticker"], live["flow"], live["joined"] = mkt["ticker"], flow, False
        add_flow(int(time.time()), amount(mkt, "volume"), amount(mkt, "open_interest"))
        live["bid"], live["ask"] = float(mkt["yes_bid_dollars"]), float(mkt["yes_ask_dollars"])
    return dict(ticker=mkt["ticker"], event=mkt["event_ticker"], open=opened, close=close,
                K=float(mkt["floor_strike"]), points=[])


def run():
    global state
    prices, w, wait, polled = Prices(), None, 2, 0
    while True:
        try:
            if w is None or time.time() >= w["close"]:
                if w:
                    state = dict(state, status="waiting")
                new = new_window()
                if new is None:
                    time.sleep(2)
                    continue
                prices.load(new["event"])
                quotes, _ = get_quotes(new["ticker"], new["close"])
                new["points"] = [[s - new["open"], model_at(prices.avg, s, new["close"], new["K"]),
                                  middle(quotes.get(s))]
                                 for s in range(new["open"] + 30, max(prices.ticks), 30)]
                w = new                            # only once everything has loaded
            if live["index_ok"]:
                if not prices.add_live():
                    say("missed too many seconds, reloading the history")
                    prices.load(w["event"])
                    with lock:
                        live["raw"].clear()
                prices.check(w["event"])
            elif time.time() - polled > 5:
                polled = time.time()
                prices.load(w["event"])
            now = min(max(prices.ticks), w["close"] - 1)
            if now < w["open"]:
                time.sleep(0.5)
                continue
            r = model(prices.ticks, now, w["close"], w["K"])
            with lock:
                bid, ask = live["bid"], live["ask"]
                flow = [[s - w["open"], v, i] for s, v, i in live["flow"]]
            mid, opened = middle((bid, ask)), w["open"]
            if not w["points"] or now - opened >= w["points"][-1][0] + 3:
                w["points"].append([now - opened, r["p"], mid])
            price = [[s - opened, round(prices.ticks[s] - w["K"], 2)]
                     for s in range(opened, now, 5) if s in prices.ticks]
            price.append([now - opened, round(prices.ticks[now] - w["K"], 2)])
            state = dict(r, status="error" if live["note"] else "ok", strike=w["K"], open=opened,
                         close=w["close"], now=now, mid=mid, bid=bid, ask=ask,
                         need_up=ask + fee(ask), need_down=1 - bid + fee(1 - bid),
                         price=price, points=list(w["points"]), past=shown(),
                         flow=flow, t0=min(prices.ticks),
                         tk=[round(prices.ticks[s], 2) for s in range(min(prices.ticks), now + 1)])
            wait = 2
            time.sleep(0.5)
        except Exception as e:                     # keep running, show it on the page
            state = dict(state, status="error")
            say(f"{type(e).__name__}: {e}"[:200] + f", trying again in {wait} seconds")
            time.sleep(wait)
            wait = min(wait * 2, 60)


# ---------- 4. The page: the one from dashboard.py, refreshed every second ----------

PAGE = add_chart(PAGE.replace("setTimeout(load,2000)", "setTimeout(load,1000)")
        .replace("'Bitcoin, '", "'Bitcoin live, '")
        .replace("Signal, practice only", "Signal, lost money in tests"))


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/data":
            body, kind = json.dumps(state).encode(), "application/json"
        elif self.path == "/":
            body, kind = PAGE.encode(), "text/html; charset=utf-8"
        else:
            return self.send_error(404)
        try:
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *args):
        pass


def main():
    load_settings()
    if "check" in sys.argv[1:]:
        return check_key()
    threading.Thread(target=run, daemon=True).start()
    while live["ticker"] is None:                  # wait for the first market
        time.sleep(0.2)
    threading.Thread(target=feed, daemon=True).start()
    threading.Thread(target=older_windows, daemon=True).start()
    print(f"Open http://localhost:{PORT} in your browser. Press Ctrl+C to stop.", flush=True)
    try:
        ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    main()