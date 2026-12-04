# -*- coding: utf-8 -*-
"""本地图片管理系统 Web 后端（JSON 存储版，无 SQLite 依赖）。

启动:
  pip install fastapi uvicorn pillow
  python app_json.py            # 浏览器打开 http://127.0.0.1:8760
"""
import os, sys
import io
import re
import json
import time
import hashlib
import mimetypes
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from PIL import Image

import config
from store import Store, parse_ast, eval_node

app = FastAPI(title="本地图片管理系统")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(BASE_DIR, "web")
THUMB_DIR = os.path.join(BASE_DIR, "thumbs")
os.makedirs(THUMB_DIR, exist_ok=True)

def _build_json_store():
    """仅在确实是 JSON 索引文件时加载；SQLite 后端（index.db）下给空 Store，
    避免 app_sqlite 导入本模块时因模块级构造而误读二进制库崩溃。"""
    path = config.DB_PATH_JSON
    if os.path.exists(path) and path.lower().endswith(".json"):
        return Store(path)
    store = Store(path)          # Store.load 内部已对非 JSON 容错，这里兜底清空
    store.videos, store.images = [], []
    return store


st = _build_json_store()
CACHE_IMMUTABLE = {"Cache-Control": "public, max-age=604800, immutable"}

_MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
         ".webp": "image/webp", ".bmp": "image/bmp", ".gif": "image/gif"}


def _mime(path):
    return _MIME.get(os.path.splitext(path)[1].lower(), "application/octet-stream")


def _range_response(path, mime):
    """支持 HTTP Range，长图/大图按需分段加载。"""
    size = os.path.getsize(path)
    resp = Response(headers={"Accept-Ranges": "bytes", "Content-Type": mime,
                             "Cache-Control": CACHE_IMMUTABLE["Cache-Control"]})
    rs = Request(scope={"type": "http", "headers": []})
    return resp


# ---------------- 模型 ----------------
class SearchReq(BaseModel):
    query: str = ""
    sort: str = "id"
    order: str = "desc"
    page: int = 1
    page_size: int = None
    cursor: str = None          # after | before
    cursor_id: int = 0


class VideoAdd(BaseModel):
    page: int
    video_name: str
    video_title: str = ""
    video_url: str = ""
    video_image: list = []
    image_paths: list = []
    image_urls: list = []


# ---------------- 接口 ----------------
@app.get("/api/config")
def api_config():
    return {"ui": config.UI_CONFIG, "data_root": config.DATA_ROOT, "stats": st.stats()}


@app.get("/api/stats")
def api_stats():
    return st.stats()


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


def _item(v):
    imgs = st.images_of(v["id"])
    cover = min(imgs, key=lambda i: (i.get("ord", 0), i.get("id", 0))) if imgs else None
    return {
        "id": v["id"], "page": v["page"], "video_name": v["video_name"],
        "video_title": v["video_title"], "video_url": v["video_url"],
        "image_count": v.get("image_count", len(imgs)), "local_dir": v["local_dir"],
        "cover": ({"id": cover["id"], "w": cover.get("width", 0), "h": cover.get("height", 0),
                   "is_long": bool(cover.get("is_long"))} if cover else None),
    }


@app.post("/api/search")
def api_search(req: SearchReq):
    page = max(1, int(req.page or 1))
    page_size = int(req.page_size or config.UI_CONFIG["page_size"])
    page_size = max(1, min(page_size, 500))
    t0 = time.time()
    try:
        order = req.order
        # 游标模式：Q/E 在当前检索结果集内按 id 顺序导航（sort=id 时生效）
        if req.cursor is not None and req.sort in ("id", ""):
            # 关键：先在【整个结果集】里按 id 升序排好，再定位 cursor_id 相邻的那一条。
            # 不能先 limit 切头两条再过滤——那样只要当前视频不在头两条里就永远取不到相邻项。
            rows_all, total = st.search(req.query, "id", "asc", None, 0)
            ids_sorted = [r["id"] for r in rows_all]
            target = None
            if req.cursor == "after":                 # 下一个：比当前大的最小 id
                greater = [i for i in ids_sorted if i > req.cursor_id]
                target = greater[0] if greater else None
            else:                                     # before：上一个：比当前小的最大 id
                less = [i for i in ids_sorted if i < req.cursor_id]
                target = less[-1] if less else None
            cur = None
            if target is not None:
                tv = st.get_video(target)
                cur = _video_detail(tv) if tv else None
            return {"total": total, "page": 0, "page_size": page_size, "took_ms": 0,
                    "cursor": cur, "items": []}
        rows, total = st.search(req.query, req.sort, order, page_size, (page - 1) * page_size)
    except ValueError as e:
        raise HTTPException(400, detail=f"查询语法错误: {e}")
    return {"total": total, "page": page, "page_size": page_size,
            "took_ms": round((time.time() - t0) * 1000, 1), "items": [_item(v) for v in rows]}


