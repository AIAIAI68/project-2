# moomoo-2-CONTEXT.md — Project 2 (Post-Earnings Intelligence) — State & Handoff
*Last updated: 2026-06-13. Companion to CLAUDE.md (Part L). Read this first for
Project 2 work.*

---

## 0. HONEST STATUS

Project 2 **runs end-to-end and produces a complete report**, but it does **not
yet meet the valuation-substance bar Low Song set** (see §6). The data plumbing,
technicals, and options legs work. The **FUNDAMENTAL VALUATION is the unsolved
core problem** — see §7, which Low Song explicitly asked to be written down.

Everything edited this session is on disk but was **NOT compile/run-tested by
Claude** (Claude's sandbox has no OpenD, no internet, and a flaky mount).
Verification is on Low Song's machine via run → paste → fix.

UPDATE: the 1f analyst layer was confirmed **WORKING** on a live ADBE run
(12 Buy / 23 Hold / 3 Sell; BEAR $190 / BASE $255 / BULL $487; EPS revisions
RAISED $26.36→$27.36) — so §8 was a non-issue, yfinance analyst data is fine.
**The real, still-unsolved gap is the VALUATION CALCULATION itself (§7).**

---

## FOR FABLE 5 / NEXT BUILDER — START HERE (the one thing that matters)

Low Song's verdict: the visible improvements (Yahoo technicals, analyst consensus
+ scenario range) are good — **but the actual VALUATION CALCULATION is missing.**
The report *borrows* analyst targets and prints *crude proxies* (Graham/PE15,
trailing-P/E comps, reverse-DCF). It never **computes its own fair value with the
method that fits the business.**

Concrete example — ADBE (software, live run 2026-06-13, spot ≈ $204):
- Graham $105.87 (asset-light → meaningless), PE15 $262.21 (arbitrary),
  "CONSERVATIVE FV" $156.44 (−23%, *misleading* — P/E read 11.67 so the
  growth-flag didn't trip and it printed as if real).
- Comps: UNAVAILABLE (auto-peers returned nothing).
- Reverse-DCF: *did* give a real signal — "market pricing ~−12%/yr FCF growth",
  i.e. Adobe is priced for **terminal decline** (AI-disruption fear quantified;
  EV/FCF only 8.3×). Useful — but it's the *implied* growth, not a forward FV.
- 1f analyst BASE $255 — but that's *borrowed*, not computed.

**What's missing: a forward, sector-right valuation that says "ADBE is worth $X
if FCF grows Y%."** For software that's a 2-stage **DCF on FCF** (Adobe gushes
~$9.85B FCF), and/or **forward P/E** (forward EPS × software multiple), and/or
**EV/Sales** — producing an intrinsic value to compare to price and to anchor the
bull/base/bear scenarios with *our own* numbers. Same idea, sector-routed, for
every business type (§7 mapping).

**TASK #1: build the sector→method valuation ENGINE (§7, path A) — every name
gets a COMPUTED fair value via the right method, not a borrowed target or a
one-size proxy.** That is the substance the report still lacks.

---

## 1. WHAT PROJECT 2 IS

A per-symbol post-earnings intelligence report. Pipeline:
SEC 8-K + news sentiment + fundamentals/fair-value → technical studies →
option-chain vol surface → gated SHORT/LONG recommendation.
Output: `C:\kimi\post earning report\<yymmdd>-<session>-<sym>.txt` + `_predictions.csv`.

Usage: `python moomoo-2-earnings_intel.py SYMBOL --amc|--bmo`

---

## 2. FILE INVENTORY

| File | Role | Touched this session? |
|---|---|---|
| `moomoo-2-earnings_intel.py` | CORE engine (the report) | **YES — heavily edited** |
| `moomoo-2-peers.json` | curated peer override for comps | created |
| `moomoo-2-data_probe.py` | one-off probe of OpenD fields + SEC tags | created |
| `moomoo-2-scheduler.py` | runs watchlist daily 08:30 NY + Telegram | **NOT reviewed** |
| `moomoo-2-prerun_alert.py` | pre-run Telegram alert 07:30 NY | **NOT reviewed** |
| `moomoo-2-watchlist.json` | symbols for scheduled runs | unchanged |
| `moomoo-2-telegram.json` | shared Telegram config | unchanged |
| `moomoo_tv_webhook_server.py` | TradingView webhook receiver | **RETIRED** for report (see §5) |
| `moomoo-2-yf_diag.py`, `moomoo-2-datafix.py` | Sonnet-era debug scripts | non-canonical; ignore |

