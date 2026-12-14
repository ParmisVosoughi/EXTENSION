# PriceMind - Chrome Extension (MV3, no build step)

## Install / نصب
1. Open `chrome://extensions`, turn on **Developer mode**.
2. Click **Load unpacked** and choose this folder (the one with `manifest.json`). Chrome 116+.
3. Click the PriceMind icon: the dashboard opens in the **side panel**.
4. Right-click the icon -> **Open full dashboard** for a full tab.
5. On Amazon, Temu, Torob or Digikala, **double-click a product title**: the panel opens with that product.

Chrome 116+ required.

## v13 (live FX, silent refresh, advanced pricing judge)
- **No more page refresh on updates**: price updates are fetched silently every 20 s; the page redraws only if data really changed, and scroll position, open fields and focus are preserved. Rate ticks never redraw the page - numbers are patched in place.
- **Live exchange rates from tgju.org**: the backend reads tgju every 10 s (`PM_FX_POLL`, 0 = off) for USD, EUR, GBP, AED, TRY, CNY, CAD, AUD, CHF, JPY, RUB, INR, SAR, KWD, IQD (+ gold/coin tiles) and stores every reading in `fx_history`. The UI polls `/api/fx` every 5 s. A manual USD rate in settings still overrides.
- **Currency Intelligence** is fully wired: live tiles with 24 h change and sparklines, real history chart (24h/7d/30d/90d), converter between any currencies / Toman / Rial, dollar-exposure table for the selected product. Dashboard currency card and Cost Shock use the same real data.
- **Pricing Decision**: new estimator `profit_optimal`, market-trend and learned-from-your-decisions modifiers, dollar-linked replacement cost (product option "Cost follows the dollar"), a **Decision judge** (grade A-D, score, 8-10 checks, advice), alternative prices (aggressive / balanced / premium / profit-optimal, one-click "Use") and a what-if simulator built from live offers (no sample data).
- New API: `/api/fx/history?code=USD&days=30`, `/api/fx/sparks`. DB: new `fx_history` table and product columns `fx_linked`, `cost_ref` are added automatically; existing data is untouched.

## v9 (strict review fixes)
- آشکارساز ناهنجاری بر اساس منطقه (ایران/خارج) قضاوت می‌کند؛ قیمت ارزان‌تر خارجی دیگر اشتباهاً حذف نمی‌شود.
- کف حداقل حاشیه قانون سخت است (سقف تغییر قیمت نمی‌تواند زیرش بزند)؛ HOLD قیمت نمی‌دهد؛ estimator دورِ cost_plus حذف شد.
- نوسان فقط از اجراهایی حساب می‌شود که ≥۶۰٪ مارکت‌های فعلی را پوشش داده‌اند.
- رویداد تغییر قیمت، قیمت‌های ناهنجار اجرای قبل را نادیده می‌گیرد؛ اعتبارسنجی ورودی‌ها؛ ترجمه‌ی فارسی UI جدید؛ تست fuzz.

## v8
- محصول: «＋ Add product» / ✎ در منوی انتخاب محصول (نام، SKU، مدل‌ها، قیمت خرید، قیمت فعلی، حداقل حاشیه، سقف تغییر).
- داشبورد: کمترین/بیشترین قیمت کل بازار (با مارکت و فروشنده) + «view all markets»؛ میانگین وزنی با نمایش محاسبات؛ حاشیه سود تخمینی (از قیمت خرید)؛ نوسان؛ فعالیت اخیر و نوتیف واقعی (تغییر قیمت، فروشنده‌ی جدید، ناهنجاری، WAIT).
- Price Anomaly Detector (z-score مقاوم روی لگاریتم قیمت + قوانین نسبت/خطای ریال-تومان): قیمت‌های غیرواقعی از min/max/میانگین حذف می‌شوند و گزارش (جایگزین) می‌آید؛ تأیید normal/abnormal کاربر ذخیره و حساسیت را آموزش می‌دهد.
- Product Intelligence: روش‌های میانگین (وزنی، حسابی، میانه، تریم) با مراحل ریاضی، آخرین آپدیت هر مارکت با آستانه‌ی قابل‌تنظیم (برای همه یا یک مارکت)، افزودن دستی پیشنهاد.
- Pricing Decision: Context → Gates → Estimators(+Modifiers) → Aggregator → Constraints → Guardrails، با Veto: ACT / WAIT / HOLD؛ Approve/Reject/Override کاربر ثبت و در اعتماد داده لحاظ می‌شود.
## v7
- **Torob sellers:** `shop_text` در جستجوی ترب فقط «در ۱۲ فروشگاه» است، نه نام فروشنده. حالا نام و قیمت هر فروشنده از API جزئیات/فروشنده‌ی ترب (با `random_key`)، بعد JSON-LD صفحه‌ی محصول، بعد JSON داخل صفحه خوانده می‌شود؛ تا ۱۵ فروشنده. اگر هیچ‌کدام خوانده نشد، دلیل دقیق در ستون «why» و پاسخ خام در `backend/debug/torob_*.json|html` ذخیره می‌شود.
- **Foreign markets:** خطای واقعی Chrome (ERR_CONNECTION_TIMED_OUT, ERR_PROXY_CONNECTION_FAILED, ...) در پیام می‌آید (permission جدید: webNavigation)؛ خطای قطعی فوری رد می‌شود؛ timeoutها یک بار دوباره با ۲ تب هم‌زمان و ۵۰ ثانیه امتحان می‌شوند؛ صفحه‌ی کند بعد از ۱۲ ثانیه همان‌طور که هست خوانده می‌شود.
- بعد از آپدیت: `chrome://extensions` → Reload، و بک‌اند را ری‌استارت کن.

