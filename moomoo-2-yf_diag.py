"""
moomoo-2-yf_diag.py — expose the REAL yfinance failure (no silent catches).
Run:  python C:/kimi/moomoo-2-yf_diag.py CASY
Paste the FULL output back to Claude.
"""
import sys, traceback

sym = sys.argv[1].upper() if len(sys.argv) > 1 else "CASY"

# TEST 0 — raw HTTP to Yahoo (bypasses yfinance entirely).
# 200 = library problem | 401/403/429 = Yahoo blocking you
# timeout/conn error = network/region block (VPN territory)
print("=== TEST 0: raw HTTP to Yahoo chart API ===")
try:
    import requests
    r = requests.get(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}",
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
        timeout=15,
    )
    print(f"  HTTP {r.status_code}")
    print(f"  body[:200]: {r.text[:200]}")
except Exception:
    traceback.print_exc()

import yfinance as yf
print(f"\nyfinance {yf.__version__}\n")
t = yf.Ticker(sym)

for name, call in [
    ("fast_info.last_price", lambda: t.fast_info.last_price),
    ("history(5d)",          lambda: t.history(period="5d").shape),
    ("info (key count)",     lambda: len(t.info)),
    ("income_stmt shape",    lambda: t.income_stmt.shape),
    ("balance_sheet shape",  lambda: t.balance_sheet.shape),
]:
    print(f"=== {name} ===")
    try:
        print(f"  OK: {call()}")
    except Exception:
        traceback.print_exc()
    print()
