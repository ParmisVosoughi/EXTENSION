"""Marketplace registry. One entry per market; edit selectors/URLs here when a site changes.
search: URL template ({q}=urlencoded, {qd}=hyphen slug, {qp}=plus-joined).
mode: 'fast' (Scrapling Fetcher, TLS impersonation) | 'stealth' (Scrapling StealthyFetcher, real browser).
api: optional JSON handler name tried before HTML. sel: optional CSS selectors (card/title/price/link/image/seller).
fa=True -> Persian-script titles (relaxed title matching)."""
RENDER = {"digikala", "technolife", "plazadigital", "torob", "asangsm"}
WOO = dict(card="li.product, div.product", title=".woocommerce-loop-product__title, h2, h3",
           price=".price ins .amount, .price .amount, .price", link="a.woocommerce-LoopProduct-link, a", image="img")
def M(key, name, region, search, cur, mode="fast", api=None, sel=None, fa=False):
    # render: the dashboard loads the page in a real browser tab (JS-heavy / bot-protected sites)
    return dict(key=key, name=name, region=region, search=search, currency=cur, mode=mode, api=api, sel=sel, fa=fa, render=mode == "stealth" or key in RENDER)
MARKETS = [
 M("amazon","Amazon","US","https://www.amazon.com/s?k={qp}","USD","fast",
   sel=dict(card='div[data-component-type="s-search-result"]',title="h2 span, h2",price=".a-price .a-offscreen",link="a.a-link-normal.s-no-outline, h2 a",image="img.s-image")),
 M("alibaba","Alibaba","CN","https://www.alibaba.com/trade/search?SearchText={q}","USD","stealth"),
 M("ebay","eBay","US","https://www.ebay.com/sch/i.html?_nkw={q}","USD","fast",
   sel=dict(card="li.s-item, li.s-card",title=".s-item__title, .s-card__title",price=".s-item__price, .s-card__price",link="a.s-item__link, a.s-card__link",image="img")),
 M("aliexpress","AliExpress","CN","https://www.aliexpress.com/wholesale?SearchText={q}","USD","stealth"),
 M("temu","Temu","CN","https://www.temu.com/search_result.html?search_key={q}","USD","stealth"),
 M("walmart","Walmart Marketplace","US","https://www.walmart.com/search?q={q}","USD","stealth",
   sel=dict(card="[data-item-id]",title='[data-automation-id="product-title"], span.lh-title',price='[data-automation-id="product-price"], div.lh-copy',link="a",image="img")),
 M("mercadolibre","Mercado Libre","LATAM","https://listado.mercadolibre.com.mx/{qd}","MXN","fast",
   sel=dict(card="li.ui-search-layout__item, div.ui-search-result",title="a.poly-component__title, h2",price=".andes-money-amount__fraction",link="a.poly-component__title, a.ui-search-link",image="img")),
 M("jd","JD.com","CN","https://search.jd.com/Search?keyword={q}","CNY","stealth",
   sel=dict(card="li.gl-item",title=".p-name em, .p-name a",price=".p-price i",link=".p-name a, .p-img a",image="img")),
 M("rakuten","Rakuten","JP","https://search.rakuten.co.jp/search/mall/{q}/","JPY","fast",
   sel=dict(card="div.searchresultitem",title=".title a, h2 a",price="[class*=price]",link=".title a, h2 a",image="img")),
 M("shopee","Shopee","SEA","https://shopee.sg/search?keyword={q}","SGD","stealth"),
 M("lazada","Lazada","SEA","https://www.lazada.sg/catalog/?q={q}","SGD","stealth"),
 M("ozon","Ozon","RU","https://www.ozon.ru/search/?text={q}","RUB","stealth"),
 M("wildberries","Wildberries","RU","https://www.wildberries.ru/catalog/0/search.aspx?search={q}","RUB","stealth"),
 M("flipkart","Flipkart","IN","https://www.flipkart.com/search?q={q}","INR","fast",
   sel=dict(card="div[data-id]",title="a[title], div.KzDlHZ, a.wjcEIp",price="div.Nx9bqj, div._30jeq3",link='a[href*="/p/"]',image="img")),
 M("coupang","Coupang","KR","https://www.coupang.com/np/search?q={q}","KRW","stealth",
   sel=dict(card="li.search-product",title=".name",price=".price-value",link="a.search-product-link",image="img")),
 M("microcenter","Micro Center","US","https://www.microcenter.com/search/search_results.aspx?N=&Ntt={q}","USD","fast",
   sel=dict(card="li.product_wrapper",title=".pDescription a, a[data-name]",price='[itemprop="price"], .price span',link=".pDescription a",image="img")),
 M("pcpartpicker","PCPartPicker","US","https://pcpartpicker.com/search/?q={q}","USD","stealth"),
 M("bestbuy","Best Buy","US","https://www.bestbuy.com/site/searchpage.jsp?st={q}","USD","stealth",
   sel=dict(card="li.sku-item",title="h4.sku-title a",price=".priceView-customer-price span",link="h4.sku-title a",image="img")),
 M("bh","B&H Photo Video","US","https://www.bhphotovideo.com/c/search?q={q}","USD","stealth",
   sel=dict(card='[data-selenium="miniProductPage"]',title='[data-selenium="miniProductPageProductName"]',price='[data-selenium="uppedDecimalPriceFirst"]',link='a[data-selenium="miniProductPageProductNameLink"]',image="img")),
 M("torob","Torob","IR","https://torob.com/search/?query={q}","IRT","fast",api="torob",fa=True),
 M("digikala","Digikala","IR","https://www.digikala.com/search/?q={q}","IRT","fast",api="digikala",fa=True),
 M("asangsm","Asangsm","IR","https://asangsm.com/search/{q}","IRT","fast",fa=True),
 M("parstel","Parstel","IR","https://parstellshop.com/?s={q}&post_type=product","IRT","fast",sel=WOO,fa=True),
 M("technolife","Technolife","IR","https://www.technolife.com/product/list/search?q={q}","IRT","fast",fa=True),
 M("plazadigital","Plazadigital","IR","https://plazadigital.ir/search/?q={q}","IRT","fast",fa=True),
]
BY_KEY = {m["key"]: m for m in MARKETS}
BY_KEY["torob"]["cap"] = 15   # Torob lists many sellers of one product: keep more than PER_MARKET
