/* v13: (1) renders never move the scroll / typing, background refresh is silent, (2) Currency Intelligence on live tgju data, (3) Pricing Decision judge. Loaded last. */

/* ===== 1. scroll- and typing-safe render ===== */
const UIS=["#v","aside",".dd",".md .cd"];
function uiSnap(){const app=$("#app");if(!app)return null;const a=document.activeElement;
 return{k:[S.route,S.pid,S.mi,S.st].join("|"),sc:UIS.map(s=>{const e=app.querySelector(s);return e?[e.scrollTop,e.scrollLeft]:null}),
  ins:[...app.querySelectorAll("input[id],textarea[id],select[id]")].filter(e=>e.id!="sq").map(e=>[e.id,e.type=="checkbox"?e.checked:e.value]),
  f:a&&a.id&&app.contains(a)?[a.id,a.selectionStart,a.selectionEnd]:null}}
function uiRestore(s){const app=$("#app");if(!app||!s)return;
 if(s.k===[S.route,S.pid,S.mi,S.st].join("|")){
  s.ins.forEach(([id,v])=>{const e=document.getElementById(id);if(!e)return;if(e.type=="checkbox")e.checked=v;else if(e.value!==v)e.value=v});
  s.sc.forEach((p,i)=>{if(!p)return;const e=app.querySelector(UIS[i]);if(e){e.scrollTop=p[0];e.scrollLeft=p[1]}})}
 if(s.f){const e=document.getElementById(s.f[0]);if(e&&document.activeElement!==e){e.focus();try{e.setSelectionRange(s.f[1],s.f[2])}catch(x){}}}}
const render8x=render;render=function(){const s=uiSnap();render8x();uiRestore(s)};

/* ===== silent live refresh: fetch, compare, redraw only if something changed ===== */
const bg=async p=>{const r=await fetch(BACKEND+p);if(!r.ok)throw 0;return r.json()};
const mapOffer=o=>({id:o.url||o.title,key:o.key,region:o.region,marketplace:o.marketplace,seller:o.seller,title:o.title,price:o.price,anom:o.anomaly,anr:o.anomaly_reason,updated:o.updated_ts,ukind:o.updated_kind,match:o.match,why:o.why,url:o.url});
const sigOf=()=>{const d=S.d;if(!d)return"";const a=d.a8,dc=a&&a.decision;return[d.offers.map(o=>o.key+"|"+o.price+"|"+o.match+"|"+(o.updated|0)).join(";"),dc&&[dc.price,dc.veto,dc.confidence,dc.judge&&dc.judge.score].join(),a&&a.stats&&a.stats.n&&[a.stats.min.price,a.stats.max.price,a.stats.wmean].join(),(S.evp[0]||{}).ts,S.evp.length,(S.ev[0]||{}).ts].join("#")};
async function bgRefresh(){if(document.hidden||!S.pid||!S.d||S.st!=="ok"||S.m8||S.dd||S.modal)return;
 const a=document.activeElement;if(a&&/^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)&&$("#app").contains(a))return;   // never disturb typing
 const pid=S.pid,mi=S.mi,before=sigOf();
 try{const[j,e1,e2]=await Promise.all([bg("/api/analysis?product_id="+pid+"&model_idx="+mi+"&cfg="+encodeURIComponent(SNAP.cfg())),bg("/api/events?limit=30"),bg("/api/events?limit=12&product_id="+pid)]);
  if(pid!=S.pid||mi!=S.mi||!S.d||S.m8||S.dd||S.modal)return;
  S.d.a8=j.analysis;S.d.offers=j.offers.map(mapOffer);S.ev=e1||[];S.evp=e2||[];
  if(sigOf()!==before)render()}catch(e){}}
setInterval(bgRefresh,20000);

