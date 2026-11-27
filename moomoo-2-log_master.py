"""
moomoo-2-log_master.py
======================
PROJECT 2 — Master earnings tracking log (append-only Excel index).

Maintains a single running spreadsheet of every earnings event the pipeline
processes, so Low Song can reference past dates/symbols/prices later:

    C:\\kimi\\post earning report\\_MASTER_earnings_log.xlsx

Columns:  Date | Session | Symbol | Pre-earn Close | Pre-mkt @8:30 | Booklet
  * Date           = the actual EARNINGS announcement date (NOT the run date).
  * Pre-earn Close = the regular-session CLOSING price the day the company
                     reported, i.e. just BEFORE the move (the reference price).
  * Pre-mkt @8:30  = the pre-market price captured at 8:30 AM NY on the reaction
                     morning. For an AMC print (after close), that is the NEXT
                     trading morning (e.g. a June 11 AMC report -> June 12 8:30).
                     For a BMO print, it is the same morning.
                     This cell is BOLD and colored GREEN if it is UP vs the
                     pre-earn close, RED if DOWN.

Up/down is decided by comparing Pre-mkt @8:30 to Pre-earn Close; if the close is
missing, fall back to --dir up|down|flat.

Design notes
------------
* APPEND-ONLY across years — never rewrites history.
* De-dupes on (Date, Symbol): re-logging the same event UPDATES that one row.
* Path resolves relative to THIS file (works on Windows C:\\kimi or the Cowork mount).
* RULE 0 — no fake data: the caller passes real values; anything missing -> "".

USAGE
-----
  python moomoo-2-log_master.py --date 2026-06-11 --session AMC --symbol ADBE \\
        --close 204.47 --premkt 200.80 --booklet 260611-ADBE-LEN.txt

  python moomoo-2-log_master.py --list        # print the whole log
"""
import sys, argparse
from pathlib import Path

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

MASTER  = Path(__file__).resolve().parent / "post earning report" / "_MASTER_earnings_log.xlsx"
HEADERS = ["Date", "Session", "Symbol", "Pre-earn Close", "Pre-mkt @8:30", "Booklet"]
WIDTHS  = [12, 9, 9, 15, 15, 30]
CLOSE_COL  = 4
PREMKT_COL = 5

GREEN = "0B8043"
RED   = "C0392B"
BLACK = "000000"


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return x


def _move_color(premkt, close, direction):
    """GREEN if up vs pre-earn close, RED if down. Else fall back to --dir."""
    p, c = _num(premkt), _num(close)
    if isinstance(p, float) and isinstance(c, float):
        return GREEN if p >= c else RED
    d = (direction or "").strip().lower()
    if d.startswith("u"):
        return GREEN
    if d.startswith("d"):
        return RED
    return BLACK


def _load_or_create():
    if MASTER.exists():
        wb = openpyxl.load_workbook(MASTER)
        # 2026-11-09 GUARD: this OLD writer knows only its own 6-column schema and writes by
        # POSITION. The live log is written by moomoo-2-earnings_prices.py (10 columns since
        # 2026-11-09). Writing here would put values under the wrong headers - refuse.
        _h = [c.value for c in wb.active[1]]
        if _h != HEADERS:
            raise SystemExit("REFUSED: %s has header %s - not this tool's schema %s. The log is "
                             "written by moomoo-2-earnings_prices.py; nothing was changed."
                             % (MASTER, _h, HEADERS))
        return wb, wb.active
    MASTER.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "earnings_log"
    ws.append(HEADERS)
    hf   = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="1F4E78")
    for c in ws[1]:
        c.font = hf
        c.fill = fill
        c.alignment = Alignment(horizontal="center")
    ws.freeze_panes = "A2"
    for i, w in enumerate(WIDTHS, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    return wb, ws


def _find_row(ws, date, symbol):
    for r in range(2, ws.max_row + 1):
        if (str(ws.cell(r, 1).value).strip() == str(date).strip()
                and str(ws.cell(r, 3).value).strip().upper() == symbol.strip().upper()):
            return r
    return None


def add(date, session, symbol, close, premkt, direction, booklet):
    wb, ws = _load_or_create()
    row = [date, (session or "").upper(), symbol.upper(),
           _num(close), _num(premkt), booklet]
    existing = _find_row(ws, date, symbol)
    if existing:
        r = existing
        for i, v in enumerate(row, 1):
            ws.cell(r, i).value = v
        action = "updated"
    else:
        ws.append(row)
        r = ws.max_row
        action = "added"
    # pre-earn close: plain numeric
    cc = ws.cell(r, CLOSE_COL)
    cc.alignment = Alignment(horizontal="right")
    if isinstance(_num(close), float):
        cc.number_format = "0.00"
    # pre-mkt: BOLD + green/red vs the close
    pc = ws.cell(r, PREMKT_COL)
    pc.font = Font(bold=True, color=_move_color(premkt, close, direction))
    pc.alignment = Alignment(horizontal="right")
    if isinstance(_num(premkt), float):
        pc.number_format = "0.00"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(HEADERS))}{ws.max_row}"
    wb.save(MASTER)
    return action


def show():
    if not MASTER.exists():
        print("(master log does not exist yet)")
        return
    ws = openpyxl.load_workbook(MASTER).active
    for row in ws.iter_rows(min_row=1):
        cells = []
        for c in row:
            tag = ""
            if c.column == PREMKT_COL and c.row > 1 and c.font and c.font.color:
                rgb = str(c.font.color.rgb)
                tag = " [GREEN]" if rgb.endswith(GREEN) else (" [RED]" if rgb.endswith(RED) else "")
            cells.append(("" if c.value is None else str(c.value)) + tag)
        print(" | ".join(cells))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--date")
    ap.add_argument("--session", default="")
    ap.add_argument("--symbol")
    ap.add_argument("--close", default="")
    ap.add_argument("--premkt", default="")
    ap.add_argument("--dir", dest="direction", default="")
    ap.add_argument("--booklet", default="")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()

    if a.list:
        show()
        sys.exit(0)
    if not (a.date and a.symbol):
        print("ERROR: --date and --symbol required (or use --list)")
        sys.exit(1)
    act = add(a.date, a.session, a.symbol, a.close, a.premkt, a.direction, a.booklet)
    print(f"{act}: {a.date} {a.session} {a.symbol}  ->  {MASTER.name}")
