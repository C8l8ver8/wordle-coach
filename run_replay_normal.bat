@echo off
rem Replays all 43 tested opening words in NORMAL mode (any guess allowed) and saves them in data\opener_replay.json.
rem Takes roughly 9 hours on 16 cores. Each batch is saved as it finishes, so an interruption only costs the batch in progress.
rem Every batch uses the same date (taken once, here) so the "used before" ages do not move on if the run goes past midnight.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" ( echo Run run_wordle_coach.bat once first, to set things up. & pause & exit /b 1 )
for /f %%d in ('powershell -NoProfile -Command "Get-Date -Format yyyy-MM-dd"') do set RUNDATE=%%d
echo Counting "used before" ages from %RUNDATE% for every batch.
.venv\Scripts\python.exe tools\opener_replay.py salet slate least peart stale leant slant leapt --normal --date %RUNDATE% --record
.venv\Scripts\python.exe tools\opener_replay.py petal tails rants lance tarps crane trace raise --normal --date %RUNDATE% --record
.venv\Scripts\python.exe tools\opener_replay.py roate stare tarse dealt tales tares soare lares --normal --date %RUNDATE% --record
.venv\Scripts\python.exe tools\opener_replay.py rales rates ranes nares reais teras aeros sater --normal --date %RUNDATE% --record
.venv\Scripts\python.exe tools\opener_replay.py tears seria saner arles tores dares serai pares --normal --date %RUNDATE% --record
.venv\Scripts\python.exe tools\opener_replay.py reals mares saine --normal --date %RUNDATE% --record
echo.
echo All batches finished.
pause