/* ===== 2. Currency Intelligence (live tgju data, real history, converter, product exposure) ===== */
S.fxc=S.fxc||"USD";S.fxr=S.fxr||7;S.fxa=S.fxa||100;S.fxf=S.fxf||"USD";S.fxt=S.fxt||"IRT";
const FXRANGES=[[1,"24h"],[7,"7d"],[30,"30d"],[90,"90d"]];
const fxRial=c=>c=="IRT"?10:c=="IRR"?1:FXV[c];
const fxT=v=>Math.round(v*(S.cur=="R"?10:1)).toLocaleString("en-US");
function fxConvOut(){const o=document.getElementById("cvo");if(!o)return;const a=+(document.getElementById("cva")||{}).value||0,rf=fxRial(S.fxf),rt=fxRial(S.fxt);if(!rf||!rt){o.textContent="–";return}
 const v=a*rf/rt;o.textContent=(Math.abs(v)<100?v.toLocaleString("en-US",{maximumFractionDigits:4}):Math.round(v).toLocaleString("en-US"))+" "+(S.fxt=="IRT"?"Toman":S.fxt=="IRR"?"Rial":S.fxt)}
function fxChartHtml(){const k=S.fxc+"|"+S.fxr,c=FXHC[k];if(!c)return`<div class="k" style="padding:40px 0">Loading history…</div>`;const p=c.pts;
 if(p.length<2)return`<div class="k" style="padding:40px 0">Collecting live readings from tgju.org (${p.length} so far) – the chart fills in automatically while the backend is running.</div>`;
 const u=S.cur=="R"?1:.1,v=p.map(x=>x[1]*u),lo=Math.min(...v),hi=Math.max(...v),avg=v.reduce((a,b)=>a+b,0)/v.length,ch=(v[v.length-1]/v[0]-1)*100,sd=Math.sqrt(v.reduce((a,b)=>a+(b-avg)*(b-avg),0)/v.length)/avg*100,
  f=x=>(x<100?x.toFixed(2):Math.round(x)).toLocaleString("en-US"),dt=t=>new Date(t*1000).toLocaleString([],{month:"short",day:"numeric",hour:"2-digit",minute:"2-digit"});
 return`<div class="g">${kpi("Now",f(v[v.length-1]))}${kpi("Change",(ch>=0?"+":"")+ch.toFixed(2)+"%",ch>=0?"up":"dn")}${kpi("Lowest",f(lo),"dn")}${kpi("Highest",f(hi),"up")}${kpi("Average",f(avg))}${kpi("Variation (σ/mean)",sd.toFixed(2)+"%",sd<2?"up":sd<5?"wn":"dn")}</div>${SV(L(v,ch>=0?"#2fcf8a":"#ff5d6c"))}<div class="row k"><span>${dt(p[0][0])}</span><span class="sp"></span><span>${p.length} real readings · ${dt(p[p.length-1][0])}</span></div>`}
async function fxChartPatch(){if(S.route!=="currency")return;const code=S.fxc,days=S.fxr;await fxHist(code,days);if(code!==S.fxc||days!==S.fxr)return;const e=document.getElementById("fxchart");if(e)e.innerHTML=fxChartHtml()}
function fxExpoHtml(){const p=P(),a=S.d&&S.d.a8;
 if(!p||!p.cost)return`<div class="k">Select a product and set its purchase cost to see how the dollar moves its margin.</div><div class="row"><button data-b="editprod" data-v="${p?esc(p.id):"new"}">Set cost</button></div>`;
 const usd=FXV.USD/10,cost=p.cost*1e6,ref=p.cost_ref||0,lk=!!p.fx_linked,f=lk&&ref?Math.max(.5,Math.min(3,usd/ref)):1,ce=cost*f,med=a&&a.stats&&a.stats.n?a.stats.median*1e6:null;
 const rows=[-10,-5,0,5,10,15].map(m=>{const c=ce*(1+m/100),mg=med?(med/c-1)*100:null;return`<tr><td>${m>0?"+":""}${m}%</td><td>${fxT(usd*(1+m/100))}</td><td>${fxT(c)}</td><td class="${mg==null?"":mg<(p.min_margin??3)?"dn":"up"}">${mg==null?"–":mg.toFixed(1)+"%"}</td></tr>`}).join("");
 return`<div class="k">${esc(p.title)} · cost ${fxT(cost)} ${fxUnitName()}${ref?" ≈ "+(cost/ref).toLocaleString("en-US",{maximumFractionDigits:0})+" USD when entered":""} · ${lk?`<b class="up">follows the dollar</b> · replacement cost ×${f.toFixed(3)} = ${fxT(ce)}`:`<b>fixed cost</b> (tick “Cost follows the dollar” in the product to track it)`}</div>
 <div class="tw"><table><tr><th>Dollar move</th><th>USD (${fxUnitName()})</th><th>Replacement cost</th><th>Markup at market median</th></tr>${rows}</table></div><div class="k">Markup at the live market median ${med?fxT(med):"–"} ${fxUnitName()} if the purchase cost follows the dollar by that move.</div>`}
