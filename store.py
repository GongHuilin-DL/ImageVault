# -*- coding: utf-8 -*-
"""
JSON 存储后端（免 SQLite 依赖，便于在受限环境/纯静态部署场景使用）。

- 索引文件 index.json：{"videos": [...], "images": [...]}，图片仍留在本地磁盘。
- 检索语法与 search.py 完全一致（复用词法分析器），在 Python 侧对内存记录求值。
"""
import os
import re
import json
import time

import config
from search import tokenize, FIELDS, _literal

INDEX_VERSION = 1
REV = {v: k for k, v in FIELDS.items()}
TEXT_FIELDS = {"video_title", "video_url", "video_name", "local_dir"}


# ---------------- AST 解析器（复用 search.tokenize） ----------------
class ASTParser:
    def __init__(self, toks):
        self.toks = toks
        self.i = 0

    def peek(self):
        return self.toks[self.i]

    def accept(self, kind, val=None):
        t = self.peek()
        if t.kind == kind and (val is None or t.val == val):
            self.i += 1
            return t
        return None

    def parse(self):
        node = self.parse_expr()
        if self.peek().kind != "eof":
            raise ValueError(f"语法错误：多余的内容 {self.peek()}")
        return node

    def parse_expr(self):
        node = self.parse_term()
        while self.accept("ident", "OR"):
            node = ("OR", node, self.parse_term())
        return node

    def parse_term(self):
        node = self.parse_factor()
        while True:
            if self.accept("ident", "AND"):
                node = ("AND", node, self.parse_factor())
            elif self.peek().kind in ("lparen", "ident", "word", "str", "num") and self._is_term_start():
                node = ("AND", node, self.parse_factor())
            else:
                break
        return node

    def _is_term_start(self):
        t = self.peek()
        if t.kind == "ident" and t.val == "NOT":
            return True
        if t.kind == "word" and t.val.upper() == "NOT":
            return True
        if t.kind == "lparen":
            return True
        return t.val.lower() in FIELDS

    def parse_factor(self):
        if self.accept("ident", "NOT") or (self.peek().kind == "word" and self.peek().val.upper() == "NOT" and self.accept("word", "NOT")):
            return ("NOT", self.parse_factor())
        if self.accept("lparen", "("):
            node = self.parse_expr()
            if not self.accept("rparen", ")"):
                raise ValueError("语法错误：缺少右括号")
            return node
        return self.parse_predicate()

    def parse_predicate(self):
        t = self.peek()
        if t.kind in ("ident", "word") and t.val.lower() in FIELDS:
            self.accept(t.kind, t.val)
            field = REV.get(FIELDS[t.val.lower()], FIELDS[t.val.lower()].split(".")[-1])
            return self._finish(field)
        if t.kind == "str":
            self.accept("str")
            return ("free", _literal(t))
        self.accept("word") or self.accept("ident")
        return ("free", t.val)

    def _finish(self, field):
        if self.accept("colon", ":"):
            return self._cmp(field, ":", self._value())
        if self.accept("ident", "LIKE") or self.accept("word", "LIKE"):
            v = _literal(self._value())
            return ("like", field, "%" + str(v) + "%")
        if self.accept("ident", "IS") or self.accept("word", "IS"):
            neg = bool(self.accept("ident", "NOT") or self.accept("word", "NOT"))
            self.accept("ident", "NULL") or self.accept("word", "NULL")
            return ("NOT", ("isnull", field)) if neg else ("isnull", field)
        neg_in = bool(self.accept("ident", "NOT") or self.accept("word", "NOT"))
        if self.accept("ident", "IN") or self.accept("word", "IN"):
            self.expect_lparen()
            vals = [self._value()]
            while self.accept("comma", ","):
                vals.append(self._value())
            self.expect_rparen()
            node = ("in", field, [_literal(v) for v in vals])
            return ("NOT", node) if neg_in else node
        if self.accept("ident", "BETWEEN") or self.accept("word", "BETWEEN"):
            a, b = self._value(), self._value()
            if not (self.accept("ident", "AND") or self.accept("word", "AND")):
                raise ValueError("BETWEEN 缺少 AND")
            return ("between", field, _literal(a), _literal(b))
        op = self.peek()
        if op.kind == "colon":
            self.accept("colon")
            return self._cmp(field, ":", self._value())
        if op.kind == "op" and op.val in ("=", "!=", "<>", ">", ">=", "<", "<="):
            self.accept("op", op.val)
            return self._cmp(field, op.val, self._value())
        raise ValueError(f"字段后缺少比较运算符，遇到 {op}")

    def expect_lparen(self):
        if not self.accept("lparen", "("):
            raise ValueError("期望 '('")

    def expect_rparen(self):
        if not self.accept("rparen", ")"):
            raise ValueError("期望 ')'")

    def _value(self):
        t = self.peek()
        if t.kind in ("str", "num"):
            self.accept(t.kind)
            return t
        if t.kind in ("ident", "word") and t.val.upper() == "NULL":
            self.accept(t.kind)
            return ("null", None)
        self.accept("word") or self.accept("ident") or self.accept("num") or self.accept("str")
        return t

    def _cmp(self, field, op, val):
        return ("cmp", field, op, _literal(val))


def parse_ast(query):
    query = (query or "").strip()
    if not query:
        return None
    return ASTParser(tokenize(query)).parse()


# ---------------- 求值 ----------------
def _get(rec, field):
    if field == "images":
        return rec.get("image_count", len(rec.get("images", [])))
    return rec.get(field)


def _as_num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _contains(hay, needle):
    hay = str(hay or "")
    if not config.UI_CONFIG.get("case_sensitive", False):
        return str(needle).lower() in hay.lower()
    return str(needle) in hay


