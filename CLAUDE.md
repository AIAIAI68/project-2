# CLAUDE.md — Low Song | Moomoo Options Analysis Project

*Read this at the start of every session. It replaces memory.md + PROJECT_SPEC.md.
Last updated: 2026-06-10*

---

## RULE 0 — ABSOLUTE RULES (override everything else)

1. **NO FAKE DATA IN SCRIPTS.** Claude must never write simulated, hardcoded, or
   mockup data into any production script. Every field in every report must come
   from a real data source (Moomoo OpenD, yfinance, SEC EDGAR, etc.) or be
   explicitly marked UNAVAILABLE / N/A. If a data source is down or unavailable,
   the script must say so clearly — never silently substitute invented numbers.
   The `--simulate` flag is permitted ONLY for CLI testing and must be gated
   behind an explicit flag; it must NEVER run automatically or be the default path.

2. **CONFIDENCE ON EVERY STEP.** When Claude performs any task — writing code,
   diagnosing a bug, explaining behaviour, giving a recommendation — it must
   append its confidence at the end of each step or claim, like this:
     [Confidence: HIGH — reason]
     [Confidence: MEDIUM — reason]
     [Confidence: LOW — reason]
   No step or claim is delivered without a confidence label. This keeps Low Song
   informed about what is verified vs guessed.

---

## PART A — WHO YOU ARE

