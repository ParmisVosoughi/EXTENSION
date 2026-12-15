/* Snapshot layer: stale-while-revalidate for market data.
   Reads never scrape: memory first, then the persistent SQLite snapshot (backend /api/snapshot). Refreshes run in the background,
   one per product+model (in-flight de-duplication here, a lease on the backend across windows), results are swapped in silently. */
const SNAP=(()=>{
const MEM=new Map(),FLY=new Map(),ST=new Map(),MAXM=80,bgPool=pool(2);let MKT=null,mkp=null,POL={ttl_s:900,poll_sec:30};
const FA={cached:"ذخیره‌شده",updating:"در حال به‌روزرسانی…",updated:"به‌روز شد",error:"خطا",stale:"قدیمی",ago:"پیش",now:"همین الان",kept:"نمایش آخرین داده سالم"};
const EN={cached:"Cached",updating:"Updating…",updated:"Updated",error:"Error",stale:"stale",ago:"ago",now:"just now",kept:"showing last good data"};
const T=k=>(S.lang=="fa"?FA:EN)[k],now=()=>Date.now()/1000,prod=id=>PRODUCTS.find(x=>x.id==id);
const irOnly=()=>{try{return localStorage.getItem("pm-all")!=="1"}catch(e){return true}};
const ready=()=>mkp||(mkp=http("/api/markets").then(({r,j})=>(MKT=r.ok&&Array.isArray(j)?j:[])).catch(()=>{mkp=null;return MKT=MKT||[]}));
const cfg=()=>(MKT||[]).filter(m=>!irOnly()||m.region==="IR").map(m=>m.key).sort().join(",");
const key=(pid,mi)=>pid+"|"+mi+"|"+cfg(),stale=e=>!e.meta||!e.meta.fetched_ts||now()-e.meta.fetched_ts>POL.ttl_s;
const q=(pid,mi)=>"product_id="+encodeURIComponent(pid)+"&model_idx="+mi+"&cfg="+encodeURIComponent(cfg());
function remember(k,e){MEM.delete(k);MEM.set(k,e);const cur=S.pid?key(S.pid,S.mi):"";for(const o of MEM.keys()){if(MEM.size<=MAXM)break;if(o!==cur)MEM.delete(o)}}
async function read(pid,mi){await ready();const p=prod(pid);if(!p)return null;const{r,j}=await http("/api/snapshot?"+q(pid,mi));
 if(!r.ok||!j||!j.offers)return null;if(j.fx)setFx(j.fx);const e={d:build(p,mi,j),meta:j.meta||{}};remember(key(pid,mi),e);return e}
const peek=(pid,mi)=>MEM.get(key(pid,mi))||null;
function setSt(pid,mi,state,msg){ST.set(key(pid,mi),{state,msg,t:now()});if(S.pid==pid&&S.mi==mi)paint()}
function sigx(){return(typeof sigOf=="function"?sigOf():"")+"|"+(S.fail||[]).map(f=>f.key).join()}
function applyTo(pid,mi,e){if(S.pid!=pid||S.mi!=mi)return;const first=S.st!=="ok",b=first?"":sigx();S.d=e.d;S.fail=e.d.failed;S.nf=e.d.nf;S.st="ok";S.errMsg="";
 if(!first&&(S.dd||S.modal||S.m8))return;   // never redraw under an open menu / dialog; the next render picks the new data up
 if(first||sigx()!==b)render();else paint()}
function show(pid,mi,e){S.d=e.d;S.fail=e.d.failed;S.nf=e.d.nf;S.st="ok";S.errMsg="";render();
 if(stale(e)&&!FLY.has(key(pid,mi)))setTimeout(()=>{if(S.pid==pid&&S.mi==mi&&!FLY.has(key(pid,mi))&&canRetry(pid,mi))refresh(pid,mi).catch(()=>{})},1200)}   // dwell first: flipping through products never starts a scrape storm
function canRetry(pid,mi){const s=ST.get(key(pid,mi));return!(s&&s.state==="error"&&now()-s.t<Math.max(120,POL.ttl_s/3))}
async function follow(pid,mi){for(let i=0,idle=0;i<120;i++){await sleep(2000);let e=null;try{e=await read(pid,mi)}catch(x){}
  if(e&&!e.meta.updating)return e;try{const{j}=await http("/api/snapshots");if(!(j&&(j.jobs||[]).some(b=>b.product_id==pid&&b.model_idx==mi))&&++idle>2)break}catch(x){}}
 const e=await read(pid,mi);if(e)return e;throw Error("Another window's refresh did not finish")}
async function run(pid,mi,opt,k){setSt(pid,mi,"updating");let job=null;
 try{const c=await http("/api/refresh/claim",{method:"POST",body:JSON.stringify({product_id:pid,model_idx:mi})});
  if(c.r.ok&&c.j){if(!c.j.granted){const e=await follow(pid,mi);setSt(pid,mi,"updated");applyTo(pid,mi,e);return e}job=c.j.job}}catch(e){}
 const had=MEM.get(k);let d=null,err=null;
 try{if(opt.force)HC.clear();d=await API.analysis(pid,mi)}catch(e){err=e;if(e.partial&&!had)d=build(e.partial.p,e.partial.mi,e.partial.res)}
 http("/api/refresh/release",{method:"POST",body:JSON.stringify({product_id:pid,model_idx:mi,job,cfg:cfg(),error:d?null:String(err&&err.message||"failed").slice(0,200)})}).catch(()=>{});
 if(d){const e={d,meta:{fetched_ts:now(),last_ts:now(),status:"ok"}};remember(k,e);setSt(pid,mi,"updated");applyTo(pid,mi,e);return e}
 setSt(pid,mi,"error",err&&err.message);if(!had)throw err;return had}
function refresh(pid,mi,opt){opt=opt||{};const k=key(pid,mi);if(FLY.has(k))return FLY.get(k);
 const p=(opt.now?run(pid,mi,opt,k):bgPool(()=>run(pid,mi,opt,k))).finally(()=>FLY.delete(k));FLY.set(k,p);return p}
async function pull(pid,mi){const k=key(pid,mi),o=MEM.get(k);if(!o||FLY.has(k))return;const e=await read(pid,mi);   // picks up what the backend's own live loop stored
 if(e&&o.meta.data_ts&&(e.meta.last_ts!==o.meta.last_ts||e.meta.data_ts!==o.meta.data_ts)&&!FLY.has(k))applyTo(pid,mi,e)}
/* ---- status badge (updated in place; never re-renders the page) ---- */
function info(){const p=S.pid;if(!p||S.st!=="ok"||!S.d)return null;const k=key(p,S.mi),e=MEM.get(k),m=(e&&e.meta)||{},
 s=ST.get(k)||(m.status==="error"&&m.error?{state:"error",msg:m.error}:{state:"cached"}),t=Math.max(m.fetched_ts||0,m.last_ts||0)||null,st=e&&stale(e);
 let tx=T(s.state==="cached"&&st?"stale":s.state);if(s.state==="cached"&&st)tx=T("cached")+" · "+T("stale");
 if(s.state!=="updating")tx+=" · "+(t?(now()-t<60?T("now"):ago(t)+" "+T("ago")):"–");if(s.state==="error")tx+=" · "+T("kept");
 return{cls:s.state==="cached"&&st?"stale":s.state,tx,tt:(t?new Date(t*1000).toLocaleString():"")+(s.msg?"\n"+s.msg:"")+(m.error&&s.state!=="error"?"":"")+"\n"+(S.lang=="fa"?"کلیک: به‌روزرسانی اجباری":"Click: force refresh")}}
function paint(){const i=info(),bc=document.querySelector("#v .bc");let b=document.getElementById("pmsnap");if(!i||!bc){if(b)b.remove();return}
 if(!b){b=document.createElement("span");b.id="pmsnap";b.dataset.sn="1";bc.appendChild(b)}
 b.className="pmsn pmsn-"+i.cls;b.title=i.tt;const t="<i></i>"+esc(i.tx);if(b.dataset.h!==t){b.innerHTML=t;b.dataset.h=t}}
const r0=render;render=function(){r0();paint()};
document.addEventListener("click",e=>{const b=e.target.closest("[data-sn]");if(b&&S.pid&&!FLY.has(key(S.pid,S.mi)))refresh(S.pid,S.mi,{now:true,force:true}).catch(()=>{})});
/* ---- scheduler: revalidate the open product when stale, adopt backend-side live updates; hidden tabs stay quiet ---- */
function tick(){try{if(!document.hidden){paint();const p=S.pid;if(p&&S.st==="ok"){const k=key(p,S.mi),e=MEM.get(k);
  if(e&&!FLY.has(k)){if(stale(e)&&canRetry(p,S.mi))refresh(p,S.mi).catch(()=>{});else pull(p,S.mi).catch(()=>{})}}}}catch(x){}setTimeout(tick,Math.max(5,POL.poll_sec)*1000)}
document.addEventListener("visibilitychange",()=>{if(!document.hidden){const p=S.pid;if(p&&S.st==="ok"){const e=MEM.get(key(p,S.mi));if(e&&stale(e)&&canRetry(p,S.mi)&&!FLY.has(key(p,S.mi)))refresh(p,S.mi).catch(()=>{});paint()}}});
async function boot(){try{await ready();const{r,j}=await http("/api/snapshots");const have=new Set();if(r.ok&&j){POL=Object.assign(POL,j.policy||{});(j.snapshots||[]).forEach(m=>{if(m.has_data)have.add(m.product_id+"|"+m.model_idx)})}
  if(!S.pid){let l=null;try{l=JSON.parse(localStorage.getItem("pm-last")||"null")}catch(x){}   // reopen where the user left off, from stored data
   if(l&&prod(l.p)&&l.m<prod(l.p).models.length){S.pid=l.p;S.mi=l.m;load()}}
  for(const p of PRODUCTS.slice())for(let mi=0;mi<(p.models||[]).length;mi++){if(MEM.has(key(p.id,mi))||!have.has(p.id+"|"+mi))continue;try{await read(p.id,mi)}catch(x){}await sleep(25)}}catch(x){}}   // warm memory for instant switching
setTimeout(tick,5000);
return{cfg,peek,read,show,refresh,boot,paint,info,drop(pid){for(const k of[...MEM.keys()])if(k.startsWith(pid+"|"))MEM.delete(k);for(const k of[...ST.keys()])if(k.startsWith(pid+"|"))ST.delete(k)},_mem:MEM}})();