---

## 3. REPORT STRUCTURE (as currently coded)

- **STEP 1 — fundamentals & valuation**
  - 1a SEC 8-K (EPS/revenue, official) · 1c news sentiment (Google News RSS) ·
    1d fundamentals (OpenD: price, EPS, book/sh, P/E, shares, mktcap)
  - 1e fair value (Graham Number + PE15) — labelled "value floor", auto-flags as
    not-meaningful on growth multiples (P/E > 25)
  - 1e-2 **trading comps** — peer median P/E × EPS; peers auto-derived from
    OpenD industry plate, `moomoo-2-peers.json` is an override. Tagged
    `[curated]` / `[auto-industry]`.
  - 1e-3 **reverse DCF** — implied FCF growth from SEC FCF + EV; guarded
    "NOT MEANINGFUL" when EV/FCF > 60 (cyclicals/banks/homebuilders)
  - 1f **analyst consensus & scenario range** (NEW) — yfinance targets →
    BEAR/BASE/BULL (low/median/high) + Buy/Hold/Sell + next-FY EPS revision trend
- **STEP 2 — technical studies (Yahoo/yfinance)** — MA50, Bollinger, RVI, MACD,
  ADX+DI, Shinohara (AR/BR), Ichimoku, COG → BULL/BEAR/NEUTRAL vote for
  daily / weekly / SPY-daily
- **STEP 3 — option chain & vol (OpenD)** — ATM IV per expiry + put-call skew
- **STEP 4 — recommendation** — alignment count, SHORT TERM (sentiment/8-K),
  LONG TERM (FV anchor priority: **analyst median > comps > value-floor**, gated
  on weekly trend agreement)

---

## 4. DATA SOURCES (all free)

- **OpenD (futu, 127.0.0.1:11111):** spot, P/E, P/B, mktcap, EBITDA, option
  chain/IV, and industry plate (`get_owner_plate`/`get_plate_stock`) for auto-peers.
- **SEC EDGAR:** 8-K filings + XBRL company-facts (`data.sec.gov/api/xbrl/...`)
  for FCF (OCF−CapEx), debt, cash, book value.
- **yfinance (Yahoo):** technical OHLCV (Step 2 studies) + analyst targets /
  ratings / EPS-revision trend (1f).
- **TradingView: RETIRED** for the report — per-symbol alert maintenance is
  impractical at 28 symbols/day. (Webhook server file kept but unused.)

---

## 5. WHAT CHANGED THIS SESSION (2026-06-13) — all in `moomoo-2-earnings_intel.py`

