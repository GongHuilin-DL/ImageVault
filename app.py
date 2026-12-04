# -*- coding: utf-8 -*-
"""
Web 服务入口：FastAPI
  GET  /api/config              前端布局参数
  GET  /api/stats               库统计
  POST /api/search              类 SQL 检索（JSON: {query, sort, order, page, page_size}）
  GET  /api/video/{id}          视频详情（含全部图片）
  GET  /api/image/{id}/file     以 FileResponse 提供本地图片（inline，可缓存）
  GET  /api/image/{id}/thumb    缩略图（按需缩放，缓存到磁盘 thumb 目录）
  POST /api/video               新增视频信息（写入本地 + 同步数据库）
"""
import os
import io
import json
import time
import hashlib

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from PIL import Image

import config
from db import connect, init_db, upsert_video, stats
from search import build_search_sql, compile_query

app = FastAPI(title="本地图片管理系统")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
THUMB_DIR = os.path.join(BASE_DIR, "thumbs")
os.makedirs(THUMB_DIR, exist_ok=True)

conn = connect()
init_db(conn)

# 兼容 Windows 上 PIL 编码名与 mime 的映射
_MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
         ".webp": "image/webp", ".bmp": "image/bmp", ".gif": "image/gif"}


def _mime(path):
    return _MIME.get(os.path.splitext(path)[1].lower(), "image/jpeg")


# ---------------- 模型 ----------------
class SearchReq(BaseModel):
    query: str = ""
    sort: str = "id"
    order: str = "desc"
    page: int = 1
    page_size: int = None


class VideoAdd(BaseModel):
    page: int
    video_name: str
    video_title: str = ""
    video_url: str = ""
    video_image: list = []
    image_paths: list = []          # 已存在于本地的图片绝对路径（可选）
    image_urls: list = []           # 需要下载的图片 URL（可选，best-effort）


# ---------------- 接口 ----------------
@app.get("/api/config")
def api_config():
    return {"ui": config.UI_CONFIG, "data_root": config.DATA_ROOT,
            "stats": stats(conn)}


@app.get("/api/stats")
def api_stats():
    return stats(conn)


@app.get("/api/fields")
def api_fields():
    return {
        "fields": [
            {"name": "title", "desc": "视频标题（中/日/英子串）", "type": "text"},
            {"name": "url", "desc": "视频链接", "type": "text"},
            {"name": "name", "desc": "视频文件夹名", "type": "text"},
            {"name": "path", "desc": "本地目录", "type": "text"},
            {"name": "page", "desc": "页码", "type": "number"},
            {"name": "images", "desc": "截图数量", "type": "number"},
            {"name": "id", "desc": "视频 ID", "type": "number"},
        ],
        "operators": ["=", "!=", ">", ">=", "<", "<=", ":", "LIKE", "IN", "NOT IN", "BETWEEN", "IS NULL"],
    }


@app.post("/api/search")
def api_search(req: SearchReq):
    page = max(1, int(req.page or 1))
    page_size = int(req.page_size or config.UI_CONFIG["page_size"])
    page_size = max(1, min(page_size, 500))
    try:
        rows_sql, count_sql, params, fts_used = build_search_sql(
            req.query, req.sort, req.order, page_size, (page - 1) * page_size)
    except ValueError as e:
        raise HTTPException(400, detail=f"查询语法错误: {e}")
    t0 = time.time()
    total = conn.execute(count_sql, params).fetchone()["c"]
    rows = conn.execute(rows_sql, params).fetchall()
    # 每个视频取一张封面图（第一张）
    items = []
    for r in rows:
        cover = conn.execute(
            "SELECT id, width, height, is_long FROM images WHERE video_id=? ORDER BY ord, id LIMIT 1",
            (r["id"],)).fetchone()
        items.append({
            "id": r["id"], "page": r["page"], "video_name": r["video_name"],
            "video_title": r["video_title"], "video_url": r["video_url"],
            "image_count": r["image_count"], "local_dir": r["local_dir"],
            "cover": ({"id": cover["id"], "w": cover["width"], "h": cover["height"],
                       "is_long": bool(cover["is_long"])} if cover else None),
        })
    return {"total": total, "page": page, "page_size": page_size,
            "took_ms": round((time.time() - t0) * 1000, 1),
            "fts": fts_used, "items": items}