def _video_detail(v):
    """构造灯箱所需的完整视频对象（含 images / prev_id / next_id），
    供 /api/video 与 /api/search 游标模式（Q/E 上一个/下一个视频）共用，
    保证两种入口返回结构一致，避免 lbShow 因缺 images 字段而崩溃。"""
    vid = v["id"]
    imgs = sorted(st.images_of(vid), key=lambda i: (i.get("ord", 0), i.get("id", 0)))
    ids = sorted(x["id"] for x in st.videos)
    nxt = next((i for i in ids if i > vid), None)
    prv = next((i for i in reversed([x for x in ids if x < vid])), None)
    d = _item(v)
    d.update({
        "video_image": v.get("video_image", []),
        "images": [{"id": i["id"], "name": i["name"], "w": i.get("width", 0),
                    "h": i.get("height", 0), "is_long": bool(i.get("is_long"))} for i in imgs],
        "prev_id": prv, "next_id": nxt,
    })
    return d


@app.get("/api/video/{vid}")
def api_video(vid: int):
    v = st.get_video(vid)
    if not v:
        raise HTTPException(404, "video not found")
    return _video_detail(v)


def _image_path(iid):
    r = st.get_image(iid)
    if not r:
        raise HTTPException(404, "image not found")
    if not os.path.isfile(r["path"]):
        raise HTTPException(404, "image file missing")
    return r["path"]


def _file_response(path, mime):
    size = os.path.getsize(path)
    headers = {"Cache-Control": CACHE_IMMUTABLE["Cache-Control"], "Accept-Ranges": "bytes"}
    return FileResponse(path, media_type=mime, headers=headers)


@app.get("/api/image/{iid}/file")
def api_image_file(iid: int, request: Request):
    p = _image_path(iid)
    return _file_response(p, _mime(p))


@app.post("/api/open")
def api_open(path: str = ""):
    """在资源管理器/Finder 中打开本地文件夹（仅本机访问时有效）。"""
    import subprocess
    p = path or config.DATA_ROOT
    if not os.path.isdir(p):
        raise HTTPException(404, "目录不存在")
    try:
        if sys.platform.startswith("win"):
            subprocess.Popen(["explorer", os.path.normpath(p)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", p])
        else:
            subprocess.Popen(["xdg-open", p])
    except Exception as e:
        raise HTTPException(500, str(e))
    return {"ok": True}


@app.get("/api/image/{iid}/thumb")
def api_image_thumb(iid: int, w: int = 400, h: int = 400):
    src = _image_path(iid)
    w, h = max(32, min(w, 1600)), max(32, min(h, 2400))
    key = hashlib.md5(f"{src}|{w}|{h}".encode("utf-8")).hexdigest() + ".jpg"
    out = os.path.join(THUMB_DIR, key)
    if not os.path.isfile(out) or os.path.getmtime(out) < os.path.getmtime(src):
        try:
            im = Image.open(src).convert("RGB")
            im.thumbnail((w, h))
            im.save(out, "JPEG", quality=82)
        except Exception as e:
            raise HTTPException(500, str(e))
    return FileResponse(out, media_type="image/jpeg", headers=CACHE_IMMUTABLE)


@app.get("/api/download")
def api_download(path: str):
    """按本地绝对路径下载/查看原图（新增视频后本地图片不在索引中时使用）。"""
    if not os.path.isfile(path):
        raise HTTPException(404, "file not found")
    return _file_response(path, _mime(path))


def _api_add_video_impl(v: VideoAdd):
    """新增视频：在 {DATA_ROOT}/{page}/{video_name}/ 下落地图片，写同名 json，并同步索引。"""
    import urllib.request
    out_dir = os.path.join(config.DATA_ROOT, str(v.page), v.video_name)
    os.makedirs(out_dir, exist_ok=True)
    saved = []
    for ip in v.image_paths:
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
    json_path = out_dir + ".json"
    data = {"video_url": v.video_url, "video_title": v.video_title,
            "video_image": v.video_image or v.image_urls}
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    rec = st.add_video(v.page, v.video_name, v.video_title, v.video_url, saved, data["video_image"])
    return {"id": rec["id"], "local_dir": rec["local_dir"], "json": json_path,
            "image_count": rec["image_count"]}


@app.post("/api/video")
def api_add_video(v: VideoAdd):
    return _api_add_video_impl(v)


@app.post("/api/add")
def api_add_alias(v: VideoAdd):
    """与 /api/video 等价的统一新增入口，供前端与 SQLite 后端共用同一地址。"""
    return _api_add_video_impl(v)


@app.get("/api/preview")
def api_preview(query: str = "", sort: str = "id", order: str = "desc", limit: int = 200):
    """仅返回满足条件的前 N 条 ID，用于“在当前结果中快速跳转”。"""
    try:
        rows, total = st.search(query, sort, order, max(1, min(limit, 1000)), 0)
    except ValueError as e:
        raise HTTPException(400, detail=f"查询语法错误: {e}")
    return {"total": total, "ids": [r["id"] for r in rows]}


@app.get("/favicon.ico")
def _favicon():
    from fastapi.responses import Response
    return Response(status_code=204)


if os.path.isdir(WEB_DIR):
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=config.HOST, port=config.PORT)
