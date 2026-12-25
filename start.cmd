@echo off
setlocal
cd /d "%~dp0" || exit /b 1
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PY=.venv\Scripts\python.exe"
if exist "%PY%" goto :check
python -c "import sys; sys.exit(not ((3,11) <= sys.version_info[:2] <= (3,14)))" >nul 2>&1
if errorlevel 1 (
  echo Install Python 3.11 to 3.14 and add python to PATH. See README.md.
  goto :failed
)
echo [Tracewise] Creating a local .venv ...
python -m venv .venv || goto :failed
:check
rem 核对导入的 tracewise 包入口与当前根目录一致，避免误启动其他项目的源码
"%PY%" -I -c "from pathlib import Path; import tracewise; from tracewise.cli import app; assert Path(tracewise.__file__).resolve().parents[2] == Path.cwd().resolve()" >nul 2>&1
if not errorlevel 1 goto :run
echo [Tracewise] First installation needs internet to download packages.
"%PY%" -I -m pip install --disable-pip-version-check -e ".[dev]" || goto :failed
:run
"%PY%" -I -X utf8 -m tracewise demo || goto :failed
echo.
echo [Tracewise] Done. See README.md for more cases and live model setup.
if /i not "%~1"=="--no-pause" pause
exit /b 0
:failed
echo [Tracewise] Could not start. See README.md for manual setup.
if /i not "%~1"=="--no-pause" pause
exit /b 1
