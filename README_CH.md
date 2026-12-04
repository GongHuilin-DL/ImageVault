# ImageVault

[English](README.md) · 简体中文

ImageVault 是一个本地部署、只增不删的图片/视频素材管理器。它按"页码+视频名"自动归集磁盘素材并建索引，支持无限滚动浏览与类 SQL 复杂检索（字段条件、区间、枚举、模糊匹配、AND/OR/NOT 嵌套、多语言全文），配套灯箱看图、键鼠翻页。SQLite 与 JSON 双后端可切换，附一键建库启动脚本，零配置开箱即用，适合长期沉淀素材库。

## 关于

ImageVault 把散落在磁盘里的图片与视频素材按「页码 + 视频名」自动归集、建索引，提供无限滚动浏览与类 SQL 检索，所有删除操作一律不开放，素材只增不减，适合长期沉淀素材库。

## 功能特性

- **扫描建索引**：递归扫描数据目录，`build_index.py` 增量或全量构建索引，自动识别图片宽高与长图
- **复杂检索**：字段条件（title/url/page/name/images/path）、`= != > >= < <=`、`LIKE`、`BETWEEN`、`IN / NOT IN`、`IS NULL`，`AND / OR / NOT` 与括号任意嵌套，冒号简写，多语言全文（CJK 短词自动降级 LIKE）
- **动态加载**：分页 + 无限滚动，大素材库也不卡
- **灯箱看图**：点击放大，鼠标按钮与 `Q`/`E`、`←`/`→` 快捷键翻上一个 / 下一个视频
- **只增不删**：新增视频走 `/api/add`，图片本地复制或远程下载，写入元数据并同步全文索引；不提供任何删除接口
- **双后端**：SQLite（默认，含 FTS5 全文索引）与纯 JSON 二选一，数据零迁移成本
- **搜索语法随程序分发**：界面 `?` 帮助弹窗在线查看 / 下载 `搜索语法.md`
- **一键脚本**：`打包.bat` 提供建库 / 启动 / 打包发布菜单

## 目录结构

```
proj/
├── app_json.py         # JSON 后端（FastAPI 应用）
├── app_sqlite.py       # SQLite 后端（FastAPI 应用）
├── build_index.py      # 扫描目录建索引
├── db.py               # SQLite 连接与建表
├── search.py           # 类 SQL 查询解析与 SQL 生成
├── store.py            # JSON 索引存取
├── config.py           # 路径、端口等配置
├── web/                # 前端：index.html / app.js / style.css
├── 搜索语法.md
├── run.bat             # 启动脚本
└── 打包.bat            # 一键建库 / 启动 / 打包
```

## 快速开始

```bat
:: 1. 安装依赖
pip install -r requirements.txt

:: 2. 双击 打包.bat，菜单选 1（自动建库 + 启动 + 打开浏览器）
打包.bat

:: 或者手动执行
python build_index.py --root scj3 --db index.db --incremental
python -m uvicorn app_sqlite:app --host 127.0.0.1 --port 8769
```

浏览器访问 <http://127.0.0.1:8769> 即可。

> 想用 JSON 后端：`python -m uvicorn app_json:app --host 127.0.0.1 --port 8769`，并把 `--db` 指向 `index.json`。**切勿让 JSON 后端读写 `.db` 文件。**

## 搜索语法（速查）

```
美食 东京                                  # 隐式 AND
title:拉面                                 # 冒号简写
title:"拉面" OR title:"寿司"               # OR 组合
page >= 3400 AND page <= 5000             # 区间
images BETWEEN 2 AND 10                   # 数量区间
page IN (3400, 3401, 5000)                # 枚举
NOT url:"tiktok"                          # 取反
(title:海鲜 OR title:拉面) AND page>=3400  # 嵌套
```

完整语法见 [搜索语法.md](搜索语法.md)。

## 配置

`打包.bat` / `run.bat` 顶部的配置区：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `IMG_DATA_ROOT` | `scj3` | 素材根目录名 |
| `IMG_DB_PATH` | `index.db` | SQLite 索引文件 |
| `IMG_PORT` | `8769` | 服务端口 |

## 技术栈

FastAPI · Uvicorn · SQLite3 (FTS5) · 原生 JavaScript · 无构建步骤

## License

[MIT](LICENSE)
