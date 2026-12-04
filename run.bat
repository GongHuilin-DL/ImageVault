@echo off

set IMG_DATA_ROOT=
set IMG_DB_JSON=
set IMG_DB_PATH=

if not defined IMG_DATA_ROOT set "IMG_DATA_ROOT=scj3"
if not defined IMG_DB_JSON   set "IMG_DB_JSON=index.json"
if not defined IMG_DB_PATH   set "IMG_DB_PATH=index.db"

echo %IMG_DATA_ROOT%
echo %IMG_DB_JSON%
echo %IMG_DB_PATH%

@REM json database
@REM python build_index_json.py --root %IMG_DATA_ROOT% --db %IMG_DB_JSON% --incremental
@REM python -m uvicorn app_json:app --host 127.0.0.1 --port 8769

@REM sqlite database, better performance
python build_index.py --root %IMG_DATA_ROOT% --db %IMG_DB_PATH% --incremental
python -m uvicorn app_sqlite:app --host 127.0.0.1 --port 8769
