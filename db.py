# -*- coding: utf-8 -*-
"""
数据库层：负责建表、FTS5 索引维护、以及基础的增删改查。
图片文件本身仍留在本地磁盘，数据库只存索引信息（路径 + 元数据）。
"""
import os
import json
import sqlite3
from contextlib import contextmanager

import config

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;

-- 视频表：一个「同名文件夹 + 同名 json」为一个视频
CREATE TABLE IF NOT EXISTS videos (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    page         INTEGER NOT NULL,          -- 所属页码目录
    video_name   TEXT    NOT NULL,          -- 文件夹名（与 json 同名）
    video_title  TEXT    NOT NULL DEFAULT '',
    video_url    TEXT    NOT NULL DEFAULT '',
    video_image  TEXT    NOT NULL DEFAULT '[]',  -- json 里的原始图片 url 列表(JSON 文本)
    local_dir    TEXT    NOT NULL,          -- 截图文件夹绝对路径
    image_count  INTEGER NOT NULL DEFAULT 0,
    UNIQUE(page, video_name)
);
CREATE INDEX IF NOT EXISTS idx_videos_page  ON videos(page);
CREATE INDEX IF NOT EXISTS idx_videos_title ON videos(video_title);

-- 图片表：一个视频下多张关键截图（含长截图）
CREATE TABLE IF NOT EXISTS images (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    path     TEXT    NOT NULL UNIQUE,
    name     TEXT    NOT NULL,
    ord      INTEGER NOT NULL DEFAULT 0,   -- 排序序号
    width    INTEGER,
    height   INTEGER,
    is_long  INTEGER NOT NULL DEFAULT 0    -- 是否长截图（高宽比超阈值）
);
CREATE INDEX IF NOT EXISTS idx_images_video ON images(video_id);

-- FTS5：trigram 分词，支持中日英的「子串」检索（SQLite 3.34+）
-- 这是一个冗余索引表，内容随 videos 同步。
CREATE VIRTUAL TABLE IF NOT EXISTS videos_fts USING fts5(
    video_title,
    video_url,
    content='',
    tokenize='trigram'
);
"""

# trigram 需要 ≥3 个字符才能匹配；更短的 CJK 查询会降级为 LIKE
TRIGRAM_MIN = 3


def connect(db_path=None):
    db_path = os.path.abspath(db_path or config.DB_PATH)
    d = os.path.dirname(db_path)
    if d:
        os.makedirs(d, exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(conn):
    conn.executescript(SCHEMA)
    conn.commit()


@contextmanager
def tx(conn):
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def fts_delete(conn, video_id):
    conn.execute("DELETE FROM videos_fts WHERE rowid=?", (video_id,))


def fts_insert(conn, video_id, title, url):
    conn.execute(
        "INSERT INTO videos_fts(rowid, video_title, video_url) VALUES (?,?,?)",
        (video_id, title or "", url or ""),
    )


def upsert_video(conn, page, video_name, video_title, video_url,
                 video_image, local_dir, images):
    """插入或更新一个视频及其图片。images: [(path, name, ord, w, h, is_long), ...]"""
    cur = conn.cursor()
    cur.execute(
        "SELECT id FROM videos WHERE page=? AND video_name=?", (page, video_name)
    )
    row = cur.fetchone()
    if row:
        vid = row["id"]
        cur.execute(
            """UPDATE videos SET video_title=?, video_url=?, video_image=?,
                                local_dir=?, image_count=? WHERE id=?""",
            (video_title, video_url, json.dumps(video_image, ensure_ascii=False),
             local_dir, len(images), vid),
        )
        cur.execute("DELETE FROM images WHERE video_id=?", (vid,))
        fts_delete(cur, vid)
    else:
        cur.execute(
            """INSERT INTO videos(page, video_name, video_title, video_url,
                                  video_image, local_dir, image_count)
               VALUES (?,?,?,?,?,?,?)""",
            (page, video_name, video_title, video_url,
             json.dumps(video_image, ensure_ascii=False), local_dir, len(images)),
        )
        vid = cur.lastrowid
    fts_insert(cur, vid, video_title, video_url)
    cur.executemany(
        "INSERT INTO images(video_id, path, name, ord, width, height, is_long) "
        "VALUES (?,?,?,?,?,?,?)",
        [(vid, p, n, o, w, h, 1 if il else 0) for (p, n, o, w, h, il) in images],
    )
    return vid


def delete_video(conn, video_id):
    fts_delete(conn, video_id)
    conn.execute("DELETE FROM images WHERE video_id=?", (video_id,))
    conn.execute("DELETE FROM videos WHERE id=?", (video_id,))


def stats(conn):
    cur = conn.cursor()
    v = cur.execute("SELECT COUNT(*) c FROM videos").fetchone()["c"]
    i = cur.execute("SELECT COUNT(*) c FROM images").fetchone()["c"]
    p = cur.execute("SELECT COUNT(DISTINCT page) c FROM videos").fetchone()["c"]
    return {"videos": v, "images": i, "pages": p}
