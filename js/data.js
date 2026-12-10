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
const fetchPool=pool(8),tabPool=pool(4);
const CUR="(?:[$€£¥₹₩₽₫฿]|USD|تومان|ریال|руб|円|원|元)";
const LOADED=new RegExp(CUR+"\\s?\\d|\\d[\\d,.٬٫]{2,}\\s?"+CUR+"|[\\d۰-۹]{1,3}(?:[,٬][\\d۰-۹]{3}){1,}","g");
function looksLoaded(h){if(!h)return false;const t=h.replace(/<(script|style)[\s\S]*?<\/\1>/gi," ");return(t.match(LOADED)||[]).length>=4||(h.match(/"(?:selling_|final_|sale_)?price"\s*:\s*"?\d/gi)||[]).length>=4}
function clean(h){return(h||"").replace(/<!--[\s\S]*?-->/g,"").replace(/<(style|svg|noscript)\b[\s\S]*?<\/\1>/gi,"").replace(/<script\b(?![^>]*(?:ld\+json|application\/json|__NEXT_DATA__))[\s\S]*?<\/script>/gi,"").slice(0,3500000)}
async function fetchHtml(u){const c=new AbortController(),t=setTimeout(()=>c.abort(),20000);try{const r=await fetch(u,{signal:c.signal,credentials:"include",redirect:"follow"});return{status:r.status,html:await r.text(),url:r.url}}finally{clearTimeout(t)}}
async function tabHtml_old(u,ms=35000){const tab=await chrome.tabs.create({url:u,active:false}),t0=Date.now();let html="";
 try{while(Date.now()-t0<ms){await sleep(1000);const t=await chrome.tabs.get(tab.id);if(t.status!=="complete"&&Date.now()-t0<ms-8000)continue;
  try{const[r]=await chrome.scripting.executeScript({target:{tabId:tab.id},func:()=>{scrollBy(0,innerHeight*2);return document.documentElement.outerHTML}});html=(r&&r.result)||""}catch(e){if(t.status==="complete"&&Date.now()-t0>4000)break;continue}
  if(looksLoaded(html)&&Date.now()-t0>2500)break}}finally{chrome.tabs.remove(tab.id).catch(()=>{})}return html}
async function tabHtml(u,ms=40000){const tab=await chrome.tabs.create({url:u,active:false}),t0=Date.now();let html="",prev=0,stable=0;
 try{while(Date.now()-t0<ms){await sleep(1200);const t=await chrome.tabs.get(tab.id);if(t.status!=="complete"&&Date.now()-t0<ms-8000)continue;
  try{const[r]=await chrome.scripting.executeScript({target:{tabId:tab.id},func:()=>{scrollBy(0,Math.max(700,innerHeight));return document.documentElement.outerHTML}});html=(r&&r.result)||""}catch(e){if(t.status==="complete"&&Date.now()-t0>4000)break;continue}
  const L=html.length;stable=Math.abs(L-prev)<L*.02?stable+1:0;prev=L;
  if(looksLoaded(html)&&Date.now()-t0>4000&&stable>=2)break}}finally{chrome.tabs.remove(tab.id).catch(()=>{})}return html}
async function grab(m,urls){urls=urls||m.urls.slice(0,1);const tr=[];let last={key:m.key,status:0,html:"",url:urls[0]};
 for(const u of urls){let got=null;
  if(!m.render){try{const r=await fetchPool(()=>fetchHtml(u));tr.push("fetch HTTP "+r.status);got=r}catch(e){tr.push("fetch failed: "+e.message)}}
  if(!got||!looksLoaded(got.html)){try{const h=await tabPool(()=>tabHtml(u));tr.push("tab "+h.length+"B");if(h)got={status:200,html:h,url:u}}catch(e){tr.push("tab failed: "+e.message)}}
  if(got){last=Object.assign({key:m.key},got);if(looksLoaded(got.html))break}}
 last.html=clean(last.html);last.trace=tr.join(" > ");return last}
function build(p,mi,res){const r=rng(p.id+mi),now=Date.now()/1000,
 offers=res.offers.map(o=>({id:o.url||o.title,key:o.key,region:o.region,marketplace:o.marketplace,seller:o.seller,title:o.title,price:o.price,updated:o.updated_ts||res.scraped_at,ukind:o.updated_kind,match:o.match,why:o.why,url:o.url})),
 pr=offers.filter(o=>o.match!="unverified"&&o.match!="rejected").map(o=>o.price),b=med(pr.length?pr:offers.map(o=>o.price));let h=[],v=b*.9;for(let i=0;i<90;i++){v*=1+(r()-.46)*.025;h.push(v)}const k=b/h[89];h=h.map(x=>x*k);
 const cost=h.map((x,i)=>x*.78*(1+Math.sin(i/9)*.02+(i>70?.05:0))),dem=h.map((x,i)=>r()<.25?0:Math.round(12+r()*14-(x-b)*.5)),
 pts=Array.from({length:28},()=>{const pr=b*(.9+r()*.2);return[pr,Math.max(2,60-(pr-b)*2.2*(1+mi*.3)+(r()-.5)*10)]}),
 el=-(1.2+r()*1.1);return{b,h,offers,cost,dem,pts,el,ci:[el-.35,el+.3],an:[12,33,58,74],fac:[["Competitor price",.82],["Exchange rate",.64],["Seasonality",.41],["Promotions",.35],["Stock-outs",.18]],stage:["Growth","Maturity","Introduction"][mi%3],rel:Math.round(70+r()*25),failed:res.failed_markets||[],nf:res.not_found||[],fx:res.fx||null}}
let FXV={USD:1864000,EUR:2000000,CNY:260000,AED:508000},FXI=null;
function setFx(f){if(f&&f.rates_rial)FXV=f.rates_rial;FXI=f}
const API={products:async()=>{const{r,j}=await http("/api/products");if(!r.ok)throw Error("products failed");return j},
 analysis:async(pid,mi)=>{const p=PRODUCTS.find(x=>x.id==pid);if(!p)throw Error("Product not found");
  const q=(p.title+(p.models[mi]&&p.models[mi]!=="Default"?" "+p.models[mi]:"")).trim();
  const pl=await http("/api/plan?q="+encodeURIComponent(q));if(!pl.r.ok){const x=Error("Backend plan failed (HTTP "+pl.r.status+")");x.failed=[];throw x}
  const prod={id:p.id,title:p.title,sku:p.sku,models:p.models,source:p.source||""},base={product:prod,model_idx:mi,query:q},post=o=>http("/api/ingest",{method:"POST",body:JSON.stringify(Object.assign({},base,o))});
  const MS=pl.j.markets,pages=await Promise.all(MS.map(m=>grab(m).catch(e=>({key:m.key,status:0,html:"",trace:"grab failed: "+e.message}))));
  let token=null;
  try{let ev=await post({pages,dry:true});token=ev.j&&ev.j.token;
   for(let rd=1;rd<=2&&ev.r.ok&&token;rd++){   // markets whose page loaded but showed nothing usable get the next (shorter / Persian-brand) search URL
    const c=[...ev.j.failed_markets.filter(f=>f.kind==="parse"),...ev.j.not_found].map(f=>MS.find(m=>m.key===f.key)).filter(m=>m&&m.urls[rd]);
    if(!c.length)break;const np=await Promise.all(c.map(m=>grab(m,[m.urls[rd]]).catch(e=>({key:m.key,status:0,html:"",trace:"grab failed: "+e.message}))));
    ev=await post({token,pages:np,dry:true,markets:c.map(m=>m.key)})}}catch(e){token=null}
  const{r,j}=await post(token?{token,pages:[]}:{pages});
  if(j&&j.fx)setFx(j.fx);
  if(j&&r.ok)return build(p,mi,j);
  const x=Error((j&&j.message)||"Scrape failed (HTTP "+r.status+")");x.failed=(j&&j.failed_markets)||[];x.nf=(j&&j.not_found)||[];x.partial=j&&j.offers&&j.offers.length?{p,mi,res:j}:null;throw x},
 fx:()=>FXV};
API.products().then(l=>{l.forEach(x=>{if(!PRODUCTS.some(y=>y.id==x.id))PRODUCTS.push(x)})}).catch(()=>{});
http("/api/fx").then(({r,j})=>{if(r.ok)setFx(j)}).catch(()=>{});
