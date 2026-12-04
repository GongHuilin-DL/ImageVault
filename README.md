# ImageVault

English · [简体中文](README_CH.md)

ImageVault is a local-first, append-only image and video manager. It scans your disk, groups files by page and video name, and builds a searchable index. Browse with infinite scroll; query with SQL-like field filters, ranges, IN, LIKE and AND/OR/NOT nesting. It ships a lightbox, keyboard navigation, switchable SQLite/JSON backends and a one-click script. No build step, no delete endpoint.

## About

ImageVault scans your disk for images and videos, groups them by *page + video name* and builds a searchable index. It offers infinite-scroll browsing and SQL-like querying. No delete endpoint exists anywhere in the project — assets only ever grow, which makes it suitable for long-term material archiving.

## Features

- **Indexing** – `build_index.py` scans recursively, incremental or full, detecting image dimensions and tall images
- **SQL-like search** – field filters (`title` / `url` / `page` / `name` / `images` / `path`), `= != > >= < <=`, `LIKE`, `BETWEEN`, `IN / NOT IN`, `IS NULL`, `AND / OR / NOT` with arbitrary parentheses, colon shorthand, multilingual full-text (CJK short terms fall back to `LIKE`)
- **Dynamic loading** – paginated infinite scroll, stays responsive on large libraries
- **Lightbox** – click to zoom, navigate with on-screen buttons or `Q` / `E`, `←` / `→`
- **Append-only** – `POST /api/add` copies local images or downloads remote ones, writes metadata and syncs the full-text index. There is no delete API.
- **Dual backend** – SQLite (default, with FTS5) or plain JSON, zero-cost switching
- **Bundled syntax doc** – the `?` help popup renders `搜索语法.md` at runtime
- **One-click script** – `打包.bat` menu for indexing, serving and packaging

## Layout

```
proj/
├── app_json.py         # JSON backend (FastAPI app)
├── app_sqlite.py       # SQLite backend (FastAPI app)
├── build_index.py      # directory scanner / index builder
├── db.py               # SQLite connection & schema
├── search.py           # SQL-like query parser
├── store.py            # JSON index access
├── config.py           # paths & port
├── web/                # index.html / app.js / style.css
├── 搜索语法.md          # search syntax reference
├── run.bat
└── 打包.bat
```

## Quick start

```bat
pip install -r requirements.txt
打包.bat                 :: menu -> 1 (build + serve + open browser)

:: or manually
python build_index.py --root scj3 --db index.db --incremental
python -m uvicorn app_sqlite:app --host 127.0.0.1 --port 8769
```

Then open <http://127.0.0.1:8769>.

> To use the JSON backend, run `app_json:app` and point `--db` to `index.json`. **Never let the JSON backend read or write a `.db` file.**

## Search cheatsheet

```
food tokyo                                 # implicit AND
title:ramen                                # colon shorthand
title:"ramen" OR title:"sushi"             # OR
page >= 3400 AND page <= 5000             # range
images BETWEEN 2 AND 10                   # count range
page IN (3400, 3401, 5000)                # enumeration
NOT url:"tiktok"                          # negation
(title:seafood OR title:ramen) AND page>=3400
```

See [搜索语法.md](搜索语法.md) for the full reference.

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `IMG_DATA_ROOT` | `scj3` | asset root directory |
| `IMG_DB_PATH` | `index.db` | SQLite index file |
| `IMG_PORT` | `8769` | server port |

## Stack

FastAPI · Uvicorn · SQLite3 (FTS5) · vanilla JavaScript · no build step

## License

[MIT](LICENSE)
