// Runs the real dashboard scripts in a stubbed browser against the real backend (backend/tests/serve_fake.py).
const vm=require("vm"),fs=require("fs"),path=require("path"),root=path.join(__dirname,"..","..");
const net=[];const el=()=>({innerHTML:"",appendChild(){},querySelector(){return null},querySelectorAll(){return[]},contains(){return false},setSelectionRange(){},focus(){},classList:{contains(){return false}}});
const app=el(),store={};
const ctx={MutationObserver:class{observe(){}},requestAnimationFrame:()=>0,matchMedia:()=>({matches:false,addEventListener(){}}),console,setTimeout,clearTimeout,setInterval:()=>0,Promise,URL,AbortController,
 document:{querySelector:s=>s==="#app"?app:null,getElementById:()=>null,querySelectorAll:()=>[],addEventListener(){},documentElement:{},activeElement:null,hidden:false,createElement:()=>el(),body:el()},
 localStorage:{getItem:k=>store[k]??null,setItem:(k,v)=>{store[k]=String(v)},removeItem:k=>delete store[k]},location:{hash:""},innerWidth:1200,addEventListener(){},
 chrome:{storage:{local:{get:()=>Promise.resolve({pm_backend:"http://127.0.0.1:8799"}),set(){},remove(){}},onChanged:{addListener(){}}},runtime:{connectNative(){throw Error("no native")},getManifest:()=>({content_scripts:[{matches:[]}]})},webNavigation:{onErrorOccurred:{addListener(){}}}},
 fetch:(u,o)=>{net.push(String(u).replace(/^http:\/\/127.0.0.1:8799/,""));return fetch(u,o)},confirm:()=>true,alert(){}};
ctx.window=ctx;vm.createContext(ctx);
for(const f of["js/data.js","js/fx.js","js/core.js","js/modules.js","js/pages.js","js/i18n.js","js/app.js","js/v8.js","js/responsive.js","js/v9.js","js/snapshot.js"])vm.runInContext(fs.readFileSync(path.join(root,f),"utf8"),ctx,{filename:f});
const R=s=>vm.runInContext(s,ctx),sleep=ms=>new Promise(r=>setTimeout(r,ms));let fail=0;
const ok=(c,m)=>{console.log((c?"PASS ":"FAIL ")+m);if(!c)fail++};
const scrapes=()=>net.filter(u=>/\/api\/(ingest|scrape|plan)/.test(u)).length;
(async()=>{
 await sleep(1500);
 R("PRODUCTS.length=0;PRODUCTS.push({id:'h1',title:'Samsung Galaxy S25 Ultra',sku:'-',models:['256GB','512GB']},{id:'h2',title:'Samsung Galaxy S25 Ultra',sku:'-',models:['256GB','512GB']})");
 // 1. reopen: last selection restored from stored data, zero scrapes
 R("localStorage.setItem('pm-last',JSON.stringify({p:'h1',m:0}))");R("S.pid=null;SNAP.boot()");await sleep(800);
 ok(R("S.pid")==="h1"&&R("S.st")==="ok"&&R("S.d.offers.length")>3,"reopen restores last product from the stored snapshot");
 ok(scrapes()===0,"no scrape/plan/ingest request on open (got "+scrapes()+")");
 // 2. switching
 await sleep(500);const n0=net.length;let worst=0;
 for(const [p,m] of [["h1",1],["h1",0],["h1",1],["h1",0]]){R(`S.pid='${p}';S.mi=${m}`);const t=Date.now();await R("load()");worst=Math.max(worst,Date.now()-t);}
 ok(worst<50,"switching among stored products/models is instant (worst "+worst+" ms)");
 ok(net.slice(n0).filter(u=>/snapshot|ingest|scrape|plan/.test(u)).length===0,"warm switching makes no snapshot or scrape request at all");
 // 3. dedupe + SWR on a never-opened model, stubbed fresh scrape
 let calls=0;ctx.__tick=()=>{calls++};
 const stub=ms=>R(`API.analysis=async(pid,mi)=>{__tick();await new Promise(r=>setTimeout(r,${ms}));const j=await(await fetch("http://127.0.0.1:8799/api/snapshot?product_id="+pid+"&model_idx=0&cfg="+encodeURIComponent(SNAP.cfg()))).json();return build(PRODUCTS.find(x=>x.id==pid),mi,j)}`);
 stub(300);
 const k=await Promise.all([1,2,3,4].map(()=>R("SNAP.refresh('h1',0,{now:true})")));
 ok(calls===1,"four simultaneous refreshes of one product+model run one scrape (calls="+calls+")");
 // 4. stale product: shown instantly, revalidated in background, page never goes to skeleton
 calls=0;R("S.pid='h2';S.mi=0");const t0=Date.now();await R("load()");
 ok(Date.now()-t0<100&&R("S.st")==="ok","stale product is shown immediately from storage ("+(Date.now()-t0)+" ms)");
 const before=R("S.d");const states=[];for(let i=0;i<30;i++){await sleep(100);states.push(R("S.st"));if(calls&&R("SNAP.info()").cls==="updated")break}
 ok(calls===1&&!states.includes("load"),"stale data triggered exactly one background refresh without a loading state");
 ok(R("SNAP.info()").cls==="updated"&&R("S.d")!==before,"result swapped in silently, status = Updated");
 // 5. error keeps data
 R("API.analysis=async()=>{await new Promise(r=>setTimeout(r,50));throw Error('boom')}");const d1=R("S.d");
 await R("SNAP.refresh('h2',0,{now:true})").catch(()=>{});
 ok(R("SNAP.info()").cls==="error"&&R("S.d")===d1&&R("S.st")==="ok","failed refresh: Error badge, healthy data untouched");
 // 6. switch away mid-refresh: background op continues, UI stays on the new product
 stub(400);
 calls=0;const pr=R("SNAP.refresh('h2',0,{now:true,force:true})");await sleep(50);R("S.pid='h1';S.mi=0");await R("load()");
 const shown=R("S.d");await pr;ok(calls===1&&R("S.pid")==="h1"&&R("S.st")==="ok"&&R("S.d.offers.length")===shown.offers.length,"changing product does not cancel or hijack the running refresh");
 ok(R("SNAP.peek('h2',0).meta.fetched_ts")>Date.now()/1000-5,"finished refresh was stored for the other product");
 // 7. policy / cfg
 ok(/^[a-z,]+$/.test(R("SNAP.cfg()")),"market config id derived from the enabled markets: "+R("SNAP.cfg()").slice(0,30)+"…");
 console.log(fail?"FAILED":"ALL PASSED");process.exit(fail?1:0)})().catch(e=>{console.log("HARNESS ERROR",e);process.exit(2)});
