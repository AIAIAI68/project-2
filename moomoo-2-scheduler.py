"""
moomoo-2-scheduler.py
======================
PROJECT 2 — Daily scheduler with Telegram notifications.

Timeline each trading day:
  07:30 NY  Pre-run alert   → Telegram checklist (open OpenD + TradingView)
  08:30 NY  Reports run     → moomoo-2-earnings_intel.py --watchlist
  ~08:40 NY Post-run alert  → Telegram summary (reports done + filenames)

USAGE
-----
  python moomoo-2-scheduler.py          always-on background process
  python moomoo-2-scheduler.py --now    fire reports immediately (test)
  python moomoo-2-scheduler.py --alert  fire pre-run alert immediately (test)
"""

import sys, time, subprocess, json, datetime as dt
from pathlib import Path

try:
    import winsound as _ws
    def _play_melody():
        MELODY = [
            (523,200),(587,200),(659,200),(698,200),(784,400),
            (784,200),(698,200),(659,200),(587,200),(523,400),
            (659,200),(784,200),(880,400),(784,200),(659,200),(523,600),
            (0,200),
            (659,150),(659,150),(784,300),(698,150),(659,150),(587,300),
            (523,150),(523,150),(659,300),(784,600),(0,200),
            (880,200),(784,200),(659,200),(523,600),
        ]
        for freq, dur in MELODY:
            if freq == 0: time.sleep(dur/1000.0)
            else:
                try: _ws.Beep(freq, dur)
                except: time.sleep(dur/1000.0)
except ImportError:
    def _play_melody(): pass

KIMI_DIR    = Path(r"C:\kimi")
PYTHON      = sys.executable
INTEL       = KIMI_DIR / "moomoo-2-earnings_intel.py"
PREALERT    = KIMI_DIR / "moomoo-2-prerun_alert.py"
LOG         = KIMI_DIR / "moomoo-2-scheduler.log"
REPORTS_DIR = KIMI_DIR / "post earning report"
TG_CONFIG   = KIMI_DIR / "moomoo-2-telegram.json"
WATCHLIST   = KIMI_DIR / "moomoo-2-watchlist.json"

RUN_HOUR      = 8
RUN_MINUTE    = 30
ALERT_HOUR    = 7
ALERT_MINUTE  = 30


def _nth_weekday(year, month, weekday, n):
    d = dt.date(year, month, 1)
    return d + dt.timedelta(days=(weekday - d.weekday()) % 7 + 7*(n-1))

def _nyse_now():
    utc = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    y = utc.year
    dst_s = _nth_weekday(y, 3, 6, 2)
    dst_e = _nth_weekday(y, 11, 6, 1)
    offset = -4 if dst_s <= utc.date() < dst_e else -5
    return utc + dt.timedelta(hours=offset)

def _us_holidays(year):
    def obs(d):
        if d.weekday()==5: return d-dt.timedelta(1)
        if d.weekday()==6: return d+dt.timedelta(1)
        return d
    def easter(y):
        a=y%19;b=y//100;c=y%100;d=b//4;e=b%4;f=(b+8)//25;g=(b-f+1)//3
        h=(19*a+b-d-g+15)%30;i=c//4;k=c%4;l=(32+2*e+2*i-h-k)%7
        m=(a+11*h+22*l)//451;mo=(h+l-7*m+114)//31;dy=((h+l-7*m+114)%31)+1
        return dt.date(y, mo, dy)
    hols = set()
    hols.add(obs(dt.date(year,1,1)))
    hols.add(_nth_weekday(year,1,0,3))
    hols.add(_nth_weekday(year,2,0,3))
    hols.add(easter(year)-dt.timedelta(2))
    d=dt.date(year,5,31)
    while d.weekday()!=0: d-=dt.timedelta(1)
    hols.add(d)
    hols.add(obs(dt.date(year,6,19)))
    hols.add(obs(dt.date(year,7,4)))
    hols.add(_nth_weekday(year,9,0,1))
    hols.add(_nth_weekday(year,11,3,4))
    hols.add(obs(dt.date(year,12,25)))
    return hols

def is_trading_day(d):
    return d.weekday() < 5 and d not in _us_holidays(d.year)

def log(msg):
    stamp = _nyse_now().strftime("%Y-%m-%d, %H:%M:%S") + " NY"
    line  = f"[{stamp}] {msg}"
    print(line)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


# ── Telegram helpers (reads same config as moomoo-2-prerun_alert.py) ──────────
def _tg_send(text):
    """Load config and send a Telegram message. Silent on failure."""
    try:
        import requests as _req
        cfg     = json.loads(TG_CONFIG.read_text(encoding="utf-8")) if TG_CONFIG.exists() else {}
        token   = cfg.get("bot_token", "")
        chat_id = cfg.get("chat_id", "")
        if not token or not chat_id:
            return
        _req.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text, "parse_mode": "HTML"},
            timeout=15,
        )
    except Exception as e:
        log(f"  [Telegram] {e}")


