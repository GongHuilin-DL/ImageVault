@echo off
setlocal EnableDelayedExpansion
chcp 65001 >nul 2>&1
cd /d "%~dp0"

title ImageManager 一键打包 / 启动

echo ============================================================
echo   ImageManager  一键打包 / 启动
echo ============================================================
echo.

REM ---------- 0. 配置区 ----------
if not defined IMG_DATA_ROOT set "IMG_DATA_ROOT=scj3"
if not defined IMG_DB_PATH   set "IMG_DB_PATH=index.db"
if not defined IMG_PORT      set "IMG_PORT=8769"
if not defined IMG_HOST      set "IMG_HOST=127.0.0.1"
set "APP_MODULE=app_sqlite:app"

REM ---------- 1. 选 Python ----------
set "PY="
where python >nul 2>&1 && set "PY=python"
if not defined PY (
  where py >nul 2>&1 && set "PY=py"
)
if not defined PY (
  echo [错误] 未找到 Python，请先安装 Python 3.9+ 并加入 PATH。
  goto :end
)
for /f "tokens=*" %%v in ('%PY% -V 2^>^&1') do echo [环境] %%v

REM ---------- 2. 菜单 ----------
echo.
echo   请选择操作:
echo     [1] 仅启动服务 - 日常使用, 推荐
echo     [2] 增量建索引 + 启动服务
echo     [3] 完全重建索引 + 启动服务 - 删库重来
echo     [4] 只打包发布 - 生成 zip, 不含数据
echo     [5] 只打包发布 - 含数据根 %IMG_DATA_ROOT%
echo     [6] 打开浏览器访问已运行的服务
echo.
set "CHOICE=1"
set /p "CHOICE=  输入序号后回车, 默认 1: "
if "!CHOICE!"=="" set "CHOICE=1"

if /i "!CHOICE!"=="3" goto :rebuild
if /i "!CHOICE!"=="2" goto :build
if /i "!CHOICE!"=="4" goto :pack
if /i "!CHOICE!"=="5" goto :packdata
if /i "!CHOICE!"=="6" goto :open
goto :run

REM ---------- 3. 完全重建 ----------
:rebuild
echo.
echo [建库] 完全重建: 删除 %IMG_DB_PATH%
if exist "%IMG_DB_PATH%"        del /q "%IMG_DB_PATH%"
if exist "%IMG_DB_PATH%-wal"    del /q "%IMG_DB_PATH%-wal"
if exist "%IMG_DB_PATH%-shm"    del /q "%IMG_DB_PATH%-shm"
if exist "index.json"           del /q "index.json"
echo [建库] 扫描 %IMG_DATA_ROOT% ...
%PY% build_index.py --root %IMG_DATA_ROOT% --db %IMG_DB_PATH%
if errorlevel 1 (
  echo [错误] 建索引失败，已终止。
  goto :end
)
goto :run

REM ---------- 4. 增量建索引 ----------
:build
echo.
echo [建库] 增量更新 %IMG_DB_PATH% - 扫描 %IMG_DATA_ROOT%
%PY% build_index.py --root %IMG_DATA_ROOT% --db %IMG_DB_PATH% --incremental
if errorlevel 1 (
  echo [错误] 建索引失败，已终止。
  goto :end
)
goto :run

REM ---------- 5. 启动服务 ----------
:run
echo.
if not exist "%IMG_DB_PATH%" (
  echo [提示] 未发现 %IMG_DB_PATH%，先做一次增量建库...
  %PY% build_index.py --root %IMG_DATA_ROOT% --db %IMG_DB_PATH% --incremental
)
echo [启动] http://%IMG_HOST%:%IMG_PORT%  后端=%APP_MODULE%
echo [提示] 关闭本窗口或按 Ctrl+C 即可停止服务。
echo.
start "" http://%IMG_HOST%:%IMG_PORT%
%PY% -m uvicorn %APP_MODULE% --host %IMG_HOST% --port %IMG_PORT%
goto :end

REM ---------- 6. 仅打开浏览器 ----------
:open
start "" http://%IMG_HOST%:%IMG_PORT%
echo [完成] 已打开浏览器。
goto :end

REM ---------- 7. 打包 ----------
:pack
set "DIST=ImageManager_dist"
echo.
echo [打包] 发布包 - 不含数据根 -^> %DIST%.zip
call :pack_common
if not exist "%DIST%" mkdir "%DIST%"
for %%f in (
  run.bat 打包.bat
  app_json.py app_sqlite.py build_index.py db.py search.py store.py config.py
  搜索语法.md
) do (
  if exist "%%f" (
    copy /y "%%f" "%DIST%\%%f" >nul && echo   + %%f
  ) else (
    echo   - 跳过缺失: %%f
  )
)
if exist "web" (
  xcopy /e /i /q /y "web" "%DIST%\web" >nul && echo   + web\
)
goto :zip

:packdata
set "DIST=ImageManager_dist_data"
echo.
echo [打包] 发布包 - 含数据根 %IMG_DATA_ROOT% -^> %DIST%.zip
call :pack_common
if not exist "%DIST%\%IMG_DATA_ROOT%" mkdir "%DIST%\%IMG_DATA_ROOT%"
xcopy /e /i /q /y "%IMG_DATA_ROOT%" "%DIST%\%IMG_DATA_ROOT%" >nul && echo   + %IMG_DATA_ROOT%\
if exist "%IMG_DB_PATH%" (
  copy /y "%IMG_DB_PATH%" "%DIST%\%IMG_DB_PATH%" >nul && echo   + %IMG_DB_PATH%
)
for %%f in (
  run.bat 打包.bat
  app_json.py app_sqlite.py build_index.py db.py search.py store.py config.py
  搜索语法.md
) do (
  if exist "%%f" (
    copy /y "%%f" "%DIST%\%%f" >nul && echo   + %%f
  ) else (
    echo   - 跳过缺失: %%f
  )
)
if exist "web" (
  xcopy /e /i /q /y "web" "%DIST%\web" >nul && echo   + web\
)
goto :zip

:pack_common
if exist "%DIST%" rd /s /q "%DIST%"
if exist "%DIST%.zip" del /q "%DIST%.zip"
exit /b 0

:zip
echo.
echo [压缩] %DIST%.zip
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Compress-Archive -Path '.\%DIST%\*' -DestinationPath '.\%DIST%.zip' -Force" ^
  && echo [完成] 已生成 %DIST%.zip ^
  || echo [警告] 压缩失败，请手动压缩 %DIST% 文件夹。
echo.
echo [提示] 解压后运行其中的 run.bat 或本 打包.bat 选 1 即可使用
goto :end

:end
echo.
pause
