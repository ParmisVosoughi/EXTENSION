/* Receives products picked on shop pages (content script -> background -> storage). */
(function(){if(typeof chrome==='undefined'||!chrome.storage)return;
const norm=s=>s.toLowerCase().replace(/[^a-z0-9]+/g,' ').trim();
function take(p){if(!p||!p.title)return;chrome.storage.local.remove('pm_incoming');
 let f=PRODUCTS.find(x=>norm(p.title).includes(norm(x.title))||norm(x.title).includes(norm(p.title)));
 if(!f){f={id:'ext'+Math.abs([...p.title].reduce((a,c)=>(a*31+c.charCodeAt(0))|0,7)),title:p.title.slice(0,80),sku:'-',base:60,models:['Default'],source:p.url};PRODUCTS.push(f)}
 S.pid=f.id;S.mi=0;S.route='product';S.dd=null;S.nav=false;load()}
chrome.storage.local.get('pm_incoming').then(r=>take(r.pm_incoming)).catch(()=>{});
chrome.storage.onChanged.addListener((c,a)=>{if(a==='local'&&c.pm_incoming&&c.pm_incoming.newValue)take(c.pm_incoming.newValue)})})();
