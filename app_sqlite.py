# -*- coding: utf-8 -*-
"""SQLite+FTS5 后端启动入口（数万规模推荐）。
先建索引: python build_index.py --root scj3
再启动:   python app_sqlite.py
用 IMG_STORE=sqlite 环境变量也可让 app.py 走此后端。"""
import os
import time

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse

import hashlib
from PIL import Image
from fastapi.responses import FileResponse

import config
import db as _db
from search import build_search_sql
from app_json import app, _mime, _file_response, THUMB_DIR, SearchReq, VideoAdd  # 复用公共接口与静态挂载

# 关键：app_json 在导入时已用【空 JSON Store】注册了同名路由；Starlette 按注册
# 顺序取第一个命中，若不移除，SQLite 后端的搜索/视频/图片会全部落到空 JSON 版本
# （表现为页面能打开但无数据、缩略图 404）。这里先删掉同名旧路由，再注册 SQLite 版。
from starlette.routing import Mount

_OVERRIDE_PATHS = {
    "/api/stats", "/api/config", "/api/search", "/api/add", "/api/video",
    "/api/video/{vid}", "/api/image/{iid}/file", "/api/image/{iid}/thumb",
}
# 关键：app_json 把 StaticFiles 挂到了根路径 "/"，是兜底路由。若直接把 SQLite 版
# API 路由 append 到列表尾部，它们会排到该 Mount 之后，导致 /api/* 先被 StaticFiles
# 拦截（POST→405、GET 找不到文件→404）。这里先把 Mount 摘出来，等下面 SQLite 路由
# 注册完，再在文件末尾把 Mount 重新挂回最后，保证 /api/* 永远优先匹配。
_mounts = [r for r in app.routes if isinstance(r, Mount)]
app.routes[:] = [r for r in app.routes
                 if getattr(r, "path", None) not in _OVERRIDE_PATHS
                 and not isinstance(r, Mount)]

# 注意：不在模块级共享同一个 sqlite 连接。FastAPI 的同步端点运行在线程池的
# 不同线程里，跨线程共用连接会抛 "SQLite objects created in a thread can only be
# used in that same thread"。因此每个请求用 _conn() 开一个短连接（SQLite 开连接
# 很轻），配合 check_same_thread=False 彻底解耦线程。
def _conn():
    c = _db.connect()
    _db.init_db(c)
    return c


def _item_from_row(c, r):
    cover = c.execute(
        "SELECT id, width, height, is_long FROM images WHERE video_id=? ORDER BY ord, id LIMIT 1",
        (r["id"],)).fetchone()
    return {
        "id": r["id"], "page": r["page"], "video_name": r["video_name"],
        "video_title": r["video_title"], "video_url": r["video_url"],
        "image_count": r["image_count"] or 0, "local_dir": r["local_dir"] or "",
        "cover": ({"id": cover["id"], "w": cover["width"], "h": cover["height"],
                   "is_long": bool(cover["is_long"])} if cover else None),
    }


def _video_detail_sqlite(c, vid):
    """构造灯箱所需的完整视频对象（含 images / prev_id / next_id），
    供 /api/video 与 /api/search 游标模式（Q/E 上一个/下一个视频）共用，
    保证两种入口返回结构一致，避免 lbShow 因缺 images 字段而崩溃。"""
    import json as _json
    v = c.execute("SELECT * FROM videos WHERE id=?", (vid,)).fetchone()
    if not v:
        return None
    imgs = c.execute(
        "SELECT id, name, ord, width, height, is_long, path FROM images "
        "WHERE video_id=? ORDER BY ord, id", (vid,)).fetchall()
    ids = [r["id"] for r in c.execute("SELECT id FROM videos ORDER BY id")]
    d = _item_from_row(c, v)
    d.update({
        "video_image": _json.loads(v["video_image"] or "[]"),
        "images": [{"id": i["id"], "name": i["name"], "w": i["width"], "h": i["height"],
                    "is_long": bool(i["is_long"])} for i in imgs],
        "prev_id": next((i for i in reversed(ids) if i < vid), None),
        "next_id": next((i for i in ids if i > vid), None),
    })
    return d


@app.get("/api/stats")
def api_stats_sqlite():
    c = _conn()
    try:
        return _db.stats(c)
    finally:
        c.close()


@app.get("/api/config")
def api_config_sqlite():
    c = _conn()
    try:
        return {"ui": config.UI_CONFIG, "data_root": config.DATA_ROOT, "stats": _db.stats(c)}
    finally:
        c.close()


