# PriceMind - Chrome Extension (MV3, no build step)

## Install / نصب
1. Open `chrome://extensions`, turn on **Developer mode**.
2. Click **Load unpacked** and choose this folder (the one with `manifest.json`). Chrome 116+.
3. Click the PriceMind icon: the dashboard opens in the **side panel**.
4. Right-click the icon -> **Open full dashboard** for a full tab.
5. On Amazon, Temu, Torob or Digikala, **double-click a product title**: the panel opens with that product.

Chrome 116+ required.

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
