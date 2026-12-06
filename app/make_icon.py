"""畫 App 圖示（墨色底、幾何線條的金色 M，平面單色），用 iconutil 輸出 AppIcon.icns。
用法：python3 make_icon.py build/AppIcon.icns [預覽.png]"""
import math, os, subprocess, sys
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

S, SS = 1024, 2
N = S * SS
L = lambda v: int(v * SS)


def layer():
    return Image.new("RGBA", (N, N), (0, 0, 0, 0))


def build() -> Image.Image:
    """平面、單色：墨色底，一個幾何的 M（直線筆畫、上下切平），不加光暈、漸層、陰影。"""
    ink, gold = (20, 23, 28, 255), (214, 178, 110, 255)
    bg = Image.new("RGBA", (N, N), ink)
    # M：四個平行四邊形（兩隻腳＋中間的 V），筆畫水平寬度一致，上下切平
    top, bot, t = L(330), L(694), L(66)
    a, b, c = L(272), L(352), L(512)                 # 左腳底的左緣、左肩的左緣、中線
    v = top + (bot - top) * 0.66                      # V 的底
    m = Image.new("L", (N, N), 0); d = ImageDraw.Draw(m)
    mir = lambda pts: [(2 * c - x, y) for x, y in pts]
    leg = [(a, bot), (a + t, bot), (b + t, top), (b, top)]
    arm = [(b, top), (b + t, top), (c + t / 2, v), (c - t / 2, v)]
    for poly in (leg, arm, mir(leg), mir(arm)):
        d.polygon(poly, fill=255)
    bg.paste(gold, (0, 0), m)
    mask = Image.new("L", (N, N), 0)
    ImageDraw.Draw(mask).rounded_rectangle((L(100), L(100), L(924), L(924)), radius=L(186), fill=255)
    out = layer(); out.paste(bg, (0, 0), mask)
    rim = layer(); ImageDraw.Draw(rim).rounded_rectangle((L(101), L(101), L(923), L(923)), radius=L(185), outline=(255, 255, 255, 26), width=L(2))
    return Image.alpha_composite(out, rim).resize((S, S), Image.LANCZOS)


if __name__ == "__main__":
    out = sys.argv[1]
    im = build()
    if len(sys.argv) > 2:
        im.save(sys.argv[2])
    iconset = out + ".iconset"
    os.makedirs(iconset, exist_ok=True)
    for s in (16, 32, 128, 256, 512):
        im.resize((s, s), Image.LANCZOS).save(f"{iconset}/icon_{s}x{s}.png")
        im.resize((s * 2, s * 2), Image.LANCZOS).save(f"{iconset}/icon_{s}x{s}@2x.png")
    subprocess.run(["iconutil", "-c", "icns", iconset, "-o", out], check=True)