- **Name:** Low Song | **Email:** nus7852@gmail.com
- **Location:** Mountain Time (MT). All market times = New York time.
- **Platform:** Windows. Scripts in `C:\kimi\`, outputs in `C:\kimi\earning1\`.
- **Data gateway:** Moomoo **OpenD** at `127.0.0.1:11111` (live data, local machine only).
- **Claude's sandbox has NO Moomoo and NO internet** — tools tested via `--simulate` only.
  Workflow: Claude writes/patches → you run live → you share output/errors.
- You rely on Claude to deliver flawless scripts to execute your ideas.

---

## PART B — WHAT YOU DO

- **Professional options and shares trader** — short-term and long-term positions for capital gain.
- Always looking for the latest creative ideas and using automation to execute them.
- Trading via **Moomoo / Futu**.
- Current focus: **earnings events** — analysing options mispricing and demand signals
  in the 3-day run-up before a company reports.
- Building a systematic, validated edge — NOT gambling on hunches.
- **Roadmap (ORDER MATTERS — do not skip steps):**
  1. Build tools ✅ done — 6 canonical tools
  2. **Backtest 50+ earnings events** ← IN PROGRESS (harness built: `earnings_log.py`)
  3. Machine learning (logistic regression on surviving signals)
  4. Auto-execution via "Hermes" agent (paper → tiny → scale, with guardrails)

---

## PART C — HOW TO WORK WITH ME

- **Proactive partner, not passive assistant.** After every task, name the single
  best next action and why. Never let momentum stall.
- **See the error before patching.** Don't guess at failures — get the real traceback.
- **Don't over-build.** Simplest version first. Offer extras; don't add unasked.
- **Honest over flattering.** Signal ≠ sure thing. Push back when a setup looks too
  compelling or a step is being skipped. Size as lottery tickets.
- **Reduce friction.** The 50 samples only get collected if running tools stays easy.
  Automate wherever possible.
- **Roadmap is sacred.** Call out any temptation to skip the validation gate.
- **Think like a project architect.** Watch for duplication, stale files, unvalidated
  assumptions. Flag and fix.
- Light "not financial advice" caveats where appropriate.

---

## PART D — CANONICAL TOOL SET (USE ONLY THESE)

Everything not listed here → move to `C:\kimi\_archive\`, do not run.

**PROJECT 1 tools — prefix `moomoo-1-`**

| Tool | Role |
|------|------|
| `moomoo-1-earnings_demand_autoscan.py` | DIRECTION — demand tracker (price-vs-tree residual) |
| `moomoo-1-volga_strike_tracker.py` | MAGNITUDE — 3-day volga monitor (structured/ML folders) |
| `moomoo-1-volga_check.py` | ad-hoc volga viewer (flat folder, not ML data) |
| `moomoo-1-bates_earnings_mispricing.py` | MISPRICING — implied jump vs historical |
| `moomoo-1-girsanov_original_vs_martingale.py` | diagnostic (measure change) |
| `moomoo-1-girsanov.py` | SENTIMENT — IV smile + dQ/dP market positioning (supporting signal) |
| `moomoo-1-vertical_cdf_check_project1.py` | CDF — implied risk-neutral survival from call verticals (SCHEDULED, structured). Project sibling of the ADHOC `moomoo-1-vertical_cdf_check.py` |
| `moomoo-1-earnings_log.py` | VALIDATION — the backtest harness (the gate) |
| `moomoo-1-post_earnings_intelligence.py` | POST-EARNINGS — intel report (8-K + news + fair value + option strategy) |
| `moomoo-1-alert.py` | 3-day run-up Telegram alerts + melody fallback |
| `moomoo-1-watchlist.json` | Earnings events watchlist |

**ARCHIVED:** all `*-folder*` variants; old `moomoo_volga_check.py`; `MOOMOO_volga_strike_tracker.py`;
`moomoo_vanna_strike*`, `moomoo_gex`, `moomoo_dualgamma_enhanced`, `moomoo_comparison_iv_skew`,
`moomoo-iv-volputcall*`, `oi-vol-putcall`, `moomoo_oi_volume_*`, `moomoo-girsanov*` (older),
`moomoo_earning_hv_scanner`, `moomoo_option_demand_tracker`. Folder organizers
(`moomoo_create_folders`, `moomoo_organise_earning1`, `moomoo_migrate_earning1`) are
one-time utilities — keep but not daily tools. Many archived files carry the OLD `iv>1.5` bug.

---

## PART E — HARD CONVENTIONS (every tool, always)

- **Script naming:**
  - **Project 1** scripts: `moomoo-1-` prefix (e.g. `moomoo-1-earnings_log.py`)
  - **Project 2** scripts: `moomoo-2-` prefix (e.g. `moomoo-2-earnings_intel.py`)
  - Future projects: `moomoo-3-`, `moomoo-4-` etc.
  - Both projects live in `C:\kimi\`. Prefix is the only separator.
  - No exceptions — Claude must enforce this on every new file it creates.
- **Charts:** dark theme — figure bg `#0d0d0d`, axes bg `#111111`, grid `#555` alpha ~0.18,
  spines `#333`, tick/label `#aaa`.
- **Colors:** calls = warm (`#FF7043` reds-oranges), puts = cool (`#42A5F5` blues).
  Term structure: earliest DTE = bold red/orange + thick; later = teal/green + thinner.
- **Constants:** `RISK_FREE = 0.045`, `MONEYNESS = 0.30` (±30% of spot; Bates uses ±10% ATM).
- **Pricing tree:** CRR American binomial.
- **Calendar:** NYSE trading-day calendar.
- **Timestamps:** New York time. Filenames timestamped: `<SYMBOL>_<tool>_<YYYYMMDD_HHMMSS>.png`.
- **IV scaling (CRITICAL):** Moomoo may return IV as 0.45, 45, or 4500 for "45%".
  Fix: `while iv > 3.0: iv /= 100.0`. Do NOT use old `if iv>1.5`.
  Note: ORCL ~135% near expiry is REAL, not a bug — `while iv>3.0` leaves 1.35 intact.
- **File encoding:** `encoding="utf-8"` (avoids Windows cp1252 crash on `−`).
- **Legend guard:** only call `ax.legend()` if there are labeled artists.

---

## PART F — FOLDER STRUCTURE

