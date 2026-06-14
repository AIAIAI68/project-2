"""
moomoo-2-prerun_alert.py
=========================
PROJECT 2 — Telegram pre-run alert.

Fires 70 minutes before the 9:00 AM NY earnings intelligence run.
Reminds you to start Moomoo OpenD and load TradingView charts.

FIRST-TIME SETUP
----------------
  python moomoo-2-prerun_alert.py --setup
  → walks through creating a bot, fetches your chat ID, sends test message

TEST (send immediately)
-----------------------
  python moomoo-2-prerun_alert.py --test

REGISTER IN WINDOWS TASK SCHEDULER (run once)
----------------------------------------------
  python moomoo-2-prerun_alert.py --schedule
  → creates a Mon-Fri task at the right local time

CONFIG FILE
-----------
  C:\\kimi\\moomoo-2-telegram.json
  { "bot_token": "...", "chat_id": "..." }

HOW IT GETS CALLED IN NORMAL USE
---------------------------------
  moomoo-2-scheduler.py calls this script at 07:30 NY automatically.
  You do NOT need to run it manually once scheduled.
"""

import sys, json, datetime as dt, subprocess, time
from pathlib import Path

try:
    import requests
    HAS_REQUESTS = True
except ImportError:
    HAS_REQUESTS = False

try:
    import winsound
    HAS_WINSOUND = True
except ImportError:
    HAS_WINSOUND = False


# ── Melody (15 seconds) ───────────────────────────────────────────────────────
MELODY = [
    (523, 200), (587, 200), (659, 200), (698, 200),
    (784, 400),
    (784, 200), (698, 200), (659, 200), (587, 200),
    (523, 400),
    (659, 200), (784, 200), (880, 400),
    (784, 200), (659, 200), (523, 600),
    (0,   200),
    (659, 150), (659, 150), (784, 300),
    (698, 150), (659, 150), (587, 300),
    (523, 150), (523, 150), (659, 300),
    (784, 600),
    (0,   200),
    (880, 200), (784, 200), (659, 200), (523, 600),
]

def play_melody():
    if not HAS_WINSOUND:
        return
    print("  ♪ Playing wake-up melody...")
    for freq, dur in MELODY:
        if freq == 0:
            time.sleep(dur / 1000.0)
        else:
            try:
                winsound.Beep(freq, dur)
            except Exception:
                time.sleep(dur / 1000.0)

KIMI_DIR    = Path(r"C:\kimi")
CONFIG_FILE = KIMI_DIR / "moomoo-2-telegram.json"
WATCHLIST   = KIMI_DIR / "moomoo-2-watchlist.json"
REPORTS_DIR = KIMI_DIR / "post earning report"


# ── NY time helper ────────────────────────────────────────────────────────────
def _nyse_now():
    utc = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    y   = utc.year
    d_mar = dt.date(y, 3, 8)
    dst_s = d_mar + dt.timedelta(days=(6 - d_mar.weekday()) % 7)
    d_nov = dt.date(y, 11, 1)
    dst_e = d_nov + dt.timedelta(days=(6 - d_nov.weekday()) % 7)
    offset = -4 if dst_s <= utc.date() < dst_e else -5
    return utc + dt.timedelta(hours=offset)


# ── Config ────────────────────────────────────────────────────────────────────
def load_config():
    if CONFIG_FILE.exists():
        try:
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}

def save_config(cfg):
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


# ── Watchlist ─────────────────────────────────────────────────────────────────
def load_watchlist():
    if not WATCHLIST.exists():
        return []
    try:
        return json.loads(WATCHLIST.read_text(encoding="utf-8")).get("symbols", [])
    except Exception:
        return []


# ── Telegram send ─────────────────────────────────────────────────────────────
def send_telegram(token, chat_id, text):
    if not HAS_REQUESTS:
        print("  [ERROR] requests not installed — run: pip install requests")
        return False
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text, "parse_mode": "HTML"},
            timeout=15,
        )
        r.raise_for_status()
        return True
    except Exception as e:
        print(f"  [Telegram] Send failed: {e}")
        return False