@app.post("/api/search")
def api_search_sqlite(req: SearchReq):
    page = max(1, int(req.page or 1))
    page_size = max(1, min(int(req.page_size or config.UI_CONFIG["page_size"]), 500))
    t0 = time.time()
    c = _conn()
    try:
        # 游标模式：Q/E 在当前检索结果集内按 id 顺序导航（与 JSON 后端行为一致）
        if req.cursor is not None and req.sort in ("id", ""):
            sql_all, _, params_all, _ = build_search_sql(
                req.query, "id", "asc", None, 0)
            ids_sorted = [r["id"] for r in c.execute(sql_all, params_all).fetchall()]
            target = None
            if req.cursor == "after":                 # 下一个：比当前大的最小 id
                greater = [i for i in ids_sorted if i > req.cursor_id]
                target = greater[0] if greater else None
            else:                                     # before：上一个：比当前小的最大 id
                less = [i for i in ids_sorted if i < req.cursor_id]
                target = less[-1] if less else None
            cur = _video_detail_sqlite(c, target) if target is not None else None
            return {"total": len(ids_sorted), "page": 0, "page_size": page_size,
                    "took_ms": 0, "cursor": cur, "items": []}

        try:
            sql, count_sql, params, _fts = build_search_sql(
                req.query, req.sort, req.order, page_size, (page - 1) * page_size)
        except ValueError as e:
            raise HTTPException(400, detail=f"查询语法错误: {e}")
        dbg_count = c.execute("SELECT COUNT(*) c FROM videos").fetchone()["c"]
        total = c.execute(count_sql, params).fetchone()["c"]
        rows = [dict(r) for r in c.execute(sql, params).fetchall()]
        print(f"[search] db={os.path.abspath(config.DB_PATH)} videos_in_db={dbg_count} "
              f"query={req.query!r} sort={req.sort!r} order={req.order!r} -> total={total}")
        return {"total": total, "page": page, "page_size": page_size,
                "took_ms": round((time.time() - t0) * 1000, 1),
                "items": [_item_from_row(c, r) for r in rows]}
    finally:
        c.close()


@app.get("/api/video/{vid}")
def api_video_sqlite(vid: int):
    c = _conn()
    try:
        d = _video_detail_sqlite(c, vid)
        if not d:
            raise HTTPException(404, "video not found")
        return d
    finally:
        c.close()


def _image_path(iid):
    c = _conn()
    try:
        r = c.execute("SELECT path FROM images WHERE id=?", (iid,)).fetchone()
        if not r:
            raise HTTPException(404, "image not found")
        if not os.path.isfile(r["path"]):
            raise HTTPException(404, "image file missing")
        return r["path"]
    finally:
        c.close()


@app.get("/api/image/{iid}/file")
def api_image_file_sqlite(iid: int, request: Request):
    return _file_response(_image_path(iid), _mime(_image_path(iid)))


@app.get("/api/image/{iid}/thumb")
def api_image_thumb_sqlite(iid: int, w: int = 400, h: int = 400):
    src = _image_path(iid)
    w, h = max(32, min(w, 1600)), max(32, min(h, 2400))
    key = hashlib.md5(f"{src}|{w}|{h}".encode()).hexdigest() + ".jpg"
    out = os.path.join(THUMB_DIR, key)
    if not os.path.isfile(out) or os.path.getmtime(out) < os.path.getmtime(src):
        im = Image.open(src).convert("RGB")
        im.thumbnail((w, h))
        im.save(out, "JPEG", quality=82)
    return FileResponse(out, media_type="image/jpeg",
                        headers={"Cache-Control": "public, max-age=604800, immutable"})


@app.post("/api/video")
def api_add_video_sqlite_alias(v: VideoAdd):
    """兼容旧前端：/api/video 同样走 SQLite 入库，避免落到 JSON 处理器写空库。"""
    return api_add_video_sqlite(v)


@app.post("/api/add")
def api_add_video_sqlite(v: VideoAdd):
    """新增视频（SQLite 后端）：图片落地到 {DATA_ROOT}/{page}/{video_name}/，
    写同名 json，并同步进 index.db（含 FTS5）。行为与 JSON 后端一致。"""
    import json as _json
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
    video_image = v.video_image or v.image_urls
    data = {"video_url": v.video_url, "video_title": v.video_title,
            "video_image": video_image}
    with open(json_path, "w", encoding="utf-8") as f:
        _json.dump(data, f, ensure_ascii=False, indent=2)
    # 读取图片宽高并判定长图，口径与 build_index.scan_page 一致
    long_ratio = float(getattr(config, "UI_CONFIG", {}).get("long_ratio", 1.8))
    images = []
    for idx, p in enumerate(saved):
        w = h = 0
        try:
            with Image.open(p) as im:
                w, h = im.size
        except Exception:
            pass
        is_long = bool(w and h and h / max(w, 1) >= long_ratio)
        images.append((p, os.path.basename(p), idx, w, h, is_long))
    conn = _db.connect(config.DB_PATH)
    try:
        vid = _db.upsert_video(conn, v.page, v.video_name, v.video_title,
                               v.video_url, video_image, out_dir, images)
        conn.commit()
    finally:
        conn.close()
    return {"id": vid, "local_dir": out_dir, "json": json_path,
            "image_count": len(images)}


# 静态根挂载放最后：确保上面的 /api/* 路由优先命中，不被 StaticFiles 吞掉
app.routes.extend(_mounts)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=config.HOST, port=config.PORT)