## v6
- **Proxy (⚙ Network & rates، پایین صفحه):** لیست پروکسی مثل تلگرام؛ SOCKS5/HTTP، پیست‌کردن لینک `tg://socks?...`، Test. فقط مارکت‌های خارجی از پروکسی می‌روند، سایت‌های ایرانی مستقیم. (SOCKS5 با رمز در کروم ممکن نیست؛ SOCKS5 بدون رمز مثل V2Ray/Nekoray یا HTTP.)
- **نرخ دلار:** نرخ بازار آزاد زنده از tgju.org (ذخیره در دیتابیس)، یا دستی از همان پنل؛ نرخ سایر ارزها از open.er-api.com. منبع نرخ بالای صفحه نمایش داده می‌شود.
- Torob: نام فروشنده‌ها از صفحه‌ی محصول؛ فروشگاه‌های ایرانی اول لیست (دکمه‌ی 🇮🇷 Iranian first).
- «Not listed in…» یعنی صفحه خوانده شد ولی کالا آنجا نیست (خطا حساب نمی‌شود)؛ خطای واقعی با 🔒 (فیلتر/بلاک) یا parse مشخص می‌شود.

## v4 – how data is read / نحوه‌ی خواندن اطلاعات
صفحات مارکت‌ها **داخل خود مرورگر تو** باز می‌شوند (fetch با دسترسی اکستنشن، و برای سایت‌های JS/ضدربات یک تب پس‌زمینه‌ی موقت) و HTML به بک‌اند (`POST /api/ingest`) فرستاده و آنجا استخراج، تطبیق و ذخیره می‌شود. بنابراین هر سایتی که در مرورگر تو (با VPN/پروکسی خودت) باز می‌شود، خوانده می‌شود. Torob/Digikala اول از API سمت سرور خوانده می‌شوند.
Pages are loaded in your own browser (so your VPN/proxy/cookies apply) and POSTed to the backend for extraction. Sites that don't open in your Chrome (e.g. blocked in your country without VPN) are reported by name in the error.
CLI/سمت‌سرور: `python check_markets.py "query"` (پروکسی: `PM_PROXY` یا فایل `backend/proxy.txt`).
دستی: `start-backend.bat`.

## v3 – auto-start / اجرای خودکار بک‌اند
یک بار `native/install.bat` (ویندوز) یا `native/install.sh` (مک/لینوکس) را اجرا کن و مرورگر را کامل ببند و باز کن. از آن به بعد با باز شدن مرورگر یا اولین استفاده از اکستنشن، بک‌اند خودش بالا می‌آید (Chrome/Edge/Brave، نیاز به Python 3.10+).
Run `native/install.bat` / `install.sh` once and restart the browser; the extension then starts the backend itself via Native Messaging (log: `backend/server.log`).
Load the extension from this exact folder (manifest pins the extension ID used by the host).

## Backend (scraper) / بک‌اند
```
cd backend && pip install -r requirements.txt && scrapling install
python app.py        # http://127.0.0.1:8787  (SQLite: backend/pricemind.db)
python tests/test_backend.py
```
- `POST /api/scrape` scrapes all 25 markets (Scrapling) in parallel and stores offers in SQLite. If any market fails -> **HTTP 502** `{error:"extraction_failed", message:"Could not extract product data from: Amazon, Temu", failed_markets:[{market,key,reason,url}], offers:[partial]}`; the dashboard shows failed markets in a red banner.
- Other: `GET /api/markets`, `/api/products`, `/api/products/<id>/offers`, `/api/products/<id>/history`, `/api/health`. Add `"refresh":true` to bypass the 15-min cache.
- Fix a broken market in `backend/markets.py` (search URL / CSS selectors). Env: `PM_FX_JSON`, `PM_USD_TOMAN`, `PM_WORKERS`, `PM_FETCH_TIMEOUT`, `PM_CACHE_TTL`.
- Other backend URL: `chrome.storage.local.set({pm_backend:'http://host:port'})`.

## Structure
- `manifest.json`, `background.js` (side panel, menu, message relay), `content/content.js` (double-click capture)
- `dashboard.html` loads, in order: `js/data.js` (typed mock API) -> `core.js` (state, helpers, NAV) -> `modules.js` (13 analytics modules + METHOD/variables) -> `pages.js` -> `i18n.js` (Persian) -> `app.js` -> `extension-bridge.js`
- Classic scripts share one global scope, so there is no bundler.

## Extending
- **New module:** add an entry to `M` and `META` in `js/modules.js`, a row to `NAV` in `js/core.js`, and a key in `KEY` in `js/pages.js`.
- **New marketplace:** add it to `backend/markets.py`, and its domain to `content_scripts.matches` in `manifest.json`.
- **Translations:** add pairs to `FA` in `js/i18n.js`.
- **Later migration to Vite + React + TS:** the data layer and page logic are already separated; port `data.js` first.

## v1.0 changes
- **Live prices**: the backend re-reads every market that needs no browser tab (Torob, Digikala APIs + plain-HTTP shops) every 2 min (`PM_LIVE_SEC`, 0 = off); the dashboard redraws every 30 s. No re-run needed.
- **Fewer tabs**: API markets never open tabs; pages are cached 10 min; max 2 tabs at once.
- **Seller names** on Torob now come from each offer (e.g. "قطعات موبایل سفیر").
- **Persian product name** field (Add/Edit product): both names are searched; "ال سی دی"/"تاچ" ≙ LCD/touch in matching.