@app.get("/api/video/{vid}")
def api_video(vid: int):
    v = conn.execute("SELECT * FROM videos WHERE id=?", (vid,)).fetchone()
    if not v:
        raise HTTPException(404, "video not found")
    imgs = conn.execute(
        "SELECT id, name, ord, width, height, is_long, path FROM images "
        "WHERE video_id=? ORDER BY ord, id", (vid,)).fetchall()
    nxt = conn.execute("SELECT id FROM videos WHERE id>? ORDER BY id LIMIT 1", (vid,)).fetchone()
    prv = conn.execute("SELECT id FROM videos WHERE id<? ORDER BY id DESC LIMIT 1", (vid,)).fetchone()
    return {
        "id": v["id"], "page": v["page"], "video_name": v["video_name"],
        "video_title": v["video_title"], "video_url": v["video_url"],
        "video_image": json.loads(v["video_image"] or "[]"),
        "local_dir": v["local_dir"], "image_count": v["image_count"],
        "images": [{"id": i["id"], "name": i["name"], "w": i["width"], "h": i["height"],
                    "is_long": bool(i["is_long"])} for i in imgs],
        "prev_id": prv["id"] if prv else None,
        "next_id": nxt["id"] if nxt else None,
    }


def _image_path(iid):
    r = conn.execute("SELECT path FROM images WHERE id=?", (iid,)).fetchone()
    if not r:
        raise HTTPException(404, "image not found")
    if not os.path.isfile(r["path"]):
        raise HTTPException(404, "image file missing")
    return r["path"]


@app.get("/api/image/{iid}/file")
def api_image_file(iid: int):
    p = _image_path(iid)
    return FileResponse(p, media_type=_mime(p),
                        headers={"Cache-Control": "public, max-age=604800, immutable"})


@app.get("/api/image/{iid}/thumb")
def api_image_thumb(iid: int, w: int = 400, h: int = 400):
    src = _image_path(iid)
    w, h = max(32, min(w, 1200)), max(32, min(h, 2000))
    key = hashlib.md5(f"{src}|{w}|{h}".encode("utf-8")).hexdigest() + ".jpg"
    out = os.path.join(THUMB_DIR, key)
    if not os.path.isfile(out) or os.path.getmtime(out) < os.path.getmtime(src):
        try:
            im = Image.open(src).convert("RGB")
            im.thumbnail((w, h))
            im.save(out, "JPEG", quality=82)
        except Exception as e:
            raise HTTPException(500, str(e))
    return FileResponse(out, media_type="image/jpeg",
                        headers={"Cache-Control": "public, max-age=604800, immutable"})


@app.post("/api/video")
def api_add_video(v: VideoAdd):
    """新增视频：在 {DATA_ROOT}/{page}/{video_name}/ 下落地图片，并同步索引。"""
    import urllib.request
    out_dir = os.path.join(config.DATA_ROOT, str(v.page), v.video_name)
    os.makedirs(out_dir, exist_ok=True)
    # 1) 复制/下载图片
    saved = []
    for k, ip in enumerate(v.image_paths):
        if not os.path.isfile(ip):
            continue
        dst = os.path.join(out_dir, os.path.basename(ip))
        if os.path.abspath(ip) != os.path.abspath(dst):
            with open(ip, "rb") as fsrc, open(dst, "wb") as fdst:
                fdst.write(fsrc.read())
        saved.append(dst)
    for k, u in enumerate(v.image_urls):
        try:
            dst = os.path.join(out_dir, f"img_{k+1:03d}.jpg")
            urllib.request.urlretrieve(u, dst)
            saved.append(dst)
        except Exception as e:
            print(f"[warn] 下载失败 {u}: {e}")
    if not saved:
        raise HTTPException(400, "没有可用的图片（image_paths / image_urls 均无效）")
    # 2) 写 json（与截图目录同名配对）
    json_path = out_dir + ".json"
    data = {"video_url": v.video_url, "video_title": v.video_title,
            "video_image": v.video_image or v.image_urls}
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    # 3) 同步数据库
    long_ratio = config.UI_CONFIG["long_image_ratio"]
    imgs = []
    for idx, p in enumerate(sorted(saved)):
        try:
            with Image.open(p) as im:
                w, h = im.size
        except Exception:
            w = h = None
        imgs.append((p, os.path.basename(p), idx, w, h,
                     bool(w and h and h / max(w, 1) >= long_ratio)))
    vid = upsert_video(conn, v.page, v.video_name, v.video_title,
                       v.video_url, data["video_image"], out_dir, imgs)
    return {"id": vid, "local_dir": out_dir, "json": json_path, "image_count": len(imgs)}


# 前端静态资源（放在最后挂载，避免覆盖 /api）
app.mount("/", StaticFiles(directory=os.path.join(BASE_DIR, "web"), html=True), name="web")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=config.HOST, port=config.PORT)
