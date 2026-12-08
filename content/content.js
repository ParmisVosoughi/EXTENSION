/* Double-click a product title on a shop page -> send it to the extension. */
(()=>{const SEL='h1,#productTitle,[data-testid="product-title"],[class*="product-title"],[class*="ProductTitle"],[itemprop="name"]';
document.addEventListener('dblclick',e=>{const el=e.target.closest&&e.target.closest(SEL);if(!el)return;
 const title=el.textContent.trim().replace(/\s+/g,' ');if(title.length<3||title.length>300)return;
 const og=document.querySelector('meta[property="og:image"]');
 chrome.runtime.sendMessage({type:'PM_PRODUCT_SELECTED',payload:{title,url:location.href,image:og?og.content:'',at:Date.now()}});
 const o=el.style.outline;el.style.outline='2px solid #4f8cff';setTimeout(()=>el.style.outline=o,1200)})})();
