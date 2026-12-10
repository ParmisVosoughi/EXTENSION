/* State, navigation and shared chart/UI helpers */
const S={lang:(()=>{try{return localStorage.getItem('pm-lang')||'en'}catch(e){return'en'}})(),pid:null,mi:0,route:"dash",cur:"T",range:30,mk:"All",inc:false,sort:["price",1],irFirst:true,col:false,dd:null,q:"",modal:null,d:null,st:"empty"};
const NAV=[["dash","Dashboard","▦"],["product","Product Intelligence","◈"],["currency","Currency Intelligence","$"],["decision","Pricing Decision","★"],["|","Analytics modules"],["audit","Data Audit","✓"],["shock","Cost Shock","⚡"],["demand","Demand Elasticity","≈"],["pel","Price Elasticity","↘"],["eel","Estimated Elasticity","±"],["interm","Intermittent Demand","▮"],["life","Product Life Cycle","◔"],["floor","Profit Margin Floor","▁"],["conf","Conformal Prediction","▒"],["resv","Reservation Price","◎"],["worst","Worst-case Revenue","▼"],["conf2","Confounding Analysis","⌗"],["anom","Price Anomalies","!"]];
const $=s=>document.querySelector(s),P=()=>PRODUCTS.find(p=>p.id==S.pid);
const fp=v=>{const r=S.cur=="R";return Math.round(v*1e6*(r?10:1)).toLocaleString("en-US")+" "+(r?"Rial":"Toman")};
const ago=t=>{if(!t)return"–";const m=Math.max(0,Math.round((Date.now()/1000-t)/60));return m<60?m+" min":m<1440?Math.round(m/60)+" h":Math.round(m/1440)+" d"};
const isFa=s=>/[\u0600-\u06ff]/.test(s||"");
const med=a=>{const s=[...a].sort((x,y)=>x-y),m=s.length>>1;return s.length%2?s[m]:(s[m-1]+s[m])/2};
const SV=(x,h=170,w=600)=>`<svg viewBox="0 0 ${w} ${h}" class="ch">${[1,2,3].map(i=>`<line x1="0" x2="${w}" y1="${i*h/4}" y2="${i*h/4}" stroke="#243040" stroke-dasharray="2 5"/>`).join("")}${x}</svg>`;
const sc=(a,h,w,lo,hi)=>{lo=lo??Math.min(...a);hi=hi??Math.max(...a);return[i=>i*w/Math.max(a.length-1,1),v=>h-10-(v-lo)/(hi-lo||1)*(h-20)]};
const L=(a,c="#4f8cff",h=170,w=600,fill=1,lo,hi)=>{const[X,Y]=sc(a,h,w,lo,hi),p=a.map((v,i)=>X(i)+","+Y(v)).join(" ");return`<polyline points="${p}" fill="none" stroke="${c}" stroke-width="2"/>`+(fill?`<polygon points="0,${h} ${p} ${w},${h}" fill="${c}" opacity=".12"/>`:"")};
const BR=(a,col,h=170,w=600,lab)=>{const m=Math.max(...a,1),bw=w/a.length;return a.map((v,i)=>`<rect x="${i*bw+2}" y="${h-14-v/m*(h-30)}" width="${bw-4}" height="${v/m*(h-30)}" rx="3" fill="${col(v,i)}"><title>${lab?lab[i]:v}</title></rect>`).join("")};
const kpi=(l,v,t="")=>`<div class="cd"><div class="k">${l}</div><div class="kv ${t}">${v}</div></div>`;
const cd=(t,b,x="")=>`<div class="cd" ${x}><div class="k" style="margin-bottom:8px">${t}</div>${b}</div>`;
const gauge=(p,c)=>{const a=p/100*Math.PI*2-Math.PI/2,R=60;return SV(`<circle cx="100" cy="90" r="${R}" fill="none" stroke="#243040" stroke-width="14"/><circle cx="100" cy="90" r="${R}" fill="none" stroke="${c}" stroke-width="14" stroke-linecap="round" stroke-dasharray="${p/100*377} 377" transform="rotate(-90 100 90)"/><text x="100" y="98" text-anchor="middle" fill="#e6ebf2" font-size="26" font-weight="700">${p}%</text>`,180,200)};
const rangeBtns=()=>`<div class="row">${[7,30,90].map(n=>`<button class="${S.range==n?"on":""}" data-a="range" data-v="${n}">${n}d</button>`).join("")}</div>`;
const mockTag=`<span class="mock">Live offers from backend · trend &amp; model series are simulated</span>`;
const failList=f=>`<ul class="k" style="text-align:start">${f.map(x=>`<li><b>${esc(x.market)}</b>: ${x.kind=="unreachable"||x.kind=="blocked"?"🔒 ":""}${esc(x.reason)}</li>`).join("")}</ul>`;
const slice=a=>a.slice(-S.range);
