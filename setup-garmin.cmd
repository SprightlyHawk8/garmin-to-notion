@echo off
setlocal
cd /d "%~dp0"
where gh >nul 2>&1 || (echo Install GitHub CLI from https://cli.github.com and reopen this script. & goto fail)
py -3.12 --version || (echo Install Python 3.12 with the Python launcher. & goto fail)
gh auth status --hostname github.com >nul 2>&1 || gh auth login --hostname github.com --web || goto fail
py -3.12 -m venv .venv-garmin || goto fail
.venv-garmin\Scripts\python.exe -m pip install -r requirements.txt || goto fail
.venv-garmin\Scripts\python.exe scripts\generate_tokens.py --repo SprightlyHawk8/garmin-to-notion || goto fail
echo Garmin session saved. Follow SETUP.md to finish the Actions setup.
pause
exit /b 0
:fail
echo Setup did not finish. See SETUP.md.
pause
exit /b 1
