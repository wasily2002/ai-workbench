"""生成插件与 PWA 图标（蓝底白字 W，圆角）。一次性脚本，产物已提交。

用法：.\.venv\Scripts\python.exe scripts\gen_icons.py
"""
import os

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BG = (37, 99, 235)
FG = (255, 255, 255)


def _font(size):
    for path in (r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf"):
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def make(size, out):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=int(size * 0.22), fill=BG)
    font = _font(int(size * 0.58))
    text = "W"
    box = d.textbbox((0, 0), text, font=font)
    d.text(((size - (box[2] - box[0])) / 2 - box[0],
            (size - (box[3] - box[1])) / 2 - box[1]), text, font=font, fill=FG)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    img.save(out)


if __name__ == "__main__":
    for s in (16, 48, 128):
        make(s, os.path.join(ROOT, "extension", "icons", f"icon{s}.png"))
    for s in (192, 512):
        make(s, os.path.join(ROOT, "web", "icons", f"icon-{s}.png"))
    print("icons generated")
