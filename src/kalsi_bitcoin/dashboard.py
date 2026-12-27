"""Live dashboard for Kalshi's 15-minute Bitcoin market. No API key needed.

The volatility formula (EWMA with a 5-minute half-life) follows
github.com/milestgg/BTC15min, MIT License, Copyright (c) 2026 milestgg.
"""
import json, math, threading, time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

from kalsi_bitcoin.check_quotes import get_quotes
from kalsi_bitcoin.edges import fee
from kalsi_bitcoin.score import get_averages, get_market, recover_ticks, score, unix
from kalsi_bitcoin.versus import CAP, FLOOR, HALF_LIFE

PORT, EVERY, PAST = 8050, 5, 30                   # port, refresh seconds, past windows
state = {"status": "starting"}


# ---------- 1. Model ----------

def volatility(ticks, now):
    keep, top, bottom = 0.5 ** (1 / HALF_LIFE), 0.0, 0.0
    for s in range(max(min(ticks) + 1, now - 3599), now + 1):
        top = keep * top + math.log(ticks[s] / ticks[s - 1]) ** 2
        bottom = keep * bottom + 1
    return min(max(math.sqrt(top / bottom), FLOOR), CAP)


def ema(values, n):
    out = [values[0]]
    for v in values[1:]:
        out.append(out[-1] + 2 / (n + 1) * (v - out[-1]))
    return out


def rsi(prices, n=14):
    moves = [b - a for a, b in zip(prices, prices[1:])]
    up = sum(max(m, 0) for m in moves[:n]) / n
    down = sum(max(-m, 0) for m in moves[:n]) / n
    for m in moves[n:]:
        up, down = (up * (n - 1) + max(m, 0)) / n, (down * (n - 1) + max(-m, 0)) / n
    return 50.0 if up + down == 0 else 100 * up / (up + down)