function fxExpoPatch(){const e=document.getElementById("fxexpo");if(e)e.innerHTML=fxExpoHtml()}
function pCur(){if(!FXI)return`<div class="note">Waiting for the rate feed from the backend…</div>`;
 const codes=Object.keys(FXV),tl=codes.map(c=>`<div class="cd fxt${S.fxc==c?" sel":""}" data-fxsel="${c}" style="cursor:pointer"><div class="k">${c} · ${esc(fxName(c))}</div><div class="kv" data-fxv="${c}">${fxFmt(FXV[c])}</div><div data-fxc="${c}">${fxChg(c)}</div><div class="spk" data-fxs="${c}">${fxSpark(c)}</div></div>`).join(""),
  gold=Object.keys(FXEX).length?`<h3>Gold &amp; coin</h3><div class="g">${Object.entries(FXEX).map(([k,v])=>`<div class="cd"><div class="k">${S.lang=="fa"?FXG[k][1]:FXG[k][0]}</div><div class="kv" data-fxg="${k}">${fxFmt(v)}</div></div>`).join("")}</div>`:"",
  opt=(sel)=>[...codes,"IRT","IRR"].map(c=>`<option value="${c}" ${c==sel?"selected":""}>${c=="IRT"?"Toman":c=="IRR"?"Rial":c}</option>`).join("");
 setTimeout(()=>{fxChartPatch();fxExpoPatch();fxConvOut()},0);
 return`<div class="row"><span id="fxlive">${fxLiveBadge()}</span><span class="sp"></span><button data-a="cur">${S.cur=="R"?"Rial":"Toman"}</button></div><div class="g">${tl}</div>
 <div class="row" style="margin-top:6px"><b>${S.fxc} · ${esc(fxName(S.fxc))}</b><span class="sp"></span>${FXRANGES.map(([d,l])=>`<button class="${S.fxr==d?"on":""}" data-fxr="${d}">${l}</button>`).join("")}</div>
 <div class="cd" id="fxchart">${fxChartHtml()}</div>
 <div class="g g2">${cd("Converter",`<div class="row"><input id="cva" type="number" value="${S.fxa}" style="width:110px"><select id="cvf">${opt(S.fxf)}</select><button data-fxswap="1" title="Swap">⇄</button><select id="cvt">${opt(S.fxt)}</select></div><div class="kv" id="cvo">–</div><div class="k">Live free-market rates from tgju.org.</div>`)}
 ${cd("Dollar exposure of the selected product",`<div id="fxexpo">${fxExpoHtml()}</div>`)}</div>${gold}`}
document.addEventListener("click",e=>{const t=e.target.closest("[data-fxsel],[data-fxr],[data-fxswap]");if(!t)return;
 if(t.dataset.fxsel){S.fxc=t.dataset.fxsel;return render()}if(t.dataset.fxr){S.fxr=+t.dataset.fxr;return render()}
 if(t.dataset.fxswap){const a=S.fxf;S.fxf=S.fxt;S.fxt=a;return render()}});
document.addEventListener("input",e=>{if(e.target.id=="cva"){S.fxa=e.target.value;fxConvOut()}});
document.addEventListener("change",e=>{if(e.target.id=="cvf"){S.fxf=e.target.value;fxConvOut()}if(e.target.id=="cvt"){S.fxt=e.target.value;fxConvOut()}});