def send_alert(text):
    """Convenience: load config and send. Returns True on success."""
    cfg     = load_config()
    token   = cfg.get("bot_token", "")
    chat_id = cfg.get("chat_id", "")
    if not token or not chat_id:
        print("  [Telegram] Not configured — run: python moomoo-2-prerun_alert.py --setup")
        return False
    return send_telegram(token, chat_id, text)


# ── Message builders ──────────────────────────────────────────────────────────
def build_prerun_message(symbols, now):
    if not symbols:
        return None    # nothing to alert about

    sym_str  = ", ".join(symbols)
    tv_lines = "\n".join(f"   • <b>{s}</b> — daily chart + weekly chart" for s in symbols)
    tv_lines += "\n   • <b>SPY</b> — daily chart"

    return (
        f"\U0001f514 <b>EARNINGS INTEL — 60 min to go (08:30 NY)</b>\n"
        f"\n"
        f"<b>Watchlist:</b> {sym_str}\n"
        f"\n"
        f"<b>Before 8:30 AM checklist:</b>\n"
        f"1️⃣  Start <b>Moomoo OpenD</b>  (127.0.0.1:11111)\n"
        f"2️⃣  Open <b>TradingView</b>:\n"
        f"{tv_lines}\n"
        f"3️⃣  Wait for webhook alerts to fire on each chart\n"
        f"\n"
        f"Report runs automatically at 08:30 NY.\n"
        f"<i>{now.strftime('%Y-%m-%d %H:%M')} NY</i>"
    )


def build_postrun_message(symbols, report_files, now):
    sym_str  = ", ".join(symbols) if symbols else "watchlist"
    file_lines = "\n".join(f"   \U0001f4c4 {f}" for f in report_files) if report_files else "   (no new files found)"

    return (
        f"✅ <b>EARNINGS INTEL COMPLETE</b>  ({now.strftime('%H:%M')} NY)\n"
        f"\n"
        f"<b>Symbols:</b> {sym_str}\n"
        f"\n"
        f"<b>Reports saved:</b>\n"
        f"{file_lines}\n"
        f"\n"
        f"Check <code>C:\\kimi\\post earning report\\</code>\n"
        f"<i>Resolve predictions:  --resolve SYMBOL WIN/LOSS pnl%</i>"
    )


# ── Main alert logic ──────────────────────────────────────────────────────────
def run_prerun_alert():
    """Called at 07:30 NY by the scheduler. Sends checklist if watchlist non-empty."""
    now     = _nyse_now()
    # Only Mon-Fri
    if now.weekday() >= 5:
        print(f"  Weekend ({now.strftime('%A')}) — no alert sent.")
        return

    # Melody fires ALWAYS on weekdays — wakes you up regardless of watchlist
    play_melody()

    symbols = load_watchlist()
    if not symbols:
        print("  Watchlist empty — melody played, no Telegram sent.")
        return

    msg = build_prerun_message(symbols, now)
    if not msg:
        return

    print(f"  Sending pre-run alert for: {', '.join(symbols)}")
    if send_alert(msg):
        print("  ✓ Pre-run alert sent via Telegram.")
    else:
        print("  ✗ Telegram failed (no internet) — melody was the alert.")