def _load_watchlist():
    try:
        return json.loads(WATCHLIST.read_text(encoding="utf-8")).get("symbols", [])
    except Exception:
        return []


def _new_report_files(since: dt.datetime):
    """Return basenames of .txt files in REPORTS_DIR created after `since`."""
    if not REPORTS_DIR.exists():
        return []
    cutoff = since.timestamp()
    files  = []
    for f in sorted(REPORTS_DIR.glob("*.txt")):
        try:
            if f.stat().st_mtime >= cutoff:
                files.append(f.name)
        except Exception:
            pass
    return files


# ── Slot actions ──────────────────────────────────────────────────────────────
def fire_alert():
    """07:30 NY — send Telegram pre-run checklist."""
    log("Firing pre-run Telegram alert (07:30 NY).")
    try:
        subprocess.run([PYTHON, str(PREALERT)], cwd=str(KIMI_DIR), timeout=30)
    except Exception as e:
        log(f"  [pre-run alert] {e}")


def fire_reports():
    """08:30 NY — run watchlist reports, then send post-run Telegram summary."""
    log(f"Firing moomoo-2-earnings_intel.py --watchlist ({RUN_HOUR:02d}:{RUN_MINUTE:02d} NY).")
    symbols   = _load_watchlist()
    run_start = _nyse_now()

    try:
        # Blocking run — wait for all reports to finish
        subprocess.run(
            [PYTHON, str(INTEL), "--watchlist"],
            cwd=str(KIMI_DIR),
            timeout=600,   # 10-minute hard limit
        )
    except subprocess.TimeoutExpired:
        log("  [reports] Timeout after 10 min.")
    except Exception as e:
        log(f"  [reports] ERROR: {e}")

    # Post-run Telegram summary
    now        = _nyse_now()
    new_files  = _new_report_files(run_start)
    sym_str    = ", ".join(symbols) if symbols else "watchlist"
    file_lines = "\n".join(f"   \U0001f4c4 {f}" for f in new_files) or "   (no new files found)"
    msg = (
        f"✅ <b>EARNINGS INTEL COMPLETE</b>  ({now.strftime('%H:%M')} NY)\n"
        f"\n"
        f"<b>Symbols:</b> {sym_str}\n"
        f"\n"
        f"<b>Reports saved:</b>\n"
        f"{file_lines}\n"
        f"\n"
        f"<code>C:\\kimi\\post earning report\\</code>\n"
        f"<i>Resolve:  --resolve SYMBOL WIN/LOSS pnl%</i>"
    )
    _play_melody()
    _tg_send(msg)
    log(f"Post-run alert sent ({len(new_files)} report(s)).")


# ── Main loop ─────────────────────────────────────────────────────────────────
GRACE_MIN = 20   # fire within 20 min after slot if missed (PC asleep, busy, etc.)

def _acquire_single_instance_lock():
    """Bind a localhost port as a process-wide lock. Second instance exits.
    Socket auto-releases on crash/kill — no stale lockfile problem."""
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", 54731))
        return s   # keep reference alive for process lifetime
    except OSError:
        log("ANOTHER SCHEDULER INSTANCE IS ALREADY RUNNING — exiting this one.")
        log("  (kill the other via Task Manager if this is unexpected)")
        sys.exit(1)


def _in_slot(now, hour, minute):
    """True if now is within [slot, slot + GRACE_MIN) — catches missed minutes."""
    slot = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return slot <= now < slot + dt.timedelta(minutes=GRACE_MIN)


def run_loop():
    _lock = _acquire_single_instance_lock()
    log("Project 2 scheduler started.")
    log(f"  Alert : {ALERT_HOUR:02d}:{ALERT_MINUTE:02d} NY")
    log(f"  Run   : {RUN_HOUR:02d}:{RUN_MINUTE:02d} NY")
    fired_today = set()

    while True:
        now      = _nyse_now()
        date_str = str(now.date())

        if is_trading_day(now.date()):
            # ── 07:30 pre-run alert ───────────────────────────────────────────
            alert_key = f"{date_str}_alert"
            if (alert_key not in fired_today
                    and _in_slot(now, ALERT_HOUR, ALERT_MINUTE)):
                fire_alert()
                fired_today.add(alert_key)

            # ── 08:30 reports run ─────────────────────────────────────────────
            run_key = f"{date_str}_run"
            if (run_key not in fired_today
                    and _in_slot(now, RUN_HOUR, RUN_MINUTE)):
                fire_reports()
                fired_today.add(run_key)

        # Clean old keys at midnight
        if now.hour == 0 and now.minute == 0:
            fired_today = {k for k in fired_today if k.startswith(date_str)}

        time.sleep(30)


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--now" in args:
        fire_reports()
    elif "--alert" in args:
        fire_alert()
    else:
        run_loop()
