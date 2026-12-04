# -*- coding: utf-8 -*-
"""生成合成测试数据：scj3/{page}/{video}/{*.jpg} + {video}.json（含中文/英文/日文标题、长截图）"""
import os, json, random
from PIL import Image, ImageDraw, ImageFont

random.seed(42)
ROOT = os.path.join(os.path.dirname(__file__), "..", "..", "scj3")
FONT = "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"
titles = ["东京深夜拉面探店", "Kyoto Street Food Tour", "大阪城公园散步 桜",
          "猫咖日常 癒し", "DIY 机械键盘组装", "上海弄堂小吃",
          "Campfire Cooking in the Rain", "京都紅葉 2024", "海鲜市场砍价实录",
          "Minecraft 建筑速建"]
pages = {3400: 3, 3401: 2, 5000: 3}
os.makedirs(ROOT, exist_ok=True)
try:
    font = ImageFont.truetype(FONT, 28)
except Exception:
    font = ImageFont.load_default()
n = 0
for page, k in pages.items():
    pdir = os.path.join(ROOT, str(page)); os.makedirs(pdir, exist_ok=True)
    for i in range(k):
        name = f"vid_{page}_{i}"
        t = random.choice(titles)
        d = os.path.join(pdir, name); os.makedirs(d, exist_ok=True)
        cnt = random.randint(1, 5)
        for j in range(cnt):
            long = random.random() < 0.3
            w, h = (400, 1100) if long else (random.choice([400, 640]), random.choice([300, 400]))
            im = Image.new("RGB", (w, h), (random.randint(30,220), random.randint(30,220), random.randint(30,220)))
            ImageDraw.Draw(im).text((10, 10), f"{t}\n#{j+1}", font=font, fill=(255,255,255))
            im.save(os.path.join(d, f"{j+1:03d}.jpg"), quality=80)
        json.dump({"video_url": f"https://example.com/{name}", "video_title": t,
                   "video_image": [f"https://img/{name}/{j}.jpg" for j in range(cnt)]},
                  open(os.path.join(pdir, name + ".json"), "w", encoding="utf-8"), ensure_ascii=False)
        n += 1
print("created", n, "videos at", os.path.abspath(ROOT))
