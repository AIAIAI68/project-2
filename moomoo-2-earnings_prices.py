#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
moomoo-2-earnings_prices.py  --  PROJECT 2: AUTOMATIC post-earnings price logger.

Keeps the master log
    C:\\kimi\\post earning report\\_MASTER_earnings_log.xlsx
up to date automatically. APPEND-ONLY for the list, FILL-FORWARD for prices
(blanks fill in as the days trade; filled cells are never overwritten).

EVENT SOURCE (merged + deduped): moomoo-1-watchlist.json  +  every
hermes_state*.json (main + backups) -> symbol / earnings_date / session. This is
why MU, AVAV, KR, FDX, ... all show up, not just the handful in the watchlist.

COLUMNS (7; prices from Moomoo OpenD daily klines, RULE 0 no fake data):
  Date | Session | Symbol | Pre-earn Close | 9:30 Open | Reaction Close |
  2nd-day Close
  Each of the last three shows  price  (+/-move% vs Pre-earn Close), green up /
  red down. Reaction day = next trading day for AMC / same day for BMO (taken
  from the actual kline dates, so holidays are handled).

RUN
  once now  : python moomoo-2-earnings_prices.py --once
  daily loop: python moomoo-2-earnings_prices.py --loop        (fires ~16:15 NY)
  offline   : python moomoo-2-earnings_prices.py --simulate --master test.xlsx
Needs Moomoo OpenD on 127.0.0.1:11111 for the live path. Not financial advice.

HARDENED 2026-07-18 (operator: "master list never updates automatically"):
  * CATCH-UP loop: a state file (moomoo-2-prices_state.json) remembers the last
    successfully-logged trading day; on process start OR any minute the loop
    notices a missed day, it runs immediately - laptop off at 16:15 no longer
    loses the day.
  * SAVE-FAIL TOLERANT: if the xlsx is OPEN in Excel/LibreOffice the save
    raises PermissionError; the loop now logs LOUD and retries every 30 min
    instead of dying silently (the old failure mode).
  * SINGLE INSTANCE: a localhost socket lock (port 51295) refuses a second
    --loop (RULE 0.4 item 6).
  * AUTO-FLUSH: rows fully filled AND older than ARCHIVE_AFTER_DAYS move to an
    'archive' sheet in the same workbook - the active sheet keeps only
    upcoming + recent events. Archived events are never re-added or refetched.
