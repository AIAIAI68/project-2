@echo off
REM Auto post-earnings price logger — daily loop (fires ~16:15 NY, after close).
REM Reads moomoo-1-watchlist.json, fills _MASTER_earnings_log.xlsx from OpenD.
REM Register once (ONLOGON):
REM   schtasks /create /tn "MoomooP2Prices" /tr "C:\kimi\moomoo-2-earnings_prices.bat" /sc ONLOGON /delay 0001:00 /f
cd /d C:\kimi
python moomoo-2-earnings_prices.py --loop >> C:\kimi\moomoo-2-prices.log 2>&1
