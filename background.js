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
