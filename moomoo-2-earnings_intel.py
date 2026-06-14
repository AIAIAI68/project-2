"""
moomoo-2-earnings_intel.py  (REBUILD 2026-06-11)
=================================================
PROJECT 2 — Post-earnings intelligence report.

Pipeline (4 steps):
  1. SEC EDGAR 8-K (primary EPS/revenue source) + news sentiment + fundamentals
  2. Technical signals (TradingView webhook file) — NOT LOADED if absent
  3. Moomoo OpenD option chain: ATM IV term structure + skew
  4. Final recommendation — gated: no named strikes without a chain,
     no LONG TERM without weekly chart, FV excluded if implausible.

RULE 0: every number is fetched live, derived by arithmetic from live data,
or printed UNAVAILABLE. No invented values. --simulate is CLI-test only,
never automatic, and labels ALL output SIMULATED.

USAGE
  python moomoo-2-earnings_intel.py CASY --bmo
  python moomoo-2-earnings_intel.py NVDA --amc
  python moomoo-2-earnings_intel.py --watchlist
  python moomoo-2-earnings_intel.py --resolve CASY WIN 12.5
  python moomoo-2-earnings_intel.py --simulate CASY --bmo   (test only)

OUTPUT
  C:\\kimi\\post earning report\\YYMMDD-bmo-symbol.txt
  C:\\kimi\\post earning report\\_predictions.csv
"""

import os, re, sys, json, time, datetime as dt
from pathlib import Path

import requests
from bs4 import BeautifulSoup

try:
    import futu as ft
    HAS_FUTU = True
except ImportError:
    HAS_FUTU = False

# ── Constants / paths ─────────────────────────────────────────────────────────
FUTU_HOST   = "127.0.0.1"
FUTU_PORT   = 11111
RISK_FREE   = 0.045
KIMI_DIR    = Path(r"C:\kimi")
REPORTS_DIR = KIMI_DIR / "post earning report"
PRED_CSV    = REPORTS_DIR / "_predictions.csv"
WATCHLIST   = KIMI_DIR / "moomoo-2-watchlist.json"
TV_SIGNALS_DIR = KIMI_DIR / "tv_signals"       # DIRECTORY written by moomoo_tv_webhook_server.py
TV_STALE_DAYS  = 14                            # ignore TV signals older than this
SEC_UA      = "LowSong Research nus7852@gmail.com"
SEC_MIN_GAP = 0.7
EDGAR_CACHE = KIMI_DIR / "edgar_tickers_cache.json"
EDGAR_CACHE_AGE = 7 * 86400
# Comps + reverse-DCF (FREE: OpenD peer P/Es + SEC XBRL cash flow). Assumptions:
PEERS_FILE  = KIMI_DIR / "moomoo-2-peers.json"   # {"CASY": ["WMT","TGT",...]}
DCF_R       = 0.09     # discount rate
DCF_GTERM   = 0.025    # terminal growth
DCF_N       = 5        # explicit-growth years

_sec_session, _sec_last_call = None, 0.0


def nyse_now():
    utc = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    y = utc.year
    def nth(mo, wd, n):
        d = dt.date(y, mo, 1)
        return d + dt.timedelta(days=(wd - d.weekday()) % 7 + 7 * (n - 1))
    off = -4 if nth(3, 6, 2) <= utc.date() < nth(11, 6, 1) else -5
    return utc + dt.timedelta(hours=off)


# ═══════════════════════════════════════════════════════════════════════════
# STEP 1a — SEC EDGAR 8-K  (verified working 2026-06-11)
# ═══════════════════════════════════════════════════════════════════════════
def _sec_get(url, timeout=20, max_tries=4):
    global _sec_session, _sec_last_call
    if _sec_session is None:
        _sec_session = requests.Session()
        _sec_session.headers.update({"User-Agent": SEC_UA,
                                     "Accept-Encoding": "gzip, deflate"})
    for attempt in range(max_tries):
        gap = SEC_MIN_GAP - (time.time() - _sec_last_call)
        if gap > 0:
            time.sleep(gap)
        try:
            r = _sec_session.get(url, timeout=timeout)
            _sec_last_call = time.time()
        except Exception as e:
            print(f"  [EDGAR] network error: {e}")
            time.sleep(2 ** attempt)
            continue
        if r.status_code == 200:
            return r
        if r.status_code in (429, 403):
            wait = r.headers.get("Retry-After")
            wait = float(wait) if (wait and wait.isdigit()) else 2 ** (attempt + 1)
            print(f"  [EDGAR] HTTP {r.status_code} — waiting {wait:.0f}s")
            time.sleep(wait)
            continue
        print(f"  [EDGAR] HTTP {r.status_code} for {url}")
        return None
    return None


def _edgar_cik(symbol):
    symbol = symbol.upper()
    tick_map = None
    if EDGAR_CACHE.exists():
        try:
            c = json.loads(EDGAR_CACHE.read_text(encoding="utf-8"))
            if time.time() - c.get("fetched_at", 0) < EDGAR_CACHE_AGE:
                tick_map = c.get("map", {})
        except Exception:
            pass
    if tick_map is None:
        r = _sec_get("https://www.sec.gov/files/company_tickers.json")
        if r is None:
            if EDGAR_CACHE.exists():
                try:
                    tick_map = json.loads(EDGAR_CACHE.read_text(encoding="utf-8")).get("map", {})
                except Exception:
                    return None
            else:
                return None
        else:
            tick_map = {v["ticker"].upper(): int(v["cik_str"]) for v in r.json().values()}
            try:
                EDGAR_CACHE.write_text(json.dumps({"fetched_at": time.time(),
                                                   "map": tick_map}), encoding="utf-8")
            except Exception:
                pass
    cik = tick_map.get(symbol)
    return f"{int(cik):010d}" if cik else None


def _edgar_find_ex991(cik10, accno):
    cik_int, acc_plain = int(cik10), accno.replace("-", "")
    base = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_plain}"
    r = _sec_get(f"{base}/index.json")
    if r is not None:
        try:
            pat = re.compile(r"ex[\-_]?99[\-_.]?1.*\.htm", re.I)
            for it in r.json()["directory"]["item"]:
                if pat.search(it.get("name", "")):
                    return f"{base}/{it['name']}"
        except Exception:
            pass
    r = _sec_get(f"{base}/{accno}-index.htm")
    if r is not None:
        try:
            soup = BeautifulSoup(r.text, "html.parser")
            for row in soup.find_all("tr"):
                cells = row.find_all("td")
                if len(cells) >= 4 and "EX-99.1" in cells[3].get_text(strip=True).upper():
                    a = cells[2].find("a")
                    if a and a.get("href"):
                        href = a["href"]
                        if "ix?doc=" in href:
                            href = href.split("ix?doc=")[-1]
                        return "https://www.sec.gov" + href
        except Exception:
            pass
    return None


