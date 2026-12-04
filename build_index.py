# -*- coding: utf-8 -*-
"""
扫描本地数据目录，建立 SQLite 索引数据库。图片文件本身不动，依旧留在本地。

用法:
    python build_index.py                 # 全量扫描 config.DATA_ROOT
    python build_index.py --root scj3 --db image_manager/index.db
    python build_index.py --pages 3400 3500   # 只扫某个页码区间（增量/调试）
    python build_index.py --incremental       # 跳过已存在且图片数未变的视频
"""
import os
import re
import sys
import json
import glob
import argparse
import time

import config
from db import connect, init_db, upsert_video, stats

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def try_image_size(path):
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.size
    except Exception:
        return (None, None)


def scan_page(page_dir, long_ratio):
    """扫描一个页码目录，yield 一个视频记录。"""
    for name in sorted(os.listdir(page_dir)):
        sub = os.path.join(page_dir, name)
        if not os.path.isdir(sub):
            continue
        json_path = sub + ".json"
        title = url = ""
        images_url = []
        if os.path.isfile(json_path):
            try:
                with open(json_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                title = data.get("video_title", "") or ""
                url = data.get("video_url", "") or ""
                images_url = data.get("video_image", []) or []
            except Exception as e:
                print(f"[warn] 读取 {json_path} 失败: {e}")
        imgs = []
        for idx, p in enumerate(sorted(glob.glob(os.path.join(sub, "*")))):
            if os.path.splitext(p)[1].lower() not in config.IMAGE_EXTS:
                continue
            w, h = try_image_size(p)
            is_long = bool(w and h and h / max(w, 1) >= long_ratio)
            imgs.append((p, os.path.basename(p), idx, w, h, is_long))
        try:
            page = int(os.path.basename(page_dir))
        except ValueError:
            page = 0
        yield dict(page=page, name=name, title=title, url=url,
                   images_url=images_url, local_dir=sub, images=imgs)


def build(root, db_path, page_range=None, incremental=False, long_ratio=1.8):
    conn = connect(db_path)
    init_db(conn)
    t0 = time.time()
    n_video = n_img = 0
    if not os.path.isdir(root):
        print(f"[error] 数据根目录不存在: {root}")
        return
    pages = sorted(os.listdir(root))
    for pg in pages:
        pdir = os.path.join(root, pg)
        if not os.path.isdir(pdir) or not re.fullmatch(r"\d+", pg):
            continue
        if page_range and not (page_range[0] <= int(pg) <= page_range[1]):
            continue
        for rec in scan_page(pdir, long_ratio):
            if incremental:
                cur = conn.execute(
                    "SELECT image_count FROM videos WHERE page=? AND video_name=?",
                    (rec["page"], rec["name"])).fetchone()
                if cur and cur["image_count"] == len(rec["images"]):
                    continue
            upsert_video(conn, rec["page"], rec["name"], rec["title"], rec["url"],
                         rec["images_url"], rec["local_dir"], rec["images"])
            n_video += 1
            n_img += len(rec["images"])
            if n_video % 500 == 0:
                print(f"  已处理 {n_video} 个视频 / {n_img} 张图片 ...", flush=True)
    # 优化 FTS 索引存储
    try:
        conn.execute("INSERT INTO videos_fts(videos_fts, rank) VALUES('optimize', 'merge')")
    except Exception:
        pass
    conn.execute("ANALYZE")
    # 关键：必须提交，否则整批 INSERT/UPDATE 在连接关闭时被回滚，
    # 导致 build 打印「视频 N」但磁盘上的库仍是空表（服务查到 0 条）。
    conn.commit()
    print(f"[done] {time.time()-t0:.1f}s  视频 {n_video}，图片 {n_img}")
    print("[stats]", stats(conn))
    conn.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=config.DATA_ROOT)
    ap.add_argument("--db", default=config.DB_PATH)
    ap.add_argument("--pages", nargs=2, type=int, default=None, help="只扫页码区间，如 3400 3500")
    ap.add_argument("--incremental", action="store_true", help="跳过图片数未变的视频")
    ap.add_argument("--long-ratio", type=float, default=config.UI_CONFIG["long_image_ratio"])
    args = ap.parse_args()
    build(args.root, args.db, args.pages, args.incremental, args.long_ratio)


if __name__ == "__main__":
    main()