def indicators(ticks, now):
    """Common indicators. Shown for information, they do not change the model."""
    marks = [s for s in range(now // 60 * 60 - 3600, now + 1, 60) if s in ticks]
    prices = [ticks[s] for s in marks] + ([ticks[now]] if now % 60 else [])
    if len(prices) < 40:
        return None
    line = [a - b for a, b in zip(ema(prices, 12), ema(prices, 26))]
    last = prices[-20:]
    mean = sum(last) / 20
    spread = math.sqrt(sum((v - mean) ** 2 for v in last) / 20)
    recent = [ticks[s] for s in range(now - 839, now + 1) if s in ticks]
    low, high = min(recent), max(recent)
    return dict(rsi=rsi(prices), macd=line[-1] - ema(line, 9)[-1],
                trend=ema(prices, 9)[-1] - ema(prices, 21)[-1],
                low_band=mean - 2 * spread, high_band=mean + 2 * spread, price=prices[-1],
                stoch=100 * (prices[-1] - low) / (high - low) if high > low else 50.0,
                change=ticks[now] - ticks.get(now - 600, ticks[now]))


def model(ticks, now, close, K):
    S, tau, sigma = ticks[now], close - 1 - now, volatility(ticks, now)
    m = min(tau, 60)
    done = [ticks[s] for s in range(close - 60, now + 1)]
    so_far = sum(done) / len(done) if done else None
    E = S if m == 60 else ((60 - m) * so_far + m * S) / 60
    V = (tau - m) + m * (m + 1) * (2 * m + 1) / 21600
    return dict(p=score(S, K, tau, sigma, so_far)[1], gap=E - K, step=S * sigma,
                typical=S * sigma * math.sqrt(V), ind=indicators(ticks, now))


def model_at(avg, now, close, K):
    """Model p at an earlier second, using only data up to that second."""
    try:
        ticks = recover_ticks({s: v for s, v in avg.items() if now - 3600 <= s <= now})
        return model(ticks, now, close, K)["p"]
    except (KeyError, ValueError):
        return None


# ---------- 2. Finished windows ----------

SAVED = Path("data/past_windows.json")
try:
    past = {w["close"]: w for w in json.loads(SAVED.read_text())}
except (OSError, ValueError, KeyError, TypeError):
    past = {}


def ny_name(close):
    et = datetime.fromtimestamp(close, ZoneInfo("America/New_York"))
    return "KXBTC15M-" + et.strftime("%y%b%d%H%M").upper(), et.strftime("-%M")


def middle(q):
    return sum(q) / 2 if q and q[1] > q[0] else None


def finished(avg, close):
    """Path, result and model forecast of one finished window."""
    if not all(s in avg for s in range(close - 901, close)):
        return None
    K, end = round(avg[close - 901], 2), round(avg[close - 1], 2)
    path = [round(avg[s] - K, 2) for s in range(close - 901, close, 30)]
    return dict(close=close, target=K, end=end, move=round(end - K, 2), up=end >= K,
                path=path + [round(end - K, 2)], p=model_at(avg, close - 300, close, K),
                mid=None, quote=None, asked=0)


later, tries = {}, {}                              # when to try a failed window again


def add_windows(wanted):
    """One request covers three windows. A failure never blocks the others."""
    missing = [c for c in wanted if c not in past and time.time() >= later.get(c, 0)]
    if not missing:
        return False
    first = missing[0]
    n = tries[first] = tries.get(first, 0) + 1
    later[first] = time.time() + min(5 * 2 ** n, 900)
    source = ny_name(first + 900 * (n % 2 == 0))[0]  # every second try, ask the next window
    try:
        avg = get_averages(source)
    except Exception as e:
        if getattr(getattr(e, "response", None), "status_code", None) == 429:
            raise                                  # Kalshi is busy, wait for everything
        print(f"Window {source}: {type(e).__name__}, trying again later", flush=True)
        return True
    for close in (first, first - 900, first - 1800):
        if close in wanted and close not in past:
            w = finished(avg, close)
            if w:
                past[close] = w
    return True


def add_quote():
    """Kalshi's old prices are only details for the pointer, so they come last."""
    for close in sorted(past, reverse=True):
        w = past[close]
        if w["mid"] is None and w.get("asked", 0) < 3:
            event, minute = ny_name(close)
            quotes, why = get_quotes(event + minute, close)
            if not quotes and "429" in str(why):
                raise RuntimeError("Kalshi is busy, older prices will load later")
            quote = quotes.get(close - 300)
            past[close] = dict(w, quote=quote, mid=middle(quote), asked=w.get("asked", 0) + 1)
            return True
    return False


def update_past(opened):
    """Fill the list a little on every call: first the windows, then the details."""
    wanted = [opened - 900 * i for i in range(PAST)]
    for close in list(past):
        if close not in wanted or not past[close]:
            del past[close]
    before = len(past)
    asked = add_windows(wanted)
    if asked:
        add_windows(wanted)
    if len(past) > before or (not asked and add_quote()):
        SAVED.parent.mkdir(exist_ok=True)
        SAVED.write_text(json.dumps(list(past.values())))


# ---------- 3. Keep the state fresh ----------

window = {"open": None, "points": []}              # [seconds, model p, Kalshi]


def update():
    mkt = get_market()
    avg = get_averages(mkt["event_ticker"])
    now, K = max(avg), float(mkt["floor_strike"])
    opened, close = unix(mkt["open_time"]), unix(mkt["close_time"])
    if not opened <= now < close:
        return {"status": "waiting"}
    ticks = recover_ticks(avg)
    r = model(ticks, now, close, K)
    bid, ask = float(mkt["yes_bid_dollars"]), float(mkt["yes_ask_dollars"])
    mid = middle((bid, ask))
    if window["open"] != opened:                   # fill in what we missed
        quotes, _ = get_quotes(mkt["ticker"], close)
        window["points"] = [[s - opened, model_at(avg, s, close, K),
                             middle(quotes.get(s))] for s in range(opened + 30, now, 30)]
        window["open"] = opened
    points = window["points"]
    if not points or points[-1][0] < now - opened:
        points.append([now - opened, r["p"], mid])
    price = [[s - opened, round(ticks[s] - K, 2)] for s in range(opened, now, 5)]
    price.append([now - opened, round(ticks[now] - K, 2)])
    return dict(r, status="ok", strike=K, open=opened, close=close, now=now, mid=mid,
                bid=bid, ask=ask, need_up=ask + fee(ask), need_down=1 - bid + fee(1 - bid),
                price=price, points=list(points))


def shown():
    return [past[c] for c in sorted(past, reverse=True) if past[c]]


def loop():
    global state
    wait, past_after = 0, 0
    while True:
        begin = time.time()
        try:
            state = dict(update(), past=shown())   # show the live part first
            wait = 0
        except Exception as e:                     # keep running, show it on the page
            reply = getattr(e, "response", None)
            busy = getattr(reply, "status_code", None) == 429
            if busy:
                asked = reply.headers.get("Retry-After", "")
                wait = max(min(wait * 2 or 10, 60), int(asked) if asked.isdigit() else 0)
            state = dict(state, status="busy" if busy else "error")
            print(f"Kalshi is busy, waiting {wait} seconds" if busy
                  else f"{type(e).__name__}: {e}", flush=True)
        if state["status"] == "ok" and begin >= past_after:
            try:
                update_past(state["open"])
                state = dict(state, past=shown())
            except Exception as e:                 # older windows can wait
                past_after = time.time() + 30
                print(f"Older windows: {e}", flush=True)
        time.sleep(max(wait, 0.5, EVERY - (time.time() - begin)))


# ---------- 4. The page ----------

PAGE = r"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Bitcoin</title>
<style>
:root{--ink:#1a1a1a;--mut:#6b6b6b;--line:#e4e4e4;--bg:#fff;--a:#257de0;--b:#8a8a8a;--up:#1b7f3b;--dn:#c0392b}
@media(prefers-color-scheme:dark){:root{--ink:#eee;--mut:#a0a0a0;--line:#383838;--bg:#181818;--a:#4a9bf2;--b:#8f8f8f;--up:#4cc274;--dn:#f0776a}}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.4 system-ui,sans-serif;font-variant-numeric:tabular-nums}
main{max-width:640px;margin:0 auto;padding:28px 20px}
.top{display:flex;justify-content:space-between;color:var(--mut)}
.two{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:18px 28px;margin-top:22px}#gap,#est,.big{font-size:27px;font-weight:600}
.mut{color:var(--mut)}
.bar{display:grid;grid-template-columns:62px 1fr 58px;gap:12px;align-items:center;margin-top:10px}
.bar b{font-size:20px;font-weight:600;text-align:right}
.track{height:14px;background:var(--line);border-radius:3px;position:relative}
.track i{display:block;height:100%;width:0;border-radius:3px}
.track::after{content:"";position:absolute;left:50%;top:-3px;bottom:-3px;width:2px;background:var(--mut)}
#ask{margin:30px 0 0}svg{display:block;width:100%}#s{margin-top:30px}svg text{font-size:13px;fill:var(--mut)}
#s{cursor:crosshair;touch-action:pan-y}.bar,.row{cursor:default}.bar:hover .track,.bar:focus .track{outline:1px solid var(--mut);outline-offset:3px}.row:hover,.row:focus{background:color-mix(in srgb,var(--line) 45%,transparent)}
#tip{position:fixed;z-index:9;pointer-events:none;background:var(--bg);border:1px solid var(--mut);border-radius:6px;padding:8px 11px;font-size:14px;max-width:270px}
#tip b{display:block;font-weight:600;margin-bottom:2px}#tip div{display:flex;justify-content:space-between;gap:18px}#tip span:first-child{color:var(--mut)}
#ih{margin-top:30px}#ind{display:grid;grid-template-columns:repeat(3,1fr);gap:16px 20px;margin-top:8px}#ind>div{cursor:default}#ind span{display:block;color:var(--mut);font-size:14px}#ind b{display:block;font-weight:600;font-size:18px}
#note{margin-top:14px}#streak{margin:34px 0 2px;font-size:20px;font-weight:600}#ph{margin:0 0 8px}
.head{font-size:13px;padding-bottom:4px;border:0!important;background:none!important}.head span{text-align:right}.said{text-align:right;white-space:nowrap}.row b{white-space:nowrap}.row{display:grid;white-space:nowrap;grid-template-columns:74px 1fr 68px 116px 92px;gap:10px;align-items:center;border-top:1px solid var(--line)}
.row b{font-weight:600;text-align:right}
@media(max-width:480px){.row{grid-template-columns:66px 1fr 106px 84px;gap:6px;min-height:28px;font-size:15px}.row svg,.head span:nth-child(2){display:none}}
</style></head><body><main>
<div class="top"><span id="win">Loading</span><span id="left"></span></div>
<div id="note" role="status" hidden></div>
<div class="two"><div><div class="mut">Now</div><div id="gap"></div><div class="mut" id="target"></div></div><div><div class="mut">Estimated finish</div><div id="est"></div><div class="mut" id="rng"></div></div></div>
<div id="ask">Chance of finishing up</div>
<div class="bar" id="bm" tabindex="0"><span>Model</span><div class="track"><i id="mb" style="background:var(--a)"></i></div><b id="mp"></b></div>
<div class="bar" id="bk" tabindex="0"><span>Kalshi</span><div class="track"><i id="kb" style="background:var(--b)"></i></div><b id="kp"></b></div>
<div class="two"><div><div class="mut">Likely outcome</div><div id="out" class="big"></div><div class="mut" id="outn"></div></div><div id="sigbox" tabindex="0"><div class="mut">Signal, practice only</div><div id="sig" class="big"></div><div class="mut" id="sign"></div></div></div>
<svg id="s" height="294" role="img" aria-label="Bitcoin price against the target"></svg>
<div id="ih" class="mut" hidden>Indicators, 1-minute prices</div><div id="ind"></div>
<div id="streak"></div><div id="ph" class="mut"></div><div id="past"></div><div id="tip" hidden></div>
</main><script>
const $=i=>document.getElementById(i);let D=null,seen='',SC=0,SW=0,hov=null,G=null;
const pc=v=>v==null?'-':v>.99?'>99%':v<.01?'<1%':Math.round(v*100)+'%';
const usd=v=>(v<0?'-$':'+$')+Math.round(Math.abs(v)).toLocaleString(),full=v=>'$'+v.toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2}),cent=v=>(v*100).toFixed(1).replace('.0','')+'\u00a2';
const hms=s=>new Date(s*1000).toLocaleTimeString([],{hour:'numeric',minute:'2-digit',second:'2-digit'});
const fit=v=>[100,200,400,800,1600,3200,6400].find(x=>x>=v)||12800;
const hm=s=>new Date(s*1000).toLocaleTimeString([],{hour:'numeric',minute:'2-digit'});
function clock(){if(!D)return;const n=Date.now()/1000,l=Math.max(0,Math.round(D.close-n)),age=n-D.now;
$('left').textContent=Math.floor(l/60)+':'+String(l%60).padStart(2,'0')+' left';
const m=l===0||D.status==='waiting'?'Waiting for the next window':D.status==='busy'?'Kalshi asked us to slow down. Trying again soon.':D.status==='error'||age>20?'Connection problem. These numbers are old.':'';
$('note').hidden=!m;$('note').textContent=m}
function bar(b,t,v){$(b).style.width=(v==null?0:v*100)+'%';$(t).textContent=pc(v)}
function show(){const last=D.close-1-D.now<60,g=last?D.gap:D.price[D.price.length-1][1],r=Math.round(Math.abs(g));
$('win').textContent='Bitcoin, '+hm(D.open)+' to '+hm(D.close);
$('gap').textContent=r?'$'+r.toLocaleString()+(g>0?' above target':' below target'):'At the target';
$('target').textContent='Target $'+D.strike.toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2});
const E=D.strike+D.gap,d0=v=>'$'+Math.round(v).toLocaleString();$('est').textContent=d0(E);$('rng').textContent='Likely '+d0(E-2*D.typical)+' to '+d0(E+2*D.typical);bar('mb','mp',D.p);bar('kb','kp',D.mid);showSignal();draw();showInd();showPast()}
function below(v){const x=(v-D.gap)/Math.max(D.typical,.01)/.82,c=6/(6+x*x);
return .5+x/Math.sqrt(6+x*x)*(1+c/2+3*c*c/8)/2}
// The chance that the final average lands in each price zone. Zones above the target add up to "up".
function zones(Y,R,W,T){const z=SC/4,list=[];for(let i=-4;i<4;i++)list.push([i*z,(i===3?1:below(i*z+z))-(i===-4?0:below(i*z))]);
const up=1-below(0);for(const d of list)d[1]*=d[0]>=0?D.p/Math.max(up,1e-9):(1-D.p)/Math.max(1-up,1e-9);
const top=Math.max(...list.map(d=>d[1]));let o=`<text x="${W-3}" y="${T-9}" text-anchor="end">Finish</text>`;
for(const[v,q]of list){const y=Y(v+z),h=Y(v)-y,best=q===top;
o+=`<rect x="${R+4}" y="${y+1}" width="${W-R-6}" height="${h-2}" rx="3" fill="var(--a)" opacity="${(.04+.42*q/top).toFixed(2)}"/>`;
if(q>=.01)o+=`<text x="${(R+W+2)/2}" y="${y+h/2+4.5}" text-anchor="middle" style="fill:var(--ink);font-weight:${best?600:400}">${q>.99?'>99%':Math.round(q*100)+'%'}</text>`}return o}
function draw(){const W=Math.max(280,$('s').clientWidth),H=294,T=24,B=H-26,R=W-58,L=66,el=D.now-D.open,w=D.close-1-D.now;
const g=D.price[D.price.length-1][1],top=Math.max(...D.price.map(d=>Math.abs(d[1])));
if(SW!==D.open){SW=D.open;SC=fit(Math.max(top,Math.abs(g)+2*D.step*Math.sqrt(w)))}else SC=Math.max(SC,fit(top));
const X=u=>L+(R-L)*u/900,Y=v=>(T+B)/2-(B-T)/2*v/SC;G={X,Y,L,R,T,B,el,g,w};
const band=k=>{const a=[],b=[];for(let i=0;i<=30;i++){const x=X(el+w*i/30),h=k*D.step*Math.sqrt(w*i/30);a.push(x+','+Y(g+h));b.unshift(x+','+Y(g-h))}return `<polygon clip-path="url(#c)" points="${a.concat(b).join(' ')}" fill="var(--a)" opacity=".15"/>`};
let o=`<clipPath id="c"><rect x="${L}" y="${T}" width="${R-L}" height="${B-T}"/></clipPath><rect x="${X(840)}" y="${T}" width="${X(900)-X(840)}" height="${B-T}" fill="var(--line)" opacity=".45"/>`;
for(const k of[1,.75,.5,.25,-.25,-.5,-.75,-1])o+=`<line x1="${L}" x2="${R}" y1="${Y(k*SC)}" y2="${Y(k*SC)}" stroke="var(--line)"/><text x="${L-7}" y="${Y(k*SC)+4}" text-anchor="end">${usd(k*SC)}</text>`;
o+=band(2.01)+band(1.18)+band(.59)+zones(Y,R,W,T);
o+=`<line x1="${L}" x2="${R}" y1="${Y(0)}" y2="${Y(0)}" stroke="var(--ink)" stroke-width="1.5" stroke-dasharray="6 4"/><text x="${L-7}" y="${Y(0)+2}" text-anchor="end" style="fill:var(--ink);font-weight:600">${'$'+Math.round(D.strike).toLocaleString()}</text><text x="${L-7}" y="${Y(0)+14}" text-anchor="end" style="font-size:11px">target</text>`;
o+=`<polyline points="${D.price.map(d=>X(d[0])+','+Y(d[1])).join(' ')}" fill="none" stroke="var(--a)" stroke-width="2.5" stroke-linejoin="round"/><circle cx="${X(el)}" cy="${Y(g)}" r="5" fill="var(--a)"/>`;
for(const u of W<480?[0,900]:[0,300,600,900])o+=`<text x="${X(u)}" y="${H-6}" text-anchor="${u===0?'start':u===900?'end':'middle'}">${hm(D.open+u)}</text>`;
$('s').setAttribute('viewBox',`0 0 ${W} ${H}`);$('s').innerHTML=o+'<g id="h"></g>';if(hov&&hov.fn)hov.fn()}
function tip(x,y,title,rows){const t=$('tip');t.replaceChildren();const b=document.createElement('b');b.textContent=title;t.append(b);
for(const r of rows){const d=document.createElement('div');for(const c of r){const q=document.createElement('span');q.textContent=c;d.append(q)}t.append(d)}
t.hidden=false;const W=t.offsetWidth,H=t.offsetHeight;t.style.left=Math.max(8,x+W+24>innerWidth?x-W-16:x+16)+'px';t.style.top=Math.max(8,Math.min(innerHeight-H-8,y-H/2))+'px'}
function off(){hov=null;$('tip').hidden=true;if($('h'))$('h').innerHTML=''}
function overChart(e){const cx=e.clientX,cy=e.clientY;hov={fn(){if(!G)return;const q=$('s').getBoundingClientRect(),u=Math.max(0,Math.min(899,(cx-q.left-G.L)/(G.R-G.L)*900));
const line=x=>`<line x1="${x}" x2="${x}" y1="${G.T}" y2="${G.B}" stroke="var(--mut)"/>`,end=u>=840?[['Final minute','average decides']]:[];
if(u<=G.el){const d=D.price.reduce((m,c)=>Math.abs(c[0]-u)<Math.abs(m[0]-u)?c:m),f=i=>{let v=null;for(const k of D.points)if(k[0]<=d[0]+5&&k[i]!=null)v=k[i];return pc(v)};
$('h').innerHTML=line(G.X(d[0]))+`<circle cx="${G.X(d[0])}" cy="${G.Y(d[1])}" r="5" fill="var(--bg)" stroke="var(--a)" stroke-width="2.5"/>`;
tip(cx,cy,hms(D.open+d[0]),[['Bitcoin',full(D.strike+d[1])],['From target',usd(d[1])],['Model, up',f(1)],['Kalshi, up',f(2)],...end])}
else{const h=D.step*Math.sqrt(u-G.el),r=k=>usd(G.g-k*h)+' to '+usd(G.g+k*h);$('h').innerHTML=line(G.X(u));tip(cx,cy,hms(D.open+u),[['5 in 10 times',r(.59)],['8 in 10',r(1.18)],['19 in 20',r(2.01)],...end])}}};hov.fn()}
$('s').addEventListener('pointermove',overChart);$('s').addEventListener('pointerdown',overChart);$('s').addEventListener('pointerleave',off);
function over(el,fn){const at=e=>{const q=el.getBoundingClientRect(),x=e.clientX||q.left+90,y=e.clientY||q.bottom+50;hov={fn(){tip(x,y,...fn())}};hov.fn()};
for(const n of['pointermove','pointerdown','focus'])el.addEventListener(n,e=>D&&at(e));el.addEventListener('pointerleave',off);el.addEventListener('blur',off)}
over($('bm'),()=>['Why the model says '+pc(D.p),[['Gap to target',usd(D.gap)],['Typical move left','$'+Math.round(D.typical)],['Past test','1,920 windows'],['Accuracy','just behind Kalshi']]]);
over($('bk'),()=>['Kalshi prices',[['Buy up',cent(D.ask)],['Buy down',cent(1-D.bid)],['Up must win','over '+cent(D.need_up).replace('\u00a2','%')],['Down must win','over '+cent(D.need_down).replace('\u00a2','%')],['','after fees']]]);
// The signal trusts Kalshi first and moves only a quarter of the way to our model.
const FEE=x=>.07*x*(1-x);
function signal(p,bid,ask){if(p==null||bid==null||!(ask>bid))return null;const mid=(bid+ask)/2,q=mid+.25*(p-mid);
const up={side:'up',price:ask,worth:q},dn={side:'down',price:1-bid,worth:1-q};
for(const k of[up,dn])k.edge=k.worth-k.price-FEE(k.price);const b=up.edge>dn.edge?up:dn;b.go=b.edge>.01&&b.price<1;return b}
function showSignal(){const p=D.p,side=p>=.55?'Up':p<=.45?'Down':'',k=D.mid==null?'':D.mid>=.55?'Up':D.mid<=.45?'Down':'';
$('out').textContent=side||'Too close to call';$('outn').textContent=!k?(D.mid==null?'No Kalshi price':'Kalshi: too close to call'):k===side?'Kalshi agrees':'Kalshi says '+k.toLowerCase();
const b=signal(p,D.bid,D.ask),old=Date.now()/1000-D.now>14||D.status!=='ok',late=D.close-D.now<=60;
$('sig').textContent=b&&b.go&&!old&&!late?'Buy '+b.side+' at '+cent(b.price):'No trade';
$('sign').textContent=old?'Data is too old':late?'Final minute, our data is too slow':!b?'No usable price':b.go?'Worth about '+cent(b.worth):'Difference does not cover the fees'}
over($('sigbox'),()=>{const b=signal(D.p,D.bid,D.ask);return['How the signal works',b?[['Best side','buy '+b.side],['Price',cent(b.price)],['Fee',cent(FEE(b.price))],['Estimated worth',cent(b.worth)],['Left after fee',cent(b.edge)],['Needed','over 1\u00a2'],['Proven to profit','no']]:[['No usable price','']]]});
const INFO=[
['RSI',i=>[Math.round(i.rsi),i.rsi>70?'Overbought':i.rsi<30?'Oversold':'Neutral'],[['Compares','recent rises and falls'],['Over 70','rose fast'],['Under 30','fell fast']]],
['MACD',i=>[usd(i.macd),i.macd>0?'Pushing up':'Pushing down'],[['Compares','fast and slow averages'],['Above 0','upward push'],['Below 0','downward push']]],
['Trend',i=>[usd(i.trend),i.trend>0?'Up':'Down'],[['Compares','9 and 21 minute averages'],['Above 0','rising'],['Below 0','falling']]],
['Bollinger',i=>[i.price>i.high_band?'Above':i.price<i.low_band?'Below':'Inside',usd(i.low_band-D.strike)+' to '+usd(i.high_band-D.strike)],[['Shows','the usual 20 minute range'],['Outside','an unusual move']]],
['Stochastic',i=>[Math.round(i.stoch),i.stoch>80?'Near the high':i.stoch<20?'Near the low':'Middle'],[['Shows','place in the 14 minute range'],['100','at the high'],['0','at the low']]],
['Last 10 min',i=>[usd(i.change),i.change>0?'Higher':'Lower'],[['Shows','price change'],['Over','the last 10 minutes']]]];
function showInd(){const i=D.ind,box=$('ind');$('ih').hidden=!i;box.hidden=!i;if(!i)return;
if(!box.children.length)for(const[n,,why]of INFO){const d=document.createElement('div');d.tabIndex=0;
for(const t of['span','b','span'])d.append(document.createElement(t));d.children[0].textContent=n;box.append(d);over(d,()=>[n,why])}
INFO.forEach(([,fn],k)=>{const[v,w]=fn(i),c=box.children[k].children;c[1].textContent=v;c[2].textContent=w})}
// How many windows in a row finished the same way right before the window that ends at `close`.
function streak(all,close){const up=new Map(all.map(w=>[w.close,w.up]));let c=close-900,n=0;const u=up.get(c);
if(u===undefined)return null;while(up.get(c)===u){n++;c-=900}return{n,u,more:!up.has(c)}}
function showPast(){const all=D.past||[],P=all.slice(0,25),key=D.close+'|'+all.map(w=>w.close+':'+w.mid).join();if(key===seen)return;seen=key;
const now=streak(all,D.close);
$('streak').textContent=now?now.n+(now.more?' or more':'')+(now.u?' up':' down')+(now.n>1||now.more?' in a row':'')+' right before this window':P.length?'The last result is still loading':'';
const before=w=>{const r=streak(all,w.close);return r?r.n+(r.more?'+':'')+(r.u?' up':' down'):'-'};
$('ph').textContent=P.length?P.filter(w=>w.up).length+' of the last '+P.length+' windows finished up. '+(P.length<25?P.length+' of 25 loaded so far. ':'')+(q=>q.length?'The model called '+q.filter(w=>(w.p>=.5)===w.up).length+' of '+q.length+' right with 5 minutes left.':'')(P.filter(w=>w.p!=null)):'';
const M=Math.max(100,...P.flatMap(w=>w.path.map(Math.abs)));
const said=w=>w.p==null?'-':(w.p>=.5?'Up ':'Down ')+pc(Math.max(w.p,1-w.p))+((w.p>=.5)===w.up?' \u2713':' \u2717');
$('past').innerHTML=(P.length?'<div class="row head mut"><span></span><span></span><span>Before it</span><span>Model said</span><span>Result</span></div>':'')+P.map(w=>{const c=w.up?'var(--up)':'var(--dn)',n=w.path.length-1,r=Math.round(Math.abs(w.move));
return `<div class="row" tabindex="0"><span class="mut">${hm(w.close-900)}</span><svg height="28" viewBox="0 0 300 44" preserveAspectRatio="none" aria-hidden="true"><line x1="0" x2="300" y1="22" y2="22" stroke="var(--b)" stroke-dasharray="4 4" vector-effect="non-scaling-stroke"/><polyline points="${w.path.map((v,i)=>300*i/n+','+(22-20*v/M)).join(' ')}" fill="none" stroke="${c}" stroke-width="2" stroke-linejoin="round" vector-effect="non-scaling-stroke"/></svg><span class="said">${before(w)}</span><span class="said">${said(w)}</span><b style="color:${c}">${w.up?'Up':'Down'} $${r.toLocaleString()}</b></div>`}).join('');
[...$('past').children].slice(1).forEach((el,i)=>{const w=P[i];over(el,()=>[hm(w.close-900)+' to '+hm(w.close),[['Target',full(w.target)],['Finished',full(w.end)],['Highest',usd(Math.max(...w.path))],['Lowest',usd(Math.min(...w.path))],['5 min before the end',''],['Model, up',pc(w.p)],['Kalshi, up',pc(w.mid)],...(b=>!b||!b.go?[['Signal','no trade']]:[['Signal','buy '+b.side+' at '+cent(b.price)],['Per contract',(v=>(v<0?'-':'+')+cent(Math.abs(v)))((w.up===(b.side==='up')?1:0)-b.price-FEE(b.price))]])(w.quote?signal(w.p,w.quote[0],w.quote[1]):null)]])})}
async function load(){try{const n=await(await fetch('/data')).json();if(n.close)D=n;else if(D)D.status=n.status;
if(D)show();else $('win').textContent=n.status==='error'?'Cannot reach Kalshi, trying again':n.status==='waiting'?'Waiting for the next window':'Loading'}
catch(e){if(D)D.status='error'}clock();setTimeout(load,2000)}
addEventListener('resize',()=>D&&draw());setInterval(clock,1000);load();
</script></body></html>"""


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
    threading.Thread(target=loop, daemon=True).start()
    print(f"Open http://localhost:{PORT} in your browser. Press Ctrl+C to stop.", flush=True)
    try:
        ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    main()