def fetch_edgar_8k(symbol, lookback_days=7):
    """Returns (plain_text, url) or (None, None)."""
    cik10 = _edgar_cik(symbol)
    if not cik10:
        print(f"  [EDGAR] no CIK for {symbol}")
        return None, None
    r = _sec_get(f"https://data.sec.gov/submissions/CIK{cik10}.json")
    if r is None:
        return None, None
    try:
        rec = r.json()["filings"]["recent"]
        forms, dates, accnos = rec["form"], rec["filingDate"], rec["accessionNumber"]
    except Exception as e:
        print(f"  [EDGAR] submissions parse: {e}")
        return None, None
    cutoff, accno = dt.date.today() - dt.timedelta(days=lookback_days), None
    for f, d, a in zip(forms, dates, accnos):
        if f in ("8-K", "8-K/A"):
            try:
                if dt.date.fromisoformat(d) >= cutoff:
                    accno = a
                    break
            except ValueError:
                continue
    if not accno:
        print(f"  [EDGAR] no 8-K in last {lookback_days}d")
        return None, None
    doc_url = _edgar_find_ex991(cik10, accno)
    if not doc_url:
        print(f"  [EDGAR] 8-K {accno} has no Ex-99.1 located")
        return None, None
    r = _sec_get(doc_url)
    if r is None:
        return None, None
    soup = BeautifulSoup(r.text, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    text = re.sub(r"\n{3,}", "\n\n", soup.get_text(separator="\n")).strip()
    print(f"  [EDGAR] Ex-99.1 OK: {doc_url}")
    return text, doc_url


# ═══════════════════════════════════════════════════════════════════════════
# 8-K PARSER — diluted EPS / net income / revenue / guidance (primary source)
# ═══════════════════════════════════════════════════════════════════════════
def _money_to_float(num, unit):
    v = float(num.replace(",", ""))
    u = (unit or "").lower()
    if u.startswith("billion"):
        v *= 1e9
    elif u.startswith("million"):
        v *= 1e6
    return v


def parse_8k_financials(text):
    """Extract from press-release text. Returns dict; missing -> None.
    The 8-K is the AUTHORITATIVE source for reported EPS / revenue."""
    out = {"eps_q": None, "eps_fy": None, "net_income": None,
           "revenue": None, "guidance": None}
    if not text:
        return out
    t = re.sub(r"\s+", " ", text)

    m = re.search(r"[Dd]iluted (?:EPS|earnings per share) (?:of|was|were)?\s*\$(\d+(?:\.\d+)?)", t)
    if m:
        out["eps_q"] = float(m.group(1))
    fy = re.search(r"(?:fiscal year|full[- ]year).{0,200}?diluted (?:EPS|earnings per share)"
                   r" (?:of|was|were)?\s*\$(\d+(?:\.\d+)?)", t, re.I)
    if fy:
        out["eps_fy"] = float(fy.group(1))

    m = re.search(r"[Nn]et income (?:was|of)?\s*\$(\d[\d,]*(?:\.\d+)?)\s*(billion|million)?", t)
    if m:
        out["net_income"] = _money_to_float(m.group(1), m.group(2))

    m = re.search(r"[Tt]otal revenue[s]? (?:was|were|of|increased(?: [\d.]+%)? to)?\s*"
                  r"\$(\d[\d,]*(?:\.\d+)?)\s*(billion|million)?", t)
    if m:
        out["revenue"] = _money_to_float(m.group(1), m.group(2))

    g = re.search(r"((?:expects|outlook|guidance|fiscal 20\d\d[, ]).{0,420})", t, re.I)
    if g:
        out["guidance"] = g.group(1).strip()
    return out


# ═══════════════════════════════════════════════════════════════════════════
# STEP 1c — News sentiment (Google News RSS, keyword scoring)
# ═══════════════════════════════════════════════════════════════════════════
POS_WORDS = ["beat", "beats", "record", "strong", "growth", "increase", "raises",
             "upgrade", "upgraded", "surge", "rises", "tops", "outperform", "up"]
NEG_WORDS = ["miss", "misses", "weak", "decline", "cut", "cuts", "downgrade",
             "downgraded", "falls", "drop", "risk", "below", "lawsuit", "down"]


def fetch_news_sentiment(symbol):
    """Returns (score, signals_dict, headlines). Score in [-1, 1]."""
    headlines = []
    try:
        r = requests.get(
            f"https://news.google.com/rss/search?q={symbol}+stock+earnings&hl=en-US&gl=US&ceid=US:en",
            headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
        if r.status_code == 200:
            headlines = re.findall(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>",
                                   r.text)[1:11]
    except Exception as e:
        print(f"  [news] {e}")
    if not headlines:
        return None, {}, []
    blob = " ".join(headlines).lower()
    sig = {}
    pos = neg = 0
    for w in POS_WORDS:
        c = len(re.findall(rf"\b{w}\b", blob))
        if c:
            sig[w] = c
            pos += c
    for w in NEG_WORDS:
        c = len(re.findall(rf"\b{w}\b", blob))
        if c:
            sig[w] = c
            neg += c
    score = 0.0 if (pos + neg) == 0 else (pos - neg) / (pos + neg)
    return round(score, 3), sig, headlines


# ═══════════════════════════════════════════════════════════════════════════
# STEP 1d — Fundamentals (OpenD primary; 8-K EPS overrides; cross-checked)
# ═══════════════════════════════════════════════════════════════════════════
def fetch_fundamentals(symbol, eightk=None):
    """Keys: price, mktcap, shares, pe, eps_ttm, book_value_ps, src (per-field).
    EPS priority: 8-K fiscal-year diluted EPS (authoritative) > OpenD price/PE.
    If the two disagree >40%, OpenD-derived EPS is DISCARDED (Rule 0)."""
    out = {k: None for k in ("price", "mktcap", "shares", "pe",
                             "eps_ttm", "book_value_ps")}
    src = {}
    if HAS_FUTU:
        try:
            with ft.OpenQuoteContext(host=FUTU_HOST, port=FUTU_PORT) as ctx:
                ret, snap = ctx.get_market_snapshot([f"US.{symbol}"])
                if ret == ft.RET_OK and not snap.empty:
                    row = snap.iloc[0]
                    def take(*names):
                        for n in names:
                            try:
                                v = float(row.get(n) or 0)
                                if v > 0:
                                    return v, n
                            except Exception:
                                pass
                        return None, None
                    out["price"], f = take("last_price")
                    if f: src["price"] = "OpenD"
                    out["mktcap"], f = take("total_market_val", "market_val")
                    if f: src["mktcap"] = f"OpenD {f}"
                    out["pe"], f = take("pe_ttm_ratio", "pe_ratio")
                    if f: src["pe"] = f"OpenD {f}"
                    pb, f = take("pb_ratio")
                    if pb and out["price"]:
                        out["book_value_ps"] = out["price"] / pb
                        src["book_value_ps"] = "derived: price/pb_ratio"
                    if out["mktcap"] and out["price"]:
                        out["shares"] = out["mktcap"] / out["price"]
                        src["shares"] = "derived: mktcap/price"
                else:
                    print("  [FUND] OpenD snapshot empty/failed")
        except Exception as e:
            print(f"  [FUND] OpenD error: {e}")
    else:
        print("  [FUND] futu-api not installed")

    # EPS — 8-K authoritative
    ek = eightk or {}
    if ek.get("eps_fy"):
        out["eps_ttm"] = ek["eps_fy"]
        src["eps_ttm"] = "8-K fiscal-year diluted EPS (authoritative)"
    elif ek.get("net_income") and out["shares"]:
        # quarterly NI alone is NOT TTM — do not annualize (Rule 0); skip.
        pass
    if out["eps_ttm"] is None and out["pe"] and out["price"]:
        derived = out["price"] / out["pe"]
        out["eps_ttm"] = derived
        src["eps_ttm"] = "derived: price/PE (UNVERIFIED basis — treat with caution)"
    elif out["eps_ttm"] and out["pe"] and out["price"]:
        derived = out["price"] / out["pe"]
        if abs(derived - out["eps_ttm"]) / out["eps_ttm"] > 0.40:
            print(f"  [FUND] WARNING: OpenD PE-derived EPS ${derived:.2f} vs "
                  f"8-K EPS ${out['eps_ttm']:.2f} disagree >40%. Using 8-K; "
                  f"recomputing PE from 8-K EPS.")
            out["pe"] = out["price"] / out["eps_ttm"]
            src["pe"] = "recomputed: price / 8-K EPS"
    out["src"] = src
    return out


# ═══════════════════════════════════════════════════════════════════════════
# STEP 1e — Fair value (only methods with real inputs; sanity-guarded)
# ═══════════════════════════════════════════════════════════════════════════
def fair_value(f):
    """Graham Number + simple earnings-power FV. Each result must land within
    [0.05x, 20x] of spot or it is marked IMPLAUSIBLE and EXCLUDED."""
    spot, eps, bvps = f.get("price"), f.get("eps_ttm"), f.get("book_value_ps")
    methods, valid = {}, []
    if eps and bvps and eps > 0 and bvps > 0:
        methods["Graham Number"] = (22.5 * eps * bvps) ** 0.5
    else:
        methods["Graham Number"] = None
    if eps and eps > 0:
        methods["Earnings Power (PE 15)"] = 15.0 * eps
    else:
        methods["Earnings Power (PE 15)"] = None
    for k in ("FCF Intrinsic", "DCF 10yr", "P/E vs Sector"):
        methods[k] = None   # inputs not available from current sources

    notes = {}
    for k, v in methods.items():
        if v is None:
            notes[k] = "(inputs missing)"
        elif spot and not (0.05 * spot <= v <= 20 * spot):
            notes[k] = f"(IMPLAUSIBLE ${v:,.0f} — excluded)"
        else:
            notes[k] = f"${v:,.2f}"
            valid.append(v)
    fv = round(sum(valid) / len(valid) * 0.85, 2) if valid else None
    # Value-floor caveat: Graham + PE15 are VALUE-stock methods. On a high
    # (growth) multiple they mechanically land far below price, so a big negative
    # "edge" is a method artifact, not a signal. Flag it instead of pretending.
    pe = (spot / eps) if (spot and eps and eps > 0) else None
    value_only = all(methods.get(k) is None
                     for k in ("FCF Intrinsic", "DCF 10yr", "P/E vs Sector"))
    fv_reliable, fv_note = True, ""
    if fv is not None and value_only and pe is not None and pe > 25:
        fv_reliable = False
        fv_note = (f"VALUE FLOOR only — Graham/PE15 understate a P/E {pe:.0f} "
                   f"growth name; not an actionable fair value")
    return methods, notes, fv, fv_reliable, fv_note


# ═══════════════════════════════════════════════════════════════════════════
# STEP 1e-2 / 1e-3 — Trading comps + Reverse DCF  (FREE: OpenD peers + SEC XBRL)
# ═══════════════════════════════════════════════════════════════════════════
def load_peers(symbol):
    if not PEERS_FILE.exists():
        return []
    try:
        d = json.loads(PEERS_FILE.read_text(encoding="utf-8"))
        return [p.upper() for p in d.get(symbol.upper(), [])]
    except Exception:
        return []


def fetch_peer_pes(peers):
    """Per-peer trailing P/E from OpenD snapshot. peers: list of tickers."""
    out = {}
    if not HAS_FUTU or not peers:
        return out
    try:
        with ft.OpenQuoteContext(host=FUTU_HOST, port=FUTU_PORT) as ctx:
            ret, snap = ctx.get_market_snapshot([f"US.{p}" for p in peers])
            if ret == ft.RET_OK and not snap.empty:
                for _, row in snap.iterrows():
                    sym = str(row.get("code", "")).split(".")[-1]
                    for fld in ("pe_ttm_ratio", "pe_ratio"):
                        try:
                            pe = float(row.get(fld) or 0)
                            if pe > 0:
                                out[sym] = pe
                                break
                        except Exception:
                            pass
    except Exception as e:
        print(f"  [COMPS] OpenD error: {e}")
    return out


def auto_peers(symbol, self_mktcap=None, max_n=6):
    """Auto-derive peers from OpenD's INDUSTRY plate — no manual list needed.
    Takes the symbol's industry co-members and keeps the ones closest in market
    cap (so we compare like-for-like, not a megacap vs a microcap). Returns []
    on any miss so the caller can fall back. peers.json overrides this."""
    if not HAS_FUTU:
        return []
    import math
    try:
        with ft.OpenQuoteContext(host=FUTU_HOST, port=FUTU_PORT) as ctx:
            ret, plates = ctx.get_owner_plate([f"US.{symbol}"])
            if ret != ft.RET_OK or plates is None or len(plates) == 0:
                return []
            ind = plates
            if "plate_type" in plates.columns:
                m = plates[plates["plate_type"].astype(str).str.upper()
                           .str.contains("INDUSTRY")]
                if len(m):
                    ind = m
            plate_code = ind.iloc[0]["plate_code"]
            ret, stocks = ctx.get_plate_stock(plate_code)
            if ret != ft.RET_OK or stocks is None or len(stocks) == 0:
                return []
            codes = [c for c in stocks["code"].tolist()
                     if c != f"US.{symbol}"][:150]
            cand = []
            for i in range(0, len(codes), 200):
                ret, snap = ctx.get_market_snapshot(codes[i:i + 200])
                if ret != ft.RET_OK or snap is None or len(snap) == 0:
                    continue
                for _, row in snap.iterrows():
                    s2 = str(row.get("code", "")).split(".")[-1]
                    try:
                        mc = float(row.get("total_market_val")
                                   or row.get("market_val") or 0)
                        pe = float(row.get("pe_ttm_ratio") or 0)
                    except Exception:
                        continue
                    if mc > 0 and pe > 0:
                        cand.append((s2, mc, pe))
            if not cand:
                return []
            if self_mktcap and self_mktcap > 0:
                cand.sort(key=lambda x: abs(math.log(x[1]) - math.log(self_mktcap)))
            else:
                cand.sort(key=lambda x: -x[1])
            return [s for s, _, _ in cand[:max_n]]
    except Exception as e:
        print(f"  [COMPS] auto-peer error: {e}")
        return []


def trading_comps(eps_ttm, peer_pes):
    """FV = median peer P/E x company EPS. Needs >=2 peers + positive EPS."""
    vals = sorted(v for v in peer_pes.values() if v and v > 0)
    if not eps_ttm or eps_ttm <= 0 or len(vals) < 2:
        return None, None
    n = len(vals)
    med = vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2
    return round(med * eps_ttm, 2), round(med, 1)


def fetch_sec_financials(symbol):
    """Latest fiscal-year FCF (OCF - CapEx) + balance-sheet debt/cash from the
    SEC XBRL company-facts API. FREE; reuses the EDGAR session + CIK lookup."""
    cik = _edgar_cik(symbol)
    if not cik:
        return {}
    r = _sec_get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json")
    if not r:
        return {}
    try:
        gaap = r.json().get("facts", {}).get("us-gaap", {})
    except Exception:
        return {}

    def latest_fy(tags):
        for t in tags:
            fact = gaap.get(t)
            if not fact:
                continue
            for vals in fact["units"].values():
                fy = [v for v in vals if v.get("form") == "10-K"
                      and v.get("fp") == "FY" and v.get("end")]
                if fy:
                    best = sorted(fy, key=lambda x: x["end"])[-1]
                    return best["val"], best["end"]
        return None, None

    def latest_pit(tags):   # balance-sheet item: newest reported 'end'
        best, bend = None, ""
        for t in tags:
            fact = gaap.get(t)
            if not fact:
                continue
            for vals in fact["units"].values():
                for v in vals:
                    if v.get("end", "") > bend:
                        best, bend = v["val"], v["end"]
        return best

    ocf, ocf_end = latest_fy(["NetCashProvidedByUsedInOperatingActivities",
                              "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"])
    capex, _ = latest_fy(["PaymentsToAcquirePropertyPlantAndEquipment",
                          "PaymentsToAcquireProductiveAssets"])
    out = {"lt_debt": latest_pit(["LongTermDebtNoncurrent", "LongTermDebt"]),
           "cash":    latest_pit(["CashAndCashEquivalentsAtCarryingValue"])}
    if ocf is not None and capex is not None:
        out["fcf"] = ocf - capex
        out["fcf_period"] = ocf_end
    return out


def _dcf_ev(fcf, g, r, g_term, N):
    pv, cf = 0.0, fcf
    for t in range(1, N + 1):
        cf = fcf * (1 + g) ** t
        pv += cf / (1 + r) ** t
    tv = cf * (1 + g_term) / (r - g_term)
    return pv + tv / (1 + r) ** N


def reverse_dcf(ev, fcf, r=None, g_term=None, N=None):
    """Solve for the FCF growth rate the current EV implies (2-stage DCF).
    Returns implied g (fraction), or '>100%' / '<-50%' if out of range, or None."""
    r      = DCF_R if r is None else r
    g_term = DCF_GTERM if g_term is None else g_term
    N      = DCF_N if N is None else N
    if not fcf or fcf <= 0 or not ev or ev <= 0 or r <= g_term:
        return None
    lo, hi = -0.5, 1.0
    if _dcf_ev(fcf, hi, r, g_term, N) < ev:
        return ">100%"
    if _dcf_ev(fcf, lo, r, g_term, N) > ev:
        return "<-50%"
    for _ in range(60):
        mid = (lo + hi) / 2
        if _dcf_ev(fcf, mid, r, g_term, N) < ev:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


# ═══════════════════════════════════════════════════════════════════════════
# STEP 2 — Technical studies from Yahoo Finance (yfinance) — self-contained,
# any symbol, no TradingView / webhook / alerts. Mirrors the user's Yahoo chart
# study set: MA50 · Bollinger(20,2) · RVI(10) · MACD(12,26,9) · ADX(14)+DI ·
# Shinohara(26 AR/BR) · Ichimoku(9,26,52) · COG(10), voted to a bias.
# ═══════════════════════════════════════════════════════════════════════════
try:
    import yfinance as _yf
    HAS_YF = True
except ImportError:
    HAS_YF = False


def _yf_hist(symbol, period, interval):
    try:
        df = _yf.Ticker(symbol).history(period=period, interval=interval,
                                        auto_adjust=True)
        return df if (df is not None and len(df) > 60) else None
    except Exception as e:
        print(f"  [YF] {symbol} {interval}: {e}")
        return None


def compute_studies(df):
    """Compute the Yahoo study set + a BULL/BEAR/NEUTRAL vote. Each study is
    guarded so one failing never kills the rest (it just abstains from the vote)."""
    import numpy as np, pandas as pd
    o, h, l, c = df["Open"], df["High"], df["Low"], df["Close"]
    last = float(c.iloc[-1])
    out, votes = {}, []

    def ema(s, n):    return s.ewm(span=n, adjust=False).mean()
    def wilder(s, n): return s.ewm(alpha=1.0 / n, adjust=False).mean()

    try:                                           # MA(50)
        ma50 = float(c.rolling(50).mean().iloc[-1])
        out["ma50"] = round(ma50, 2); votes.append(1 if last > ma50 else -1)
    except Exception: pass
    try:                                           # Bollinger(20,2) %B
        mid = c.rolling(20).mean(); sd = c.rolling(20).std()
        up, lo = mid + 2 * sd, mid - 2 * sd
        pctb = float((c.iloc[-1] - lo.iloc[-1]) / (up.iloc[-1] - lo.iloc[-1]))
        out["bb_pctb"] = round(pctb, 2); votes.append(1 if pctb > 0.5 else -1)
    except Exception: pass
    try:                                           # MACD(12,26,9)
        macd = ema(c, 12) - ema(c, 26); sgl = ema(macd, 9)
        hist = float(macd.iloc[-1] - sgl.iloc[-1])
        out["macd_hist"] = round(hist, 3); votes.append(1 if hist > 0 else -1)
    except Exception: pass
    try:                                           # ADX(14) + DI
        upm, dnm = h.diff(), -l.diff()
        pdm = upm.where((upm > dnm) & (upm > 0), 0.0)
        ndm = dnm.where((dnm > upm) & (dnm > 0), 0.0)
        prev = c.shift()
        tr = pd.concat([(h - l), (h - prev).abs(), (l - prev).abs()], axis=1).max(axis=1)
        atr = wilder(tr, 14)
        pdi, mdi = 100 * wilder(pdm, 14) / atr, 100 * wilder(ndm, 14) / atr
        dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
        adx = float(wilder(dx, 14).iloc[-1])
        out["adx"], out["pdi"], out["mdi"] = round(adx), round(float(pdi.iloc[-1])), round(float(mdi.iloc[-1]))
        if adx > 20:
            votes.append(1 if pdi.iloc[-1] > mdi.iloc[-1] else -1)
    except Exception: pass
    try:                                           # Relative Vigor Index(10)
        a, b = (c - o), (h - l)
        num = (a + 2 * a.shift(1) + 2 * a.shift(2) + a.shift(3)) / 6
        den = (b + 2 * b.shift(1) + 2 * b.shift(2) + b.shift(3)) / 6
        rvi = num.rolling(10).mean() / den.rolling(10).mean()
        sgr = (rvi + 2 * rvi.shift(1) + 2 * rvi.shift(2) + rvi.shift(3)) / 6
        out["rvi"] = round(float(rvi.iloc[-1]), 3)
        votes.append(1 if rvi.iloc[-1] > sgr.iloc[-1] else -1)
    except Exception: pass
    try:                                           # COG(10) Ehlers Center of Gravity
        N = 10
        num = sum((1 + i) * c.shift(i) for i in range(N))
        den = sum(c.shift(i) for i in range(N))
        cg = -num / den + (N + 1) / 2.0
        out["cog"] = round(float(cg.iloc[-1]), 2)
        votes.append(1 if cg.iloc[-1] > cg.shift(1).iloc[-1] else -1)
    except Exception: pass
    try:                                           # Ichimoku(9,26,52) — price vs cloud
        conv = (h.rolling(9).max() + l.rolling(9).min()) / 2
        base = (h.rolling(26).max() + l.rolling(26).min()) / 2
        a_now = float(((conv + base) / 2).shift(26).iloc[-1])
        b_now = float(((h.rolling(52).max() + l.rolling(52).min()) / 2).shift(26).iloc[-1])
        top, bot = max(a_now, b_now), min(a_now, b_now)
        out["ichimoku"] = "above" if last > top else "below" if last < bot else "inside"
        votes.append(1 if last > top else -1 if last < bot else 0)
    except Exception: pass
    try:                                           # Shinohara(26) AR/BR (Strong/Weak)
        N = 26; prev = c.shift()
        ar = 100 * (h - o).rolling(N).sum() / (o - l).rolling(N).sum()
        br = (100 * (h - prev).clip(lower=0).rolling(N).sum()
              / (prev - l).clip(lower=0).rolling(N).sum())
        strong, weak = float(ar.iloc[-1]), float(br.iloc[-1])
        out["shino_strong"], out["shino_weak"] = round(strong), round(weak)
        votes.append(1 if strong > weak else -1)
    except Exception: pass

    score = sum(votes)
    out["bias"]  = "BULL" if score > 1 else "BEAR" if score < -1 else "NEUTRAL"
    out["score"], out["n"] = score, len(votes)
    bits = []
    if "macd_hist" in out: bits.append("MACD" + ("+" if out["macd_hist"] > 0 else "-"))
    if "adx" in out:       bits.append(f"ADX{out['adx']:.0f}")
    if "rvi" in out:       bits.append(f"RVI{out['rvi']:+.2f}")
    if "ichimoku" in out:  bits.append(f"Ichi:{out['ichimoku']}")
    if "shino_strong" in out: bits.append(f"Shin{out['shino_strong']:.0f}/{out['shino_weak']:.0f}")
    out["summary"] = f"{out['bias']} (vote {score:+d}/{len(votes)}) · " + " · ".join(bits)
    return out


def analyze_technicals(symbol):
    """Yahoo technicals for daily + weekly + SPY-daily. Returns the {daily,
    weekly, spy} shape Step 2/recommend expect; each a study dict or None."""
    if not HAS_YF:
        print("  [YF] yfinance not installed — run: pip install yfinance")
        return {"daily": None, "weekly": None, "spy": None}

    def one(sym, period, interval):
        df = _yf_hist(sym, period, interval)
        if df is None:
            return None
        try:
            return compute_studies(df)
        except Exception as e:
            print(f"  [YF] study calc {sym} {interval}: {e}")
            return None

    return {"daily":  one(symbol, "1y", "1d"),
            "weekly": one(symbol, "5y", "1wk"),
            "spy":    one("SPY",   "1y", "1d")}


# ═══════════════════════════════════════════════════════════════════════════
# Analyst consensus + revision trend (yfinance) — the sector-appropriate FV
# anchor (analysts already use the right method per business) + scenario range.
# ═══════════════════════════════════════════════════════════════════════════
def fetch_analyst(symbol):
    """Analyst price targets, rating split, and next-FY EPS revision trend via
    yfinance. Defensive: yfinance shapes vary by version, so each piece is
    guarded — anything missing is omitted, never fabricated."""
    if not HAS_YF:
        return {}
    out = {}
    try:
        t = _yf.Ticker(symbol)
    except Exception as e:
        print(f"  [analyst] {symbol}: {e}")
        return {}
    try:                                    # price targets: low/high/mean/median
        pt = t.analyst_price_targets
        if isinstance(pt, dict):
            for k in ("low", "high", "mean", "median", "current"):
                v = pt.get(k)
                if v:
                    out[f"pt_{k}"] = float(v)
    except Exception:
        pass
    try:                                    # rating split (most recent period)
        rec = t.recommendations
        if rec is not None and len(rec):
            row = rec.iloc[0]
            for k in ("strongBuy", "buy", "hold", "sell", "strongSell"):
                try:
                    out[k] = int(row[k])
                except Exception:
                    pass
    except Exception:
        pass
    try:                                    # next-FY EPS revision trend vs ~90d ago
        tr = t.eps_trend
        if tr is not None and len(tr):
            idx = "+1y" if "+1y" in tr.index else tr.index[-1]
            cur = float(tr.loc[idx, "current"])
            old = None
            for col in ("90daysAgo", "60daysAgo", "30daysAgo", "7daysAgo"):
                try:
                    val = tr.loc[idx, col]
                    if val == val and float(val) != 0:      # not NaN, not 0
                        old = float(val); break
                except Exception:
                    pass
            if cur and old:
                out["eps_now"], out["eps_90d"] = round(cur, 2), round(old, 2)
                out["revision"] = ("UP" if cur > old * 1.01 else
                                   "DOWN" if cur < old * 0.99 else "FLAT")
    except Exception:
        pass
    return out


# ═══════════════════════════════════════════════════════════════════════════
# (legacy) TradingView webhook reader — kept for reference, no longer wired in
# ═══════════════════════════════════════════════════════════════════════════
# Reads the webhook server's REAL output (moomoo_tv_webhook_server.py):
#   C:\kimi\tv_signals\<SYM>_<tf>_combined.json   (e.g. CASY_daily_combined.json)
# Each combined file holds up to 4 indicators (macd/adx/hhlls/shinohara). We
# derive a BULL/BEAR/NEUTRAL bias from whichever indicators are present, so a
# partial set still gives a usable read. Stale files (> TV_STALE_DAYS) are
# dropped. (The earlier rebuild read a nonexistent single tv_signals.json with
# a different format — that mismatch is why Step 2 was always 0/3.)
# ═══════════════════════════════════════════════════════════════════════════
def _read_tv_combined(name):
    fp = TV_SIGNALS_DIR / f"{name}_combined.json"
    if not fp.exists():
        return None
    try:
        d = json.loads(fp.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"  [TV] {fp.name}: {e}")
        return None
    # staleness guard on last_update ("YYYY-MM-DD, HH:MM:SS")
    upd = str(d.get("last_update", "")).split(",")[0].strip()
    try:
        when = dt.datetime.strptime(upd, "%Y-%m-%d").date()
        if (nyse_now().date() - when).days > TV_STALE_DAYS:
            return None
    except Exception:
        pass
    # derive a bias from the indicator fields actually present
    score, n = 0, 0
    for key, field in (("macd", "bias"), ("adx", "direction"),
                       ("hhlls", "structure"), ("shinohara", "bias")):
        sub = d.get(key)
        if not isinstance(sub, dict):
            continue
        val = str(sub.get(field, "")).upper()
        if not val or val == "UNKNOWN":
            continue
        n += 1
        if "BULL" in val or "ACCUMULAT" in val:
            score += 1
        elif "BEAR" in val or "RETAIL" in val:
            score -= 1
    if n == 0:
        return None
    bias = "BULL" if score > 0 else "BEAR" if score < 0 else "NEUTRAL"
    return {"bias": bias, "score": score, "indicators": f"{n}/4",
            "updated": upd or "?"}


def read_tv_signals(symbol):
    return {
        "daily":  _read_tv_combined(f"{symbol}_daily"),
        "weekly": _read_tv_combined(f"{symbol}_weekly"),
        "spy":    _read_tv_combined("SPY_daily"),
    }


# ═══════════════════════════════════════════════════════════════════════════
# STEP 3 — Option chain & vol summary via OpenD
# ═══════════════════════════════════════════════════════════════════════════
def _fix_iv(iv):
    iv = float(iv or 0)
    while iv > 3.0:
        iv /= 100.0
    return iv


def fetch_vol_summary(symbol, spot, months=3):
    """ATM IV per expiry within `months`, plus simple put-call skew at ~10% OTM.
    Returns (rows, err). rows: [{expiry, dte, atm_iv, skew}]"""
    if not HAS_FUTU:
        return None, "futu-api not installed"
    try:
        with ft.OpenQuoteContext(host=FUTU_HOST, port=FUTU_PORT) as ctx:
            code = f"US.{symbol}"
            ret, exps = ctx.get_option_expiration_date(code)
            if ret != ft.RET_OK or exps.empty:
                return None, f"no expirations from OpenD ({exps if ret != ft.RET_OK else 'empty'})"
            today = nyse_now().date()
            horizon = today + dt.timedelta(days=int(30.4 * months))
            rows = []
            picked = [e for e in exps["strike_time"].tolist()
                      if today <= dt.date.fromisoformat(e[:10]) <= horizon][:6]
            for exp in picked:
                ret, chain = ctx.get_option_chain(code, start=exp[:10], end=exp[:10])
                if ret != ft.RET_OK or chain.empty:
                    continue
                # subscribe for quotes incl. implied vol
                codes = chain["code"].tolist()
                ctx.subscribe(codes, [ft.SubType.QUOTE], subscribe_push=False)
                time.sleep(0.6)
                ret, q = ctx.get_stock_quote(codes)
                if ret != ft.RET_OK or q.empty:
                    continue
                m = chain.merge(q[["code"] + [c for c in q.columns
                                              if "implied" in c.lower()]],
                                on="code", how="left")
                ivcol = next((c for c in m.columns if "implied" in c.lower()), None)
                if ivcol is None:
                    continue
                m["iv"] = m[ivcol].apply(_fix_iv)
                m["dist"] = (m["strike_price"] - spot).abs()
                atm = m.nsmallest(4, "dist")["iv"].replace(0, float("nan")).dropna()
                atm_iv = float(atm.mean()) if len(atm) else None
                otm_p = m[(m["option_type"] == ft.OptionType.PUT) &
                          (m["strike_price"] <= spot * 0.92)]
                otm_c = m[(m["option_type"] == ft.OptionType.CALL) &
                          (m["strike_price"] >= spot * 1.08)]
                skew = None
                if len(otm_p) and len(otm_c):
                    pv = otm_p.nlargest(2, "strike_price")["iv"].mean()
                    cv = otm_c.nsmallest(2, "strike_price")["iv"].mean()
                    if pv and cv:
                        skew = round(float(pv - cv), 4)
                dte = (dt.date.fromisoformat(exp[:10]) - today).days
                rows.append({"expiry": exp[:10], "dte": dte,
                             "atm_iv": atm_iv, "skew": skew})
            return (rows or None), (None if rows else "no usable chain data")
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"


# ═══════════════════════════════════════════════════════════════════════════
# STEP 4 — Recommendation (hard-gated)
# ═══════════════════════════════════════════════════════════════════════════
def recommend(sent_score, ek, tv, vol_rows, fv, spot, fv_reliable=True,
              comps_fv=None, analyst_fv=None):
    lines, conviction = [], 0
    quality = (ek.get("eps_q") is not None) or (ek.get("revenue") is not None)
    if quality:
        conviction += 1
    if sent_score is not None:
        conviction += 1 if sent_score > 0.25 else (-1 if sent_score < -0.25 else 0)
    direction = "BULLISH" if (sent_score or 0) > 0.25 else \
                "BEARISH" if (sent_score or 0) < -0.25 else "NEUTRAL"

    tv_loaded = sum(1 for k in ("daily", "weekly", "spy") if tv.get(k))
    lines.append(f"ALIGNMENT: {tv_loaded}/3 technical signals loaded"
                 + ("" if tv_loaded == 3 else " — INCOMPLETE"))

    lines.append("")
    lines.append("SHORT TERM (1 week — earnings momentum):")
    if direction == "NEUTRAL" or not quality:
        lines.append("  NEUTRAL — no confirmed short-term edge. WAIT.")
    elif vol_rows:
        near = vol_rows[0]
        iv_txt = f"{near['atm_iv']*100:.0f}%" if near.get("atm_iv") else "n/a"
        lines.append(f"  {direction} bias (sentiment {sent_score:+.2f}, "
                     f"8-K quality {'OK' if quality else 'thin'}).")
        lines.append(f"  Nearest expiry {near['expiry']} (DTE {near['dte']}), "
                     f"ATM IV {iv_txt}.")
        lines.append("  Structure: debit vertical in trend direction, strikes at "
                     "ATM and ~1 expected-move; size as lottery ticket.")
    else:
        lines.append(f"  {direction} bias from sentiment/8-K, BUT option chain "
                     "unavailable —")
        lines.append("  NO strikes recommended without live IV. Re-run with "
                     "OpenD during market hours.")

    lines.append("")
    lines.append("LONG TERM (up to 2 months — FV + weekly chart):")
    # FV anchor priority: analyst median (sector-appropriate, what pros derived)
    # > trading comps > Graham/PE15 value-floor (context only).
    use_fv = analyst_fv or comps_fv or (fv if fv_reliable else None)
    src    = ("Analyst-median" if analyst_fv else
              "Comps" if comps_fv else "Conservative")
    if not tv.get("weekly"):
        lines.append("  DISABLED — weekly chart NOT loaded. Never enter 2-month "
                     "positions without weekly confirmation.")
    elif use_fv is None:
        lines.append("  FV inconclusive — only a value-floor estimate for a growth "
                     "name. Lean on the weekly trend + momentum; ignore the FV gap.")
    else:
        edge = (use_fv - spot) / spot * 100 if spot else 0
        lines.append(f"  {src} FV ${use_fv:,.2f} vs spot ${spot:,.2f} ({edge:+.1f}%).")
        lines.append("  Act only if FV edge and weekly signal agree.")
    lines.append("")
    lines.append("NOT FINANCIAL ADVICE — validate all signals; the 50-sample "
                 "gate applies before sizing.")
    return direction, conviction, lines


# ═══════════════════════════════════════════════════════════════════════════
# REPORT
# ═══════════════════════════════════════════════════════════════════════════
def fmt(v, money=True):
    if v is None:
        return "UNAVAILABLE"
    if isinstance(v, float):
        return f"${v:,.2f}" if money else f"{v:,.2f}"
    return str(v)


def run_report(symbol, session="BMO", simulate=False):
    symbol, session = symbol.upper(), session.upper()
    now = nyse_now()
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    tag = "SIMULATED — TEST ONLY, ALL VALUES FAKE" if simulate else ""

    L = []
    L.append("PROJECT 2 — POST-EARNINGS INTELLIGENCE" + ("  [" + tag + "]" if tag else ""))
    L.append(f"{now:%Y-%m-%d, %H:%M:%S} NY   |   {symbol}  [{session}]")
    L.append("=" * 72)

    # STEP 1
    print("Fetching 8-K ...")
    text, url = (None, None) if simulate else fetch_edgar_8k(symbol)
    ek = parse_8k_financials(text)
    L.append("\nSTEP 1 — EARNINGS FUNDAMENTALS")
    L.append("1a. SEC 8-K (official earnings press release)")
    L.append(f"  Diluted EPS (Q, reported) : {fmt(ek['eps_q'])}")
    L.append(f"  Diluted EPS (FY, reported): {fmt(ek['eps_fy'])}")
    L.append(f"  Net income (reported)     : {fmt(ek['net_income'])}")
    L.append(f"  Revenue (reported)        : {fmt(ek['revenue'])}")
    if ek["guidance"]:
        L.append(f"  Guidance: {ek['guidance'][:380]}")
    if url:
        L.append(f"  Source: {url}")
    else:
        L.append("  [8-K not retrieved — check SEC EDGAR manually]")

    print("Fetching news ...")
    sent, sig, heads = (None, {}, []) if simulate else fetch_news_sentiment(symbol)
    L.append("\n1c. News sentiment")
    if sent is None:
        L.append("  UNAVAILABLE")
    else:
        lab = "BULLISH" if sent > 0.25 else "BEARISH" if sent < -0.25 else "NEUTRAL"
        L.append(f"  Score: {sent:+.3f}  ->  {lab}")
        L.append("  Signals: " + ", ".join(f"{k}({v})" for k, v in
                 sorted(sig.items(), key=lambda x: -x[1])[:8]))
        for h in heads[:6]:
            L.append(f"   * {h[:78]}")

    print("Fetching fundamentals ...")
    f = {"price": None} if simulate else fetch_fundamentals(symbol, ek)
    L.append("\n1d. Fundamentals")
    for label, key in (("Price", "price"), ("EPS (TTM)", "eps_ttm"),
                       ("Book value/sh", "book_value_ps"), ("P/E", "pe"),
                       ("Shares", "shares"), ("Mkt cap", "mktcap")):
        srcnote = f.get("src", {}).get(key, "")
        money = key not in ("pe", "shares")
        L.append(f"  {label:<14}: {fmt(f.get(key), money):<22} {srcnote}")

    L.append("\n1e. Fair value (sanity-guarded)")
    methods, notes, fv, fv_reliable, fv_note = fair_value(f)
    for k in methods:
        L.append(f"  {k:<24}: {notes[k]}")
    spot = f.get("price")
    if fv and spot and fv_reliable:
        L.append(f"  CONSERVATIVE FV          : ${fv:,.2f}  "
                 f"({(fv-spot)/spot*100:+.1f}% vs spot)   "
                 f"[avg of valid methods x 0.85]")
    elif fv and spot and not fv_reliable:
        L.append(f"  CONSERVATIVE FV          : ${fv:,.2f}  [{fv_note}]")
    else:
        L.append("  CONSERVATIVE FV          : UNAVAILABLE")

    # 1e-2. Trading comps (peer median P/E) — the growth-appropriate FV.
    # peers.json is an optional hand-pick OVERRIDE; otherwise peers are derived
    # automatically from OpenD's industry classification (works for any symbol).
    eps_ttm  = f.get("eps_ttm")
    peers    = load_peers(symbol)
    peer_src = "curated"
    if not peers and not simulate:
        peers    = auto_peers(symbol, f.get("mktcap"))
        peer_src = "auto-industry"
    peer_pes = fetch_peer_pes(peers) if (peers and not simulate) else {}
    comps_fv, comps_pe = trading_comps(eps_ttm, peer_pes)
    L.append("\n1e-2. Trading comps (peer median P/E)")
    if comps_fv and spot:
        L.append(f"  Peers [{peer_src}]: "
                 + ", ".join(f"{k} {v:.0f}x" for k, v in peer_pes.items()))
        L.append(f"  Median P/E {comps_pe}x x EPS ${eps_ttm:.2f}  ->  "
                 f"COMPS FV ${comps_fv:,.2f}  ({(comps_fv-spot)/spot*100:+.1f}% vs spot)")
    else:
        L.append(f"  UNAVAILABLE — no usable peers (auto industry lookup empty or "
                 f"<2 valid P/Es). Optional: add \"{symbol}\": [tickers] to "
                 f"moomoo-2-peers.json")

    # 1e-3. Reverse DCF — the FCF growth rate the price implies
    sec = {} if simulate else fetch_sec_financials(symbol)
    L.append("\n1e-3. Reverse DCF (growth the price implies)")
    if sec.get("fcf") and f.get("mktcap"):
        ev = f["mktcap"] + (sec.get("lt_debt") or 0) - (sec.get("cash") or 0)
        impl = reverse_dcf(ev, sec["fcf"])
        L.append(f"  FCF ${sec['fcf']/1e6:,.0f}M (FY {sec.get('fcf_period','?')}) · "
                 f"EV ${ev/1e9:,.1f}B · disc {DCF_R:.0%} · term {DCF_GTERM:.1%} · {DCF_N}y")
        evfcf = ev / sec["fcf"] if sec.get("fcf") else 0
        if impl is None:
            L.append("  UNAVAILABLE — FCF non-positive or inputs missing")
        elif isinstance(impl, str) or evfcf > 60:
            L.append(f"  NOT MEANINGFUL for this name — FCF is low/cyclical "
                     f"(EV/FCF {evfcf:,.0f}x). Reverse DCF assumes stable growing FCF, "
                     f"so it doesn't fit homebuilders / banks / heavy-inventory names.")
        else:
            L.append(f"  Market is pricing ~{impl*100:.0f}%/yr FCF growth for {DCF_N}y "
                     f"— is that bar reachable?")
    else:
        L.append("  UNAVAILABLE — SEC FCF or market cap missing")

    # 1f. Analyst consensus + scenario range (the sector-appropriate FV anchor)
    an  = {} if simulate else fetch_analyst(symbol)
    med = an.get("pt_median") or an.get("pt_mean")
    L.append("\n1f. Analyst consensus & scenario range")
    if med and spot:
        lo, hi = an.get("pt_low"), an.get("pt_high")
        nbuy  = an.get("strongBuy", 0) + an.get("buy", 0)
        nhold = an.get("hold", 0)
        nsell = an.get("sell", 0) + an.get("strongSell", 0)
        if (nbuy + nhold + nsell):
            L.append(f"  Ratings: {nbuy} Buy / {nhold} Hold / {nsell} Sell "
                     f"({nbuy + nhold + nsell} analysts)")
        if lo and hi:
            L.append(f"  Scenario range:  BEAR ${lo:,.0f} ({(lo-spot)/spot*100:+.0f}%)"
                     f"  ·  BASE ${med:,.0f} ({(med-spot)/spot*100:+.0f}%)"
                     f"  ·  BULL ${hi:,.0f} ({(hi-spot)/spot*100:+.0f}%)")
        else:
            L.append(f"  Median target ${med:,.0f} ({(med-spot)/spot*100:+.0f}% vs spot)")
        if an.get("revision"):
            tag = {"UP": "RAISED", "DOWN": "CUT", "FLAT": "flat"}.get(an["revision"], "")
            L.append(f"  Revision trend (next-FY EPS): {tag}  "
                     f"(${an.get('eps_90d','?')} -> ${an.get('eps_now','?')} over ~90d)")
    else:
        L.append("  UNAVAILABLE — yfinance analyst data not returned for this name")

    # STEP 2
    print("Computing technicals (Yahoo) ...")
    tv = {"daily": None, "weekly": None, "spy": None} if simulate else analyze_technicals(symbol)
    L.append("\nSTEP 2 — TECHNICAL STUDIES (Yahoo Finance)")
    for label, key in ((f"{symbol} daily", "daily"), (f"{symbol} weekly", "weekly"),
                       ("SPY daily", "spy")):
        v = tv.get(key)
        if v:
            L.append(f"  {label:<14}: {v['summary']}")
        else:
            L.append(f"  {label:<14}: UNAVAILABLE — Yahoo fetch failed "
                     "(pip install yfinance; check symbol/internet)")

    # STEP 3
    print("Fetching option chain ...")
    vol_rows, vol_err = (None, "simulated") if simulate else \
        (fetch_vol_summary(symbol, spot) if spot else (None, "no spot price"))
    L.append("\nSTEP 3 — OPTION CHAIN & VOL (3 months)")
    if vol_rows:
        L.append(f"  {'Expiry':<12}{'DTE':>5}{'ATM IV':>10}{'Skew(P-C)':>12}")
        for r in vol_rows:
            iv = f"{r['atm_iv']*100:.1f}%" if r["atm_iv"] else "n/a"
            sk = f"{r['skew']*100:+.1f}%" if r["skew"] is not None else "n/a"
            L.append(f"  {r['expiry']:<12}{r['dte']:>5}{iv:>10}{sk:>12}")
    else:
        L.append(f"  UNAVAILABLE — {vol_err}")

    # STEP 4
    L.append("\nSTEP 4 — FINAL RECOMMENDATION")
    direction, conviction, rec_lines = recommend(sent, ek, tv, vol_rows, fv, spot,
                                                  fv_reliable, comps_fv, med)
    L.extend("  " + ln for ln in rec_lines)
    L.append("\nEND OF REPORT")

    fname = f"{now:%y%m%d}-{session.lower()}-{symbol.lower()}.txt"
    path = REPORTS_DIR / fname
    path.write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L))
    print(f"\nSaved -> {path}")

    if not simulate:
        log_prediction(symbol, session, now, direction, conviction)
    return path


