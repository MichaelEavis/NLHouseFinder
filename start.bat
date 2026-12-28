@echo off
cd /d "%~dp0"
title NLHouseFinder
.venv\Scripts\python.exe -c "import lxml" 2>nul
if errorlevel 1 (
  echo First start: installing, this takes a moment...
  echo Eerste keer: installeren, dit duurt even...
  python -m venv --clear .venv || goto fail
  .venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -r requirements.txt || goto fail
)
.venv\Scripts\python.exe app.py %*
if errorlevel 1 goto fail
exit /b
:fail
echo Something went wrong. Python 3.10 or newer is needed: https://www.python.org
echo Er ging iets mis. Python 3.10 of nieuwer is nodig: https://www.python.org
pause
