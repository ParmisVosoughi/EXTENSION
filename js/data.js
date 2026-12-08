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
function build(p,mi,res){const r=rng(p.id+mi),now=Date.now()/1000,
 offers=res.offers.map(o=>({marketplace:o.marketplace,seller:o.seller,title:o.title,price:o.price,age:Math.max(0,Math.round((now-res.scraped_at)/60)),match:o.match,why:o.why,url:o.url})),
 pr=offers.filter(o=>o.match!="unverified").map(o=>o.price),b=med(pr.length?pr:offers.map(o=>o.price));let h=[],v=b*.9;for(let i=0;i<90;i++){v*=1+(r()-.46)*.025;h.push(v)}const k=b/h[89];h=h.map(x=>x*k);
 const cost=h.map((x,i)=>x*.78*(1+Math.sin(i/9)*.02+(i>70?.05:0))),dem=h.map((x,i)=>r()<.25?0:Math.round(12+r()*14-(x-b)*.5)),
 pts=Array.from({length:28},()=>{const pr=b*(.9+r()*.2);return[pr,Math.max(2,60-(pr-b)*2.2*(1+mi*.3)+(r()-.5)*10)]}),
 el=-(1.2+r()*1.1);return{b,h,offers,cost,dem,pts,el,ci:[el-.35,el+.3],an:[12,33,58,74],fac:[["Competitor price",.82],["Exchange rate",.64],["Seasonality",.41],["Promotions",.35],["Stock-outs",.18]],stage:["Growth","Maturity","Introduction"][mi%3],rel:Math.round(70+r()*25),failed:res.failed_markets||[]}}
const API={products:async()=>{const{r,j}=await http("/api/products");if(!r.ok)throw Error("products failed");return j},
 analysis:async(pid,mi)=>{const p=PRODUCTS.find(x=>x.id==pid);if(!p)throw Error("Product not found");
  const{r,j}=await http("/api/scrape",{method:"POST",body:JSON.stringify({product:{id:p.id,title:p.title,sku:p.sku,models:p.models,source:p.source||""},model_idx:mi})});
  if(j&&r.ok)return build(p,mi,j);
  const x=Error((j&&j.message)||"Scrape failed (HTTP "+r.status+")");x.failed=(j&&j.failed_markets)||[];x.partial=j&&j.offers&&j.offers.length?{p,mi,res:j}:null;throw x},
 fx:()=>({USD:608500,EUR:661200,CNY:87200,AED:165700})};
API.products().then(l=>{l.forEach(x=>{if(!PRODUCTS.some(y=>y.id==x.id))PRODUCTS.push(x)})}).catch(()=>{});
