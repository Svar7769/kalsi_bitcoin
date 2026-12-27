"""The chart of dashboard_live.py: candles, indicators, grid and look. dashboard.py is not changed."""

CSS = r"""
main{max-width:900px}
.ctl{display:flex;flex-wrap:wrap;gap:8px 18px;align-items:center;font-size:14px;margin-top:10px}#c1{margin-top:30px}
.ctl span.g{display:flex;align-items:center;gap:6px;color:var(--mut)}
.seg{display:inline-flex;border:1px solid var(--line);border-radius:6px;overflow:hidden}
.ctl button{font:inherit;color:var(--mut);background:none;border:0;padding:4px 10px;cursor:pointer}
.seg button[aria-pressed=true]{background:var(--line);color:var(--ink)}
#c2{gap:6px}#c2 button{border:1px solid var(--line);border-radius:6px}#c2 button[aria-pressed=true]{color:var(--ink);border-color:var(--mut)}
#c2 i{display:inline-block;width:10px;height:3px;margin-right:6px;vertical-align:middle;opacity:.35}#c2 button[aria-pressed=true] i{opacity:1}
.ctl input{width:90px;accent-color:var(--a)}
#leg{display:flex;flex-wrap:wrap;gap:2px 16px;font-size:13px;min-height:19px;margin-top:10px}#s{margin-top:4px!important}
"""

HTML = r"""<div class="ctl" id="c1"></div><div class="ctl" id="c2"></div><div id="leg"></div>"""

