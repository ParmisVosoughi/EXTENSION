chrome.runtime.onInstalled.addListener(()=>{
 chrome.sidePanel.setPanelBehavior({openPanelOnActionClick:true}).catch(()=>{});
 chrome.contextMenus.create({id:'pm-full',title:'Open full dashboard',contexts:['action']});});
chrome.contextMenus.onClicked.addListener(i=>{if(i.menuItemId==='pm-full')chrome.tabs.create({url:chrome.runtime.getURL('dashboard.html')})});
chrome.runtime.onMessage.addListener((m,s)=>{if(m&&m.type==='PM_PRODUCT_SELECTED'){
 chrome.storage.local.set({pm_incoming:m.payload});
 if(s.tab)chrome.sidePanel.open({tabId:s.tab.id}).catch(()=>chrome.action.setBadgeText({text:'1',tabId:s.tab.id}))}});
