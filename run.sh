#!/bin/sh
# 1) 建索引  2) 启动 Web；JSON 后端（零依赖，适合数万小文件）
export IMG_DATA_ROOT=${IMG_DATA_ROOT:-scj3}
export IMG_DB_JSON=${IMG_DB_JSON:-index.json}
python3 build_index_json.py --root "$IMG_DATA_ROOT" --db "$IMG_DB_JSON" --incremental
python3 -m uvicorn app_json:app --host ${IMG_HOST:-127.0.0.1} --port ${IMG_PORT:-8760}
# SQLite+FTS5 后端（检索更快）：python3 build_index.py --root scj3 && python3 -m uvicorn app_sqlite:app --port 8760