JS = r"""<script>
// ---------- settings, remembered by this browser ----------
const CF={type:'line',size:15,look:'detail',place:'on',scale:'fixed',grid:45,step:4,ema:1,vwap:1,boll:0,rsi:0,macd:0,vol:1,oi:0,fore:1};
try{Object.assign(CF,JSON.parse(localStorage.getItem('chart')||'{}'))}catch(e){}
const keepCF=()=>{try{localStorage.setItem('chart',JSON.stringify(CF))}catch(e){}};
const COL={ema:'#e08600',ema2:'#8e5bd0',vwap:'#d6409f',boll:'#149a9a',rsi:'#b59a00',macd:'#3f6fe0',sig:'#e0683c',vol:'#8a8a8a',oi:'#9c6b3f',fore:'var(--a)'};
const NAMES=[['ema','EMA 9, 21'],['vwap','VWAP'],['boll','Bollinger 20, 2'],['rsi','RSI 14'],['macd','MACD 12, 26, 9'],['vol','Volume'],['oi','Open interest'],['fore','Forecast']];
const GROUPS=[['','type',[['line','Line'],['candle','Candles']]],['Candle size','size',[[5,'5s'],[15,'15s'],[30,'30s'],[60,'1m']]],['Look','look',[['detail','Detailed'],['kalshi','Kalshi style']]],
['RSI, MACD, volume, OI','place',[['on','On chart'],['below','Below']]],['Price scale','scale',[['fixed','Fixed'],['close','Close-up']]],['Grid','step',[[2,'Wide'],[4,'Normal'],[8,'Fine']]]];
function controls(){for(const[label,key,opts]of GROUPS){const g=document.createElement('span'),s=document.createElement('span');g.className='g';s.className='seg';if(label)g.append(label);
for(const[v,t]of opts){const b=document.createElement('button');b.textContent=t;b.onclick=()=>{CF[key]=v;press()};b.is=()=>CF[key]===v;s.append(b)}g.append(s);
if(key==='step'){const r=document.createElement('input');r.type='range';r.min=0;r.max=100;r.value=CF.grid;r.setAttribute('aria-label','Grid strength');r.oninput=()=>{CF.grid=+r.value;press()};g.append(r)}$('c1').append(g)}
for(const[key,t]of NAMES){const b=document.createElement('button'),i=document.createElement('i');i.style.background=COL[key];b.append(i,t);b.onclick=()=>{CF[key]=CF[key]?0:1;press()};b.is=()=>CF[key];b.id='b_'+key;$('c2').append(b)}press()}
function press(){keepCF();for(const b of document.querySelectorAll('.ctl button'))b.setAttribute('aria-pressed',b.is()?'true':'false');$('b_fore').hidden=CF.look==='kalshi';if(D)draw()}

// ---------- indicators ----------
const emaOf=(v,n)=>{let e=null;return v.map(x=>x==null?null:e=e==null?x:e+2/(n+1)*(x-e))},after=(v,n)=>v.map((x,i)=>i<n?null:x);
function rsiOf(v,n){let u=0,d=0;return v.map((x,i)=>{if(!i)return null;const m=x-v[i-1],a=Math.max(m,0),b=Math.max(-m,0);
if(i<=n){u+=a/n;d+=b/n}else{u=(u*(n-1)+a)/n;d=(d*(n-1)+b)/n}return i<n?null:u+d===0?50:100*u/(u+d)})}
// Contracts traded since the window opened. Kalshi gives whole minutes for the time before the dashboard started.
function flowAt(u,i){const F=D.flow;if(!F.length||u<F[0][0])return null;let a=0,b=F.length-1;if(u>=F[b][0])return F[b][i];
while(b-a>1){const m=(a+b)>>1;F[m][0]<=u?a=m:b=m}return F[a][i]+(F[b][i]-F[a][i])*(u-F[a][0])/(F[b][0]-F[a][0])}
function series(){const n=CF.size,c=[],el=D.now-D.open;D.tk.forEach((p,i)=>{const s=D.t0+i,t=Math.floor((s-D.open)/n)*n;let k=c[c.length-1];
if(!k||k.t!==t)c.push(k={t,o:p,h:p,l:p,c:p});k.h=Math.max(k.h,p);k.l=Math.min(k.l,p);k.c=p});if((D.t0-D.open)%n)c.shift();
const v=c.map(k=>k.c),S={c,e9:after(emaOf(v,9),8),e21:after(emaOf(v,21),20),rsi:rsiOf(v,14)};
const f=emaOf(v,12),s=emaOf(v,26);S.macd=after(v.map((x,i)=>f[i]-s[i]),25);S.sig=after(emaOf(S.macd,9),33);
S.lo=[];S.hi=[];S.mid=[];v.forEach((x,i)=>{if(i<19){S.lo.push(null);S.hi.push(null);S.mid.push(null);return}
const w=v.slice(i-19,i+1),m=w.reduce((a,b)=>a+b)/20,d=Math.sqrt(w.reduce((a,b)=>a+(b-m)**2,0)/20);S.mid.push(m);S.lo.push(m-2*d);S.hi.push(m+2*d)});
let pv=0,vv=0;S.vol=[];S.vwap=[];S.oi=[];for(const k of c){let q=null;
if(k.t>=0){const a=flowAt(k.t,1),b=flowAt(Math.min(k.t+n,Math.max(el,k.t)),1);q=a==null||b==null?null:Math.max(0,b-a)}
if(q!=null){pv+=q*(k.h+k.l+k.c)/3;vv+=q}S.vol.push(q);S.vwap.push(k.t>=0&&vv?pv/vv:null);S.oi.push(k.t>=0?flowAt(Math.min(k.t+n,el),2):null)}return S}

// ---------- drawing ----------
const nice=v=>{const k=10**Math.floor(Math.log10(v));return[1,2,3,4,5,6,8,10].find(x=>x*k>=v*.999)*k},short=v=>v>=10000?+(v/1000).toFixed(1)+'k':Math.round(v).toLocaleString();
let S=null,AT=null;const num=v=>Math.round(v).toLocaleString(),px=v=>'$'+Math.round(v).toLocaleString();
draw=function(){if(!D.tk)return;S=series();const K=CF.look==='kalshi',W=Math.max(280,$('s').clientWidth),small=W<520,T=24,main=small?300:400,B=T+main,L=K?10:66,R=W-(K?70:58),el=D.now-D.open,w=D.close-1-D.now,n=CF.size;
const low=CF.place==='below'?['vol','rsi','macd','oi'].filter(k=>CF[k]):[],PH=84,H=B+26+low.length*PH;
const g=D.price[D.price.length-1][1],top=Math.max(...D.price.map(d=>Math.abs(d[1])));
if(SW!==D.open){SW=D.open;SC=fit(Math.max(top,Math.abs(g)+2*D.step*Math.sqrt(w)))}else SC=Math.max(SC,fit(top));
const X=u=>L+(R-L)*u/900,path0=D.price.map(d=>d[1]),near=CF.scale==='close';let gs=SC/CF.step,lo=-SC,hi=SC;
if(near){const a=Math.min(0,...path0),b=Math.max(0,...path0),room=Math.max(20,(b-a)*.3);gs=[5,10,20,25,50,100,200,500,1000,2000].find(x=>(b-a+2*room)/x<=CF.step*2)||5000;lo=Math.floor((a-room)/gs)*gs;hi=Math.ceil((b+room)/gs)*gs}
const Y=v=>B-(B-T)*(v-lo)/(hi-lo),P=v=>Y(v-D.strike);G={X,Y,L,R,T,B:H-26,el,g,w,low,base:B,PH};
const line=(x1,x2,y1,y2,a)=>`<line x1="${x1}" x2="${x2}" y1="${y1}" y2="${y2}" ${a}/>`,text=(x,y,t,a='')=>`<text x="${x}" y="${y}" ${a}>${t}</text>`;
const idx=S.c.map((k,i)=>i).filter(i=>S.c[i].t>=-n),mid=k=>X(Math.min(k.t+n/2,Math.max(el,k.t)));
const path=(v,y,color,a='')=>`<polyline points="${idx.filter(i=>v[i]!=null).map(i=>mid(S.c[i]).toFixed(1)+','+y(v[i]).toFixed(1)).join(' ')}" fill="none" stroke="${color}" stroke-width="1.6" stroke-linejoin="round" ${a}/>`;
let o=`<clipPath id="c"><rect x="${L}" y="${T}" width="${R-L}" height="${B-T}"/></clipPath><rect x="${X(840)}" y="${T}" width="${X(900)-X(840)}" height="${B-T}" fill="var(--line)" opacity=".45"/>`;
// grid
const ga=`stroke="var(--mut)" opacity="${CF.grid/100}" ${K?'stroke-dasharray="2 4"':''}`,every=CF.step===2?300:CF.step===4?180:60;
for(let i=0;i<=Math.round((hi-lo)/gs);i++){const v=lo+i*gs,y=Y(v);if(Math.abs(v)<gs/2)continue;o+=line(L,R,y,y,ga)+(K?Math.abs(y-Y(g))<16?'':text(R+7,y+4,px(D.strike+v)):text(L-7,y+4,usd(v),'text-anchor="end"'))}
for(let u=0;u<=900;u+=every){o+=line(X(u),X(u),T,H-26,ga);if(small?u%900===0:every===300?1:u%180===0)o+=text(X(u),H-6,hm(D.open+u),`text-anchor="${u===0?'start':u===900&&!K?'end':'middle'}"`)}
// forecast
if(CF.fore&&!K){const band=k=>{const a=[],b=[];for(let i=0;i<=30;i++){const x=X(el+w*i/30),h=k*D.step*Math.sqrt(w*i/30);a.push(x+','+Y(g+h));b.unshift(x+','+Y(g-h))}return `<polygon clip-path="url(#c)" points="${a.concat(b).join(' ')}" fill="var(--a)" opacity=".15"/>`};
o+=band(2.01)+band(1.18)+band(.59);if(typeof zones==='function')o+=near?`<clipPath id="c2z"><rect x="${R}" y="0" width="${W-R}" height="${B}"/></clipPath><g clip-path="url(#c2z)">`+zones(Y,R,W,T).replace(/<rect[^>]* y="(-?[\d.]+)"[^>]*height="([\d.]+)"[^>]*>(<text[^]*?<\/text>)?/g,(m,y,h,t)=>t&&(+y+h/2<T+8||+y+h/2>B-8)?m.replace(t,''):m)+'</g>':zones(Y,R,W,T)}
// target
o+=line(L,R,Y(0),Y(0),'stroke="var(--ink)" stroke-width="1.5" stroke-dasharray="6 4"');
const mark=K?text(L+4,Y(0)-7,'Target '+full(D.strike),'style="fill:var(--ink);paint-order:stroke;stroke:var(--bg);stroke-width:4px"'):'';if(!K)o+=text(L-7,Y(0)+2,px(D.strike),'text-anchor="end" style="fill:var(--ink);font-weight:600"')+text(L-7,Y(0)+14,'target','text-anchor="end" style="font-size:11px"');
// one group for each indicator with its own scale: [top, bottom] of the space it may use
const bw=Math.max(1.5,(X(n)-X(0))*.68),h=B-T;let p='';
let lab='';const mark2=(k,y,t,name,c)=>{lab+=low.includes(k)?text(K?R+7:L-7,y+4,t,`text-anchor="${K?'start':'end'}" style="font-size:12px;fill:${c}"`):text(R-4,y+4,name+' '+t,`text-anchor="end" style="font-size:11px;fill:${c};paint-order:stroke;stroke:var(--bg);stroke-width:3px"`)};
const area=(k,a,b)=>{const i=low.indexOf(k);return i<0?[T+h*a,T+h*b]:[B+i*PH+22,B+(i+1)*PH-5]};
const seen=v=>idx.filter(i=>S.c[i].t>=0&&v[i]!=null).map(i=>v[i]);
const title=(k,t,a)=>low.includes(k)?line(L,R,a[0]-20,a[0]-20,'stroke="var(--line)"')+text(L+4,a[0]-5,t):'';
if(CF.vol){const a=area('vol',.8,1),m=nice(Math.max(1,...seen(S.vol)));p+=title('vol','Volume, contracts per candle',a);mark2('vol',a[0],short(m),'Volume','var(--mut)');if(low.length)mark2('vol',a[1],'0','','var(--mut)');for(const i of idx){const k=S.c[i],q=S.vol[i];if(q)p+=`<rect x="${(X(k.t+n/2)-bw/2).toFixed(1)}" width="${bw.toFixed(1)}" y="${(a[1]-(a[1]-a[0])*q/m).toFixed(1)}" height="${((a[1]-a[0])*q/m).toFixed(1)}" fill="${k.c>=k.o?'var(--up)':'var(--dn)'}" opacity=".32"/>`}}
if(CF.oi){const a=area('oi',.5,.95),v=seen(S.oi),v0=v.length?Math.min(...v):0,v1=v.length?Math.max(...v):1,st=nice(Math.max(1,(v1-v0)/4)),x=Math.floor(v0/st)*st,m=Math.max(x+st,Math.ceil(v1/st)*st);mark2('oi',a[0],short(m),'OI',COL.oi);mark2('oi',a[1],short(x),'OI',COL.oi);p+=title('oi','Open interest, contracts still open',a)+path(S.oi,q=>a[1]-(a[1]-a[0])*(q-x)/(m-x),COL.oi)}
if(CF.rsi){const a=area('rsi',0,1),y=v=>a[1]-(a[1]-a[0])*v/100;p+=title('rsi','RSI, 0 to 100',a);for(const v of[30,70])p+=line(L,R,y(v),y(v),`stroke="${COL.rsi}" stroke-dasharray="1 5" stroke-width="1.5"`),mark2('rsi',y(v),v,'RSI',COL.rsi);p+=path(S.rsi,y,COL.rsi)}
if(CF.macd){const a=area('macd',.03,.25),m=nice(Math.max(1,...seen(S.macd).map(Math.abs),...seen(S.sig).map(Math.abs))),z=(a[0]+a[1])/2,y=v=>z-(a[1]-a[0])/2*v/m;mark2('macd',a[0],'+$'+m,'MACD',COL.macd);mark2('macd',z,'0','MACD',COL.macd);mark2('macd',a[1],'-$'+m,'MACD',COL.macd);p+=title('macd','MACD, dollars',a)+line(L,R,z,z,`stroke="${COL.macd}" stroke-dasharray="1 5"`);
for(const i of idx)if(S.sig[i]!=null){const d=S.macd[i]-S.sig[i];p+=`<rect x="${(X(S.c[i].t+n/2)-bw/2).toFixed(1)}" width="${bw.toFixed(1)}" y="${Math.min(z,y(d)).toFixed(1)}" height="${Math.abs(y(d)-z).toFixed(1)}" fill="${d>=0?'var(--up)':'var(--dn)'}" opacity=".3"/>`}p+=path(S.macd,y,COL.macd)+path(S.sig,y,COL.sig)}
if(CF.boll){const q=idx.filter(i=>S.hi[i]!=null),pt=(v,i)=>mid(S.c[i]).toFixed(1)+','+P(v[i]).toFixed(1);p+=`<g clip-path="url(#c)"><polygon points="${q.map(i=>pt(S.hi,i)).concat([...q].reverse().map(i=>pt(S.lo,i))).join(' ')}" fill="${COL.boll}" opacity=".08"/>`+path(S.hi,P,COL.boll)+path(S.lo,P,COL.boll)+path(S.mid,P,COL.boll,'stroke-dasharray="3 3"')+'</g>'}
o+=`<clipPath id="c3"><rect x="${L}" y="${T}" width="${R-L}" height="${H-26-T}"/></clipPath><g clip-path="url(#c3)">${p}</g>`+lab;
// price
const tone=K?(g>=0?'var(--up)':'var(--dn)'):'var(--a)';let q='';
if(CF.type==='candle'){for(const i of idx){const k=S.c[i];if(k.t<0)continue;const x=X(k.t+n/2),c=k.c>=k.o?'var(--up)':'var(--dn)',y=Math.min(P(k.o),P(k.c));
q+=line(x.toFixed(1),x.toFixed(1),P(k.h).toFixed(1),P(k.l).toFixed(1),`stroke="${c}" stroke-width="1.3"`)+`<rect x="${(x-bw/2).toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(1.2,Math.abs(P(k.o)-P(k.c))).toFixed(1)}" fill="${c}"/>`}}
else q=`<polyline points="${D.price.map(d=>X(d[0])+','+Y(d[1])).join(' ')}" fill="none" stroke="${tone}" stroke-width="2.5" stroke-linejoin="round"/><circle cx="${X(el)}" cy="${Y(g)}" r="5" fill="${tone}"/>`;
if(CF.ema)q+=path(S.e9,P,COL.ema)+path(S.e21,P,COL.ema2);if(CF.vwap)q+=path(S.vwap,P,COL.vwap,'stroke-dasharray="7 3"');
o+=`<g clip-path="url(#c)">${q}</g>`+mark;
if(K)o+=line(X(el),R,Y(g),Y(g),`stroke="${tone}" stroke-dasharray="2 3"`)+`<rect x="${R+2}" y="${Y(g)-11}" width="66" height="22" rx="4" fill="${tone}"/>`+text(R+35,Y(g)+4.5,px(D.strike+g),'text-anchor="middle" style="fill:var(--bg);font-weight:600"');
$('s').setAttribute('height',H);$('s').setAttribute('viewBox',`0 0 ${W} ${H}`);$('s').innerHTML=o+'<g id="h"></g>';AT=null;if(hov&&hov.fn)hov.fn();legend()};

// The line above the chart: values now, or at the pointer.
function legend(){const i=AT==null?S.c.length-1:AT,box=$('leg'),out=[],put=(k,t,v,c)=>CF[k]&&out.push([t+' '+(v==null?'-':v),c]);const f=(v,fn)=>v[i]==null?null:fn(v[i]);
put('ema','EMA 9',f(S.e9,px),COL.ema);put('ema','EMA 21',f(S.e21,px),COL.ema2);put('vwap','VWAP',f(S.vwap,px),COL.vwap);
put('boll','Bollinger',S.lo[i]==null?null:px(S.lo[i])+' to '+px(S.hi[i]),COL.boll);put('rsi','RSI',f(S.rsi,Math.round),COL.rsi);
const m=v=>(v<0?'-':'+')+Math.abs(v).toFixed(1);put('macd','MACD',f(S.macd,m),COL.macd);put('macd','Signal',f(S.sig,m),COL.sig);put('vol','Volume',f(S.vol,num),'var(--mut)');put('oi','Open interest',f(S.oi,num),COL.oi);
box.replaceChildren(...out.map(([t,c])=>{const e=document.createElement('span');e.textContent=t;e.style.color=c;return e}))}

// ---------- explanations, only under the pointer ----------
const HELP={
ema:['EMA 9 and 21',i=>S.e21[i]==null?'-':S.e9[i]>S.e21[i]?'leaning up':'leaning down',[['Orange','average of about 9 candles'],['Purple','average of about 21 candles'],['Orange on top','price rising lately'],['Purple on top','price falling lately']]],
vwap:['VWAP',i=>S.vwap[i]==null?'-':'price is '+(S.c[i].c>=S.vwap[i]?'above it':'below it'),[['Shows','average price, busy moments count more'],['Weighted by','Kalshi contracts'],['Starts again','every window']]],
boll:['Bollinger bands',i=>S.hi[i]==null?'-':S.c[i].c>S.hi[i]?'above the band':S.c[i].c<S.lo[i]?'below the band':'inside the band',[['Shows','usual range, last 20 candles'],['Wide band','price is jumpy'],['Narrow band','price is calm'],['Outside','an unusual move']]],
rsi:['RSI 14',i=>S.rsi[i]==null?'-':Math.round(S.rsi[i])+(S.rsi[i]>70?', rose fast':S.rsi[i]<30?', fell fast':', normal'),[['Scale','0 to 100'],['Over 70','rose fast, "overbought"'],['Under 30','fell fast, "oversold"']]],
macd:['MACD 12, 26, 9',i=>S.sig[i]==null?'-':S.macd[i]>S.sig[i]?'push is turning up':'push is turning down',[['Blue','fast minus slow average'],['Orange','its own average, the signal'],['Bars','blue minus orange'],['Scale','dollars']]],
vol:['Volume',i=>S.vol[i]==null?'-':num(S.vol[i])+' contracts',[['Shows','Kalshi contracts traded'],['Green bar','Bitcoin rose in that candle'],['Red bar','Bitcoin fell in that candle']]],
oi:['Open interest',i=>S.oi[i]==null?'-':num(S.oi[i])+' contracts',[['Shows','Kalshi contracts still open'],['Rising','new positions being opened'],['Falling','positions being closed']]],
fore:['Forecast',()=>'finish near '+px(D.strike+D.gap),[['Dark area','5 in 10 times'],['Middle area','8 in 10'],['Light area','19 in 20'],['Right column','chance of each price zone']]]};
const WHY={size:['Candle size',[['Each candle','covers this much time'],['Indicators','use the same candles']]],look:['Look',[['Detailed','forecast, gap to the target'],['Kalshi style','simple, full prices']]],place:['Where to draw them',[['On chart','over the price, own scale'],['Below','separate strips']]],
scale:['Price scale',[['Fixed','same range, easy to compare'],['Close-up','zooms in, best for candles']]],step:['Grid',[['Wide to Fine','space between lines'],['Slider','how strong the lines are']]]};
function explain(){if(typeof over!=='function')return;for(const k in HELP)over($('b_'+k),()=>S?[HELP[k][0],[['Now',HELP[k][1](S.c.length-1)],...HELP[k][2]]]:[HELP[k][0],HELP[k][2]]);
[...$('c1').children].forEach((g,i)=>{const w=WHY[GROUPS[i][1]];if(w&&g.firstChild.nodeType===3){const t=document.createElement('span');t.textContent=g.firstChild.data;t.style.cursor='help';g.firstChild.replaceWith(t);over(t,()=>w)}})}
// History: green and red for the run before each window, darker for longer runs.
const plainPast=typeof showPast==='function'?showPast:null;
if(plainPast)showPast=function(){plainPast();const paint=(e,t)=>{const m=/^(\d+)(?:\+| or more)? (up|down)/.exec(t);if(e)e.style.color=m?m[2]==='up'?'var(--up)':'var(--dn)':'';return m};
paint($('streak'),$('streak').textContent);
for(const row of $('past').children){const e=row.children[2];if(!e||e.dataset.done)continue;e.dataset.done=1;
if(row.classList.contains('head')){if(e.textContent==='Before it'&&typeof over==='function'){const tips=[['Before it',[['2 up','the 2 windows before it finished up'],['3+ up','at least 3, older ones not loaded'],['Darker','a longer run']]],['Model said',[['When','5 minutes before the end'],['Tick or cross','right or wrong']]],['Result',[['Up or Down','how the window finished'],['Dollars','distance from the target']]]];
tips.forEach((t,i)=>{const c=row.children[i+2];c.style.cursor='help';over(c,()=>t)})}continue}
const m=paint(e,e.textContent);if(m){const n=Math.min(+m[1],5);e.style.cssText+=`;font-weight:600;border-radius:4px;padding:1px 4px;background:color-mix(in srgb,currentColor ${n*6}%,transparent)`}}};

// ---------- pointer ----------
const fresh=$('s').cloneNode(false);$('s').replaceWith(fresh);
function move(e){const cx=e.clientX,cy=e.clientY;hov={fn(){if(!G||!S)return;const r=$('s').getBoundingClientRect(),u=Math.max(0,Math.min(899,(cx-r.left-G.L)/(G.R-G.L)*900)),n=CF.size;
const bar=x=>`<line x1="${x}" x2="${x}" y1="${G.T}" y2="${G.B}" stroke="var(--mut)"/>`,end=u>=840?[['Final minute','average decides']]:[];
if(u<=G.el){const d=D.price.reduce((m,c)=>Math.abs(c[0]-u)<Math.abs(m[0]-u)?c:m),f=i=>{let v=null;for(const k of D.points)if(k[0]<=d[0]+5&&k[i]!=null)v=k[i];return pc(v)};
AT=S.c.findIndex(k=>k.t===Math.floor(u/n)*n);if(AT<0)AT=null;const k=AT==null?null:S.c[AT],chances=[['Model, up',f(1)],['Kalshi, up',f(2)],...end],under=cy-r.top>G.base?G.low[Math.floor((cy-r.top-G.base)/G.PH)]:null;
if(under&&k){$('h').innerHTML=bar(G.X(Math.min(k.t+n/2,G.el)));tip(cx,cy,HELP[under][0]+', '+hms(D.open+k.t),[['Value',HELP[under][1](AT)],...HELP[under][2]])}
else if(CF.type==='candle'&&k){$('h').innerHTML=bar(G.X(k.t+n/2));tip(cx,cy,hms(D.open+k.t)+', '+(n===60?'1 minute':n+' seconds'),[['Open',full(k.o)],['High',full(k.h)],['Low',full(k.l)],['Close',full(k.c)],['From target',usd(k.c-D.strike)],...chances])}
else{$('h').innerHTML=bar(G.X(d[0]))+`<circle cx="${G.X(d[0])}" cy="${G.Y(d[1])}" r="5" fill="var(--bg)" stroke="var(--ink)" stroke-width="2"/>`;tip(cx,cy,hms(D.open+d[0]),[['Bitcoin',full(D.strike+d[1])],['From target',usd(d[1])],...chances])}}
else{AT=null;const h=D.step*Math.sqrt(u-G.el),q=k=>usd(G.g-k*h)+' to '+usd(G.g+k*h);$('h').innerHTML=bar(G.X(u));tip(cx,cy,hms(D.open+u),[['5 in 10 times',q(.59)],['8 in 10',q(1.18)],['19 in 20',q(2.01)],...end])}legend()}};hov.fn()}
fresh.addEventListener('pointermove',move);fresh.addEventListener('pointerdown',move);fresh.addEventListener('pointerleave',()=>{off();AT=null;if(S)legend()});
controls();explain();
</script>"""


def add_chart(page):
    """Put the new chart into the page from dashboard.py."""
    parts = ('<svg id="s"', "function draw()", "function tip(", "</style>", "</body>")
    if not all(part in page for part in parts):
        print("The new chart needs the newest dashboard.py, showing the old chart")
        return page
    return (page.replace("</style>", CSS + "</style>", 1).replace('<svg id="s"', HTML + '<svg id="s"', 1)
            .replace("</body>", JS + "</body>", 1))
