# -*- coding: utf-8 -*-
"""
强大灵活的检索引擎。

支持两种写法（可混用）：
1) 自由文本：  美食 东京            -> 标题/URL 同时包含「美食」与「东京」
2) 类 SQL 条件： title LIKE '%猫%' AND page >= 100 AND images BETWEEN 2 AND 10
                 (title:"拉面" OR title:"寿司") AND NOT url:"tiktok"

支持：
  - 字段:  title / url / page / name / images / id / path
  - 比较:  =  !=  <>  >  >=  <  <=
  - 其他:  IN (...)   NOT IN (...)   BETWEEN a AND b   LIKE   IS NULL / IS NOT NULL
  - 逻辑:  AND  OR  NOT  以及括号分组
  - 冒号简写: title:猫  url:xxx

安全：所有值都以「参数绑定」传入，绝不拼接成 SQL 字面量，杜绝注入。
自由文本的中/日/英子串检索走 FTS5 trigram 索引；<3 字符的短词自动降级为 LIKE。
"""
import re
from db import TRIGRAM_MIN

# ---------------- 字段映射 ----------------
FIELDS = {
    "title": "v.video_title", "video_title": "v.video_title",
    "url": "v.video_url", "video_url": "v.video_url",
    "page": "v.page", "name": "v.video_name", "video_name": "v.video_name",
    "images": "v.image_count", "image_count": "v.image_count",
    "id": "v.id", "path": "v.local_dir", "local_dir": "v.local_dir",
}
TEXT_FIELDS = {"v.video_title", "v.video_url", "v.video_name", "v.local_dir"}

KEYWORDS = {"AND", "OR", "NOT", "IN", "BETWEEN", "LIKE", "IS", "NULL"}

# ---------------- 词法分析 ----------------
TOKEN_RE = re.compile(r"""
    \s*(?:
        (?P<str>'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")
      | (?P<op><>|<=|>=|=|!|<|>)
      | (?P<lparen>\()
      | (?P<rparen>\))
      | (?P<comma>,)
      | (?P<colon>:)
      | (?P<ident>[A-Za-z_][\w]*)
      | (?P<num>\d+(?:\.\d+)?)
      | (?P<word>[^\s(),:=<>!]+)
    )
""", re.VERBOSE)


class Token:
    __slots__ = ("kind", "val")

    def __init__(self, kind, val):
        self.kind, self.val = kind, val

    def __repr__(self):
        return f"<{self.kind}:{self.val}>"


def tokenize(s):
    pos, toks = 0, []
    while pos < len(s):
        if s[pos].isspace():
            pos += 1
            continue
        m = TOKEN_RE.match(s, pos)
        if not m or m.end() == pos:
            # 无法识别的字符（如中文冒号）当作一个符号跳过
            toks.append(Token("word", s[pos]))
            pos += 1
            continue
        pos = m.end()
        if m.group("str") is not None:
            raw = m.group("str")
            toks.append(Token("str", _unescape(raw[1:-1])))
        elif m.group("op") is not None:
            toks.append(Token("op", m.group("op")))
        elif m.group("lparen") is not None:
            toks.append(Token("lparen", "("))
        elif m.group("rparen") is not None:
            toks.append(Token("rparen", ")"))
        elif m.group("comma") is not None:
            toks.append(Token("comma", ","))
        elif m.group("colon") is not None:
            toks.append(Token("colon", ":"))
        elif m.group("ident") is not None:
            toks.append(Token("ident", m.group("ident")))
        elif m.group("num") is not None:
            toks.append(Token("num", m.group("num")))
        elif m.group("word") is not None:
            toks.append(Token("word", m.group("word")))
    toks.append(Token("eof", None))
    return toks


def _unescape(s):
    return s.replace("\\'", "'").replace('\\"', '"')


def _has_cjk(s):
    return bool(re.search(r"[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]", s))


