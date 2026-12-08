/* Typed mock service layer. Replace API.* bodies with fetch() to your backend. */
/* ===== types + mock service layer (swap API for REST later) ===== */
const rng=s=>{let x=0;for(const c of s)x=(x*31+c.charCodeAt(0))>>>0;return()=>(x=(x*1664525+1013904223)>>>0)/4294967296};
const PRODUCTS=[
 {id:"s25",title:"Samsung Galaxy S25 Ultra",sku:"SM-S938B",base:96.8,models:["256GB Titanium Black","512GB Titanium Gray","1TB Titanium Silver"]},
 {id:"ip16",title:"iPhone 16 Pro Max",sku:"A3296",base:112,models:["256GB Desert Titanium","512GB Natural Titanium"]},
 {id:"xm14",title:"Xiaomi 14T Pro",sku:"2407FPN8EG",base:41.5,models:["256GB Black","512GB Blue"]}];
const SHOPS={Torob:["Digikala Store","Mobail Center","Tak Shop","Zarin Phone"],Amazon:["Amazon Global","Amazon Direct","Tech World"],Temu:["Temu Official","Gadget Hub"]};
const URLS={Torob:q=>"https://torob.com/search/?query="+q,Amazon:q=>"https://www.amazon.com/s?k="+q,Temu:q=>"https://www.temu.com/search_result.html?search_key="+q};
function build(p,mi){const r=rng(p.id+mi),b=p.base*(1+mi*.22);let h=[],v=b*.9;for(let i=0;i<90;i++){v*=1+(r()-.46)*.025;h.push(v)}const k=b/h[89];h=h.map(x=>x*k);
 const offers=[];for(const m in SHOPS)SHOPS[m].forEach(s=>{const mt=r();offers.push({marketplace:m,seller:s,price:+(b*(.93+r()*.14)).toFixed(2),ship:m=="Amazon"?.4:0,stock:r()>.15,age:Math.floor(r()*600),match:mt>.35?"confirmed":mt>.12?"probable":"unverified",why:mt>.35?"GTIN + model + capacity match":mt>.12?"Model matches; colour not stated":"Capacity differs / no identifier",url:URLS[m](encodeURIComponent(p.title+" "+p.models[mi]))})});
 const cost=h.map((x,i)=>x*.78*(1+Math.sin(i/9)*.02+(i>70?.05:0))),dem=h.map((x,i)=>r()<.25?0:Math.round(12+r()*14-(x-b)*.5)),
 pts=Array.from({length:28},()=>{const pr=b*(.9+r()*.2);return[pr,Math.max(2,60-(pr-b)*2.2*(1+mi*.3)+(r()-.5)*10)]}),
 el=-(1.2+r()*1.1);return{b,h,offers,cost,dem,pts,el,ci:[el-.35,el+.3],an:[12,33,58,74].map(i=>i),fac:[["Competitor price",.82],["Exchange rate",.64],["Seasonality",.41],["Promotions",.35],["Stock-outs",.18]],stage:["Growth","Maturity","Introduction"][mi%3],rel:Math.round(70+r()*25)}}
const API={products:()=>new Promise(r=>setTimeout(()=>r(PRODUCTS),80)),analysis:(pid,mi)=>new Promise((res,rej)=>setTimeout(()=>{const p=PRODUCTS.find(x=>x.id==pid);p?res(build(p,mi)):rej(Error("Product not found"))},450)),
 fx:()=>({USD:608500,EUR:661200,CNY:87200,AED:165700})};
