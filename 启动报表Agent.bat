@echo off
title 零售访店数据 Agent
cd /d "%~dp0"

set "PORT=8000"
set "BASE_URL=http://127.0.0.1:%PORT%"
set "VENV_PY=%~dp0.venv\Scripts\python.exe"

echo ==========================================================
echo    零售访店数据 Agent   (FastAPI + LangChain + DeepSeek)
echo ==========================================================
echo.

echo [1/4] 检查运行环境 ...
if exist "%VENV_PY%" goto deps_check

call :find_python
if not defined BASE_PY_CMD goto no_python
echo       未找到虚拟环境，正在创建 .venv ...
%BASE_PY_CMD% -m venv .venv
if not exist "%VENV_PY%" goto venv_fail

:deps_check
echo [2/4] 检查依赖 ...
"%VENV_PY%" -c "import fastapi, uvicorn, langchain_deepseek, jinja2" >nul 2>&1
if errorlevel 1 goto install_deps
goto env_check

:install_deps
echo       首次运行，正在安装依赖（可能需要 1-3 分钟，请勿关闭窗口）...
"%VENV_PY%" -m pip install --upgrade pip --quiet
"%VENV_PY%" -m pip install -r requirements.txt
if errorlevel 1 goto deps_fail

:env_check
echo [3/4] 检查配置与演示数据 ...
if exist ".env" goto db_check
copy /y ".env.example" ".env" >nul
echo       已生成 .env，请用记事本填入 DEEPSEEK_API_KEY 后重新双击运行。
:db_check
if exist "data\retail.db" goto key_check
echo       正在生成演示数据库 ...
"%VENV_PY%" scripts\seed_data.py
:key_check
findstr /c:"sk-xxx" ".env" >nul 2>&1
if errorlevel 1 goto serve_check
echo       [提示] .env 中的 DEEPSEEK_API_KEY 仍是占位符，页面可以打开，但提问会返回 503。
echo              请填入真实 Key（https://platform.deepseek.com）后重新运行。

:serve_check
echo [4/4] 启动服务 ...
powershell -NoProfile -Command "try { [void](Invoke-WebRequest -Uri '%BASE_URL%/api/health' -UseBasicParsing -TimeoutSec 1); exit 0 } catch { exit 1 }"
if errorlevel 1 goto start_server

powershell -NoProfile -Command "try { [void](Invoke-WebRequest -Uri '%BASE_URL%/login' -UseBasicParsing -TimeoutSec 2); exit 0 } catch { exit 1 }"
if errorlevel 1 goto old_server

echo       服务已在运行，直接打开浏览器。
start "" "%BASE_URL%/"
goto done

:old_server
echo.
echo       [警告] 8000 端口被旧版本服务占用（没有登录页，页面可能报 500）。
echo              请关闭之前打开的服务窗口，再重新双击本脚本。
echo.
pause
exit /b 1

:start_server
start "" /b powershell -NoProfile -WindowStyle Hidden -Command "for($i=0;$i -lt 60;$i++){ try { [void](Invoke-WebRequest -Uri '%BASE_URL%/api/health' -UseBasicParsing -TimeoutSec 1); Start-Process '%BASE_URL%/'; break } catch { Start-Sleep -Milliseconds 500 } }"
echo.
echo       服务地址：%BASE_URL%
echo       浏览器会自动打开，关闭本窗口即停止服务。
echo.
"%VENV_PY%" -m uvicorn app.main:app --host 127.0.0.1 --port %PORT%
echo.
echo 服务已停止，按任意键关闭窗口。
pause >nul
goto :eof

:find_python
set "BASE_PY_CMD="
where py >nul 2>&1
if not errorlevel 1 set "BASE_PY_CMD=py -3"
if defined BASE_PY_CMD goto :eof
where python >nul 2>&1
if not errorlevel 1 set "BASE_PY_CMD=python"
if defined BASE_PY_CMD goto :eof
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python*") do if exist "%%D\python.exe" set BASE_PY_CMD="%%D\python.exe"
goto :eof

:no_python
echo.
echo [错误] 未检测到 Python。请先安装 Python 3.10+（安装时勾选 Add to PATH）后重试。
echo        下载地址：https://www.python.org/downloads/
echo.
pause
exit /b 1

:venv_fail
echo.
echo [错误] 虚拟环境创建失败，请检查 Python 安装是否完整。
echo.
pause
exit /b 1

:deps_fail
echo.
echo [错误] 依赖安装失败，请检查网络（或配置国内 pip 镜像）后重试。
echo.
pause
exit /b 1

:done
endlocal
exit /b 0
