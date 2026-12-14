/* v13 live FX: real tgju.org rates polled every few seconds. Values are patched into the existing DOM - the page is never re-rendered by a rate tick. */
const FXN={USD:"US Dollar",EUR:"Euro",GBP:"British Pound",AED:"UAE Dirham",TRY:"Turkish Lira",CNY:"Chinese Yuan",CAD:"Canadian Dollar",AUD:"Australian Dollar",CHF:"Swiss Franc",JPY:"Japanese Yen",RUB:"Russian Ruble",INR:"Indian Rupee",SAR:"Saudi Riyal",KWD:"Kuwaiti Dinar",IQD:"Iraqi Dinar"};
const FXNF={USD:"دلار آمریکا",EUR:"یورو",GBP:"پوند انگلیس",AED:"درهم امارات",TRY:"لیر ترکیه",CNY:"یوان چین",CAD:"دلار کانادا",AUD:"دلار استرالیا",CHF:"فرانک سوئیس",JPY:"ین ژاپن",RUB:"روبل روسیه",INR:"روپیه هند",SAR:"ریال عربستان",KWD:"دینار کویت",IQD:"دینار عراق"};
const FXG={GOLD18:["18k Gold (gram)","طلای ۱۸ (گرم)"],COIN:["Emami Coin","سکه امامی"],MESGHAL:["Gold Mesghal","مثقال طلا"]};
let FXCH={},FXEX={},FXLIVE=false,FXTS=0,FXERR="",FXHC={},FXSPK={};
const fxName=c=>S.lang=="fa"?FXNF[c]||c:FXN[c]||c;
const fxUnitName=()=>S.cur=="R"?"Rial":"Toman";
const fxFmt=r=>{const v=r*(S.cur=="R"?1:.1);return(v<100?v.toFixed(2):Math.round(v)).toLocaleString("en-US")};
const fxChg=c=>{const v=FXCH[c];if(v==null)return`<span class="k">–</span>`;return`<span class="${v>=0?"up":"dn"}">${v>=0?"▲":"▼"}${Math.abs(v).toFixed(2)}%</span>`};
const fxPd=s=>S.lang=="fa"&&typeof pd=="function"?pd(String(s)):s;
const fxPdEl=e=>{if(S.lang!="fa"||typeof pd!="function"||!e)return;const w=document.createTreeWalker(e,NodeFilter.SHOW_TEXT);let n;while(n=w.nextNode())n.nodeValue=pd(n.nodeValue)};
const fxAge=()=>{if(!FXTS)return"–";const s=Math.max(0,Math.round(Date.now()/1000-FXTS)),fa=S.lang=="fa";return s<90?s+(fa?" ثانیه":" s"):Math.round(s/60)+(fa?" دقیقه":" min")};
function fxHdrInner(){if(!FXI)return`USD …`;return`USD <b data-fxv="USD">${fxFmt(FXV.USD)}</b> <span data-fxc="USD">${fxChg("USD")}</span> <span class="${FXLIVE?"up":"wn"}" title="${FXLIVE?"live from tgju.org":"not live: "+(FXERR||(FXI.manual?"manual rate":"stale"))}">${FXLIVE?"●":"○"}</span>`}
function fxNoteHtml(){if(!FXI)return"";return`USD = <b data-fxv="USD">${fxFmt(FXV.USD)}</b> ${fxUnitName()} · ${esc(FXI.manual?"manual rate":FXI.source)} · <span id="fxstat">${fxStat()}</span>${FXI.stale?" · set the real rate in ⚙ Network &amp; rates":""}`}
function fxStat(){const fa=S.lang=="fa";return FXI&&FXI.manual?(fa?"دستی":"manual"):FXLIVE?(fa?"● زنده · "+fxAge()+" پیش":"● live · "+fxAge()+" ago"):(fa?"○ غیرزنده · "+fxAge()+" پیش":"○ not live · "+fxAge()+" ago")}
function setFx(f){if(!f||!f.rates_rial)return;FXV=f.rates_rial;FXI=f;FXCH=f.changes||{};FXEX=f.extras||{};FXLIVE=!!f.live;FXTS=f.polled||f.ts||0;FXERR="";fxPatch()}
function fxPatch(){
 const h=document.getElementById("hdrfx");if(h){h.innerHTML=fxHdrInner();fxPdEl(h)}
 document.querySelectorAll("[data-fxv]").forEach(e=>{if(e.closest("#hdrfx"))return;const c=e.dataset.fxv,v=FXV[c];if(v!=null)e.textContent=fxPd(fxFmt(v))});
 document.querySelectorAll("[data-fxc]").forEach(e=>{if(e.closest("#hdrfx"))return;e.innerHTML=fxChg(e.dataset.fxc);fxPdEl(e)});
 document.querySelectorAll("[data-fxg]").forEach(e=>{const v=FXEX[e.dataset.fxg];if(v!=null)e.textContent=fxPd(fxFmt(v))});
 const n=document.getElementById("fxnote");if(n){n.innerHTML=fxNoteHtml();fxPdEl(n)}
 const st=document.getElementById("fxstat");if(st)st.textContent=fxPd(fxStat());
 const s2=document.getElementById("fxlive");if(s2){s2.innerHTML=fxLiveBadge();fxPdEl(s2)}
 if(typeof fxConvOut=="function")fxConvOut();
 if(typeof fxExpoPatch=="function")fxExpoPatch()}
