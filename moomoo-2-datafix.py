"""
moomoo-2-datafix.py  (v3 — thin test harness)
==============================================
The fetchers now live INSIDE moomoo-2-earnings_intel.py (rebuilt 2026-06-11).
This file only tests them standalone. The old shim/patch-block era is over —
if your old earnings_intel still contains the importlib shim, it is obsolete:
replace the whole file with the rebuilt one.

Run:  python C:/kimi/moomoo-2-datafix.py CASY
"""
import sys
import importlib.util as ilu

_spec = ilu.spec_from_file_location("intel", r"C:\kimi\moomoo-2-earnings_intel.py")
intel = ilu.module_from_spec(_spec)
_spec.loader.exec_module(intel)

if __name__ == "__main__":
    sym = sys.argv[1].upper() if len(sys.argv) > 1 else "CASY"

    print(f"\n=== EDGAR 8-K: {sym} ===")
    text, url = intel.fetch_edgar_8k(sym)
    if text:
        print(f"  OK {len(text):,} chars  {url}")
        ek = intel.parse_8k_financials(text)
        for k, v in ek.items():
            print(f"  {k:<11}: {str(v)[:90] if v is not None else 'not parsed'}")
    else:
        ek = {}
        print("  FAILED (None, None)")

    print(f"\n=== Fundamentals (OpenD must be running): {sym} ===")
    f = intel.fetch_fundamentals(sym, ek)
    for k in ("price", "eps_ttm", "book_value_ps", "pe", "shares", "mktcap"):
        v = f.get(k)
        v = f"{v:,.2f}" if isinstance(v, float) else "UNAVAILABLE"
        print(f"  {k:<14}: {v:<22} {f.get('src', {}).get(k, '')}")

    print(f"\n=== Fair value (sanity-guarded) ===")
    methods, notes, fv = intel.fair_value(f)
    for k in methods:
        print(f"  {k:<24}: {notes[k]}")
    print(f"  CONSERVATIVE FV          : "
          f"{('$%.2f' % fv) if fv else 'UNAVAILABLE'}")