1. **Step 2 rebuilt: TradingView → Yahoo.** `read_tv_signals` (which read a
   nonexistent `tv_signals.json` and was always 0/3) replaced by
   `analyze_technicals()` computing 8 studies from yfinance OHLCV. Self-contained,
   any symbol, no alerts. (Shinohara is the AR/BR variant — may not match Low
   Song's Yahoo chart values; flagged.)
2. **Fair value (1e)** — value-floor labeling so Graham/PE15 stops printing a
   misleading edge on growth names.
3. **Trading comps (1e-2)** — `trading_comps` + `fetch_peer_pes` +
   `auto_peers` (OpenD industry). Peer source tagged.
4. **Reverse DCF (1e-3)** — `fetch_sec_financials` + `reverse_dcf`; guards out
   low/cyclical-FCF names.
5. **Analyst consensus + scenario range (1f)** — `fetch_analyst` (yfinance) +
   the recommendation now anchors LONG TERM on the analyst median.

No math/protocol tool of Project 1 was touched.

---

## 6. THE STANDARD LOW SONG SET (the acceptance bar)

An acceptable post-earnings report MUST have substance, not a single number:
- **Verified, specific inputs** — actual EPS, revenue, margins, book value,
  guidance — never a generic placeholder or one blunt multiple.
- **The RIGHT method for the business** — P/B for homebuilders/financials,
  forward-P/E + EV/Sales for software, FFO for REITs, DDM for utilities. A
  wrong-method number is WORSE than none.
- **Cross-checked lenses** — fundamentals, analyst consensus *and its revision
  direction*, technicals, options/IV — and where they disagree, say why.
- **Scenario range (bull/base/bear)** with the macro/business lever named — a
  range, not a false-precision point.
- **Honest conclusion + triggers** — including "no edge, wait" when true.
- **Confidence on each claim; "I don't know" when unknown** — never fabricated.

Reference example produced manually for LEN (2026-06-13):
book ≈ $90 (trades ~1.0× book); BEAR ~$80 / BASE ~$93 / BULL ~$130; macro lever =
mortgage rates; analyst median $115 (being CUT, $127→$115); conclusion: fairly
valued cyclical at a trough, no short-term edge, long-term rate-gated → watch-and-wait.

---

## 7. OPEN PROBLEM — VALUATION CALCULATION  (write-up Low Song requested)

**The core problem:** there is no single valuation method that fits all
businesses, and doing it *right* is gated by data and judgment a free, automated,
28-symbol/day script cannot fully provide. Concretely:

1. **Method-fit.** Each sector needs its own method:
   - Homebuilders / cyclicals → **P/B vs own history + peers**, EV/EBITDA on
     *normalized* (mid-cycle) earnings. Trailing P/E is a peak/trough trap.
   - Banks / insurers → **P/B, P/TBV, ROE-justified P/B.** No clean FCF → DCF invalid.
   - Software / growth → **forward P/E, EV/Sales, PEG.** Asset-light → book
     meaningless; high growth → 15× cap absurd (this is the CASY −76% bug).
   - REITs → **P/FFO, P/AFFO.** Depreciation makes P/E garbage.
   - Utilities → **dividend yield / DDM, P/B (rate base).**
   - Energy → **EV/EBITDA, P/CF, reserve NAV.**
   - Biotech (pre-revenue) → **none** — trade on catalysts, not FV.
   The script currently forces every stock through Graham/PE15 + trailing-P/E
   comps + reverse-DCF, which mislead for growth, financials, and cyclicals.
   (LEN read "16% rich" on trailing-P/E comps when P/B said fairly valued.)

2. **Sector classification not yet built.** The right fix is to detect sector
   (SEC SIC code — present in `data.sec.gov/submissions/CIK<cik>.json` as
   `sicDescription`/`sic`) and ROUTE to the correct method. Designed (§ mapping
   above) but NOT implemented.

3. **Forward inputs are not cleanly free.** Forward EPS/revenue/growth — needed
   for forward P/E, PEG, DCF — and analyst estimates come from yfinance, which is
   **version-dependent and flaky** (see §8). A robust feed is paid (Bigdata,
   FMP, etc.).

4. **The qualitative layer cannot be automated for free.** Management GUIDANCE
   interpretation, "look-through-the-cycle" earnings normalization, and the
   VARIANT PERCEPTION / macro-lever (rates for homebuilders, AI/Firefly for
   Adobe) are what gave the manual LEN report its substance — but they came from
   **Claude doing per-name web research + reasoning**, NOT from the local script.
   The script cannot replicate this for 28 names for free.

**The gap, stated plainly:** the script can automate ~80% (verified *trailing*
fundamentals + analyst consensus *if yfinance cooperates* + scenario range from
targets + technicals + options + a synthesized conclusion). The remaining ~20%
(sector judgment, guidance, variant perception, macro lever) — which is exactly
what makes a report worth reading — is the hard, non-automatable part. Closing
that gap fully requires either a paid data/research API or a per-name AI/web pass.

**Resolution paths (pick per appetite):**
- **A. Build SEC-SIC sector→method routing** (gets the right multiple per
  sector). Buildable now, no new data. ~80% solution. *Recommended next.*
- **B. Lean on analyst consensus as the sector-appropriate FV** (analysts already
  used the right method). Implemented as 1f, but **blocked by yfinance
  reliability (§8)**; a paid analyst feed makes it robust.
- **C. Per-name qualitative enrichment** (guidance, variant perception, macro)
  via an on-demand AI/web pass — the only route to full substance, not
  automatable free at scale.
- **D. Accept the split:** automated script = quantitative scaffold; a per-name
  AI pass adds the qualitative depth on the handful of names that matter.

---

## 8. yfinance analyst endpoints — CONFIRMED WORKING (was a worry, now resolved)

The 1f analyst section + scenario range depends on yfinance's
`analyst_price_targets` and `eps_trend`. These were **confirmed working** on the
live ADBE run (1f populated fully). Kept here only as a fallback diagnostic: if
1f ever shows `UNAVAILABLE` on another name, the cause is an older yfinance
lacking those endpoints —

Diagnose / fix on Low Song's machine:
```
findstr /C:"fetch_analyst" moomoo-2-earnings_intel.py     # confirms the new code is present
py -m pip install -U yfinance                              # get a recent version
python -c "import yfinance as yf; print(yf.__version__); print(yf.Ticker('ADBE').analyst_price_targets)"
```
- Prints a dict (low/high/median) → 1f will populate; re-run the report.
- Errors / empty → this yfinance build lacks the endpoint → analyst data needs a
  different source (paid API), or fall back to resolution path A (SEC-SIC routing).

---

## 9. NEXT STEPS / HANDOFF

1. Resolve §8 (yfinance version) — fastest unblock for 1f.
2. Build §7-A: SEC-SIC sector→method routing (the real valuation fix).
3. Review the untouched orchestration: `moomoo-2-scheduler.py`,
   `moomoo-2-prerun_alert.py`.
4. Confirm Step 2 Shinohara variant matches Low Song's Yahoo chart, or adjust.
5. Verify everything with `py -m py_compile moomoo-2-earnings_intel.py` and a
   live `ADBE`/`CASY` run; the engine is unverified by Claude.

*Not financial advice — operational handoff doc.*

---

## 10. 2026-07-18 — MASTER XLSX LOGGER HARDENED (auto-update + auto-flush, permanent)

Operator: "_MASTER_earnings_log.xlsx never updates automatically; reported
symbols must flush out periodically; I don't want to interfere." Root causes
found: (1) the `MoomooP2Prices` task was never registered (the .bat existed,
nothing launched it); (2) the old `--loop` DIED unhandled on the first save
while the xlsx was open in Excel/LibreOffice (PermissionError); (3) laptop off
at 16:15 NY = day silently skipped, no catch-up; (4) no flush logic existed.

Fixes in `moomoo-2-earnings_prices.py` (all tested offline via `--simulate`
on a scratch master + scratch watchlist):
- **CATCH-UP loop**: `moomoo-2-prices_state.json` stores the last successfully
  logged trading day; `_due_day()` computes what should be logged by now
  (today after 16:15 NY, else previous trading day - holiday-aware, verified
  for the Jul-4 weekend). Missed day -> runs at next boot/any minute.
- **Save-fail tolerant**: PermissionError (file open) -> LOUD "CLOSE IT" +
  retry every 30 min; any other error same; the loop NEVER dies.
- **Single instance**: localhost socket lock port 51295; second --loop exits.
- **AUTO-FLUSH**: rows fully price-filled AND older than 7 days
  (`ARCHIVE_AFTER_DAYS`) move to an `archive` sheet in the same workbook;
  archived keys are excluded from re-add AND from OpenD refetch (quota).
- `_key()` date-normalized (LibreOffice re-saves turn text dates into real
  datetimes; raw str() keys would have duplicated rows).
Watchdog: `moomoo-watchdog.bat` list now = P1Hermes, P1Alert, Scheduler,
P4Catalyst, **P2Prices** (dead MoomooP1vCDF entry removed).

Verified in-sandbox: 3-run cycle (fill -> flush 6 -> idempotent, archived
never re-added), `_due_day` 5 cases incl. holiday, double-lock refused,
py_compile -W error::SyntaxWarning clean. HOST steps for operator: py_compile,
register `schtasks /create /tn "MoomooP2Prices" /tr
"C:\kimi\moomoo-2-earnings_prices.bat" /sc ONLOGON /delay 0001:00 /f`, then
`schtasks /run /tn "MoomooP2Prices"`, keep the xlsx CLOSED.

---

## 11. 2026-08-03 — RECONCILE GATE: "every reporting symbol registers promptly, once and for all"

Operator found blank/missing rows again (thought LII 07-28 was missing — it is
present, keyed by EARNINGS DATE 2026-07-29 BMO, cutoff 07-28 is the P1 folder
name). The REAL gaps: AAPL/AMZN (07-30 AMC) + ABBV/AN (07-31 BMO) rows fully
blank, AWK missing 2nd-day, plus a phantom empty `2026-07-31 AMC MNST` dup row.

**Root cause (three stacked holes, same class as the 2026-07-21 girsanov one):**
(1) the .bat had NO output redirect — every `price fetch FAILED` line went to an
invisible ONLOGON console; (2) `run_once` marked the whole day success even when
individual symbols failed; (3) nothing ever checked the sheet for completeness.
Plus: a LibreOffice `.~lock._MASTER_earnings_log.xlsx#` from 07-30 19:53 shows
the xlsx was open in LibreOffice (the known save-blocker), and hermes_state
carried MNST under TWO dates (07-30 + 07-31 TE dup-date leak).

**Fixes in `moomoo-2-earnings_prices.py`:**
- `reconcile(ws, events, arch, due)` — after every run, every tracked event that
  has reported must have its row; every settled cell (pre-earn/open/reaction
  once reaction day settled; 2nd-day once settled) must be filled. Violations
  listed LOUDLY; `--once` exits 1.
- per-symbol fetch failure = run failure: loop retries every 30 min, cap
  `MAX_ATTEMPTS = 8`, then gives up LOUDLY for the day + **Telegram**
  (`send_telegram`, shared `moomoo-2-telegram.json`); state still advances so
  tomorrow fires; incomplete rows auto-retry next run regardless.
- DUP-DATE guard in `load_events` (P1 keep-earlier policy, operator 2026-07-07):
  same symbol, two dates <=7 days apart -> keep earliest, drop later loudly;
  `purge_empty_dup_rows` removes an already-written EMPTY later-dup row (filled
  rows never deleted).
- `warn_stale_lock` — LibreOffice lock file next to the master -> loud warning.
- `.bat` now `>> C:\kimi\moomoo-2-prices.log 2>&1` (stdout is ASCII-only).

**Data quarantine:** phantom `MNST_2026-07-31.json` pending + the
`earning1\2026-07-31\MNST` cutoff folder -> `_archive\rejected_samples\
2026-08-03_MNST_dupdate\` (WHY.txt inside). Without this, `--resolve-due` would
have graded a phantom event into `earnings_master.csv` after Aug 4. The real
07-30 campaign is untouched. hermes_state still holds the stale MNST_2026-07-31
entry (campaign over, harmless — the logger drops it each run).

**Tested in-sandbox:** py_compile `-W error::SyntaxWarning` clean; full
`--simulate` pipeline on a COPY of the real master (MNST dup dropped, empty dup
row removed, 43 blanks filled synthetic, reconcile OK, exit 0); live negative
path without futu (43 fetch FAILs -> exit 1, reconcile names AAPL/AMZN/ABBV/AN/
AWK exactly). NOT testable in-sandbox: real OpenD fetch, Telegram send, host
py_compile (authoritative — operator runs it).

**2026-08-05 addendum — LIVE-CONFIRMED + the stale-LibreOffice-view lesson.**
The gate ran live: 08-04 16:15 NY run filled everything owed + REMOVED the
phantom MNST 07-31 row; 08-05 06:22 NY boot catch-up filled due-day 08-04
(CAT/EXPD/KMB/MCD/PEG/TSN etc.), state advanced. Operator then reported
"completely failed" from a screenshot showing the OLD sheet — his LibreOffice
window had the xlsx open since 08-04 03:03 (lock file present, undeletable =
app live) and was showing a 2-day-old buffer while DISK was already correct.
LESSON: verify complaints against DISK, and warn loudly: closing that window
must be WITHOUT saving (saving the stale buffer would overwrite fresh rows).
Two more layers added the same session: (1) PermissionError/crash retry paths
now COUNT attempts too - at cap 8 a Telegram fires ("close the xlsx WITHOUT
saving" / "run CRASHED") and retries continue, day never falsely marked done;
(2) operator-independent COWORK HEARTBEAT `master-earnings-log-heartbeat`:
read-only check of prices_state vs the last completed NYSE session, one quiet
line when on time, loud report + log tail in chat when stale. It runs even if
every host scheduler is dead. RETIMED 2026-08-05 to 23:00 SGT (~10/11am NY,
inside the operator's power window, after the morning catch-up) - the original
05:00 SGT slot fell outside laptop hours and would have fired late at boot.

**OPERATING WINDOW (operator, 2026-08-05: "ok is a deal, until 16.25"):**
laptop powered 09:30 - 16:25 NY. The 16:15 NY slot therefore FIRES SAME-DAY
(run takes ~2-5 min); the catch-up for the previous session is GATED TO
11:00 NY (`CATCHUP_EARLIEST`, operator: "i prefer 11.00am than 9.31-9.40" -
no fetching at the open while he is trading). Rhythm: 11:00 NY = yesterday
logged; 16:15 NY = today logged; a failing 11:00 run retries every 30 min and
Telegrams its give-up ~15:00 NY, still inside the window. The 16:15 same-day
run is NEVER delayed by the gate. Keep the xlsx CLOSED around 16:15-16:25;
any LibreOffice window older than the last run must be closed WITHOUT saving.

## 2026-09-10 - the DUP-DATE guard was deleting real events (FIXED)

OPERATOR: "some symbols are missing and other there is double reporting ...
resolve the issues of missing once and for all".

FROM P2'S OWN LOG, every run since 2026-09-08:
    ! DELL DUP-DATE 2026-09-01,2026-09-03 -> keep 2026-09-01, drop 2026-09-03
DELL reported on 09-03. earning1\2026-09-03\DELL holds the full capture and
charm table. The keep-EARLIEST policy threw away the real print and kept a
stale scrape - and did the same to CASY, CPRT and PANW. That is the entire
"missing symbols" complaint, and it was P2, not the scheduler: the scheduler
fired on time every day.

NEW ORDER OF AUTHORITY. Keeping a duplicate row is recoverable; deleting a real
event is not, so the guard now refuses to delete unless it can show its work.
  1. moomoo-2-confirmed_events.json - an event listed there is never dropped
  2. else the date whose overnight reaction stands out most against its own
     21-day median wins, read from the cached earning1\_klines daily bars
     (AMC -> next session, BMO -> same session). RULE 0: nothing modelled
  3. else - klines silent, winner under 2.0x its own median, or under 2x the
     runner-up - KEEP BOTH and print AMBIGUOUS

REGRESSION, offline against the live klines, 23 real dup clusters:
16 resolved, 18 dummy rows dropped, 7 kept for review, 0 real events lost.

TWO ENVIRONMENT FAULTS FOUND IN THE SAME PASS, both outside the code:
  * OpenD was refusing connections - 709 consecutive WSAECONNREFUSED on
    2026-09-10 - so no price could be fetched at all
  * a stale LibreOffice lock, .~lock._MASTER_earnings_log.xlsx#, made the
    2026-09-09 runs abort before any fetch
The master xlsx had therefore not been written since 2026-09-08, which is why
AVAV never appeared anywhere in the P2 log after it was added to hermes_state
on 09-09.

STALE DOC CORRECTED: the module docstring claimed the event source was "every
hermes_state*.json (main + backups)". The code reads the LIVE state only.