# ═══════════════════════════════════════════════════════════════════════════
# Predictions log  (--resolve SYMBOL WIN|LOSS pnl%)
# ═══════════════════════════════════════════════════════════════════════════
def log_prediction(symbol, session, now, direction, conviction):
    new = not PRED_CSV.exists()
    with open(PRED_CSV, "a", encoding="utf-8") as fh:
        if new:
            fh.write("date,symbol,session,direction,conviction,outcome,pnl_pct\n")
        fh.write(f"{now:%Y-%m-%d},{symbol},{session},{direction},{conviction},,\n")
    print(f"[log] Prediction saved -> {PRED_CSV.name}")


def resolve_prediction(symbol, outcome, pnl):
    if not PRED_CSV.exists():
        print("No predictions file.")
        return
    rows = PRED_CSV.read_text(encoding="utf-8").splitlines()
    done = False
    for i in range(len(rows) - 1, 0, -1):
        c = rows[i].split(",")
        if len(c) >= 7 and c[1] == symbol.upper() and c[5] == "":
            c[5], c[6] = outcome.upper(), str(pnl)
            rows[i] = ",".join(c)
            done = True
            break
    if done:
        PRED_CSV.write_text("\n".join(rows) + "\n", encoding="utf-8")
        print(f"Resolved {symbol.upper()} -> {outcome.upper()} {pnl}%")
    else:
        print(f"No unresolved prediction for {symbol.upper()}.")


# ═══════════════════════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    args  = sys.argv[1:]
    flags = [a for a in args if a.startswith("--")]
    pos   = [a for a in args if not a.startswith("--")]
    session = "AMC" if "--amc" in flags else "BMO"

    if "--resolve" in flags and len(pos) >= 3:
        resolve_prediction(pos[0], pos[1], pos[2])
    elif "--watchlist" in flags:
        try:
            syms = json.loads(WATCHLIST.read_text(encoding="utf-8")).get("symbols", [])
        except Exception:
            syms = []
        if not syms:
            print("Watchlist empty — edit moomoo-2-watchlist.json")
        for s in syms:
            try:
                run_report(s, session)
            except Exception as e:
                print(f"[{s}] ERROR: {e}")
    elif "--simulate" in flags and pos:
        run_report(pos[0], session, simulate=True)
    elif pos:
        run_report(pos[0], session)
    else:
        print(__doc__)