/* ===== 3. Pricing Decision: judge, alternatives, live what-if ===== */
const SCN={aggressive:"Aggressive (win share)",balanced:"Balanced (suggested)",premium:"Premium (margin)",profit_max:"Profit-optimal"},JI={ok:["✓","up"],warn:["⚠","wn"],bad:["✗","dn"]};
function judgeHtml(d){const a=d.a8,x=a&&a.decision;if(!x||!x.judge&&!(x.scenarios||[]).length)return"";const j=x.judge;let h="<h3>Decision judge</h3>";
 if(j){const gc=j.grade=="A"||j.grade=="B"?"#2fcf8a":j.grade=="C"?"#f5b942":"#ff5d6c",chk=j.checks.map(c=>`<div style="padding:5px 0;border-bottom:1px solid var(--ln)"><span class="${JI[c.status][1]}">${JI[c.status][0]}</span> <b>${esc(c.label)}</b><div class="k">${esc(c.detail)}</div></div>`).join(""),
  recs=j.recs.length?j.recs.map(r=>`<div class="it">💡 ${esc(r)}</div>`).join(""):'<div class="k">No improvement suggested – the price holds up on every check.</div>';
  h+=`<div class="g g2">${cd("Verdict",`<div class="row"><div class="kv" style="font-size:54px;color:${gc}">${j.grade}</div><div><b>${esc(j.verdict)}</b><div class="k">score ${j.score} / 100</div></div></div>${gauge(j.score,gc)}${recs}`)}${cd("Checks",chk)}</div>`}
 const fi=x.fx,tr=x.trend||{},sc=x.scenarios||[];
 const rows=sc.map(s=>`<tr><td><b>${SCN[s.name]||s.name}</b></td><td>${fp(s.price)}</td><td>${s.vs_median>=0?"+":""}${s.vs_median.toFixed(1)}%</td><td>${(100-s.pct_cheaper).toFixed(0)}%</td><td>${(s.win*100).toFixed(0)}%</td><td>${s.mg_cost==null?"–":s.mg_cost.toFixed(1)+"%"}</td><td>${s.idx==null?"–":s.idx}</td><td>${s.floor_ok?`<button data-b="usescen" data-p="${s.price}" data-n="${s.name}">Use</button>`:'<span class="dn" title="below minimum price">⚠ floor</span>'}</td></tr>`).join("");
 h+=`<div class="g g2">${cd("Alternative prices",`<div class="tw"><table><tr><th>Strategy</th><th>Price</th><th>vs median</th><th>Cheaper than</th><th>Win chance</th><th>Margin</th><th>Profit idx</th><th></th></tr>${rows}</table></div><div class="k">Win chance and profit index are model estimates from live offers (see simulator note).</div>`)}
 ${cd("Dollar &amp; market context",`<div>USD <b data-fxv="USD">${FXI?fxFmt(FXV.USD):"–"}</b> ${fxUnitName()} <span data-fxc="USD">${fxChg("USD")}</span> <span class="k">24h</span>${fi&&fi.ch7!=null?` · <span class="${fi.ch7>=0?"up":"dn"}">${fi.ch7>=0?"+":""}${fi.ch7}%</span> <span class="k">7d</span>`:""}</div>
  <div class="k">${fi?(fi.linked?`Cost follows the dollar: replacement cost ×${fi.factor.toFixed(3)}`:"Cost is fixed (not dollar-linked)"):"Dollar data unavailable"}</div>
  <div class="k">Market trend: ${tr.label&&tr.label!="n/a"?esc(tr.label)+" ("+(tr.pct>=0?"+":"")+tr.pct+"%)":"not enough runs yet"}</div>
  ${x.modifiers.filter(m=>m.name=="user-bias").map(m=>`<div class="k">Learned from your decisions: ${esc(m.value)}</div>`).join("")}`)}</div>`;return h}
