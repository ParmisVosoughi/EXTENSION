/* ⚙ Network & rates panel: Telegram-style proxy list (SOCKS5 / HTTP, paste a tg:// link) + USD->Toman rate. Independent of the app's render loop. */
(function(){
const $=(s,r=document)=>r.querySelector(s),st=chrome.storage.local;
const PROBE="https://www.amazon.com/robots.txt";
const fmt=n=>Math.round(n).toLocaleString("en-US");
let list=[],active=null,msg="",fxMsg="";
function parse(t){t=(t||"").trim();if(!t)return null;let u;
 try{if(/^(tg:\/\/|https?:\/\/t\.me\/)(socks|proxy)/i.test(t)){u=new URL(t.replace(/^tg:\/\//,"https://t.me/"));const g=k=>u.searchParams.get(k)||"";if(!g("server"))return null;
   if(/proxy/i.test(u.pathname)&&g("secret"))throw Error("MTProto proxies are not supported by browsers - use a SOCKS5/HTTP proxy");
   return{type:"socks5",host:g("server"),port:+g("port"),user:g("user"),pass:g("pass")}}
  if(/^(socks5h?|socks|http|https):\/\//i.test(t)){u=new URL(t);return{type:/^socks/i.test(u.protocol)?"socks5":"http",host:u.hostname,port:+u.port||(u.protocol.startsWith("socks")?1080:8080),user:decodeURIComponent(u.username),pass:decodeURIComponent(u.password)}}
  const m=t.match(/^([^\s:]+):(\d{2,5})$/);if(m)return{type:"socks5",host:m[1],port:+m[2],user:"",pass:""}}catch(e){if(/MTProto/.test(e.message))throw e}
 return null}
async function load(){const r=await st.get(["pm_proxies","pm_proxy_active"]);list=r.pm_proxies||[];active=r.pm_proxy_active||null}
async function persist(){await st.set({pm_proxies:list,pm_proxy_active:active});const p=list.find(x=>x.id===active);
 await st.set({pm_proxy:p?{enabled:true,type:p.type,host:p.host,port:p.port,user:p.user,pass:p.pass,scope:p.scope||"markets"}:{enabled:false}});
 try{await http("/api/settings",{method:"POST",body:JSON.stringify({proxy:p?{enabled:true,type:p.type,host:p.host,port:p.port,user:p.user,pass:p.pass}:{enabled:false}})})}catch(e){}}
async function test(){msg="Testing…";draw();await new Promise(r=>setTimeout(r,900));const t0=performance.now(),c=new AbortController(),to=setTimeout(()=>c.abort(),12000);
 try{const r=await fetch(PROBE,{signal:c.signal,cache:"no-store"});msg=`✅ amazon.com reachable (HTTP ${r.status}, ${Math.round(performance.now()-t0)} ms)`}catch(e){msg="❌ amazon.com not reachable: "+(e.name==="AbortError"?"timeout":"connection failed")+(active?" - check server/port/type":" - turn on a proxy or VPN")}finally{clearTimeout(to)}draw()}
async function refreshFx(q){try{const{r,j}=await http("/api/fx"+(q||""));if(r.ok){setFx(j);fxMsg=`USD = ${fmt(j.usd_toman)} Toman · ${j.source}${j.stale?" (stale)":""}`}else fxMsg="rate unavailable"}catch(e){fxMsg=e.message}draw()}
function draw(){const P=$("#pm-net");if(!P||P.hidden)return;
 P.querySelector(".b").innerHTML=`
 <h3>Proxy / پروکسی</h3>
 <div class="k">Used only for foreign marketplaces (Amazon, Temu, …); Iranian sites and localhost stay direct.</div>
 ${list.map(x=>`<div class="r"><span>${x.id===active?"✅":"⚪"} <b>${esc(x.type.toUpperCase())}</b> ${esc(x.host)}:${x.port}${x.user?" 🔑":""}</span><span><button data-n="use" data-i="${x.id}">${x.id===active?"Stop":"Use"}</button><button data-n="del" data-i="${x.id}">✕</button></span></div>`).join("")||'<div class="k">No proxy saved.</div>'}
 <div class="f"><input id="pm-link" placeholder="Paste proxy link: tg://socks?server=… · socks5://user:pass@host:port · host:port">
 <div class="g3"><select id="pm-t"><option value="socks5">SOCKS5</option><option value="http">HTTP</option></select><input id="pm-h" placeholder="Server"><input id="pm-p" placeholder="Port" size="5"></div>
 <div class="g3"><input id="pm-u" placeholder="Username (optional)"><input id="pm-w" type="password" placeholder="Password"></div>
 <label><input type="checkbox" id="pm-all"> Route all non-Iranian traffic (not only marketplaces)</label>
 <div><button data-n="add">Add &amp; use</button><button data-n="test">Test connection</button></div></div>
 <div class="k">Chrome cannot log in to SOCKS5 – use a no-login SOCKS5 (e.g. V2Ray/Nekoray on 127.0.0.1) or an HTTP proxy for logins.</div>
 <div class="m">${esc(msg)}</div>
 <h3>USD → Toman / نرخ دلار</h3>
 <div class="m">${esc(fxMsg)}</div>
 <div class="f"><div class="g3"><input id="pm-fx" placeholder="Manual Toman per 1 USD (empty = live)"><button data-n="fxset">Save</button><button data-n="fxlive">Refresh live</button></div></div>`;}
async function act(e){const b=e.target.closest("[data-n]");if(!b)return;const n=b.dataset.n,i=b.dataset.i;
 if(n==="close"){$("#pm-net").hidden=true;return}
 if(n==="use"){active=active===i?null:i;await persist();msg=active?"Applied. Press Test.":"Proxy off.";draw()}
 if(n==="del"){list=list.filter(x=>x.id!==i);if(active===i)active=null;await persist();draw()}
 if(n==="test")test();
 if(n==="add"){let p;try{p=parse($("#pm-link").value)}catch(er){msg="❌ "+er.message;return draw()}
  if(!p)p={type:$("#pm-t").value,host:$("#pm-h").value.trim(),port:+$("#pm-p").value,user:$("#pm-u").value,pass:$("#pm-w").value};
  if(!p.host||!(p.port>0&&p.port<65536)){msg="❌ Enter a server and a valid port (or paste a link).";return draw()}
  p.scope=$("#pm-all").checked?"all":"markets";p.id="p"+Date.now();list.push(p);active=p.id;await persist();msg="Saved and applied. Press Test.";draw()}
 if(n==="fxset"){const v=$("#pm-fx").value.trim();const{r,j}=await http("/api/settings",{method:"POST",body:JSON.stringify({usd_toman_manual:v?+v.replace(/[,٬\s]/g,""):null})});if(!r.ok){fxMsg="❌ "+((j&&j.message)||"invalid");return draw()}await refreshFx()}
 if(n==="fxlive"){await http("/api/settings",{method:"POST",body:JSON.stringify({usd_toman_manual:null})});await refreshFx("?refresh=1")}}
async function boot(){const css=document.createElement("style");css.textContent=`#pm-fab{position:fixed;inset-inline-end:14px;bottom:14px;z-index:60;border:1px solid var(--bd,#3a4658);background:var(--cd,#1b2432);color:inherit;border-radius:20px;padding:6px 12px;cursor:pointer;font:13px system-ui}
#pm-net{position:fixed;inset:0;z-index:70;background:rgba(0,0,0,.5);display:flex;align-items:center;justify-content:center}#pm-net[hidden]{display:none}
#pm-net .p{background:var(--bg,#0e141c);color:var(--fg,#e6ebf2);border:1px solid var(--bd,#3a4658);border-radius:12px;width:min(480px,94vw);max-height:90vh;overflow:auto;padding:14px}
#pm-net h3{margin:12px 0 4px}#pm-net .r{display:flex;justify-content:space-between;align-items:center;padding:4px 0}#pm-net .f>*{margin:4px 0}#pm-net input,#pm-net select{width:100%;box-sizing:border-box;padding:6px;border-radius:6px;border:1px solid var(--bd,#3a4658);background:transparent;color:inherit}
#pm-net .g3{display:flex;gap:6px}#pm-net button{cursor:pointer;margin-inline-end:4px;padding:4px 10px;border-radius:6px;border:1px solid var(--bd,#3a4658);background:transparent;color:inherit}#pm-net .m{min-height:1.2em;margin:6px 0}`;document.head.append(css);
 const f=document.createElement("button");f.id="pm-fab";f.textContent="⚙ Network & rates";document.body.append(f);
 const P=document.createElement("div");P.id="pm-net";P.hidden=true;P.innerHTML='<div class="p"><div style="text-align:end"><button data-n="close">✕</button></div><div class="b"></div></div>';document.body.append(P);
 f.onclick=async()=>{await load();P.hidden=false;draw();refreshFx()};P.addEventListener("click",e=>{if(e.target===P)P.hidden=true;else act(e)})}
document.addEventListener("DOMContentLoaded",boot);if(document.readyState!=="loading")boot();})();
