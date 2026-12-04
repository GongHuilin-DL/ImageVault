# -*- coding: utf-8 -*-
"""扫描本地数据目录 {root}/{page}/{video}/*.jpg + {video}.json，生成 index.json（不改动原图）。

用法:
  python build_index_json.py [--root scj3] [--db index.json] [--incremental] [--long-ratio 1.8]
"""
import os
import re
import sys
import json
import glob
import argparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config
from PIL import Image

PAGE_RE = re.compile(r"^\d+$")


def natural_key(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", str(s))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=config.DATA_ROOT)
    ap.add_argument("--db", default=config.DB_PATH_JSON)
    ap.add_argument("--pages", default=None, help="如 3400-3500 或 1,2,3")
    ap.add_argument("--incremental", action="store_true", help="保留已存在视频的记录（按 page/name 去重）")
    ap.add_argument("--long-ratio", type=float, default=config.UI_CONFIG["long_image_ratio"])
    args = ap.parse_args()

    import store as store_mod
    st = store_mod.Store(args.db)
    videos, images = ([], []) if not args.incremental else (list(st.videos), list(st.images))
    known = {(v.get("page"), v.get("video_name")) for v in videos}
    vid = max([v.get("id", 0) for v in videos] or [0]) + 1 - (1 if not args.incremental else 0)
    iid = max([i.get("id", 0) for i in images] or [0]) + 1 - (1 if not args.incremental else 0)

    page_set = None
    if args.pages:
        if "-" in args.pages:
            a, b = args.pages.split("-", 1)
            page_set = set(range(int(a), int(b) + 1))
        else:
            page_set = {int(x) for x in args.pages.split(",")}

    root = args.root
    n_new = 0
    for page in sorted(os.listdir(root), key=natural_key):
        pdir = os.path.join(root, page)
        if not os.path.isdir(pdir) or not PAGE_RE.match(page):
            continue
        pnum = int(page)
        if page_set and pnum not in page_set:
            continue
        for name in sorted(os.listdir(pdir), key=natural_key):
            vdir = os.path.join(pdir, name)
            jf = os.path.join(pdir, name + ".json")
            if not os.path.isdir(vdir) or not os.path.isfile(jf):
                continue
            if (pnum, name) in known:
                continue
            try:
                with open(jf, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception as e:
                print(f"[warn] 读取 {jf} 失败: {e}")
                continue
            imgs = sorted(glob.glob(os.path.join(vdir, "*.jpg")) +
                          glob.glob(os.path.join(vdir, "*.jpeg")) +
                          glob.glob(os.path.join(vdir, "*.png")), key=natural_key)
            if not imgs:
                continue
            rec = {"id": vid, "page": pnum, "video_name": name,
                   "video_title": data.get("video_title", "") or "",
                   "video_url": data.get("video_url", "") or "",
                   "video_image": data.get("video_image", []) or [],
                   "local_dir": os.path.abspath(vdir), "image_count": len(imgs)}
            videos.append(rec)
            for k, p in enumerate(imgs):
                w = h = 0
                try:
                    with Image.open(p) as im:
                        w, h = im.size
                except Exception as e:
                    print(f"[warn] 读取图片 {p} 失败: {e}")
                images.append({"id": iid, "video_id": vid, "path": os.path.abspath(p),
                               "name": os.path.basename(p), "ord": k, "width": w, "height": h,
                               "is_long": 1 if (h and w and h / max(w, 1) >= args.long_ratio) else 0})
                iid += 1
            vid += 1
            n_new += 1
        print(f"page {page} done, total {len(videos)} videos", flush=True)

    st.videos, st.images = videos, images
    st.path = args.db
    st.save()
    print(f"indexed {len(videos)} videos, {len(images)} images -> {args.db} (new {n_new})")


if __name__ == "__main__":
    main()