# ---------------- 编译器：把表达式编译成 (sql, params) ----------------
class Compiler:
    def __init__(self):
        self.params = []
        self.fts_used = False

    def placeholder(self, val):
        self.params.append(val)
        return "?"

    # —— 自由文本：走 FTS5 trigram（多词 AND 短语）——
    def free_text(self, text):
        text = text.strip().strip('"').strip("'")
        if not text:
            return "1=1"
        if _has_cjk(text) and len(text) < TRIGRAM_MIN:
            # 短 CJK 无法 trigram，降级 LIKE。
            # 注意：SQL 里有两个占位符，必须各绑定一个参数，否则
            # 会报 "uses 2, supplied 1" → 500 → 前端显示“没有匹配的结果”
            p1 = self.placeholder(f"%{text}%")
            p2 = self.placeholder(f"%{text}%")
            return f"(v.video_title LIKE {p1} OR v.video_url LIKE {p2})"
        # FTS5 短语：内部双引号翻倍转义，整串作为字面短语
        phrase = '"' + text.replace('"', '""') + '"'
        p = self.placeholder(phrase)
        self.fts_used = True
        return f"(v.id IN (SELECT rowid FROM videos_fts WHERE videos_fts MATCH {p}))"

    def fts_match(self, field_sql, text):
        """对单个文本字段做子串检索。trigram 索引覆盖 title/url，其它字段回退 LIKE。"""
        if _has_cjk(text) and len(text) < TRIGRAM_MIN:
            p = self.placeholder(f"%{text}%")
            return f"({field_sql} LIKE {p})"
        if field_sql in ("v.video_title", "v.video_url"):
            phrase = '"' + text.replace('"', '""') + '"'
            p = self.placeholder(phrase)
            self.fts_used = True
            col = "video_title" if field_sql == "v.video_title" else "video_url"
            return (f"({field_sql} IN "
                    f"(SELECT {col} FROM videos_fts WHERE videos_fts MATCH {p}))")
        p = self.placeholder("%" + text + "%")
        return f"({field_sql} LIKE {p})"


class Parser:
    def __init__(self, toks):
        self.toks = toks
        self.i = 0

    def peek(self):
        return self.toks[self.i]

    def next(self):
        t = self.toks[self.i]
        self.i += 1
        return t

    def accept(self, kind, val=None):
        t = self.peek()
        if t.kind == kind and (val is None or t.val == val):
            self.i += 1
            return t
        return None

    def expect(self, kind, val=None):
        t = self.accept(kind, val)
        if t is None:
            raise ValueError(f"语法错误：期望 {kind}({val})，实际遇到 {self.peek()}")
        return t

    # 文法：
    #   expr   := term (OR term)*
    #   term   := factor (AND factor | factor)*      # 隐式 AND
    #   factor := NOT factor | '(' expr ')' | predicate
    def parse_expr(self, c):
        node = self.parse_term(c)
        nodes = [node]
        while self.accept("ident", "OR"):
            nodes.append(self.parse_term(c))
        if len(nodes) == 1:
            return nodes[0]
        return "(" + " OR ".join(nodes) + ")"

    def parse_term(self, c):
        nodes = [self.parse_factor(c)]
        while True:
            if self.accept("ident", "AND"):
                nodes.append(self.parse_factor(c))
            elif self.peek().kind in ("lparen", "ident", "word", "str", "num") \
                    and self.peek().val not in ("OR",):
                # 隐式 AND：两个条件之间没有写 AND
                if self._is_term_start():
                    nodes.append(self.parse_factor(c))
                else:
                    break
            else:
                break
        if len(nodes) == 1:
            return nodes[0]
        return "(" + " AND ".join(nodes) + ")"

    def _is_term_start(self):
        t = self.peek()
        if t.kind == "ident" and t.val in ("NOT",):
            return True
        if t.kind == "word" and t.val.upper() == "NOT":
            return True
        if t.kind in ("lparen",):
            return True
        # field: value 形式
        if t.kind in ("ident", "word") and FIELDS.get(t.val.lower()):
            return True
        return False

    def parse_factor(self, c):
        if self.accept("ident", "NOT") or (self.peek().kind == "word" and self.peek().val.upper() == "NOT" and self.accept("word", "NOT")):
            return "NOT " + self.parse_factor(c)
        if self.accept("lparen", "("):
            node = self.parse_expr(c)
            self.expect("rparen", ")")
            return "(" + node + ")"
        return self.parse_predicate(c)

    def parse_predicate(self, c):
        t = self.next()
        # 字段条件：field op value / field:value / field IN (...) / field BETWEEN .. AND ..
        if t.kind in ("ident", "word") and t.val.lower() in FIELDS:
            field = FIELDS[t.val.lower()]
            return self._finish_predicate(c, field)
        if t.kind in ("ident", "word"):
            up = t.val.upper()
            if up in ("NOT",):
                return "NOT " + self.parse_factor(c)
            # 裸词当自由文本
            return c.free_text(t.val)
        if t.kind == "str":
            return c.free_text(t.val)
        raise ValueError(f"语法错误：意外的符号 {t}")

    def _finish_predicate(self, c, field):
        # 支持 field:value 简写
        if self.accept("colon", ":"):
            val = self._value_token()
            return self._cmp(c, field, ":", val)
        # LIKE
        if self.accept("ident", "LIKE") or self.accept("word", "LIKE"):
            val = self._value_token()
            p = c.placeholder(_like_value(val))
            return f"({field} LIKE {p})"
        # IS [NOT] NULL
        if self.accept("ident", "IS") or self.accept("word", "IS"):
            neg = self.accept("ident", "NOT") or self.accept("word", "NOT")
            self.accept("ident", "NULL") or self.accept("word", "NULL")
            return f"({field} IS {'NOT ' if neg else ''}NULL)"
        # IN / NOT IN
        neg_in = False
        if (self.accept("ident", "NOT") or self.accept("word", "NOT")):
            neg_in = True
        if self.accept("ident", "IN") or self.accept("word", "IN"):
            self.expect("lparen", "(")
            vals = []
            while True:
                vals.append(self._value_token())
                if self.accept("comma", ","):
                    continue
                break
            self.expect("rparen", ")")
            ps = ", ".join(c.placeholder(_literal(v)) for v in vals)
            return f"({field} {'NOT IN' if neg_in else 'IN'} ({ps}))"
        # BETWEEN
        if self.accept("ident", "BETWEEN") or self.accept("word", "BETWEEN"):
            a = self._value_token()
            if not (self.accept("ident", "AND") or self.accept("word", "AND")):
                raise ValueError("BETWEEN 缺少 AND")
            b = self._value_token()
            pa, pb = c.placeholder(_literal(a)), c.placeholder(_literal(b))
            return f"({field} BETWEEN {pa} AND {pb})"
        # 比较运算符
        op = self.next()
        if op.kind not in ("op", "colon"):
            raise ValueError(f"字段后缺少比较运算符，遇到 {op}")
        val = self._value_token()
        return self._cmp(c, field, op.val, val)

    def _cmp(self, c, field, op, val):
        sql_op = {":": "=", "=": "=", "!=": "!=", "<>": "!=", ">": ">", ">=": ">=", "<": "<", "<=": "<="}.get(op, "=")
        if op == ":" and field in TEXT_FIELDS:
            # 冒号简写：文本字段做子串检索
            return c.fts_match(field, _literal(val))
        p = c.placeholder(_literal(val))
        return f"({field} {sql_op} {p})"

    def _value_token(self):
        t = self.next()
        if t.kind == "str":
            return ("str", t.val)
        if t.kind == "num":
            return ("num", t.val)
        if t.kind == "ident" and t.val.upper() == "NULL":
            return ("null", None)
        if t.kind in ("ident", "word"):
            return ("str", t.val)  # 裸词当字符串
        raise ValueError(f"期望一个值，遇到 {t}")


