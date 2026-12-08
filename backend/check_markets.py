"""Usage: python check_markets.py "Samsung Galaxy S25 Ultra" [market_key ...]
Prints OK/FAIL per market with the reason. Paste the FAIL lines to get selectors fixed."""
import sys
import scraper
from markets import MARKETS
q = sys.argv[1] if len(sys.argv) > 1 else "Samsung Galaxy S25 Ultra"
keys = sys.argv[2:] or None
offers, failed = scraper.scrape_all(q, keys)
ok = {}
for o in offers:
    ok.setdefault(o["marketplace"], []).append(o)
for m, v in ok.items():
    print("OK   %-20s %d offers, cheapest %.2f USD  %s" % (m, len(v), min(x["price_usd"] for x in v), v[0]["title"][:50]))
for f in failed:
    print("FAIL %-20s %s\n     %s" % (f["market"], f["reason"], f["url"]))
print("\n%d OK / %d FAIL" % (len(ok), len(failed)))
