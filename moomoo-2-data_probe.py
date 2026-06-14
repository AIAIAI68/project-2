# -*- coding: utf-8 -*-
"""
moomoo-2-data_probe.py  —  one-off data-availability probe (FREE sources only)
=============================================================================
Tells us exactly what financial data is reachable for Trading Comps + Reverse
DCF, WITHOUT any paid feed:

  1. OpenD (futu) get_market_snapshot — dumps EVERY field returned for a symbol
     (so we see what fundamentals/ratios OpenD exposes), plus the StockField
     financial-field names available in this futu version.
  2. SEC EDGAR XBRL company-facts (data.sec.gov) — checks which cash-flow /
     income tags exist (Operating Cash Flow, CapEx -> FCF; Operating Income +
     D&A -> EBITDA proxy; Revenue, Net income) and prints the latest value.

Both are free. No keys. ASCII-only output (avoids Windows cp1252 crashes).

USAGE
  python moomoo-2-data_probe.py CASY
  python moomoo-2-data_probe.py NVDA
"""
import sys
import requests

SYM = (sys.argv[1].upper() if len(sys.argv) > 1 else "CASY")
UA  = "LowSong Research nus7852@gmail.com"

print("=" * 70)
print(f"  DATA PROBE — {SYM}   (free sources: OpenD + SEC EDGAR XBRL)")
print("=" * 70)

# ── 1. OpenD snapshot: dump every field ──────────────────────────────────────
print("\n[1] OpenD get_market_snapshot — all fields:")
try:
    import futu as ft
    with ft.OpenQuoteContext(host="127.0.0.1", port=11111) as ctx:
        ret, snap = ctx.get_market_snapshot([f"US.{SYM}"])
        if ret == ft.RET_OK and not snap.empty:
            row = snap.iloc[0]
            for col in snap.columns:
                print(f"    {col:38} = {row.get(col)}")
        else:
            print(f"    snapshot failed/empty: {snap}")
    # financial field names this futu version exposes (for the filter API)
    print("\n[1b] OpenD StockField names containing fundamental keywords:")
    keys = ("EPS", "PE", "PB", "PROFIT", "REVENUE", "INCOME", "ROE", "ROA",
            "MARKET", "DIVIDEND", "CASH", "DEBT", "EBIT", "MARGIN", "GROWTH")
    names = [f for f in dir(ft.StockField)
             if not f.startswith("_") and any(k in f.upper() for k in keys)]
    print("    " + ", ".join(sorted(names)) if names else "    (none found)")
except ImportError:
    print("    futu-api not installed (pip install futu-api), or OpenD not running.")
except Exception as e:
    print(f"    OpenD error: {type(e).__name__}: {e}")

# ── 2. SEC EDGAR XBRL company-facts: which FCF/EBITDA tags exist ──────────────
print("\n[2] SEC EDGAR XBRL company-facts:")
try:
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept-Encoding": "gzip, deflate"})

    tk = s.get("https://www.sec.gov/files/company_tickers.json", timeout=20).json()
    cik = None
    for v in tk.values():
        if str(v["ticker"]).upper() == SYM:
            cik = str(v["cik_str"]).zfill(10)
            break
    print(f"    CIK: {cik or 'NOT FOUND'}")

    if cik:
        cf = s.get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json",
                   timeout=30).json()
        gaap = cf.get("facts", {}).get("us-gaap", {})
        wanted = [
            ("Revenue",            ["RevenueFromContractWithCustomerExcludingAssessedTax",
                                    "Revenues", "SalesRevenueNet"]),
            ("Net income",         ["NetIncomeLoss"]),
            ("Operating income",   ["OperatingIncomeLoss"]),
            ("D&A",                ["DepreciationDepletionAndAmortization",
                                    "DepreciationAmortizationAndAccretionNet",
                                    "DepreciationAndAmortization"]),
            ("Operating cash flow",["NetCashProvidedByUsedInOperatingActivities",
                                    "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"]),
            ("CapEx",              ["PaymentsToAcquirePropertyPlantAndEquipment",
                                    "PaymentsToAcquireProductiveAssets"]),
            ("Cash & equiv",       ["CashAndCashEquivalentsAtCarryingValue"]),
            ("Long-term debt",     ["LongTermDebtNoncurrent", "LongTermDebt"]),
            ("Shareholders equity",["StockholdersEquity"]),
        ]
        for label, tags in wanted:
            hit = None
            for t in tags:
                if t in gaap:
                    hit = (t, gaap[t]); break
            if not hit:
                print(f"    [--] {label:22} : not tagged")
                continue
            tag, fact = hit
            unit = next(iter(fact["units"]))
            vals = [x for x in fact["units"][unit] if x.get("end")]
            latest = sorted(vals, key=lambda x: x["end"])[-1] if vals else None
            if latest:
                print(f"    [OK] {label:22} : {latest['val']:>18,} {unit} "
                      f"(end {latest['end']}, {latest.get('form','?')})  <{tag}>")
            else:
                print(f"    [OK] {label:22} : tag present, no dated value  <{tag}>")
except Exception as e:
    print(f"    SEC error: {type(e).__name__}: {e}")

print("\n" + "=" * 70)
print("  Reverse DCF needs: Operating cash flow + CapEx (-> FCF) + price.")
print("  Trading Comps need: this stock's P/E + a few peers' P/E (all OpenD).")
print("  Paste this output back and I'll build exactly what's reachable.")
print("=" * 70)