# ── Setup wizard ──────────────────────────────────────────────────────────────
def setup_wizard():
    print("=" * 58)
    print("  TELEGRAM BOT SETUP  (Project 2 Pre-run Alert)")
    print("=" * 58)
    print()
    print("  STEP 1 — Create a Telegram bot")
    print("    1. Open Telegram → search for @BotFather → tap Start")
    print("    2. Send:  /newbot")
    print("    3. Choose a name and username for your bot")
    print("    4. Copy the bot token BotFather gives you")
    print()
    token = input("  Paste your bot token: ").strip()
    if not token:
        print("  No token entered. Exiting.")
        return

    print()
    print("  STEP 2 — Get your chat ID")
    print("    1. In Telegram, find your new bot and send it any message (e.g. 'hello')")
    print("    2. Press Enter here — I will fetch your chat ID automatically.")
    input("  Press Enter when ready: ")

    if not HAS_REQUESTS:
        print("  [ERROR] requests not installed. Run: pip install requests")
        return

    try:
        r = requests.get(
            f"https://api.telegram.org/bot{token}/getUpdates",
            timeout=12,
        )
        r.raise_for_status()
        updates = r.json().get("result", [])
        if not updates:
            print("  No messages found in the bot's inbox.")
            print("  Send your bot a message in Telegram first, then run --setup again.")
            return
        chat_id = str(updates[-1]["message"]["chat"]["id"])
        name    = updates[-1]["message"]["chat"].get("first_name", "")
        print(f"\n  Found:  chat_id = {chat_id}  (name: {name})")
    except Exception as e:
        print(f"  Auto-fetch failed: {e}")
        chat_id = input("  Enter chat ID manually: ").strip()
        if not chat_id:
            print("  No chat ID. Exiting.")
            return

    cfg = load_config()
    cfg["bot_token"] = token
    cfg["chat_id"]   = chat_id
    save_config(cfg)
    print(f"\n  Config saved → {CONFIG_FILE}")

    # Send test message
    symbols = load_watchlist()
    now     = _nyse_now()
    msg     = build_prerun_message(symbols or ["NVDA", "AAPL"], now)
    print("\n  Sending test pre-run alert...")
    if send_telegram(token, chat_id, msg):
        print("  ✓ Test message sent — check your Telegram.")
    else:
        print("  ✗ Test failed. Check token and chat_id.")

    print()
    print("  STEP 3 — Register in Windows Task Scheduler")
    print("  Run:  python moomoo-2-prerun_alert.py --schedule")
    print()


# ── Windows Task Scheduler registration ──────────────────────────────────────
def schedule_task():
    print("=" * 58)
    print("  WINDOWS TASK SCHEDULER — Pre-run Alert")
    print("=" * 58)
    print()
    print("  Alert fires at 07:30 AM NY time.")
    print()
    print("  Your location: Mountain Time (MT)")
    print("    Summer MDT (UTC-6):  07:30 NY  =  05:30 MT")
    print("    Winter MST (UTC-7):  07:30 NY  =  04:30 MT")
    print()
    local_time = input("  Enter LOCAL time to schedule (e.g. 05:50): ").strip()
    if not local_time:
        local_time = "05:50"

    script  = str(Path(__file__).resolve())
    python  = sys.executable

    cmd = (
        f'schtasks /create /f '
        f'/tn "MoomooPreAlert" '
        f'/tr "\\"{python}\\" \\"{script}\\"" '
        f'/sc WEEKLY '
        f'/d MON,TUE,WED,THU,FRI '
        f'/st {local_time}'
    )
    print(f"\n  Creating task...\n")
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if result.returncode == 0:
        print(f"  ✓ Task created:  MoomooPreAlert")
        print(f"    Fires:  Mon–Fri at {local_time} (local time)")
        print(f"    To remove:  schtasks /delete /tn MoomooPreAlert /f")
    else:
        print(f"  ✗ schtasks failed: {result.stderr.strip()}")
        print()
        print("  Manual Task Scheduler setup:")
        print(f'    Action  :  "{python}" "{script}"')
        print(f'    Trigger :  Weekly, Mon–Fri at {local_time}')
        print(f'    Run as  :  your Windows user account')

    print()
    print("  NOTE: moomoo-2-scheduler.py also calls this automatically")
    print("  at 07:30 NY if it is running as a background process.")


# ── CLI ───────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    args = sys.argv[1:]

    if "--setup" in args:
        setup_wizard()

    elif "--schedule" in args:
        schedule_task()

    elif "--test" in args:
        cfg     = load_config()
        token   = cfg.get("bot_token", "")
        chat_id = cfg.get("chat_id", "")
        if not token or not chat_id:
            print("  Not configured. Run: python moomoo-2-prerun_alert.py --setup")
        else:
            symbols = load_watchlist()
            now     = _nyse_now()
            msg     = build_prerun_message(symbols or ["NVDA", "AAPL"], now)
            play_melody()
            print("  Sending test message...")
            if send_telegram(token, chat_id, msg):
                print("  ✓ Test sent.")

    else:
        run_prerun_alert()