HARDENED 2026-08-03 (operator: "every reporting symbol must be registered
promptly - resolve it once and for all"):
  * RECONCILE GATE: after every run, every tracked event whose session has
    SETTLED must have its row and its settled price cells filled. Anything
    missing/unfilled is listed LOUDLY and the run is NOT marked successful.
  * PER-SYMBOL FAILURE = RUN FAILURE: a failed price fetch no longer lets the
    day be marked success. The loop retries every 30 min (max 8 attempts),
    then gives up LOUDLY + sends a Telegram alert (shared P1/P2 bot).
  * DUP-DATE GUARD (see 2026-09-10 below - the keep-earlier policy this
    line used to describe was WRONG and has been replaced).
  * STALE-LOCK WARNING: a LibreOffice .~lock file next to the master means
    the xlsx is (or was) open - warned loudly at every run start.
  * The .bat now redirects all output to C:\\kimi\\moomoo-2-prices.log so
    failures are finally VISIBLE (ASCII-only stdout, cp1252-safe).
FIXED 2026-09-10 (operator: "resolve the issues of missing once and for all"):
  * THE DUP GUARD NO LONGER DELETES REAL EVENTS. Keep-earliest was dropping
    DELL 2026-09-03 - the real print - in favour of the stale 09-01 scrape, on
    every run since 09-08. New order of authority: an operator-CONFIRMED event
    (moomoo-2-confirmed_events.json) always wins; otherwise the date whose
    overnight reaction stands out most against its own 21-day median in
    earning1\\_klines wins; and if the klines cannot answer, or the two are
    within 2x of each other, BOTH rows are kept and the run says so. Keeping a
    duplicate is recoverable, deleting a real event is not.

FIXED 2026-09-10b (operator: "look at casy on 11 june is a dummy. you did not
remove it"): the DUP guard now runs a SECOND time over the merged list of
scraped events PLUS existing sheet rows. It used to run only over the scraped
source, so the stale moomoo-1-watchlist.json entry CASY 2026-06-11 BMO had no
partner to be judged against and was silently re-added after the sheet had been
cleaned. Its real event, CASY 2026-06-09 AMC, existed only as a row.

Register (once):
  schtasks /create /tn "MoomooP2Prices" /tr "C:\\kimi\\moomoo-2-earnings_prices.bat" /sc ONLOGON /delay 0001:00 /f
"""

import sys
import csv
import glob
import json
import time
import shutil
import argparse
from pathlib import Path
from datetime import datetime, timedelta

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.properties import PageSetupProperties
from openpyxl.worksheet.page import PageMargins


# --- shared daily-closes store (moomoo-1-klines.py), loaded once ------------
_KLINES_CACHE = {}


def _klines_module():
    """Import moomoo-1-klines.py on first use. Raises when missing; the caller
    falls back to its original direct history-kline pull."""
    if "m" not in _KLINES_CACHE:
        import importlib.util, os as _os, sys as _sys
        p = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                          "moomoo-1-klines.py")
        if not _os.path.exists(p):
            raise FileNotFoundError(p)
        spec = importlib.util.spec_from_file_location("MOOMOO_KLINES", p)
        mod = importlib.util.module_from_spec(spec)
        _argv = _sys.argv[:]
        _sys.argv = ["klines"]
        try:
            spec.loader.exec_module(mod)
        finally:
            _sys.argv = _argv
        _KLINES_CACHE["m"] = mod
    return _KLINES_CACHE["m"]



try:
    from zoneinfo import ZoneInfo
    NY = ZoneInfo("America/New_York")
except Exception:                                   # pragma: no cover
    NY = None

HERE = Path(__file__).resolve().parent
MASTER = HERE / "post earning report" / "_MASTER_earnings_log.xlsx"
WATCHLIST = HERE / "moomoo-1-watchlist.json"
STATE = HERE / "moomoo-2-prices_state.json"     # last successfully-logged day
SHEET = "earnings_log"
ARCHIVE_SHEET = "archive"                        # flushed (reported) rows land here
ARCHIVE_AFTER_DAYS = 7                           # keep completed rows visible this long
LOCK_PORT = 51295                                # single-instance guard for --loop
TELEGRAM_CFG = HERE / "moomoo-2-telegram.json"   # shared P1/P2 bot config
MAX_ATTEMPTS = 8                                 # per-day retry cap (8 x 30 min)
CATCHUP_EARLIEST = (11, 0)                       # NY time; operator 2026-08-05:
                                                 # no boot catch-up before 11am
                                                 # (open = trading time, OpenD
                                                 # busy; same-day 16:15 slot is
                                                 # NOT gated by this)
HEADERS = ["Date", "Session", "Symbol", "Pre-earn Close", "9:30 Open",
           "Low", "High", "Reaction Close", "SPY Close", "2nd-day Close"]
# 2026-11-09 (operator): + Low / High (the symbol's range on the REACTION day) and SPY Close
# (SPY's close that day, % vs SPY's close on the symbol's pre-earn day). Every column is now
# addressed BY NAME (COL[...]) - nothing in this file may assume a column position again.
OLD_HEADERS_7 = ["Date", "Session", "Symbol", "Pre-earn Close", "9:30 Open",
                 "Reaction Close", "2nd-day Close"]
COL = {h: i + 1 for i, h in enumerate(HEADERS)}
PRICECOLS = [COL[h] for h in ("Pre-earn Close", "9:30 Open", "Low", "High",
                              "Reaction Close", "SPY Close", "2nd-day Close")]
MOVECOLS = [COL[h] for h in ("9:30 Open", "Low", "High", "Reaction Close",
                             "SPY Close", "2nd-day Close")]      # "price (+x.xx%)", green/red
REACTION_DAY_COLS = ("9:30 Open", "Low", "High", "Reaction Close", "SPY Close")
CHECK_FILL = "FFC000"                    # amber: Low/High fail the range check
OPEND_HOST, OPEND_PORT = "127.0.0.1", 11111

# NYSE full-holiday closes (a mis-dated earnings on one of these = bogus event)
NYSE_HOLIDAYS = {
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25",
    "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25",
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31",
    "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24",
}


def is_trading_day(d):
    """True only for a NYSE weekday that isn't a full holiday."""
    d = str(d)[:10]
    try:
        dt = datetime.strptime(d, "%Y-%m-%d").date()
    except ValueError:
        return False
    return dt.weekday() < 5 and d not in NYSE_HOLIDAYS

# style palette
GREEN_HDR = "1B7F4B"
ZEBRA = "EAF4EE"
GRID = "B7C9BD"
UP = "1B7A3D"
DOWN = "C0161C"
DATA_SZ = 14
HEAD_SZ = 16


def ny_now():
    return datetime.now(NY) if NY else datetime.now()


def send_telegram(text):
    """Best-effort Telegram notify (shared P1/P2 bot config). Never raises."""
    try:
        import requests
    except ImportError:
        return False
    try:
        cfg = json.load(open(TELEGRAM_CFG, encoding="utf-8"))
        token, chat_id = cfg.get("bot_token", ""), cfg.get("chat_id", "")
        if not token or not chat_id:
            return False
        r = requests.post("https://api.telegram.org/bot%s/sendMessage" % token,
                          json={"chat_id": chat_id, "text": text}, timeout=15)
        r.raise_for_status()
        return True
    except Exception as e:
        print("  [telegram] send failed: %s" % e)
        return False


def warn_stale_lock(master):
    """A LibreOffice lock file next to the master = the xlsx is (or was) OPEN.
    Open file -> PermissionError on save = the classic silent-miss cause."""
    lock = master.parent / (".~lock." + master.name + "#")
    if lock.exists():
        print("!! WARNING: LibreOffice lock file present (%s). The master is "
              "(or was) OPEN in LibreOffice - saving can fail. Close "
              "LibreOffice; if it is not running, delete the stale lock file."
              % lock.name)


def _next_td(d):
    """Next NYSE trading day after date d."""
    d = d + timedelta(days=1)
    while not is_trading_day(d.strftime("%Y-%m-%d")):
        d = d + timedelta(days=1)
    return d


# --------------------------------------------------------------------------- #
#  events  (watchlist + hermes_state*, deduped)
# --------------------------------------------------------------------------- #
KLINES_DIR = HERE / "earning1" / "_klines"
CONFIRMED_JSON = HERE / "moomoo-2-confirmed_events.json"
DUP_WINDOW_DAYS = 7
AMBIGUOUS_RATIO = 2.0      # winner must be this many times the runner-up
# AND the winner must itself look like an earnings reaction in absolute terms.
# WDAY 08-27 beat 08-20 by 14x but was only 1.4x its own 21-day median, i.e.
# an ordinary day winning against a quieter one - not evidence of a print. A
# floor turns that into KEEP BOTH instead of a deletion on thin grounds.
MIN_REACTION_RATIO = 2.0


def _load_confirmed():
    r"""{"SYM_YYYY-MM-DD", ...} - events verified as REAL. Never dropped.

    WHY (2026-09-10, operator: "resolve the issues of missing once and for
    all"). The old guard kept the EARLIEST of two dates unconditionally, and
    that policy deleted real events: the log shows
        ! DELL DUP-DATE 2026-09-01,2026-09-03 -> keep 2026-09-01, drop 2026-09-03
    on every run since 2026-09-08, while DELL actually reported on 09-03 - the
    capture folder earning1\2026-09-03\DELL proves the campaign ran. A wrong
    keep decision is unrecoverable once the row is gone, so an operator-verified
    event now outranks any heuristic.
    """
    try:
        with open(CONFIRMED_JSON, "r", encoding="utf-8") as fh:
            return {str(k).upper() for k in json.load(fh).get("confirmed", [])}
    except Exception:
        return set()


def _reaction_strength(sym, date, session):
    """How much the EARNINGS REACTION stands out, from the cached daily klines.

    Returns (reaction_date, gap_pct, gap / 21-day median gap) or None.

    The reaction day is the next session for AMC and the same session for BMO.
    A real earnings reaction is an outlier against its own neighbourhood - the
    measured separation on the 2026 dup pairs was decisive: ACM 08-10 at 12.2x
    the median against 3.7x for the phantom 08-11, INTU 08-25 at 10.1x against
    0.9x, JKHY 08-18 at 15.9x against 0.5x. RULE 0: read from the cached
    klines only, nothing modelled; returns None when the cache cannot answer,
    and the caller then keeps BOTH rows rather than guessing.
    """
    f = KLINES_DIR / ("%s.csv" % sym.upper())
    try:
        with open(f, "r", encoding="utf-8", errors="replace") as fh:
            k = [(r["date"], float(r["open"]), float(r["close"]))
                 for r in csv.DictReader(fh)]
    except Exception:
        return None
    if len(k) < 25:
        return None
    idx = {d: i for i, (d, o, c) in enumerate(k)}
    i = idx.get(date)
    if i is None:
        later = [j for j, (dd, _, _) in enumerate(k) if dd >= date]
        if not later:
            return None
        i = later[0]
    r = i if str(session).upper() == "BMO" else i + 1
    if r < 1 or r >= len(k):
        return None
    gap = k[r][1] / k[r - 1][2] - 1.0
    win = [abs(k[j][1] / k[j - 1][2] - 1.0)
           for j in range(max(1, r - 10), min(len(k), r + 11)) if j != r]
    if not win:
        return None
    win.sort()
    n = len(win)
    med = win[n // 2] if n % 2 else (win[n // 2 - 1] + win[n // 2]) / 2.0
    if med <= 0:
        return None
    return (k[r][0], gap * 100.0, abs(gap) / med)


def load_events(watchlist):
    ev = {}

    def add(sym, d, s):
        sym = (sym or "").upper().strip()
        d = (d or "").strip()
        s = (s or "AMC").upper().strip()
        if sym and d and is_trading_day(d):        # reject holiday/weekend dates
            ev[(d, s, sym)] = {"date": d, "session": s, "symbol": sym}

    try:
        for e in json.load(open(watchlist, encoding="utf-8")).get("events", []):
            add(e.get("symbol"), e.get("date"), e.get("session"))
    except Exception:
        pass
    # LIVE state ONLY — never the .backup files (they still hold purged/mis-dated
    # rows, e.g. the Jul-3 holiday batch the operator already removed)
    try:
        for v in json.load(open(HERE / "hermes_state.json", encoding="utf-8")
                           ).get("symbols", {}).values():
            add(v.get("symbol"), v.get("earnings_date"), v.get("session"))
    except Exception:
        pass
    return dedupe_events(list(ev.values()))

def dedupe_events(ev_list):
    r"""(kept, dropped) - the DUP-DATE guard, callable more than once.

    RUN IT AGAIN AFTER THE SHEET ROWS ARE MERGED IN (2026-09-10b). The
    guard used to run ONLY over the scraped event source, so a stale entry
    in moomoo-1-watchlist.json had no partner to be compared against and
    sailed straight into the sheet: CASY 2026-06-11 BMO is hardcoded in
    that watchlist, its real event CASY 2026-06-09 AMC lived only as an
    existing ROW, and the dummy was re-added on the next run after it had
    already been cleaned out by hand. Running the same guard over the
    merged list lets the sheet row win (13.1x vs 1.0x median gap) and the
    empty dummy is then removed by purge_empty_dup_rows.
    """
    ev = {(e["date"], e["session"].upper(), e["symbol"].upper()): e
          for e in ev_list}
    # DUP-DATE GUARD - REWRITTEN 2026-09-10. Same symbol on two dates within
    # DUP_WINDOW_DAYS is ONE real event scraped twice (TE dup-date leak).
    #
    # THE OLD POLICY WAS KEEP-EARLIEST, AND IT DELETED REAL EVENTS. Measured on
    # this machine: DELL reported 2026-09-03 (capture folder proves it) and the
    # guard dropped it in favour of the stale 09-01 scrape on every run since
    # 09-08. Keeping a duplicate row is recoverable; deleting a real event is
    # not, so the order of authority is now:
    #   1. an operator-CONFIRMED event is kept, always
    #   2. otherwise the date whose REACTION actually looks like earnings wins
    #      (biggest overnight gap against its own 21-day median, from the
    #      cached klines)
    #   3. if the klines cannot answer, or the two candidates are within
    #      AMBIGUOUS_RATIO of each other, KEEP BOTH and say so - never guess
    confirmed = _load_confirmed()
    by_sym = {}
    for e in [ev[k] for k in sorted(ev)]:
        by_sym.setdefault(e["symbol"], []).append(e)
    out, dropped = [], []
    for sym in sorted(by_sym):
        lst = sorted(by_sym[sym], key=lambda e: e["date"])
        clusters, cur = [], [lst[0]] if lst else []
        for e in lst[1:]:
            gap = (datetime.strptime(e["date"], "%Y-%m-%d")
                   - datetime.strptime(cur[-1]["date"], "%Y-%m-%d")).days
            if gap <= DUP_WINDOW_DAYS:
                cur.append(e)
            else:
                clusters.append(cur); cur = [e]
        if cur:
            clusters.append(cur)
        for cl in clusters:
            if len(cl) == 1:
                out.extend(cl); continue
            tag = lambda e: "%s_%s" % (e["symbol"], e["date"])
            conf = [e for e in cl if tag(e) in confirmed]
            if len(conf) == 1:
                win, why = conf[0], "operator-confirmed"
            elif len(conf) > 1:
                out.extend(cl)
                print("! %s DUP-DATE %s -> ALL CONFIRMED, keeping every row"
                      % (sym, ",".join(e["date"] for e in cl)))
                continue
            else:
                scored = [(e, _reaction_strength(sym, e["date"], e["session"]))
                          for e in cl]
                usable = [(e, r) for e, r in scored if r]
                if len(usable) < len(scored):
                    out.extend(cl)
                    print("! %s DUP-DATE %s -> no kline read for every "
                          "candidate, KEEPING BOTH (nothing deleted)"
                          % (sym, ",".join(e["date"] for e in cl)))
                    continue
                usable.sort(key=lambda x: x[1][2], reverse=True)
                best, second = usable[0], usable[1]
                if (best[1][2] < AMBIGUOUS_RATIO * max(second[1][2], 1e-9)
                        or best[1][2] < MIN_REACTION_RATIO):
                    out.extend(cl)
                    print("! %s DUP-DATE %s -> AMBIGUOUS (%.1fx vs %.1fx "
                          "median gap), KEEPING BOTH for review"
                          % (sym, ",".join(e["date"] for e in cl),
                             best[1][2], second[1][2]))
                    continue
                win = best[0]
                why = "reaction %+.2f%% = %.1fx median on %s" % (
                    best[1][1], best[1][2], best[1][0])
            out.append(win)
            for e in cl:
                if e is not win:
                    dropped.append(e)
            print("! %s DUP-DATE %s -> keep %s (%s), drop %s"
                  % (sym, ",".join(e["date"] for e in cl), win["date"], why,
                     ",".join(e["date"] for e in cl if e is not win)))
    out.sort(key=lambda e: (e["date"], e["session"], e["symbol"]))
    return out, dropped




# --------------------------------------------------------------------------- #
#  price data
# --------------------------------------------------------------------------- #
def _mkt(sym):
    return sym if "." in sym else "US." + sym


def fetch_daily(symbol, start, end):
    """LIVE OpenD daily klines -> {YYYY-MM-DD: (open, close, high, low)}."""
    import importlib
    try:
        futu = importlib.import_module("futu")
    except ImportError as e:
        raise RuntimeError("futu SDK not importable: %s (`pip install futu-api`)" % e)
    qc = futu.OpenQuoteContext(host=OPEND_HOST, port=OPEND_PORT)
    try:
        # ── STORE FIRST (2026-07-29) ──────────────────────────────────────
        # Tiers: store -> store+tail -> get_cur_kline -> request_history_kline.
        # This logger records (open, close) per session, so the OPEN is
        # required; a close-only bar is refused, never substituted (RULE 0).
        try:
            import datetime as _dt
            _KL = _klines_module()
            _s = _dt.date.fromisoformat(str(start)[:10])
            _e = _dt.date.fromisoformat(str(end)[:10])
            _b, _src = _KL.get_ohlc(qc, symbol, n=1000, as_of=_e,
                                    require_open=True)
            _out = {d.isoformat(): (float(v["open"]), float(v["close"]),
                                    float(v["high"]) if v.get("high") else None,
                                    float(v["low"]) if v.get("low") else None)
                    for d, v in (_b or {}).items()
                    if _s <= d <= _e and v.get("open") and v.get("close")}
            if _out:
                print("  [kl] %s: %d session(s) via %s" % (symbol, len(_out), _src))
                return _out
            print("  [kl] %s: store held no session in range (%s) - "
                  "trying history kline" % (symbol, _src))
        except Exception as _e2:
            print("  [kl] %s: klines store errored (%s) - trying history kline"
                  % (symbol, _e2))

        res = qc.request_history_kline(_mkt(symbol), start=start, end=end,
                                       ktype=futu.KLType.K_DAY, max_count=1000)
        ret, df = res[0], res[1]           # returns (ret, data, page_req_key)
        if ret != futu.RET_OK:
            raise RuntimeError("kline fetch failed: %s" % df)
        return {str(r["time_key"])[:10]: (float(r["open"]), float(r["close"]),
                                          float(r["high"]), float(r["low"]))
                for _, r in df.iterrows()}
    finally:
        qc.close()


def simulate_daily(symbol, start, end):
    """GATED synthetic klines (NOT real)."""
    import random
    rnd = random.Random(hash(symbol) & 0xffff)
    d0 = datetime.strptime(start, "%Y-%m-%d").date()
    d1 = datetime.strptime(end, "%Y-%m-%d").date()
    px, out, d = 100.0 + rnd.uniform(0, 400), {}, d0
    while d <= d1:
        if d.weekday() < 5:
            op = px
            cl = round(px * (1 + rnd.uniform(-0.06, 0.06)), 2)
            hi = round(max(op, cl) * (1 + rnd.uniform(0, 0.02)), 2)
            lo = round(min(op, cl) * (1 - rnd.uniform(0, 0.02)), 2)
            out[d.strftime("%Y-%m-%d")] = (round(op, 2), cl, hi, lo)
            px = cl
        d += timedelta(days=1)
    return out


# --------------------------------------------------------------------------- #
#  reaction-day logic + row build
# --------------------------------------------------------------------------- #
def pick_days(event_date, session, kdates):
    D = datetime.strptime(event_date, "%Y-%m-%d").date()
    ds = sorted(datetime.strptime(x, "%Y-%m-%d").date() for x in kdates)
    after = [d for d in ds if d > D] if session == "AMC" else [d for d in ds if d >= D]
    if not after:
        return None, None, None
    reaction = after[0]
    pre = max([d for d in ds if d < reaction], default=None)
    second = min([d for d in ds if d > reaction], default=None)
    f = lambda x: x.strftime("%Y-%m-%d") if x else None
    return f(pre), f(reaction), f(second)


def _cell(pre, x):
    """'price (+move%)' string, or plain price if no pre-earn close."""
    if x is None:
        return None
    if pre in (None, 0):
        return "%.2f" % x
    return "%.2f  (%+.2f%%)" % (x, (x - pre) / pre * 100.0)


def _bar(kmap, day, i):
    v = kmap.get(day) if day else None
    return v[i] if (v is not None and len(v) > i) else None


def compute_row(ev, kmap, spymap=None, pre_logged=None):
    """One sheet row in HEADERS order. Low / High = the symbol's range on the REACTION day;
    SPY Close = SPY's close that day, % vs SPY's close on the symbol's pre-earn day.
    A value the klines cannot give stays None (blank) - never substituted (RULE 0)."""
    pre, react, second = pick_days(ev["date"], ev["session"], kmap.keys())
    pc = _bar(kmap, pre, 1)
    spy_pre = _bar(spymap or {}, pre, 1)
    # A row completed AFTER its reaction day gets today's forward-adjusted bars (a dividend or
    # split since then rescales them - MPLX 2026-11-03, MNST 2026-08-06). Low / High are put on
    # the ROW's own scale: factor = the Pre-earn Close already in the row / this fetch's pre close.
    f = (pre_logged / pc) if (pre_logged and pc) else 1.0
    base = pre_logged if pre_logged else pc
    lo_, hi_ = _bar(kmap, react, 3), _bar(kmap, react, 2)
    v = {"Date": ev["date"], "Session": ev["session"], "Symbol": ev["symbol"],
         "Pre-earn Close": pc,
         "9:30 Open": _cell(pc, _bar(kmap, react, 0)),
         "Low": _cell(base, round(lo_ * f, 2)) if lo_ is not None else None,
         "High": _cell(base, round(hi_ * f, 2)) if hi_ is not None else None,
         "Reaction Close": _cell(pc, _bar(kmap, react, 1)),
         "SPY Close": _cell(spy_pre, _bar(spymap or {}, react, 1)) if spy_pre else None,
         "2nd-day Close": _cell(pc, _bar(kmap, second, 1))}
    return [v[h] for h in HEADERS]


# --------------------------------------------------------------------------- #
#  workbook: open / migrate / upsert / style
# --------------------------------------------------------------------------- #
def open_book(master):
    if master.exists():
        wb = openpyxl.load_workbook(master)
        ws = wb[SHEET] if SHEET in wb.sheetnames else wb.active
        aws0 = wb[ARCHIVE_SHEET] if ARCHIVE_SHEET in wb.sheetnames else None
        if [c.value for c in ws[1]] != HEADERS or \
                (aws0 is not None and [c.value for c in aws0[1]] != HEADERS):
            bak = master.with_suffix(".bak-%s.xlsx" % ny_now().strftime("%Y%m%d"))
            if not bak.exists():
                shutil.copy(master, bak)
                print("backed up old master -> %s" % bak.name)
        ws = migrate(wb, ws)
        if aws0 is not None:
            migrate(wb, aws0)                # the archive gets the same columns (2026-11-09)
    else:
        master.parent.mkdir(parents=True, exist_ok=True)
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = SHEET
        ws.append(HEADERS)
    return wb, ws


def migrate(wb, ws):
    """Rebuild to the 7-col schema from ANY prior schema (old 6-col Pre-mkt, or
    the interim 9-col). Keeps Date/Session/Symbol/Pre-earn Close; price columns
    (which are text now) start blank and re-fill from OpenD."""
    hdr = [c.value for c in ws[1]]
    if hdr == HEADERS:
        return ws
    if hdr and all(h in HEADERS for h in hdr if h not in (None, "")):
        # 2026-11-09: every old column still exists (7 -> 10 columns): move each cell
        # BY NAME into the new layout - nothing is blanked, values and cell styles kept.
        return _migrate_by_name(wb, ws, hdr)
    old = [[c.value for c in row] for row in ws.iter_rows(min_row=2)
           if any(c.value not in (None, "") for c in row)]
    idx, title = wb.sheetnames.index(ws.title), ws.title
    wb.remove(ws)
    ws2 = wb.create_sheet(title, idx)
    ws2.append(HEADERS)
    for row in old:
        pre = row[3] if len(row) > 3 else None
        try:
            pre = float(pre)
        except (TypeError, ValueError):
            pre = None
        ws2.append([row[0], row[1], row[2], pre] + [None] * (len(HEADERS) - 4))
    return ws2


def _migrate_by_name(wb, ws, hdr):
    """Rebuild a sheet in HEADERS order from an older header whose names all still exist.
    Values AND each cell's font / fill / border / alignment / number format move with it."""
    from copy import copy as _cp
    pos = {h: i for i, h in enumerate(hdr) if h not in (None, "")}
    rows = [list(r) for r in ws.iter_rows(min_row=1)]
    widths = {get_column_letter(i + 1): ws.column_dimensions[get_column_letter(i + 1)].width
              for i in range(len(hdr))}
    idx, title, frz = wb.sheetnames.index(ws.title), ws.title, ws.freeze_panes
    wb.remove(ws)
    ws2 = wb.create_sheet(title, idx)
    for r, row in enumerate(rows, 1):
        for c, h in enumerate(HEADERS, 1):
            dst = ws2.cell(r, c)
            if h in pos and pos[h] < len(row):
                src = row[pos[h]]
                dst.value = src.value if r > 1 else h
                if src.has_style:
                    dst.font, dst.fill, dst.border = _cp(src.font), _cp(src.fill), _cp(src.border)
                    dst.alignment, dst.number_format = _cp(src.alignment), src.number_format
            elif r == 1:
                dst.value = h
                ref = row[pos["Reaction Close"]] if "Reaction Close" in pos else None
                if ref is not None and ref.has_style:      # a new header looks like its neighbours
                    dst.font, dst.fill, dst.border = _cp(ref.font), _cp(ref.fill), _cp(ref.border)
                    dst.alignment = _cp(ref.alignment)
    for h, i in pos.items():
        w = widths.get(get_column_letter(i + 1))
        if w:
            ws2.column_dimensions[get_column_letter(COL[h])].width = w
    if frz:
        ws2.freeze_panes = frz
    print("migrated '%s' to %d columns by name (%d rows kept)" % (title, len(HEADERS), len(rows) - 1))
    return ws2


def purge_nontrading(wb, ws):
    """Drop rows whose Date is a weekend/NYSE holiday — cleans out already-written
    mis-dated bogus events (e.g. the Jul-3 holiday batch)."""
    data = [[c.value for c in row] for row in ws.iter_rows(min_row=2)]
    real = [r for r in data if any(v not in (None, "") for v in r)]
    keep = [r for r in real if is_trading_day(r[0])]
    if len(keep) == len(real):
        return ws
    idx, title = wb.sheetnames.index(ws.title), ws.title
    wb.remove(ws)
    ws2 = wb.create_sheet(title, idx)
    ws2.append(HEADERS)
    for r in keep:
        ws2.append(list(r)[:len(HEADERS)])
    print("purged %d non-trading-day row(s)" % (len(real) - len(keep)))
    return ws2


def _norm_date(v):
    """ISO date string from a cell that may be str OR datetime (LibreOffice
    re-saves can convert text dates to real dates - raw str() would then give
    '2026-07-01 00:00:00' and break key matching = duplicate rows)."""
    return v.strftime("%Y-%m-%d") if hasattr(v, "strftime") else str(v)[:10]


def _key(v):
    return (_norm_date(v[0]), str(v[1]).upper(), str(v[2]).upper())


def row_complete(ws, r):
    return all(ws.cell(r, c).value not in (None, "") for c in PRICECOLS)


def upsert(ws, row):
    tgt = _key(row)
    for r in range(2, ws.max_row + 1):
        if _key([ws.cell(r, c).value for c in (1, 2, 3)]) == tgt:
            changed = False
            for c in PRICECOLS:
                cur = ws.cell(r, c).value
                if (cur is None or cur == "") and row[c - 1] not in (None, ""):
                    ws.cell(r, c).value = row[c - 1]
                    changed = True
            return "updated" if changed else "nochange"
    ws.append(row)
    return "added"


def _num_of(v):
    try:
        return float(str(v).split()[0])
    except (TypeError, ValueError, IndexError):
        return None


def range_check_ws(ws, tol=0.01):
    """{(row, col)} of Low / High cells that FAIL Low <= 9:30 Open and Reaction Close <= High
    (also Low <= High). tol absorbs the 2-decimal rounding. Printed, and painted amber."""
    bad = set()
    hdr = [c.value for c in ws[1]]
    if not all(h in hdr for h in ("Low", "High", "9:30 Open", "Reaction Close")):
        return bad
    ci = {h: hdr.index(h) + 1 for h in hdr if h}
    for r in range(2, ws.max_row + 1):
        lo, hi = _num_of(ws.cell(r, ci["Low"]).value), _num_of(ws.cell(r, ci["High"]).value)
        op, rc = _num_of(ws.cell(r, ci["9:30 Open"]).value), _num_of(ws.cell(r, ci["Reaction Close"]).value)
        why = []
        if lo is not None and op is not None and lo > op + tol:
            why.append("Low %.2f > 9:30 Open %.2f" % (lo, op)); bad.add((r, ci["Low"]))
        if hi is not None and rc is not None and rc > hi + tol:
            why.append("Reaction Close %.2f > High %.2f" % (rc, hi)); bad.add((r, ci["High"]))
        if lo is not None and hi is not None and lo > hi + tol:
            why.append("Low > High"); bad.add((r, ci["Low"])); bad.add((r, ci["High"]))
        if why:
            print("!! RANGE CHECK %s %s %s: %s" % (ws.cell(r, 1).value, ws.cell(r, 2).value,
                                                   ws.cell(r, 3).value, "; ".join(why)))
    return bad


def style_sheet(ws):
    thin = Side(style="thin", color=GRID)
    bd = Border(left=thin, right=thin, top=thin, bottom=thin)
    for c in range(1, len(HEADERS) + 1):
        h = ws.cell(1, c)
        h.fill = PatternFill("solid", fgColor=GREEN_HDR)
        h.font = Font(bold=True, color="FFFFFF", size=HEAD_SZ)
        h.alignment = Alignment("center", "center")
        h.border = bd
    ws.row_dimensions[1].height = 34
    widths = {"Date": 16, "Session": 12, "Symbol": 12, "Pre-earn Close": 20}
    for h in HEADERS:
        ws.column_dimensions[get_column_letter(COL[h])].width = widths.get(h, 22)
    bad = range_check_ws(ws)
    for r in range(2, ws.max_row + 1):
        ws.row_dimensions[r].height = 26
        zebra = PatternFill("solid", fgColor=ZEBRA) if r % 2 == 0 else None
        for c in range(1, len(HEADERS) + 1):
            cell = ws.cell(r, c)
            color = "000000"
            if c in MOVECOLS:
                v = str(cell.value or "")
                if "(-" in v:
                    color = DOWN
                elif "(+" in v:
                    color = UP
            cell.font = Font(size=DATA_SZ, bold=(c == COL["Symbol"] or c in MOVECOLS),
                             color=color)
            cell.alignment = Alignment("center", "center")
            cell.border = bd
            if zebra:
                cell.fill = zebra
            if (r, c) in bad:
                cell.fill = PatternFill("solid", fgColor=CHECK_FILL)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = "A1:%s1" % get_column_letter(len(HEADERS))
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.page_margins = PageMargins(left=0.4, right=0.4, top=0.5, bottom=0.5)


# --------------------------------------------------------------------------- #
#  archive (flush of reported symbols)
# --------------------------------------------------------------------------- #
def get_archive_ws(wb):
    if ARCHIVE_SHEET in wb.sheetnames:
        return wb[ARCHIVE_SHEET]
    aws = wb.create_sheet(ARCHIVE_SHEET)
    aws.append(HEADERS)
    return aws


def archive_keys(wb):
    """Keys already flushed - these events are never re-added or refetched."""
    if ARCHIVE_SHEET not in wb.sheetnames:
        return set()
    aws = wb[ARCHIVE_SHEET]
    return {_key([aws.cell(r, 1).value, aws.cell(r, 2).value, aws.cell(r, 3).value])
            for r in range(2, aws.max_row + 1) if aws.cell(r, 3).value}


def flush_reported(wb, ws, today_iso):
    """Move rows that are FULLY filled and older than ARCHIVE_AFTER_DAYS to the
    archive sheet. Active sheet keeps upcoming + recent only."""
    cutoff = (datetime.strptime(today_iso, "%Y-%m-%d").date()
              - timedelta(days=ARCHIVE_AFTER_DAYS)).strftime("%Y-%m-%d")
    move, keep = [], []
    for row in ws.iter_rows(min_row=2):
        vals = [c.value for c in row]
        if not any(v not in (None, "") for v in vals):
            continue
        complete = all(vals[c - 1] not in (None, "") for c in PRICECOLS)
        if complete and _norm_date(vals[0]) <= cutoff:
            move.append(vals)
        else:
            keep.append(vals)
    if not move:
        return ws, 0
    aws = get_archive_ws(wb)
    for vals in move:
        aws.append(list(vals)[:len(HEADERS)])
    idx, title = wb.sheetnames.index(ws.title), ws.title
    wb.remove(ws)
    ws2 = wb.create_sheet(title, idx)
    ws2.append(HEADERS)
    for vals in keep:
        ws2.append(list(vals)[:len(HEADERS)])
    print("flushed %d reported row(s) -> '%s' sheet" % (len(move), ARCHIVE_SHEET))
    return ws2, len(move)


def purge_empty_dup_rows(wb, ws, dropped):
    """Remove sheet rows for dup-date events (keep-earlier policy) - ONLY when
    the row has NO price data at all. Filled rows are never deleted."""
    if not dropped:
        return ws
    bad = {(e["date"], e["session"], e["symbol"]) for e in dropped}
    data = [[c.value for c in row] for row in ws.iter_rows(min_row=2)]
    real = [r for r in data if any(v not in (None, "") for v in r)]
    keep, removed = [], 0
    for r in real:
        k = _key([r[0], r[1], r[2]])
        empty = all(r[c - 1] in (None, "") for c in PRICECOLS)
        if k in bad and empty:
            removed += 1
            print("! removed empty dup-date row: %s %s %s" % k)
            continue
        keep.append(r)
    if not removed:
        return ws
    idx, title = wb.sheetnames.index(ws.title), ws.title
    wb.remove(ws)
    ws2 = wb.create_sheet(title, idx)
    ws2.append(HEADERS)
    for r in keep:
        ws2.append(list(r)[:len(HEADERS)])
    return ws2


def reconcile(ws, events, arch, due_iso):
    """THE COMPLETENESS GATE (2026-08-03). Every tracked event that has
    REPORTED must have its row; every price cell whose session has SETTLED
    (by the due day) must be filled. Returns (missing_rows, unfilled) - both
    empty = the master log is provably complete for everything owed so far."""
    due = datetime.strptime(due_iso, "%Y-%m-%d").date()
    rows = {}
    for r in range(2, ws.max_row + 1):
        if ws.cell(r, 3).value:
            rows[_key([ws.cell(r, c).value for c in (1, 2, 3)])] = r
    missing, late = [], []
    for e in events:
        k = (e["date"], e["session"], e["symbol"])
        if k in arch:
            continue                      # archived = fully done
        D = datetime.strptime(e["date"], "%Y-%m-%d").date()
        if D > due:
            continue                      # not reported yet - nothing owed
        r = rows.get(k)
        if r is None:
            missing.append("%s %s %s" % k)
            continue
        reaction = _next_td(D) if e["session"] == "AMC" else D
        second = _next_td(reaction)
        owed = []
        if reaction <= due:
            for h in ("Pre-earn Close",) + REACTION_DAY_COLS:
                if ws.cell(r, COL[h]).value in (None, ""):
                    owed.append(h)
        if second <= due and ws.cell(r, COL["2nd-day Close"]).value in (None, ""):
            owed.append("2nd-day Close")
        if owed:
            late.append("%s %s %s: missing %s" % (k[0], k[1], k[2],
                                                  ",".join(owed)))
    if missing or late:
        print("!! RECONCILE: master log NOT complete for settled sessions:")
        for m in missing:
            print("!!   NO ROW  : %s" % m)
        for l in late:
            print("!!   UNFILLED: %s" % l)
    else:
        print("reconcile OK: every settled cell for %d tracked event(s) filled"
              % len(events))
    return missing, late


# --------------------------------------------------------------------------- #
#  one pass
# --------------------------------------------------------------------------- #
_SPY_RUN = {}


def _spy_for_run(simulate, start, end):
    """SPY bars for "SPY Close" as {date: (open, close, high, low)}: ACTUAL (unadjusted) closes
    from OpenD, fetched ONCE per run for a wide window and cross-checked (spy_actual_daily).
    Falls back to the store (fetch_daily) only if that fails; {} if both fail."""
    if simulate:
        return simulate_daily("SPY", start, end)
    if "m" not in _SPY_RUN:
        try:
            lo = (ny_now() - timedelta(days=120)).strftime("%Y-%m-%d")
            a = spy_actual_daily(lo, ny_now().strftime("%Y-%m-%d"))
            _SPY_RUN["m"] = {d: (v[0], v[3], v[1], v[2]) for d, v in a.items()}
        except Exception as e:
            print("  [SPY] actual closes unavailable (%s) - using the klines store" % e)
            _SPY_RUN["m"] = None
    if _SPY_RUN["m"] is not None and any(start <= d <= end for d in _SPY_RUN["m"]):
        return {d: v for d, v in _SPY_RUN["m"].items() if start <= d <= end}
    try:
        return fetch_daily("SPY", start, end)
    except Exception as e:
        print("  [SPY] price fetch FAILED (%s) - SPY Close left blank" % e)
        return {}


def run_once(master, watchlist, simulate):
    _SPY_RUN.clear()
    warn_stale_lock(master)
    events, dup_dropped = load_events(watchlist)
    wb, ws = open_book(master)
    ws = purge_nontrading(wb, ws)          # remove any mis-dated holiday rows
    ws = purge_empty_dup_rows(wb, ws, dup_dropped)
    # events already flushed to the archive sheet are DONE - never re-add
    arch = archive_keys(wb)
    events = [e for e in events
              if (e["date"], e["session"].upper(), e["symbol"].upper()) not in arch]
    # also treat any row ALREADY in the log as an event (fills legacy rows like
    # ADBE/LEN/CASY that have rotated out of hermes_state)
    seen = {(e["date"], e["session"].upper(), e["symbol"].upper()) for e in events}
    for r in range(2, ws.max_row + 1):
        d, s, sym = (ws.cell(r, 1).value, ws.cell(r, 2).value, ws.cell(r, 3).value)
        if not (d and sym):
            continue
        d = d.strftime("%Y-%m-%d") if hasattr(d, "strftime") else str(d)[:10]
        k = (d, str(s).upper(), str(sym).upper())
        if k not in seen:
            events.append({"date": d, "session": str(s).upper(), "symbol": str(sym).upper()})
            seen.add(k)
    # SECOND PASS OF THE DUP GUARD, over the MERGED list (2026-09-10b).
    # The first pass only saw the scraped source, so a stale watchlist entry
    # whose real event exists only as a SHEET ROW had nothing to lose against
    # and was re-added every run - CASY 2026-06-11 came back this way after
    # being cleaned out. Now the sheet row is a candidate too, so the real
    # event wins on the reaction test and the empty dummy is purged.
    events, more_dropped = dedupe_events(events)
    if more_dropped:
        dup_dropped = list(dup_dropped) + more_dropped
        ws = purge_empty_dup_rows(wb, ws, more_dropped)
    if not events:
        print("no events found (watchlist + hermes_state + existing rows)")
        return {"failed": [], "missing": [], "late": []}
    done = {_key([ws.cell(r, c).value for c in (1, 2, 3)])
            for r in range(2, ws.max_row + 1) if row_complete(ws, r)}
    done |= arch                            # archived = complete, skip fetches
    added = updated = same = skipped = 0
    failed = []
    for ev in events:
        if (ev["date"], ev["session"].upper(), ev["symbol"].upper()) in done:
            skipped += 1
            continue                       # already complete -> save OpenD quota
        D = datetime.strptime(ev["date"], "%Y-%m-%d").date()
        start = (D - timedelta(days=8)).strftime("%Y-%m-%d")
        end = (D + timedelta(days=12)).strftime("%Y-%m-%d")
        try:
            kmap = simulate_daily(ev["symbol"], start, end) if simulate \
                else fetch_daily(ev["symbol"], start, end)
            spymap = _spy_for_run(simulate, start, end)   # SPY Close; a failure never blocks the row
        except Exception as e:
            print("  [%s] price fetch FAILED: %s" % (ev["symbol"], e))
            failed.append("%s %s %s" % (ev["date"], ev["session"],
                                        ev["symbol"]))
            continue
        _rk = (ev["date"], ev["session"].upper(), ev["symbol"].upper())
        _pl = None
        for _r in range(2, ws.max_row + 1):
            if _key([ws.cell(_r, c).value for c in (1, 2, 3)]) == _rk:
                _pl = _num_of(ws.cell(_r, COL["Pre-earn Close"]).value)
                break
        res = upsert(ws, compute_row(ev, kmap, spymap, _pl))
        added += res == "added"
        updated += res == "updated"
        same += res == "nochange"
        print("  [%s %s %s] -> %s" % (ev["date"], ev["session"], ev["symbol"], res))
    ws, n_flushed = flush_reported(wb, ws, ny_now().strftime("%Y-%m-%d"))
    style_sheet(ws)
    wb.save(master)
    print("saved %s  (added %d, updated %d, unchanged %d, skipped-complete %d, "
          "flushed %d)" % (master, added, updated, same, skipped, n_flushed))
    # completeness gate - re-read archive AFTER the flush so freshly-archived
    # rows are not reported as missing
    missing, late = reconcile(ws, events, archive_keys(wb), _due_day(ny_now()))
    if failed:
        print("!! %d price fetch failure(s) this run: %s"
              % (len(failed), "; ".join(failed)))
    return {"failed": failed, "missing": missing, "late": late}


def _single_instance_or_exit():
    """Bind a localhost port as a process-wide lock; a second --loop exits
    loudly instead of double-running (RULE 0.4 item 6). Returns the socket -
    the CALLER must keep the reference alive for the process lifetime."""
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", LOCK_PORT))
        s.listen(1)
        return s
    except OSError:
        print("[LOCK] another moomoo-2-earnings_prices --loop is already "
              "running (port %d bound) - exiting." % LOCK_PORT)
        raise SystemExit(0)


def _last_success():
    try:
        return json.load(open(STATE, encoding="utf-8")).get("last_success")
    except Exception:
        return None


def _mark_success(day_iso):
    try:
        with open(STATE, "w", encoding="utf-8") as f:
            json.dump({"last_success": day_iso,
                       "written": ny_now().strftime("%Y-%m-%d %H:%M:%S")}, f)
    except Exception as e:
        print("[WARN] could not write state file %s: %s" % (STATE, e))


def _due_day(n):
    """The trading day whose post-close data SHOULD be logged by now:
    today if it's a trading day and we're past 16:15 NY, else the most
    recent prior trading day."""
    d = n.date()
    if not (is_trading_day(d.strftime("%Y-%m-%d")) and (n.hour, n.minute) >= (16, 15)):
        d = d - timedelta(days=1)
        while not is_trading_day(d.strftime("%Y-%m-%d")):
            d = d - timedelta(days=1)
    return d.strftime("%Y-%m-%d")


# --------------------------------------------------------------------------- #
#  --fill-new-columns  (2026-11-09): Low / High / SPY Close for EVERY past row
# --------------------------------------------------------------------------- #
def _store_bars(sym):
    """{date: (open, high, low, close)} from earning1/_klines/<SYM>.csv (QFQ - adjusted back for
    dividends / splits to today's scale). {} when the store has no file."""
    import csv as _csv
    f = KLINES_DIR / ("%s.csv" % sym.upper())
    if not f.exists():
        return {}
    out = {}
    for r in _csv.DictReader(open(f, encoding="utf-8")):
        try:
            out[r["date"][:10]] = (float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def spy_actual_daily(start, end):
    """SPY's ACTUAL (unadjusted) daily bars from OpenD, {date: (open, high, low, close)}, CHECKED
    against the klines store put back on the actual scale with OpenD's own rehab factors
    (store / prod(forward_adj_factorA of later ex-dates)): any day off by > $0.02 -> refused."""
    import futu as ft
    qc = ft.OpenQuoteContext(host=OPEND_HOST, port=OPEND_PORT)
    try:
        ret, df, _ = qc.request_history_kline("US.SPY", start=start, end=end, ktype=ft.KLType.K_DAY,
                                              autype=ft.AuType.NONE, max_count=1000)
        if ret != ft.RET_OK:
            raise RuntimeError("SPY unadjusted kline fetch failed: %s" % df)
        act = {str(r["time_key"])[:10]: (float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]))
               for _, r in df.iterrows()}
        ret2, rh = qc.get_rehab("US.SPY")
        if ret2 != ft.RET_OK:
            raise RuntimeError("SPY rehab factors unavailable: %s" % rh)
        fac = [(str(r["ex_div_date"])[:10], float(r["forward_adj_factorA"] or 1.0),
                float(r["forward_adj_factorB"] or 0.0)) for _, r in rh.iterrows()]
    finally:
        qc.close()
    store = _store_bars("SPY")
    worst, n = 0.0, 0
    for d, v in act.items():
        if d not in store:
            continue
        a, b = 1.0, 0.0
        for ex, fa, fb in fac:
            if ex > d:
                a, b = a * fa, b * fa + fb
        conv = (store[d][3] - b) / a
        worst, n = max(worst, abs(conv - v[3])), n + 1
    if n == 0 or worst > 0.02:
        raise RuntimeError("SPY cross-check failed: %d days, worst |store->actual - unadjusted| = %.4f"
                           % (n, worst))
    print("SPY actual closes: %d days from OpenD (unadjusted); cross-check vs store+rehab on %d days, "
          "worst diff $%.4f" % (len(act), n, worst))
    return act


def rehab_factors(symbols, cache_file):
    """{SYM: [(ex_date, A, B)]} from OpenD get_rehab (corporate actions; NOT the history-kline
    quota). Cached in cache_file for the day. The store is QFQ: stored = actual * A + B for every
    ex-date AFTER the bar's day, so actual = (stored - B_cum) / A_cum."""
    import time as _t
    import futu as ft
    try:
        cache = json.loads(Path(cache_file).read_text(encoding="utf-8"))
    except Exception:
        cache = {}
    if cache.get("date") != ny_now().strftime("%Y-%m-%d"):
        cache = {"date": ny_now().strftime("%Y-%m-%d"), "f": {}}
    need = [s_ for s_ in symbols if s_ not in cache["f"]]
    if need:
        qc = ft.OpenQuoteContext(host=OPEND_HOST, port=OPEND_PORT)
        try:
            for i, s_ in enumerate(need):
                ret, rh = qc.get_rehab(_mkt(s_))
                if ret == ft.RET_OK:
                    cache["f"][s_] = [[str(r["ex_div_date"])[:10], float(r["forward_adj_factorA"] or 1.0),
                                       float(r["forward_adj_factorB"] or 0.0)] for _, r in rh.iterrows()]
                else:
                    cache["f"][s_] = None
                    print("  [rehab] %s: unavailable (%s)" % (s_, rh))
                if i % 50 == 49:
                    Path(cache_file).write_text(json.dumps(cache), encoding="utf-8")
                _t.sleep(0.55)                 # stay under OpenD's request rate
        finally:
            qc.close()
        Path(cache_file).write_text(json.dumps(cache), encoding="utf-8")
    return cache["f"]


def to_actual(v, day, fac):
    """QFQ store value -> actual price on that day (OpenD's forward factors of later ex-dates)."""
    a, b = 1.0, 0.0
    for ex, fa, fb in fac:
        if ex > day:
            a, b = a * fa, b * fa + fb
    return (v - b) / a


def fill_new_columns(master, dry_run=False, report=None, force=False):
    """Fill Low / High / SPY Close on EVERY row of both sheets whose reaction day has settled.
    Prices: the klines store (QFQ) put back on the ACTUAL scale with a factor that TWO independent
    sources agree on (OpenD rehab factors; the log's own Pre-earn / 9:30 Open / Reaction Close -
    the straddle review's method). Each row is
    also checked against the log's own Pre-earn Close / 9:30 Open / Reaction Close: a disagreement
    > 0.3% is REPORTED (log column wrong or store wrong) - the log's existing cells are NOT changed.
    SPY: actual unadjusted closes (spy_actual_daily). Only blank cells are written unless force."""
    import csv as _csv
    wb, ws = open_book(master)                    # migrates both sheets to the new columns
    sheets = [ws] + ([wb[ARCHIVE_SHEET]] if ARCHIVE_SHEET in wb.sheetnames else [])
    items = []
    for sh in sheets:
        for r in range(2, sh.max_row + 1):
            if sh.cell(r, COL["Symbol"]).value:
                items.append((sh, r))
    dates = [_norm_date(sh.cell(r, COL["Date"]).value) for sh, r in items]
    lo_d = (datetime.strptime(min(dates), "%Y-%m-%d") - timedelta(days=10)).strftime("%Y-%m-%d")
    spy = spy_actual_daily(lo_d, ny_now().strftime("%Y-%m-%d"))
    syms = sorted({str(sh.cell(r, COL["Symbol"]).value).upper() for sh, r in items})
    fac = rehab_factors(syms, Path(master).with_name("_rehab_factors_cache.json"))
    cache, rep = {}, []
    for sh, r in items:
        sym = str(sh.cell(r, COL["Symbol"]).value).upper()
        d = _norm_date(sh.cell(r, COL["Date"]).value)
        sess = str(sh.cell(r, COL["Session"]).value or "").upper()
        row = {"sheet": sh.title, "row": r, "date": d, "session": sess, "symbol": sym,
               "status": "", "why": "", "pre_day": "", "react_day": "",
               "act_pre": "", "act_open": "", "act_low": "", "act_high": "", "act_close": "",
               "log_pre": "", "log_open": "", "log_close": "", "log_check": "", "scale": "", "candidates": "",
               "spy_pre": "", "spy_react": ""}
        rep.append(row)
        have = {h: sh.cell(r, COL[h]).value for h in ("Low", "High", "SPY Close")}
        if not force and all(v not in (None, "") for v in have.values()):
            row.update(status="ALREADY", why="all three filled before")
            continue
        pre_a = _num_of(sh.cell(r, COL["Pre-earn Close"]).value)
        op_a = _num_of(sh.cell(r, COL["9:30 Open"]).value)
        rc_a = _num_of(sh.cell(r, COL["Reaction Close"]).value)
        row.update(log_pre=pre_a or "", log_open=op_a or "", log_close=rc_a or "")
        if rc_a is None:
            row.update(status="BLANK", why="no Reaction Close in the log (reaction day not settled)")
            continue
        if sym not in cache:
            cache[sym] = _store_bars(sym)
        bars = cache[sym]
        if not bars:
            row.update(status="NOT FILLED", why="no klines store file earning1/_klines/%s.csv" % sym)
            continue
        if not fac.get(sym) and fac.get(sym) is not None:
            pass
        if fac.get(sym) is None:
            row.update(status="NOT FILLED", why="OpenD rehab factors unavailable for %s" % sym)
            continue
        pre, react, _second = pick_days(d, sess, bars.keys())
        row.update(react_day=react or "", pre_day=pre or "")
        if react is None or react not in bars or pre not in bars:
            row.update(status="NOT FILLED", why="klines store has no bar for the reaction / pre-earn day")
            continue
        F = fac[sym]
        o_s, h_s, l_s, c_s = bars[react]
        # THE SCALE of this bar, confirmed by TWO independent sources (2026-11-09): the store's
        # scale is not always today's (a file downloaded before a split, MNST 2026-08-06), and
        # the log's own Open / Close are not always the official prints (AIG / BKNG / DDOG
        # 2026-11-04 - checked against OpenD unadjusted bars). Candidates:
        cand = {"rehab": to_actual(c_s, react, F) / c_s,
                "log Pre-earn": (pre_a / bars[pre][3]) if pre_a else None,
                "log 9:30 Open": (op_a / o_s) if op_a else None,
                "log Reaction Close": (rc_a / c_s) if rc_a else None}
        pairs = []
        ks = [k for k, v in cand.items() if v]
        for i in range(len(ks)):
            for j in range(i + 1, len(ks)):
                a_, b_ = cand[ks[i]], cand[ks[j]]
                if abs(a_ / b_ - 1) <= 0.003:
                    pairs.append((ks[i], ks[j], (a_ + b_) / 2))
        if not pairs:
            row.update(status="NOT FILLED", why="no two sources agree on the price scale: " +
                       ", ".join("%s %.4f" % (k, v) for k, v in cand.items() if v))
            continue
        # most-supported scale: the pair agreeing with the most other candidates
        best = max(pairs, key=lambda q: sum(1 for k in ks if abs(cand[k] / q[2] - 1) <= 0.003))
        f = best[2]
        row["scale"] = "%.6f (%s)" % (f, " + ".join(k for k in ks if abs(cand[k] / f - 1) <= 0.003))
        row["candidates"] = "; ".join("%s %.4f" % (k, v) for k, v in cand.items() if v)
        if abs(cand["rehab"] / f - 1) > 0.05:      # split-sized only: the store is not always
                                                     # re-adjusted for later DIVIDENDS (ACN / CAG
                                                     # 2026-11-09 matched OpenD at scale 1.000)
            # the log row's own prices agree with each other but NOT with OpenD's corporate-action
            # factors: the row is on another scale than the actual prices (MNST 2026-08-06: the
            # log holds split-adjusted prices, half the actual). New cells follow the ROW's scale
            # (operator: "same price scale as the existing columns"); reported, not changed.
            row["log_check"] = ("ROW SCALE != ACTUAL (x%.4f): " % (cand["rehab"] / f)) + str(row.get("log_check") or "")
        o_, h_, l_, c_ = (round(v * f, 2) for v in (o_s, h_s, l_s, c_s))
        p_ = round(bars[pre][3] * (cand["log Pre-earn"] if cand["log Pre-earn"] and
                                    abs(cand["log Pre-earn"] / f - 1) <= 0.003 else f), 2)
        row.update(act_pre=p_, act_open=o_, act_low=l_, act_high=h_, act_close=c_)
        chk = []
        for nm, logged, act in (("Pre-earn Close", pre_a, p_), ("9:30 Open", op_a, o_), ("Reaction Close", rc_a, c_)):
            if logged is None or abs(logged - act) / act > 0.003:
                chk.append("%s logged %s vs actual %.2f" % (nm, logged, act))
        _pfx = row["log_check"] if str(row.get("log_check", "")).startswith("ROW SCALE") else ""
        row["log_check"] = _pfx + ("OK" if not chk else "MISMATCH: " + "; ".join(chk))
        vals = {"Low": _cell(pre_a, l_), "High": _cell(pre_a, h_)}
        sp_pre, sp_r = (spy.get(pre) or (None,) * 4)[3], (spy.get(react) or (None,) * 4)[3]
        row.update(spy_pre=sp_pre or "", spy_react=sp_r or "")
        if sp_pre and sp_r:
            vals["SPY Close"] = _cell(sp_pre, sp_r)
        for h, v in vals.items():
            if v is not None and (force or have[h] in (None, "")):
                sh.cell(r, COL[h]).value = v
        miss = [h for h in ("Low", "High", "SPY Close") if sh.cell(r, COL[h]).value in (None, "")]
        row.update(status="FILLED" if not miss else "PARTIAL",
                   why="" if not miss else "no SPY bar for %s / %s" % (pre, react))
    style_sheet(ws)
    if ARCHIVE_SHEET in wb.sheetnames:
        aws = wb[ARCHIVE_SHEET]
        for (r, c) in range_check_ws(aws):
            aws.cell(r, c).fill = PatternFill("solid", fgColor=CHECK_FILL)
    if report:
        with open(report, "w", newline="", encoding="utf-8") as fh:
            w = _csv.DictWriter(fh, fieldnames=list(rep[0].keys()))
            w.writeheader(); w.writerows(rep)
    cnt = {}
    for x in rep:
        cnt[x["status"]] = cnt.get(x["status"], 0) + 1
    print("fill-new-columns: " + "  ".join("%s %d" % kv for kv in sorted(cnt.items())))
    for x in rep:
        if x["status"] in ("NOT FILLED", "PARTIAL"):
            print("  %-10s %s %s %s %s: %s" % (x["status"], x["sheet"], x["date"], x["session"], x["symbol"], x["why"]))
    mm = [x for x in rep if str(x["log_check"]).startswith("MISMATCH")]
    print("log cross-check: %d row(s) where the log's own Pre-earn / Open / Close disagree with the "
          "actual price by > 0.3%% (listed in the report; the log's cells are NOT changed)" % len(mm))
    if dry_run:
        print("(--dry-run: nothing saved)")
    else:
        wb.save(master)
        print("saved %s" % master)
    return rep


def selftest():
    """SYNTHETIC, temp folder only (gated - never the real log): new columns end to end."""
    import tempfile
    fails = []

    def ck(ok, what):
        print(("  [ok]   " if ok else "  [FAIL] ") + what)
        if not ok:
            fails.append(what)
    ev = {"date": "2026-11-03", "session": "AMC", "symbol": "TST"}
    k = {"2026-11-03": (99.0, 100.0, 101.0, 98.0), "2026-11-04": (104.0, 103.0, 106.0, 102.5),
         "2026-11-05": (103.0, 101.0, 104.0, 100.0)}
    spy = {"2026-11-03": (700.0, 700.0, 702.0, 698.0), "2026-11-04": (705.0, 707.0, 709.0, 704.0)}
    row = compute_row(ev, k, spy)
    ck(len(row) == len(HEADERS) == 10, "row has the 10 columns in HEADERS order")
    v = dict(zip(HEADERS, row))
    ck(v["Low"] == "102.50  (+2.50%)" and v["High"] == "106.00  (+6.00%)", "Low / High = reaction-day range, %% vs Pre-earn (%s / %s)" % (v["Low"], v["High"]))
    ck(v["SPY Close"] == "707.00  (+1.00%)", "SPY Close %% vs SPY on the pre-earn day (%s)" % v["SPY Close"])
    ck(v["Reaction Close"] == "103.00  (+3.00%)" and v["2nd-day Close"] == "101.00  (+1.00%)", "old columns unchanged")
    half = {d: tuple(x / 2 for x in t) for d, t in k.items()}          # a split since the reaction day
    v2 = dict(zip(HEADERS, compute_row(ev, half, spy, pre_logged=100.0)))
    ck(v2["Low"] == "102.50  (+2.50%)" and v2["High"] == "106.00  (+6.00%)", "late fill on a split-adjusted fetch -> the ROW's scale (%s)" % v2["Low"])
    ck(dict(zip(HEADERS, compute_row({"date": "2026-11-05", "session": "AMC", "symbol": "TST"}, k, spy)))["Low"] is None,
       "reaction day not in the bars -> blank, nothing guessed")
    tmp = Path(tempfile.mkdtemp(prefix="earnlog_selftest_"))
    m = tmp / "log.xlsx"
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = SHEET
    ws.append(OLD_HEADERS_7); ws.append(["2026-11-03", "AMC", "TST", 100.0, "104.00  (+4.00%)", "103.00  (+3.00%)", "101.00  (+1.00%)"])
    ws.cell(2, 6).font = Font(color=UP)
    aw = wb.create_sheet(ARCHIVE_SHEET); aw.append(OLD_HEADERS_7); aw.append(["2026-06-11", "AMC", "OLD", 50.0, "49.00  (-2.00%)", "48.00  (-4.00%)", "47.00  (-6.00%)"])
    wb.save(m)
    wb2, ws2 = open_book(m)
    ck([c.value for c in ws2[1]] == HEADERS and [c.value for c in wb2[ARCHIVE_SHEET][1]] == HEADERS, "both sheets migrated to the 10 columns")
    r2 = [c.value for c in ws2[2]]
    ck(r2[COL["Reaction Close"] - 1] == "103.00  (+3.00%)" and r2[COL["2nd-day Close"] - 1] == "101.00  (+1.00%)"
       and r2[COL["Low"] - 1] is None, "migration moves every value BY NAME, new cells blank")
    ck(ws2.cell(2, COL["Reaction Close"]).font.color.rgb.endswith(UP), "cell style moves with its value")
    ws2.cell(2, COL["Low"]).value = "104.50  (+4.50%)"                 # Low above the 9:30 Open
    ws2.cell(2, COL["High"]).value = "102.00  (+2.00%)"                # High below the close
    bad = range_check_ws(ws2)
    ck((2, COL["Low"]) in bad and (2, COL["High"]) in bad, "range check flags Low > Open and Close > High")
    shutil.rmtree(tmp, ignore_errors=True)
    print("SELFTEST %s - %d failed" % ("PASSED" if not fails else "FAILED", len(fails)))
    return 0 if not fails else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="Auto post-earnings price logger")
    ap.add_argument("--master", default=str(MASTER))
    ap.add_argument("--watchlist", default=str(WATCHLIST))
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--loop", action="store_true", help="daily ~16:15 NY")
    ap.add_argument("--simulate", action="store_true",
                    help="OFFLINE synthetic prices - NOT real data (gated)")
    ap.add_argument("--fill-new-columns", action="store_true",
                    help="fill Low / High / SPY Close on every past row (both sheets)")
    ap.add_argument("--dry-run", action="store_true", help="with --fill-new-columns: do not save")
    ap.add_argument("--report", help="with --fill-new-columns: per-row CSV report")
    ap.add_argument("--force", action="store_true", help="with --fill-new-columns: overwrite filled cells")
    ap.add_argument("--selftest", action="store_true", help="synthetic tests in a temp folder")
    a = ap.parse_args(argv)
    master, wl = Path(a.master), Path(a.watchlist)
    if a.selftest:
        return selftest()
    if a.fill_new_columns:
        fill_new_columns(master, dry_run=a.dry_run, report=a.report, force=a.force)
        return 0
    if a.loop:
        _lock = _single_instance_or_exit()          # keep ref = keep lock
        print("daily loop armed: fires ~16:15 NY, CATCHES UP missed days on "
              "start, retries every 30 min on failure. Ctrl-C to stop.")
        RETRY_MIN = 30
        next_try = 0.0                              # monotonic gate for retries
        attempts = 0                                # per-due-day attempt count
        while True:
            n = ny_now()
            due = _due_day(n)
            last = _last_success()
            # CATCH-UP WINDOW (operator 2026-08-05): a run for a PRIOR session
            # (due < today) waits until 11:00 NY - never at the 09:30 open.
            # A same-day run (due == today, only possible at/after 16:15) is
            # never delayed by this gate.
            if (due < n.strftime("%Y-%m-%d")
                    and (n.hour, n.minute) < CATCHUP_EARLIEST):
                time.sleep(60)
                continue
            if (last is None or last < due) and time.monotonic() >= next_try:
                print("[%s NY] run due (last logged: %s, due: %s)"
                      % (n.strftime("%Y-%m-%d %H:%M"), last or "never", due))
                try:
                    res = run_once(master, wl, a.simulate)
                    bad = res["failed"] + res["missing"] + res["late"]
                    if not bad:
                        _mark_success(due)
                        next_try, attempts = 0.0, 0
                    else:
                        attempts += 1
                        if attempts >= MAX_ATTEMPTS:
                            # give up on TODAY (state advances so tomorrow's
                            # run still fires) but say so LOUDLY + Telegram.
                            # Unfilled rows auto-retry next run anyway - rows
                            # are only skipped once COMPLETE.
                            msg = ("earnings_prices GAVE UP after %d attempts "
                                   "(%s). Master log STILL INCOMPLETE:\n%s"
                                   % (attempts, due, "\n".join(bad[:20])))
                            print("!! " + msg.replace("\n", "\n!! "))
                            if not a.simulate:
                                send_telegram(msg)
                            _mark_success(due)
                            next_try, attempts = 0.0, 0
                        else:
                            print("!! run INCOMPLETE (%d problem(s)) - day NOT "
                                  "marked done; retry %d/%d in %d min"
                                  % (len(bad), attempts, MAX_ATTEMPTS,
                                     RETRY_MIN))
                            next_try = time.monotonic() + RETRY_MIN * 60
                except PermissionError as e:
                    attempts += 1
                    print("!! SAVE BLOCKED - the master xlsx is OPEN in "
                          "Excel/LibreOffice. CLOSE IT WITHOUT SAVING (the "
                          "app's buffer is OLDER than disk - saving it would "
                          "wipe fresh rows). Attempt %d/%d; retry in %d min. "
                          "(%s)" % (attempts, MAX_ATTEMPTS, RETRY_MIN, e))
                    if attempts >= MAX_ATTEMPTS:
                        if not a.simulate:
                            send_telegram(
                                "earnings_prices: SAVE BLOCKED %d times - "
                                "_MASTER_earnings_log.xlsx is OPEN on the desktop. Close it "
                                "WITHOUT saving or day %s stays unwritten. "
                                "Still retrying every %d min."
                                % (attempts, due, RETRY_MIN))
                        attempts = 0          # keep nagging every ~4h
                    next_try = time.monotonic() + RETRY_MIN * 60
                except Exception as e:
                    attempts += 1
                    print("!! run FAILED (%s: %s) - attempt %d/%d, retrying "
                          "in %d min" % (type(e).__name__, e, attempts,
                                         MAX_ATTEMPTS, RETRY_MIN))
                    if attempts >= MAX_ATTEMPTS:
                        if not a.simulate:
                            send_telegram(
                                "earnings_prices: run CRASHED %d times on %s "
                                "(%s: %s). Master log not updating - needs a "
                                "look." % (attempts, due, type(e).__name__, e))
                        attempts = 0
                    next_try = time.monotonic() + RETRY_MIN * 60
            time.sleep(60)
    else:
        res = run_once(master, wl, a.simulate)
        return 1 if (res["failed"] or res["missing"] or res["late"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