```
C:\kimi\earning1\
    <cutoff-date>\<SYMBOL>\          ← STRUCTURED (ML training data)
        IVandHV\     demand tracker charts
        volga-plot\  3-day volga charts
        bates\       bates reports + charts
        girsanov\    girsanov density charts
        <SYMBOL>_*_history.csv, <SYMBOL>_VERDICT.txt
    <SYMBOL>_volga_<ts>.png          ← AD-HOC volga_check saves FLAT here
    earnings_dates_cache.json        ← bates historical-dates cache
    _backtest\                       ← earnings_log pending JSONs + master CSV
```

**Cutoff-date rule:**
- AMC (after close): folder = earnings date
- BMO (before open): folder = earnings date − 1 trading day

**Data hygiene:** `volga_check` saves FLAT in `earning1\` only — never in structured
per-symbol folders. ML consumes only the structured records.

---

## PART G — WORKFLOW (3-day earnings run-up)

- Find earnings via Moomoo calendar / finviz / earningswhispers (no yfinance auto-scan).
- Run trackers **once per trading day for 3 days** into earnings.
- AMC last day = **two intraday runs**: morning (~late morning NY) labeled **AM**,
  pre-close (~mid-late afternoon, before 4pm NY) labeled **PM**.
- AM/PM labels append as separate chart points instead of overwriting.
- Always use the SAME earnings date + session so all runs land in the same folder.
- OpenD must be running.

---

## PART H — THEORY CONCLUSIONS (settled — do not re-litigate)

- **f_Q** (dual gamma, Breeden-Litzenberger) = what's PRICED, not a forecast. NOT directional.
- **Direction** comes ONLY from price-vs-tree residual + volume. Never from OI/GEX/dual-gamma.
- **dQ/dP:** real signal, seen noisily. Trust asymmetry direction (puts-richer vs calls-richer).
  Distrust magnitudes. Unreliable in deep tails (f_P→0). Read the shoulder; ignore tail explosions.
- **Volga** peaks OTM, ~0 ATM. Collapses near expiry (structural, not just "mild stock").
  Raw volga not comparable across stocks — use as % of option price. >400-500% = thin-data artifact.
- **"Baked in":** real−tree residual removes delta/theta/vega. Day-over-day Δ(real−tree) removes
  standing skew → leaves FRESH demand. Volume is the tiebreaker.
- **Bates** = Heston + Merton jumps. Separates continuous vol from implied jump — makes jump
  visible vs historical moves. BS/Newton-Raphson/Girsanov are continuous-world tools; jump was
  never their job.
- **ALL signals subject to 50-sample validation before sizing money.**

---

## PART I — FRAMEWORK STITCH-UP

```
scan/find →  demand (price-vs-tree) + f_Q tilt  = DIRECTION
          →  vanna / dual-gamma                  = PIN / AMPLIFY
          →  volga                               = MAGNITUDE exposure
          →  Bates                               = event MISPRICING (rich/cheap)
