# -*- coding: utf-8 -*-
"""诊断：确认 build 写入的库 与 服务读取的库 是否为同一个、里面到底有没有数据。
用法：  python diagnose.py
"""
import os, sqlite3, config

print("=== 环境与路径 ===")
print("cwd            :", os.getcwd())
print("IMG_DATA_ROOT  :", os.environ.get("IMG_DATA_ROOT", "(未设，用默认 scj3)"))
print("IMG_DB_PATH    :", os.environ.get("IMG_DB_PATH", "(未设)"))
print("config.DATA_ROOT        :", config.DATA_ROOT, "存在?", os.path.isdir(config.DATA_ROOT))
print("config.DB_PATH (服务读) :", os.path.abspath(config.DB_PATH), "存在?", os.path.isfile(config.DB_PATH))

# 列出项目目录下所有 .db 文件，看看是不是有多个库
here = os.path.dirname(os.path.abspath(__file__))
dbs = [f for f in os.listdir(here) if f.endswith(".db")]
print("项目目录下的 .db 文件   :", dbs)

def dump(path):
    print(f"\n=== 库内容: {path} ===")
    if not os.path.isfile(path):
        print("  文件不存在"); return
    con = sqlite3.connect(path); con.row_factory = sqlite3.Row
    try:
        v = con.execute("SELECT COUNT(*) c FROM videos").fetchone()["c"]
        i = con.execute("SELECT COUNT(*) c FROM images").fetchone()["c"]
        print(f"  videos={v}  images={i}")
        for r in con.execute("SELECT id,page,video_title FROM videos ORDER BY id LIMIT 10"):
            print("   ", r["id"], r["page"], repr(r["video_title"]))
        # 模拟前端空查询
        try:
            from search import build_search_sql
            sql, cs, params, _ = build_search_sql("", "id", "desc", 60, 0)
            print("  空查询 total =", con.execute(cs, params).fetchone()["c"])
        except Exception as e:
            print("  空查询报错:", e)
    except Exception as e:
        print("  查询失败（可能不是有效 sqlite 库）:", e)
    finally:
        con.close()

dump(os.path.abspath(config.DB_PATH))
for f in dbs:
    p = os.path.join(here, f)
    if os.path.abspath(p) != os.path.abspath(config.DB_PATH):
        dump(p)