def _cmp_vals(a, b, op):
    if op in (">", ">=", "<", "<="):
        na, nb = _as_num(a), _as_num(b)
        if na is None or nb is None:
            return False
        return {">": na > nb, ">=": na >= nb, "<": na < nb, "<=": na <= nb}[op]
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return {"=": a == b, "!=": a != b}[op]
    eq = _contains(a, b) if op == "=" else not _contains(a, b)
    return eq if op == "=" else not eq


def eval_node(node, rec):
    if node is None:
        return True
    kind = node[0]
    if kind == "AND":
        return eval_node(node[1], rec) and eval_node(node[2], rec)
    if kind == "OR":
        return eval_node(node[1], rec) or eval_node(node[2], rec)
    if kind == "NOT":
        return not eval_node(node[1], rec)
    if kind == "free":
        return any(_contains(rec.get(f, ""), node[1]) for f in ("video_title", "video_url"))
    if kind == "isnull":
        v = _get(rec, node[1])
        return v is None or v == ""
    if kind == "like":
        pat = str(node[2]).replace("%", ".*").replace("_", ".")
        return bool(re.search(pat, str(_get(rec, node[1]) or ""), re.I))
    if kind == "in":
        v = _get(rec, node[1])
        return any(_cmp_vals(v, x, "=") for x in node[2])
    if kind == "between":
        v, a, b = _get(rec, node[1]), node[2], node[3]
        return not (v is None or a is None or b is None) and (
            (v >= a <= b) if isinstance(v, (int, float)) else str(a) <= str(v) <= str(b))
    if kind == "cmp":
        _, field, op, val = node
        if op == ":" and field in TEXT_FIELDS:
            return _contains(_get(rec, field), val)
        return _cmp_vals(_get(rec, field), val, op)
    return True


# ---------------- 存储 ----------------
class Store:
    def __init__(self, path=None):
        self.path = path or config.DB_PATH_JSON
        self.videos = []
        self.images = []
        self.mtime = 0
        self.load()

    def load(self, force=False):
        m = os.path.getmtime(self.path) if os.path.exists(self.path) else 0
        if not force and m == self.mtime:
            return
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    d = json.load(f)
                self.videos, self.images = d.get("videos", []), d.get("images", [])
            except (UnicodeDecodeError, json.JSONDecodeError, OSError) as e:
                # 指向的并非 JSON 索引（例如 SQLite 的 index.db），优雅降级为空，
                # 避免 SQLite 后端导入 app_json 时因模块级构造 Store 而崩溃。
                print(f"[store] 警告：{self.path} 不是有效的 JSON 索引，按空处理（{e}）")
                self.videos, self.images = [], []
        self.mtime = m

    def save(self):
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"version": INDEX_VERSION, "updated_at": time.time(),
                       "videos": self.videos, "images": self.images}, f, ensure_ascii=False)
        os.replace(tmp, self.path)
        self.load(force=True)

    # —— 查询 ——
    def search(self, query, sort="id", order="desc", limit=None, offset=0):
        self.load()
        ast = parse_ast(query)
        rows = [v for v in self.videos if eval_node(ast, v)] if ast else list(self.videos)
        reverse = str(order).lower() != "asc"
        if sort == "title":
            rows.sort(key=lambda v: str(v.get("video_title") or ""), reverse=reverse)
        elif sort == "page":
            rows.sort(key=lambda v: v.get("page", 0), reverse=reverse)
        elif sort == "images":
            rows.sort(key=lambda v: v.get("image_count", 0), reverse=reverse)
        elif sort == "random":
            import random
            random.shuffle(rows)
        else:
            rows.sort(key=lambda v: v.get("id", 0), reverse=reverse)
        total = len(rows)
        if limit is not None:
            rows = rows[offset:offset + int(limit)]
        return rows, total

    def get_video(self, vid):
        self.load()
        for v in self.videos:
            if v.get("id") == vid:
                return v
        return None

    def images_of(self, vid):
        self.load()
        return [i for i in self.images if i.get("video_id") == vid]

    def get_image(self, iid):
        self.load()
        for i in self.images:
            if i.get("id") == iid:
                return i
        return None

    def stats(self):
        self.load()
        return {"videos": len(self.videos), "images": len(self.images),
                "pages": len({v.get("page") for v in self.videos}),
                "updated_at": self.mtime}

    # —— 写入 ——
    def add_video(self, page, video_name, video_title, video_url, image_paths, video_image=None):
        self.load(force=True)
        vid = max([v.get("id", 0) for v in self.videos] or [0]) + 1
        iid = max([i.get("id", 0) for i in self.images] or [0]) + 1
        local_dir = os.path.join(config.DATA_ROOT, str(page), video_name)
        images = []
        for k, p in enumerate(image_paths):
            w = h = 0
            try:
                from PIL import Image
                with Image.open(p) as im:
                    w, h = im.size
            except Exception:
                pass
            images.append({"id": iid, "video_id": vid, "path": os.path.abspath(p),
                           "name": os.path.basename(p), "ord": k,
                           "width": w, "height": h,
                           "is_long": 1 if (h and w and h / max(w, 1) >= config.UI_CONFIG["long_image_ratio"]) else 0})
            iid += 1
        rec = {"id": vid, "page": int(page), "video_name": video_name,
               "video_title": video_title or "", "video_url": video_url or "",
               "video_image": video_image or [], "local_dir": os.path.abspath(local_dir),
               "image_count": len(images)}
        self.videos.append(rec)
        self.images.extend(images)
        self.save()
        return rec


def get_store():
    return Store()
