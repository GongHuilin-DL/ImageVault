# -*- coding: utf-8 -*-
"""
全局配置：数据路径、数据库路径、以及「可由参数控制的 UI 布局」。
所有界面布局相关的可调项集中在此，前端通过 /api/config 读取。
"""
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ---------------- 路径配置 ----------------
# 本地数据根目录（保持你原有的 scj3 结构：scj3/{page}/{video}/{*.jpg} + {video}.json）
DATA_ROOT = os.environ.get("IMG_DATA_ROOT", "scj3")
# 索引数据库文件路径
DB_PATH = os.environ.get("IMG_DB_PATH", os.path.join(BASE_DIR, "index.db"))
# 索引文件（JSON 后端）：SQLite 不可用时使用；STORE=json 强制使用
DB_PATH_JSON = os.environ.get("IMG_DB_JSON", os.path.join(BASE_DIR, "index.json"))
STORE = os.environ.get("IMG_STORE", "auto").lower()  # auto | json | sqlite
CASE_SENSITIVE = os.environ.get("IMG_CASE_SENSITIVE", "0") == "1"
# 服务监听
HOST = os.environ.get("IMG_HOST", "127.0.0.1")
PORT = int(os.environ.get("IMG_PORT", "8760"))

# ---------------- UI 布局参数（前端可读、可覆盖） ----------------
UI_CONFIG = {
    "case_sensitive": CASE_SENSITIVE,
    # 瀑布流列数策略：0 表示按 column_width 自适应；>0 表示固定列数
    "column_count": 0,
    # 固定列宽（column_count=0 时生效），瀑布流会按容器宽度排布
    "column_width": 240,
    # 卡片间距（px）
    "gap": 14,
    # 卡片内图片最大高度（px），超过则按长图样式裁剪预览
    "card_max_height": 260,
    # 长图判定：图片高宽比超过该值视为长截图（展示「长图」角标 + 特殊样式）
    "long_image_ratio": 1.8,
    # 每页加载数量（无限滚动分页）
    "page_size": 60,
    # 主题：dark / light
    "theme": "dark",
    # 是否在卡片上显示标题
    "show_title": True,
    # 是否在卡片上显示页码/图片数等信息
    "show_meta": True,
    # 缩略图填充方式：cover（裁剪填满）/ contain（完整显示）
    "thumb_fit": "cover",
}

# 支持的图片扩展名
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}