def _literal(v):
    """把解析到的值 token 转成 Python 值。v 为 (kind, val)。"""
    if not isinstance(v, tuple):
        v = (v.kind, v.val)
    kind, val = v
    if kind == "num":
        return float(val) if "." in val else int(val)
    return val


def _like_value(v):
    kind, val = v
    if kind == "num":
        return str(val)
    return "%" + val + "%"


def compile_query(query):
    """输入用户查询串，返回 (where_sql, params, fts_used)。空查询返回 (1=1, [], False)。"""
    query = (query or "").strip()
    if not query:
        return "1=1", [], False
    toks = tokenize(query)
    c = Compiler()
    p = Parser(toks)
    node = p.parse_expr(c)
    if not node or node.strip() == "":
        return "1=1", [], False
    return node, c.params, c.fts_used


def build_search_sql(query, sort="id", order="desc", limit=None, offset=0):
    where, params, fts_used = compile_query(query)
    sort_map = {
        "id": "v.id", "page": "v.page", "title": "v.video_title",
        "images": "v.image_count", "random": "RANDOM()",
    }
    sort_col = sort_map.get(sort, "v.id")
    order_sql = "ASC" if str(order).lower() == "asc" else "DESC"
    if sort_col == "RANDOM()":
        order_sql = ""
    sql = f"SELECT v.* FROM videos v WHERE {where}"
    # 注意：ORDER BY 片段前必须保留一个空格，不能对整段 .strip()，
    # 否则当 where 非空（如 WHERE 1 / xxx=1）时会粘成 "...1ORDER BY..." 导致 SQL 语法错误
    if sort_col == "RANDOM()":
        sql += " ORDER BY RANDOM()"
    else:
        sql += f" ORDER BY {sort_col} {order_sql}".rstrip()
    if limit is not None:
        sql += f" LIMIT {int(limit)} OFFSET {int(offset)}"
    count_sql = f"SELECT COUNT(*) c FROM videos v WHERE {where}"
    return sql, count_sql, params, fts_used