const fxLiveBadge=()=>{if(!FXI)return`<span class="k">${S.lang=="fa"?"در حال اتصال…":"connecting…"}</span>`;const fa=S.lang=="fa";return`<span class="${FXI.manual?"wn":FXLIVE?"up":"dn"}">${FXI.manual?(fa?"✎ نرخ دستی":"✎ manual rate"):FXLIVE?(fa?"● زنده":"● LIVE"):(fa?"○ غیرزنده":"○ not live")}</span> <span class="k">${esc(FXI.source)} · ${fa?"آخرین به‌روزرسانی "+fxAge()+" پیش":"updated "+fxAge()+" ago"}${FXERR?" · "+esc(FXERR):""}</span>`};
async function fxTick(){if(document.hidden)return;try{const r=await fetch(BACKEND+"/api/fx");if(r.ok)setFx(await r.json());else FXERR="HTTP "+r.status}catch(e){FXERR="backend unreachable"}}
setInterval(fxTick,5000);
setInterval(()=>{const e=document.getElementById("fxstat");if(e&&FXI)e.textContent=fxPd(fxStat());const b=document.getElementById("fxlive");if(b&&FXI){b.innerHTML=fxLiveBadge();fxPdEl(b)}},1000);
/* history / sparklines come from the stored real readings; refreshed once a minute, patched in place */
async function fxHist(code,days){const k=code+"|"+days,c=FXHC[k];if(c&&Date.now()-c.t<60000)return c.pts;try{const r=await fetch(BACKEND+"/api/fx/history?code="+code+"&days="+days);if(!r.ok)throw 0;const j=await r.json();FXHC[k]={t:Date.now(),pts:j.points||[],chg:j.change};return FXHC[k].pts}catch(e){return c?c.pts:[]}}
async function fxSparks(){try{const r=await fetch(BACKEND+"/api/fx/sparks?days=7");if(r.ok)FXSPK=await r.json()}catch(e){}}
const fxSpark=c=>{const a=FXSPK[c];return a&&a.length>1?SV(L(a,(FXCH[c]||0)>=0?"#2fcf8a":"#ff5d6c",44,160,1),44,160):""};
async function fxRefreshViews(){await fxSparks();document.querySelectorAll("[data-fxs]").forEach(e=>{e.innerHTML=fxSpark(e.dataset.fxs)});
 if(typeof fxChartPatch=="function")await fxChartPatch()}
setInterval(()=>{if(!document.hidden)fxRefreshViews()},60000);setTimeout(fxRefreshViews,1500);
const fxMove=()=>FXCH.USD==null?"–":(FXCH.USD>=0?"+":"")+FXCH.USD.toFixed(2)+"%";
/* dashboard card: real USD history from tgju (never a made-up series) */
function fxDashCard(){const u=fxUnitName();setTimeout(fxDashPatch,0);
 return cd("Currency (USD → "+(S.cur=="R"?"IRR":"Toman")+")",`<div class="row"><b class="kv" style="font-size:20px" data-fxv="USD">${FXI?fxFmt(FXV.USD):"…"}</b><span data-fxc="USD">${fxChg("USD")}</span><span class="sp"></span><span id="fxlive">${fxLiveBadge()}</span></div><div id="fxdash"></div><div class="row"><a href="#currency" class="k" style="color:var(--ac)">Open Currency Intelligence ›</a></div>`)}
async function fxDashPatch(){const e=document.getElementById("fxdash");if(!e)return;const p=await fxHist("USD",7),el=document.getElementById("fxdash");if(!el)return;
 el.innerHTML=p.length>1?SV(L(p.map(x=>x[1]*(S.cur=="R"?1:.1)),"#2fcf8a"))+`<div class="k">last 7 days · ${p.length} real readings</div>`:`<div class="k" style="padding:30px 0">Collecting live readings from tgju.org – the chart fills in as rates are read.</div>`}
