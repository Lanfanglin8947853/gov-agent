"""生成 iOS / PWA / Android 各分辨率高清应用图标（政务蓝金庄重风格）。"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parents[1] / "runtime" / "icons_gen"
OUT.mkdir(parents=True, exist_ok=True)


def main():
    sz = 1024
    im = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, sz - 1, sz - 1], radius=210, fill="#1e3a8a")
    d.rounded_rectangle([54, 54, sz - 55, sz - 55], radius=175, outline="#60a5fa", width=14)

    # 政务厅堂金色屋脊与四柱图形
    d.polygon([(512, 160), (210, 312), (814, 312)], fill="#fbbf24")
    d.rectangle([238, 328, 786, 360], fill="#f59e0b")
    for x in (288, 418, 548, 678):
        d.rounded_rectangle([x, 382, x + 56, 646], radius=14, fill="#ffffff")
    d.rectangle([224, 664, 800, 708], fill="#e2e8f0")

    for fp in (
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    ):
        if Path(fp).exists():
            font = ImageFont.truetype(fp, 134)
            break
    else:
        font = ImageFont.load_default()

    d.text((246, 732), "政务AI", fill="#ffffff", font=font)

    bg = Image.new("RGB", (sz, sz), "#1e3a8a")
    bg.paste(im, mask=im.split()[3])

    sizes = [
        ("icon-1024.png", 1024),
        ("icon-512.png", 512),
        ("icon-192.png", 192),
        ("apple-touch-icon.png", 180),
        ("ic-xxxhdpi.png", 192),
        ("ic-xxhdpi.png", 144),
        ("ic-xhdpi.png", 96),
        ("ic-hdpi.png", 72),
        ("ic-mdpi.png", 48),
    ]
    for fn, target in sizes:
        resized = bg.resize((target, target), Image.Resampling.LANCZOS)
        resized.save(OUT / fn, format="PNG", optimize=True)
    print(f"已生成 {len(sizes)} 个尺寸应用图标 -> {OUT}")


if __name__ == "__main__":
    main()
