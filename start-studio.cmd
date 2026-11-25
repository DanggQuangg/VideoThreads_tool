@echo off
setlocal
pushd "%~dp0" || goto :failed

if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv || goto :failed
)

set "THREADCUT_PYTHON=.venv\Scripts\python.exe"
if not defined PLAYWRIGHT_BROWSERS_PATH set "PLAYWRIGHT_BROWSERS_PATH=%CD%\.venv\studio-browsers"
"%THREADCUT_PYTHON%" -m pip install --disable-pip-version-check -q -r requirements.txt || goto :failed
"%THREADCUT_PYTHON%" -m playwright install chromium --only-shell || goto :failed
"%THREADCUT_PYTHON%" -m threads_video web %* || goto :failed
popd
exit /b 0

:failed
echo.
echo ThreadCut Studio could not start. Check the error above and make sure Python 3.10 or later is installed.
pause
exit /b 1
