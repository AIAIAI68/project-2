@echo off
REM ============================================================
REM  moomoo-2-scheduler-loop.bat -- launcher for MoomooScheduler.
REM  Created 2026-10-01.
REM
REM  The task was registered as an INLINE command:
REM      /tr "python C:\kimi\moomoo-2-scheduler.py"
REM  Task Scheduler does NOT resolve "python" from PATH the way cmd
REM  does, so every run failed with 0x80070002 ERROR_FILE_NOT_FOUND.
REM  Confirmed from the task inventory on 2026-10-01: the only three
REM  tasks returning 0x80070002 were the only three registered with a
REM  bare inline "python" action (MoomooScheduler, MoomooP4Catalyst,
REM  MoomooP1GapCalib). Bare python INSIDE a .bat is fine -- that is
REM  why MoomooP1Alert and MoomooP2Prices always worked.
REM
REM  No arguments: the original registration passed none.
REM
REM  FIXED 2026-10-29: every start since 2026-10-01 21:21, 3,787 of
REM  them, died at once with PermissionError: [Errno 13] Permission
REM  denied: C:\kimi\moomoo-2-scheduler.log. This .bat kept that file
REM  open for its output redirection while the script's own log
REM  function opened the same file to append, and Windows refuses the
REM  second writer. The .bat now writes ONLY
REM  moomoo-2-scheduler-console.log; the script alone writes
REM  moomoo-2-scheduler.log. One writer per file.
REM ============================================================
cd /d C:\kimi
set "PY=%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe"
if not exist "%PY%" set "PY=python"
set PYTHONIOENCODING=ascii:replace
set PYTHONUNBUFFERED=1
echo ---- p2 scheduler START %DATE% %TIME%  py=%PY% ---->> "C:\kimi\moomoo-2-scheduler-console.log"
"%PY%" moomoo-2-scheduler.py >> "C:\kimi\moomoo-2-scheduler-console.log" 2>&1
echo ---- p2 scheduler EXITED code %ERRORLEVEL% at %DATE% %TIME% ---->> "C:\kimi\moomoo-2-scheduler-console.log"
