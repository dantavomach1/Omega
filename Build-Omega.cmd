@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "OMEGA_BUILD_PY="
for /f "usebackq delims=" %%P in (`powershell.exe -NoProfile -Command "(Get-Content -Raw -LiteralPath '..\omega-build.json' | ConvertFrom-Json).python"`) do set "OMEGA_BUILD_PY=%%P"
if not exist "%OMEGA_BUILD_PY%" (
  echo Missing build Python. Check ..\omega-build.json
  pause
  exit /b 1
)
"%OMEGA_BUILD_PY%" packaging\local_release.py %*
set "result=%errorlevel%"
if not "%result%"=="0" (
  echo Build incomplete. Inspect the release log above.
  if /i "%~1"=="--no-open" exit /b %result%
  pause
)
exit /b %result%
