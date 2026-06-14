# Project 2 — Post-Earnings Intelligence

Post-earnings analysis engine: SEC 8-K + news sentiment + 5-method fair value +
TradingView signals -> short-term & long-term option recommendations. USA market.
Data via Moomoo **OpenD** (127.0.0.1:11111) + SEC EDGAR. Not financial advice.

## Files
- `moomoo-2-earnings_intel.py` — core engine (8-K, sentiment, fair value, TV, strategy)
- `moomoo-2-scheduler.py` — 07:30 pre-alert, 08:30 reports, 08:40 post-alert (NY)
- `moomoo-2-prerun_alert.py` — pre-run Telegram checklist
- `moomoo-2-log_master.py` — master earnings log (xlsx)
- `moomoo-2-data_probe.py`, `moomoo-2-yf_diag.py`, `moomoo-2-datafix.py` — diagnostics
- `moomoo-2-watchlist.json`, `moomoo-2-peers.json` — config/data
- `CLAUDE.md`, `moomoo-2-CONTEXT.md`, `script-summary.*` — project reference

## Run
- On demand: `python moomoo-2-earnings_intel.py NVDA`
- Scheduled:  `python moomoo-2-scheduler.py`  (08:30 NY daily)
- Output:    `C:\kimi\post earning report\<SYMBOL>_<ts>.txt`

## Requirements
`requests beautifulsoup4 futu-api yfinance numpy pandas`

## Secrets
Telegram config is NOT in this repo. Copy `telegram.example.json` to
`moomoo-2-telegram.json` and fill in bot_token + chat_id (gitignored).
TradingView signals expected in `C:\kimi\tv_signals\` (from the webhook server).
