# PriceMind - Chrome Extension (MV3, no build step)

## Install / نصب
1. Open `chrome://extensions`, turn on **Developer mode**.
2. Click **Load unpacked** and choose this folder (the one with `manifest.json`). Chrome 116+.
3. Click the PriceMind icon: the dashboard opens in the **side panel**.
4. Right-click the icon -> **Open full dashboard** for a full tab.
5. On Amazon, Temu, Torob or Digikala, **double-click a product title**: the panel opens with that product.

Chrome 116+ required. All data is sample (mock) data; nothing is scraped.

## Structure
- `manifest.json`, `background.js` (side panel, menu, message relay), `content/content.js` (double-click capture)
- `dashboard.html` loads, in order: `js/data.js` (typed mock API) -> `core.js` (state, helpers, NAV) -> `modules.js` (13 analytics modules + METHOD/variables) -> `pages.js` -> `i18n.js` (Persian) -> `app.js` -> `extension-bridge.js`
- Classic scripts share one global scope, so there is no bundler.

## Extending
- **Real backend:** replace the bodies of `API.products / analysis / fx` in `js/data.js` with `fetch()` calls (keep the return shapes).
- **New module:** add an entry to `M` and `META` in `js/modules.js`, a row to `NAV` in `js/core.js`, and a key in `KEY` in `js/pages.js`.
- **New marketplace:** add it to `SHOPS` and `URLS` in `js/data.js`, and its domain to `content_scripts.matches` in `manifest.json`.
- **Translations:** add pairs to `FA` in `js/i18n.js`.
- **Later migration to Vite + React + TS:** the data layer and page logic are already separated; port `data.js` first.
