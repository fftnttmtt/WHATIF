@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
if defined WHATIF_PYTHON goto runpython
where py >nul 2>nul
if errorlevel 1 goto usepython
py -3 whatif_server.py
goto done
:usepython
if defined WHATIF_PYTHON goto runpython
for /f "delims=" %%P in ('where python 2^>nul') do if not defined WHATIF_PYTHON if /i not "%%~dpP"=="%LOCALAPPDATA%\Microsoft\WindowsApps\" set "WHATIF_PYTHON=%%P"
if defined WHATIF_PYTHON goto runpython
for /f "usebackq delims=" %%P in (`powershell.exe -NoProfile -Command "foreach ($package in (Get-AppxPackage -Name 'OpenAI.CodexPrimaryRuntime*')) { $candidate = Join-Path $package.InstallLocation 'dependencies\python\python.exe'; if (Test-Path -LiteralPath $candidate) { $candidate } }"`) do set "WHATIF_PYTHON=%%P"
if defined WHATIF_PYTHON goto runpython
echo 未找到 Python 3。请先安装 Python 3，或设置 WHATIF_PYTHON 为 Python 程序路径。
pause
exit /b 1
:runpython
"%WHATIF_PYTHON%" whatif_server.py
:done
if errorlevel 1 pause
endlocal
