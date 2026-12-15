/* Data layer: offers come from the PriceMind backend (backend/app.py); trend/model series are simulated around the real median. */
/* ===== types + mock service layer (swap API for REST later) ===== */
const rng=s=>{let x=0;for(const c of s)x=(x*31+c.charCodeAt(0))>>>0;return()=>(x=(x*1664525+1013904223)>>>0)/4294967296};
const PRODUCTS=[
 {id:"s25",title:"Samsung Galaxy S25 Ultra",sku:"SM-S938B",base:96.8,models:["256GB Titanium Black","512GB Titanium Gray","1TB Titanium Silver"]},
 {id:"ip16",title:"iPhone 16 Pro Max",sku:"A3296",base:112,models:["256GB Desert Titanium","512GB Natural Titanium"]},
 {id:"xm14",title:"Xiaomi 14T Pro",sku:"2407FPN8EG",base:41.5,models:["256GB Black","512GB Blue"]}];
const esc=s=>String(s==null?"":s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
let BACKEND="http://127.0.0.1:8787";
try{chrome.storage.local.get("pm_backend").then(r=>{if(r&&r.pm_backend)BACKEND=r.pm_backend})}catch(e){}
let _ens=null;
function ensureBackend(){if(_ens)return _ens;_ens=new Promise((res,rej)=>{let port;try{port=chrome.runtime.connectNative("com.pricemind.host")}catch(e){return rej(e)}
 const t=setTimeout(()=>{try{port.disconnect()}catch(e){}rej(Error("timed out"))},900000);
 port.onMessage.addListener(m=>{if(m.status==="ready"){clearTimeout(t);try{port.disconnect()}catch(e){}res()}else if(m.status==="error"){clearTimeout(t);rej(Error(m.message))}});
 port.onDisconnect.addListener(()=>{clearTimeout(t);const e=chrome.runtime.lastError;rej(Error(e?e.message:"native host closed"))});
 port.postMessage({cmd:"start"})});const p=_ens;p.then(()=>{_ens=null},()=>{_ens=null});return p}
async function http(path,opt,retry=1){let r;try{r=await fetch(BACKEND+path,Object.assign({headers:{"Content-Type":"application/json"}},opt))}catch(e){
 if(retry&&BACKEND.indexOf("127.0.0.1")>0){try{await ensureBackend()}catch(n){const x=Error("Backend is not running and could not be started automatically ("+n.message+"). Run native/install.bat (or install.sh) once, then restart the browser.");x.failed=[];throw x}return http(path,opt,0)}
 const x=Error("Backend unreachable at "+BACKEND);x.failed=[];throw x}
 let j=null;try{j=await r.json()}catch(e){}return{r,j}}
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
function pool(n){let a=0;const q=[];const nx=()=>{if(a<n&&q.length){a++;const[f,s,j]=q.shift();f().then(s,j).finally(()=>{a--;nx()})}};return f=>new Promise((s,j)=>{q.push([f,s,j]);nx()})}
const fetchPool=pool(10),tabPool=pool(3),retryPool=pool(3);
const CUR="(?:[$€£¥₹₩₽₫฿]|USD|تومان|ریال|руб|円|원|元)";
const LOADED=new RegExp(CUR+"\\s?\\d|\\d[\\d,.٬٫]{2,}\\s?"+CUR+"|[\\d۰-۹]{1,3}(?:[,٬][\\d۰-۹]{3}){1,}","g");
function looksLoaded(h){if(!h)return false;const t=h.replace(/<(script|style)[\s\S]*?<\/\1>/gi," ");return(t.match(LOADED)||[]).length>=4||(h.match(/"(?:selling_|final_|sale_)?price"\s*:\s*"?\d/gi)||[]).length>=4}
function clean(h){return(h||"").replace(/<!--[\s\S]*?-->/g,"").replace(/<(style|svg|noscript)\b[\s\S]*?<\/\1>/gi,"").replace(/<script\b(?![^>]*(?:ld\+json|application\/json|__NEXT_DATA__))[\s\S]*?<\/script>/gi,"").slice(0,3500000)}
async function fetchHtml(u){const c=new AbortController(),t=setTimeout(()=>c.abort(),25000);try{const r=await fetch(u,{signal:c.signal,credentials:"include",redirect:"follow"});return{status:r.status,html:await r.text(),url:r.url}}finally{clearTimeout(t)}}
const NAVERR={};   // tabId -> Chrome's real network error (ERR_CONNECTION_TIMED_OUT, ERR_PROXY_CONNECTION_FAILED ...)
try{chrome.webNavigation.onErrorOccurred.addListener(d=>{if(d.frameId===0&&d.error&&d.error!=="net::ERR_ABORTED")NAVERR[d.tabId]=d.error.replace("net::","")})}catch(e){}
const FATAL=/NAME_NOT_RESOLVED|CONNECTION_REFUSED|PROXY_CONNECTION_FAILED|TUNNEL_CONNECTION_FAILED|ADDRESS_UNREACHABLE|INTERNET_DISCONNECTED|CERT_|SSL_PROTOCOL/;
async function tabHtml(u,ms=25000){const tab=await chrome.tabs.create({url:u,active:false}),t0=Date.now();let html="",prev=0,stable=0,note="",st="",rerr="";
 try{while(Date.now()-t0<ms){await sleep(400);
   if(NAVERR[tab.id]){note=NAVERR[tab.id];break}   // Chrome reported a definite network error: stop waiting
   const t=await chrome.tabs.get(tab.id);st=t.status;
   if(t.status!=="complete"&&Date.now()-t0<8000)continue;   // slow pages: after 12s read whatever is already rendered
   try{const[r]=await chrome.scripting.executeScript({target:{tabId:tab.id},func:()=>{scrollBy(0,Math.max(700,innerHeight));return document.documentElement.outerHTML}});html=(r&&r.result)||"";rerr=""}
   catch(e){rerr=String(e.message||e).slice(0,70);if(t.status==="complete"&&Date.now()-t0>4000)break;continue}
   const L=html.length;stable=Math.abs(L-prev)<L*.02?stable+1:0;prev=L;
   if(looksLoaded(html)&&Date.now()-t0>2500&&stable>=1)break}
  if(!html&&!note)note=rerr?"page not readable: "+rerr:"stalled "+Math.round((Date.now()-t0)/1000)+"s, tab status "+(st||"?")+" (site slow/blocked: check VPN/proxy)"}
 finally{delete NAVERR[tab.id];chrome.tabs.remove(tab.id).catch(()=>{})}return{html,note}}
const HC=new Map();   // url -> {t,res}: pages are reused for 10 min, so re-analysing never reopens tabs
async function grab(m,urls,opt){opt=opt||{};urls=urls||m.urls.slice(0,1);const ck=urls.join("|"),hc=HC.get(ck);if(hc&&Date.now()-hc.t<6e5&&!opt.fresh)return hc.res;const res=await grab0(m,urls,opt);if(res.html)HC.set(ck,{t:Date.now(),res});return res}
async function grab0(m,urls,opt){const tr=[];let last={key:m.key,status:0,html:"",url:urls[0]};
 for(const u of urls){let got=null;
  if(!m.render&&!opt.tabOnly){try{const r=await fetchPool(()=>fetchHtml(u));tr.push("fetch HTTP "+r.status);got=r}catch(e){tr.push(e.name==="AbortError"?"fetch timeout 25s":"fetch failed: "+e.message)}}
  if(!got||!looksLoaded(got.html)){try{const r=await tabPool(()=>tabHtml(u,opt.ms));tr.push("tab "+r.html.length+"B"+(r.note?" ("+r.note+")":""));if(r.html)got={status:200,html:r.html,url:u}}catch(e){tr.push("tab failed: "+e.message)}}
  if(got){last=Object.assign({key:m.key},got);if(looksLoaded(got.html))break}}
 last.html=clean(last.html);last.trace=tr.join(" > ");return last}
function build(p,mi,res){const r=rng(p.id+mi),now=Date.now()/1000,
 offers=res.offers.map(o=>({id:o.url||o.title,key:o.key,region:o.region,marketplace:o.marketplace,seller:o.seller,title:o.title,price:o.price,anom:o.anomaly,anr:o.anomaly_reason,updated:o.updated_ts||res.scraped_at,ukind:o.updated_kind,match:o.match,why:o.why,url:o.url})),
 pr=offers.filter(o=>o.match!="unverified"&&o.match!="rejected").map(o=>o.price),b=med(pr.length?pr:offers.map(o=>o.price));let h=[],v=b*.9;for(let i=0;i<90;i++){v*=1+(r()-.46)*.025;h.push(v)}const k=b/h[89];h=h.map(x=>x*k);
 const cost=h.map((x,i)=>x*.78*(1+Math.sin(i/9)*.02+(i>70?.05:0))),dem=h.map((x,i)=>r()<.25?0:Math.round(12+r()*14-(x-b)*.5)),
 pts=Array.from({length:28},()=>{const pr=b*(.9+r()*.2);return[pr,Math.max(2,60-(pr-b)*2.2*(1+mi*.3)+(r()-.5)*10)]}),
 el=-(1.2+r()*1.1);return{b,h,offers,cost,dem,pts,el,ci:[el-.35,el+.3],an:[12,33,58,74],fac:[["Competitor price",.82],["Exchange rate",.64],["Seasonality",.41],["Promotions",.35],["Stock-outs",.18]],stage:["Growth","Maturity","Introduction"][mi%3],rel:Math.round(70+r()*25),failed:res.failed_markets||[],nf:res.not_found||[],fx:res.fx||null,a8:res.analysis||null}}
let FXV={USD:1864000,EUR:2000000,CNY:260000,AED:508000},FXI=null;
function setFx(f){if(f&&f.rates_rial)FXV=f.rates_rial;FXI=f}
const API={products:async()=>{const{r,j}=await http("/api/products");if(!r.ok)throw Error("products failed");return j},
 analysis:async(pid,mi)=>{const p=PRODUCTS.find(x=>x.id==pid);if(!p)throw Error("Product not found");
  const mv=p.models[mi]&&p.models[mi]!=="Default"?" "+p.models[mi]:"",q=(p.title+mv).trim()+(p.title_fa?" | "+p.title_fa.trim()+mv:"");
  const pl=await http("/api/plan?q="+encodeURIComponent(q));if(!pl.r.ok){const x=Error("Backend plan failed (HTTP "+pl.r.status+")");x.failed=[];throw x}
  const prod={id:p.id,title:p.title,title_fa:p.title_fa||"",sku:p.sku,models:p.models,source:p.source||""},base={product:prod,model_idx:mi,query:q},post=o=>http("/api/ingest",{method:"POST",body:JSON.stringify(Object.assign({},base,o))});
  const IRONLY=()=>{try{return localStorage.getItem("pm-all")!=="1"}catch(e){return true}},MS=pl.j.markets.filter(m=>!IRONLY()||m.region==="IR");base.markets=MS.map(m=>m.key);base.cfg=base.markets.slice().sort().join(",");const pages=await Promise.all(MS.filter(m=>!m.api).map(m=>grab(m).catch(e=>({key:m.key,status:0,html:"",trace:"grab failed: "+e.message}))));
  // second chance (quieter network, 2 tabs at a time, 50s) for markets that returned nothing for a non-fatal reason (timeout / stalled)
  const redo=pages.filter(p=>!p.html&&!FATAL.test(p.trace)).map(p=>MS.find(m=>m.key===p.key)).filter(m=>m&&!m.api);
  if(redo.length){const rp=await Promise.all(redo.map(m=>retryPool(()=>grab(m,null,{tabOnly:true,ms:30000})).catch(e=>({key:m.key,status:0,html:"",trace:"grab failed: "+e.message}))));
   rp.forEach(r=>{const i=pages.findIndex(p=>p.key===r.key);if(i>=0){r.trace=pages[i].trace+" >> retry: "+r.trace;pages[i]=r}})}
  let token=null;
  try{let ev=await post({pages,dry:true});token=ev.j&&ev.j.token;
   // Torob seller names: product pages are read by the browser itself (cookies, not blocked), then sent to the backend
   if(ev.r.ok&&ev.j.need_pages&&ev.j.need_pages.length){const tp=await Promise.all(ev.j.need_pages.slice(0,3).map(async u=>{try{const r=await fetchPool(()=>fetchHtml(u));if(r.status<400&&r.html.length>5000)return{key:"torobp",url:u,html:clean(r.html)}}catch(e){}try{const r=await tabPool(()=>tabHtml(u,30000));return{key:"torobp",url:u,html:clean(r.html)}}catch(e){return null}}));
    ev=await post({token,pages:tp.filter(Boolean),dry:true,markets:["torob"]})}
   for(let rd=1;rd<=2&&ev.r.ok&&token;rd++){   // markets whose page loaded but showed nothing usable get the next (shorter / Persian-brand) search URL
    const fbk=rd===1?ev.j.failed_markets.filter(f=>MS.find(m=>m.key===f.key&&m.api)):[];
    if(fbk.length){const fp=await Promise.all(fbk.map(f=>grab(MS.find(m=>m.key===f.key)).catch(e=>({key:f.key,status:0,html:"",trace:"grab failed: "+e.message}))));ev=await post({token,pages:fp,dry:true,markets:fbk.map(f=>f.key)})}
    const c=[...ev.j.failed_markets.filter(f=>f.kind==="parse"&&!fbk.some(x=>x.key===f.key)),...ev.j.not_found].map(f=>MS.find(m=>m.key===f.key)).filter(m=>m&&m.urls[rd]);
    if(!c.length)break;const np=await Promise.all(c.map(m=>grab(m,[m.urls[rd]]).catch(e=>({key:m.key,status:0,html:"",trace:"grab failed: "+e.message}))));
    ev=await post({token,pages:np,dry:true,markets:c.map(m=>m.key)})}}catch(e){token=null}
  const{r,j}=await post(token?{token,pages:[]}:{pages});
  if(j&&j.fx)setFx(j.fx);
  if(j&&r.ok)return build(p,mi,j);
  const x=Error((j&&j.message)||"Scrape failed (HTTP "+r.status+")");x.failed=(j&&j.failed_markets)||[];x.nf=(j&&j.not_found)||[];x.partial=j&&j.offers&&j.offers.length?{p,mi,res:j}:null;throw x},
 fx:()=>FXV};
API.products().then(l=>{l.forEach(x=>{const y=PRODUCTS.find(y=>y.id==x.id);if(y)Object.assign(y,x);else PRODUCTS.push(x)});try{const h=JSON.parse(localStorage.getItem('pm-hidden')||'[]');for(let i=PRODUCTS.length-1;i>=0;i--)if(h.includes(PRODUCTS[i].id))PRODUCTS.splice(i,1)}catch(e){}try{render()}catch(e){}try{SNAP.boot()}catch(e){}}).catch(()=>{});
http("/api/fx").then(({r,j})=>{if(r.ok)setFx(j)}).catch(()=>{});
