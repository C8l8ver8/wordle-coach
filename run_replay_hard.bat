@echo off
rem Replays all 43 tested opening words in HARD MODE and saves them in data\opener_replay.json.
rem Takes many hours on a fast computer. Each batch is saved as it finishes, so an interruption only costs the batch in progress.
rem For normal mode (any guess allowed), use run_replay_normal.bat instead.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" ( echo Run run_wordle_coach.bat once first, to set things up. & pause & exit /b 1 )
.venv\Scripts\python.exe tools\opener_replay.py salet slate least peart stale leant slant leapt --record
.venv\Scripts\python.exe tools\opener_replay.py petal tails rants lance tarps crane trace raise --record
.venv\Scripts\python.exe tools\opener_replay.py roate stare tarse dealt tales tares soare lares --record
.venv\Scripts\python.exe tools\opener_replay.py rales rates ranes nares reais teras aeros sater --record
.venv\Scripts\python.exe tools\opener_replay.py tears seria saner arles tores dares serai pares --record
.venv\Scripts\python.exe tools\opener_replay.py reals mares saine --record
echo.
echo All batches finished.
pause