const pDec9=pDec;pDec=function(d){const h=pDec9(d);return h.replace("<h3>What-if price simulator</h3>",judgeHtml(d)+"<h3>What-if price simulator</h3>")};
function sim(d,m){const a=d.a8,x=a&&a.decision;if(!x||!x.curve||!x.curve.length)return`<div class="note">Run an analysis with at least one clean offer to use the simulator.</div>`;
 const cv=x.curve,c=cv.reduce((b,q)=>Math.abs(q.m-m)<Math.abs(b.m-m)?q:b),has=c.idx!=null,ser=cv.map(q=>has?q.idx:q.win*100),i=cv.indexOf(c),[X,Y]=sc(ser,170,600,0,100);
 return`<div class="g">${kpi("Test price ("+((c.m-1)*100).toFixed(0)+"%)",fp(c.price))}${kpi("Cheaper than",(100-c.pct_cheaper).toFixed(0)+"% of offers")}${kpi("Win chance (model)",(c.win*100).toFixed(0)+"%",c.win>=.35?"up":"wn")}${has?kpi("Margin on cost",c.mg_cost.toFixed(1)+"%",c.floor_ok?"":"dn")+kpi("Profit index",c.idx+" / 100",c.idx>=90?"up":"wn"):kpi("Margin","set cost")}</div>${cd(has?"Profit index (−15% … +25% of the market median)":"Win chance (−15% … +25% of the market median)",SV(L(ser,"#2fcf8a",170,600,0,0,100)+`<circle cx="${X(i)}" cy="${Y(ser[i])}" r="7" fill="#f5b942"/>`))}<div class="note">${c.floor_ok?"":"Below the minimum allowed price. "}${Math.abs(c.vs_median).toFixed(1)}% ${c.vs_median>=0?"above":"below"} the market median. Win chance = match-weighted share of clean offers priced above you (smoothed); profit index = (price − cost) × win chance, 100 = best point of the curve. Built from live offers.</div>`}
document.addEventListener("click",async e=>{const t=e.target.closest('[data-b="usescen"]');if(!t||t.disabled)return;t.disabled=true;const a=S.d&&S.d.a8;
 try{const{r,j}=await J("/api/decision","POST",{product_id:S.pid,model_idx:S.mi,action:"override",suggested:a&&a.decision.price,price:+t.dataset.p,note:"scenario: "+t.dataset.n});if(!r.ok)throw Error((j&&j.message)||"Failed");await refreshA()}catch(err){alert(err.message||"Failed to apply scenario")}finally{t.disabled=false}});

Object.assign(FA,{'Now':'اکنون','Change':'تغییر','Lowest':'کمترین','Highest':'بیشترین','Average':'میانگین','Variation (σ/mean)':'نوسان (σ/میانگین)','Converter':'مبدل ارز','Dollar exposure of the selected product':'ریسک دلاری محصول انتخابی','Gold & coin':'طلا و سکه','Decision judge':'داور تصمیم قیمت','Verdict':'حکم نهایی','Checks':'بررسی‌ها','Alternative prices':'قیمت‌های جایگزین','Dollar & market context':'وضعیت دلار و بازار','Strategy':'استراتژی','Price':'قیمت','vs median':'نسبت به میانه','Cheaper than':'ارزان‌تر از','Win chance':'شانس برد','Margin':'حاشیه','Profit idx':'شاخص سود','Use':'استفاده','Dollar move':'تغییر دلار','Replacement cost':'هزینه جایگزینی','Markup at market median':'سود در قیمت میانه بازار','Set cost':'ثبت هزینه','Aggressive (win share)':'تهاجمی (سهم بازار)','Balanced (suggested)':'متعادل (پیشنهادی)','Premium (margin)':'پریمیوم (حاشیه سود)','Profit-optimal':'بهینه سود','Win chance (model)':'شانس برد (مدل)','Margin on cost':'حاشیه روی هزینه','Profit index':'شاخص سود','Open Currency Intelligence ›':'هوش ارزی ›','Cost follows the dollar (price floor uses replacement cost)':'هزینه با دلار تغییر می‌کند (کف قیمت بر اساس هزینه جایگزینی)','Waiting for the rate feed from the backend…':'در انتظار دریافت نرخ ارز از بک‌اند…','Collecting live readings from tgju.org – the chart fills in as rates are read.':'در حال جمع‌آوری نرخ زنده از tgju.org – نمودار به‌مرور پر می‌شود.','Loading history…':'در حال بارگذاری تاریخچه…','Select a product and set its purchase cost to see how the dollar moves its margin.':'یک محصول انتخاب کنید و قیمت خرید را ثبت کنید تا اثر دلار بر سود را ببینید.','Live free-market rates from tgju.org.':'نرخ‌های زنده بازار آزاد از tgju.org.','Run an analysis with at least one clean offer to use the simulator.':'برای استفاده از شبیه‌ساز، تحلیل را با حداقل یک پیشنهاد سالم اجرا کنید.','No improvement suggested – the price holds up on every check.':'پیشنهاد اصلاحی وجود ندارد – قیمت همه بررسی‌ها را پاس کرد.'});