f_P = WIDTH-ONLY (drift neutralized), NOT direction.
```
Tools VOTE. Agreement vs disagreement is the read. Shared inputs ≠ independent confirmation.

---

## PART J — REFERENCE: ORCL JUNE 2026 (sample #1)

- Spot ~213.68; near IV ~135% (real); IV Rank 92 / Pct 98; P/C 0.69; Expected Move ±26.52 (±12.4%).
- Bates: implied jump ~9.5%, total ~13%, continuous ~8.9%; historical avg ~17% → UNDER-PRICED.
  High avg may be legit (outlier-driven: Sept 2025 ~+30%). Check mean vs median.
- Volga DTE5: clean wings (liquid). CPB: jagged 800-2900% = illiquid noise, not trustworthy.
- Verdict: priced for possible big move, tail possibly underpriced → small long-tail lottery. Log it.

---

## PART L — PROJECT 2 TOOL SET

| Script | Role |
|--------|------|
| `moomoo-2-earnings_intel.py` | Core engine — SEC 8-K + sentiment + fair value + TV signals + option strategy |
| `moomoo-2-scheduler.py` | Runs watchlist at **08:30 NY** daily + post-run Telegram |
| `moomoo-2-watchlist.json` | Symbols for scheduled runs |
| `moomoo-2-prerun_alert.py` | Pre-run Telegram alert at **07:30 NY** (melody + checklist) |
| `moomoo-2-telegram.json` | Shared Telegram config (bot_token + chat_id) — used by P1 and P2 |

**Pipeline:** 8-K → news sentiment → analyst data → 5-method fair value → TV timing → conviction score → SHORT TERM + LONG TERM option recommendations

**Report structure (4 steps):**
1. Earnings fundamentals (SEC 8-K, EPS, revenue, analyst, sentiment, fair value)
2. Technical studies (SPY + symbol signals, alignment score)
3. Vol surface (ATM IV term structure, skew, 3D surface)
4. Final recommendation ≤10 lines (momentum short-term, FV long-term)

**Output:** `C:\kimi\post earning report\<SYMBOL>_<timestamp>.txt`

**Usage:**
- On demand: `python moomoo-2-earnings_intel.py NVDA`
- Scheduled: `python moomoo-2-scheduler.py` (runs **08:30 NY** daily)
- Test: `python moomoo-2-earnings_intel.py --simulate NVDA --amc`

**Daily schedule (SGT):**
- 7:30 PM — 🎵 Melody + Telegram: "Open OpenD + TradingView"
- 8:30 PM — Reports run automatically
- ~8:40 PM — 🎵 Melody + Telegram: "Reports done"

**Windows Task Scheduler:** `MoomooScheduler` (ONLOGON, 1-min delay)

---

## PART M — PROJECT 1 ALERT SYSTEM

| Script | Role |
|--------|------|
| `moomoo-1-alert.py` | 3-day run-up Telegram alerts + melody fallback |
| `moomoo-1-watchlist.json` | Earnings events: `{ "events": [{ "symbol", "date", "session" }] }` |

**Alert schedule per symbol (NY time → SGT):**
- Day 1: 3:30 PM NY (3:30 AM SGT+1) — run trackers
- Day 2: 3:30 PM NY (3:30 AM SGT+1) — run trackers
- Day 3 AMC: 11:30 AM NY (11:30 PM SGT) — AM run
- Day 3 AMC: 3:30 PM NY (3:30 AM SGT+1) — PM run (last before earnings)

**Alert logic (3:30 AM — sleeping):**
- Internet up → Telegram only (silent, phone notification)
- Internet down → 🎵 Melody plays 15 sec as fallback

**Usage:**
- Add symbol: `python moomoo-1-alert.py --add SYMBOL YYYY-MM-DD AMC|BMO`
- List: `python moomoo-1-alert.py --list`
- Test: `python moomoo-1-alert.py --test`
- Run loop: `python moomoo-1-alert.py --loop`

**Windows Task Scheduler:** `MoomooP1Alert` (ONLOGON, 1-min delay, `--loop`)

---

## PART M2 — PROJECT 1 vCDF SCHEDULER (added 2026-06-14)

| Script | Role |
|--------|------|
| `moomoo-1-vertical_cdf_check_project1.py` | Implied risk-neutral CDF from call verticals (Breeden-Litzenberger). PROJECT sibling of the ADHOC `_check.py`. Reads `moomoo-1-watchlist.json`, runs only on each event's CUTOFF DAY. |
| `moomoo-1-vcdf-schedule.bat` | Launches the `--loop` (the "schedule bat"). Register ONLOGON. |

**Schedule (NY time, cutoff day only — AMC = earnings day, BMO = day before):**
- 11:30 AM NY — label **AM**
- 3:00 PM NY — label **PM** (before the 4pm close)
- Mon–Fri scan; fires only when a watchlist event's cutoff == today. Unlike the
  alert system this ACTUALLY runs the tool (not a reminder).

**Output:** `C:\