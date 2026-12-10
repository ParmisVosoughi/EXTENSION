chrome.runtime.onInstalled.addListener(()=>{
 chrome.sidePanel.setPanelBehavior({openPanelOnActionClick:true}).catch(()=>{});
 chrome.contextMenus.create({id:'pm-full',title:'Open full dashboard',contexts:['action']});});
chrome.contextMenus.onClicked.addListener(i=>{if(i.menuItemId==='pm-full')chrome.tabs.create({url:chrome.runtime.getURL('dashboard.html')})});
chrome.runtime.onMessage.addListener((m,s)=>{if(m&&m.type==='PM_PRODUCT_SELECTED'){
 chrome.storage.local.set({pm_incoming:m.payload});
 if(s.tab)chrome.sidePanel.open({tabId:s.tab.id}).catch(()=>chrome.action.setBadgeText({text:'1',tabId:s.tab.id}))}});

function warm(){try{const p=chrome.runtime.connectNative('com.pricemind.host');p.onMessage.addListener(m=>{if(m.status==='ready'||m.status==='error')p.disconnect()});p.onDisconnect.addListener(()=>void chrome.runtime.lastError);p.postMessage({cmd:'start'})}catch(e){}}
chrome.runtime.onStartup.addListener(warm);chrome.runtime.onInstalled.addListener(warm);
chrome.runtime.onMessage.addListener(m=>{if(m&&m.type==='PM_PRODUCT_SELECTED')warm()});

/* ---- proxy (set from the dashboard: storage.pm_proxy) : PAC routes only foreign marketplaces (+ their CDNs) through the proxy ---- */
const CDN=['alicdn.com','aliexpress.us','lazcdn.com','mlstatic.com','susercontent.com','coupangcdn.com','wb.ru','wbbasket.ru','wbstatic.net','360buyimg.com','jd.hk','ozone.ru','ozonusercontent.com','media-amazon.com','ssl-images-amazon.com','ebaystatic.com','ebayimg.com','temucdn.com','kwcdn.com','cloudflare.com','cloudflareinsights.com','gstatic.com','recaptcha.net','shopee.com','rakuten.com','rakuten.net','r10s.jp','walmartimages.com','bbystatic.com','bhphotovideo.com'];
function proxyDomains(){const s=new Set(CDN);for(const x of chrome.runtime.getManifest().content_scripts[0].matches){const d=x.replace(/^\*:\/\/\*\./,'').replace(/\/\*$/,'');if(!/\.ir$|^snapp/.test(d))s.add(d)}return[...s]}
function pacFor(c){const t=c.type==='socks5'?`SOCKS5 ${c.host}:${c.port}; SOCKS ${c.host}:${c.port}`:`PROXY ${c.host}:${c.port}`;
 if(c.scope==='all')return`function FindProxyForURL(u,h){if(isPlainHostName(h)||shExpMatch(h,'*.ir')||shExpMatch(h,'*.local')||isInNet(dnsResolve(h),'10.0.0.0','255.0.0.0')||isInNet(dnsResolve(h),'192.168.0.0','255.255.0.0')||isInNet(dnsResolve(h),'127.0.0.0','255.0.0.0'))return 'DIRECT';return '${t}';}`;
 return`function FindProxyForURL(u,h){var d=${JSON.stringify(proxyDomains())};for(var i=0;i<d.length;i++){if(h===d[i]||dnsDomainIs(h,'.'+d[i]))return '${t}';}return 'DIRECT';}`}
async function applyProxy(){const{pm_proxy:c}=await chrome.storage.local.get('pm_proxy');
 if(!c||!c.enabled||!c.host||!c.port){await chrome.proxy.settings.clear({scope:'regular'});return}
 await chrome.proxy.settings.set({value:{mode:'pac_script',pacScript:{data:pacFor(c)}},scope:'regular'})}
chrome.storage.onChanged.addListener((ch,a)=>{if(a==='local'&&ch.pm_proxy)applyProxy()});
chrome.runtime.onStartup.addListener(applyProxy);chrome.runtime.onInstalled.addListener(applyProxy);
const authTry={};
chrome.webRequest.onAuthRequired.addListener((d,cb)=>{if(!d.isProxy)return cb({});authTry[d.requestId]=(authTry[d.requestId]||0)+1;if(authTry[d.requestId]>2)return cb({cancel:true});
 chrome.storage.local.get('pm_proxy').then(({pm_proxy:c})=>cb(c&&c.enabled&&c.user?{authCredentials:{username:c.user,password:c.pass||''}}:{}))},{urls:['<all_urls>']},['asyncBlocking']);
chrome.webRequest.onCompleted.addListener(d=>{delete authTry[d.requestId]},{urls:['<all_urls>']});
