#!/usr/bin/env python3
"""Generate the brand images in custom_components/ekoregion_waste/brand/.

Home Assistant (2026.3+) shows the images from a custom integration's local
``brand`` folder in the UI: icon.png / logo.png (+ @2x and dark_ variants).

    pip install pillow
    python scripts/make_brand.py

The artwork is drawn from scratch (a bin with a calendar page on a green
gradient), it is not the logo of EKO-REGION.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).resolve().parent.parent / "custom_components" / "ekoregion_waste" / "brand"
FONT_BOLD = ["segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"]
FONT_REG = ["seguisb.ttf", "segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"]
SS = 4  # supersampling factor


def font(candidates: list[str], size: int) -> ImageFont.FreeTypeFont:
    for name in candidates:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def icon(size: int) -> Image.Image:
    """Draw the square icon at ``size`` px."""
    s = size * SS
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))

    # green gradient clipped to a rounded square
    grad = Image.new("RGBA", (s, s))
    px = grad.load()
    top, bottom = (102, 187, 106), (27, 122, 61)
    for y in range(s):
        t = y / (s - 1)
        color = (*tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)), 255)
        for x in range(s):
            px[x, y] = color
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, s - 1, s - 1), radius=int(s * 0.22), fill=255)
    img.paste(grad, (0, 0), mask)

    def bin_shape(draw: ImageDraw.ImageDraw, color: tuple[int, ...], dy: float = 0) -> None:
        def y(value: float) -> float:
            return s * (value + dy)

        draw.rounded_rectangle((s * 0.41, y(0.17), s * 0.59, y(0.30)), int(s * 0.04), fill=color)
        draw.rounded_rectangle((s * 0.20, y(0.23), s * 0.80, y(0.32)), int(s * 0.03), fill=color)
        draw.polygon(
            [(s * 0.25, y(0.355)), (s * 0.75, y(0.355)), (s * 0.70, y(0.80)), (s * 0.30, y(0.80))],
            fill=color,
        )
        draw.rounded_rectangle((s * 0.295, y(0.74), s * 0.705, y(0.84)), int(s * 0.04), fill=color)

    shadow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    bin_shape(ImageDraw.Draw(shadow), (8, 60, 25, 110), dy=0.02)
    layer = shadow.filter(ImageFilter.GaussianBlur(s * 0.025))
    d = ImageDraw.Draw(layer)
    bin_shape(d, (255, 255, 255, 255))

    # calendar days in the colours of the waste fractions
    colors = ((255, 214, 0), (66, 165, 245), (102, 187, 106), (141, 98, 69), (117, 117, 117))
    cells = ((0.345, 0.43), (0.46, 0.43), (0.575, 0.43), (0.4025, 0.58), (0.5175, 0.58))
    for color, (cx, cy) in zip(colors, cells, strict=True):
        d.rounded_rectangle(
            (s * cx, s * cy, s * (cx + 0.08), s * (cy + 0.095)), int(s * 0.015), fill=(*color, 255)
        )

    img = Image.alpha_composite(img, layer)
    return img.resize((size, size), Image.LANCZOS)


def logo(height: int, dark: bool) -> Image.Image:
    """Icon plus the wordmark, ``height`` px tall."""
    ic = icon(height)
    ink = (255, 255, 255, 255) if dark else (20, 50, 30, 255)
    sub = (165, 214, 167, 255) if dark else (27, 122, 61, 255)
    big, small = font(FONT_BOLD, int(height * 0.40)), font(FONT_REG, int(height * 0.2))
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    w1 = probe.textlength("Eko-Region", font=big)
    w2 = probe.textlength("O D P A D Y", font=small)
    gap, width = int(height * 0.12), int(height + height * 0.12 + max(w1, w2))
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    img.paste(ic, (0, 0), ic)
    d = ImageDraw.Draw(img)
    x = height + gap
    d.text((x, height * 0.50), "Eko-Region", font=big, fill=ink, anchor="ls")
    d.text((x + height * 0.01, height * 0.74), "O D P A D Y", font=small, fill=sub, anchor="ls")
    return img


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    icon(256).save(OUT / "icon.png", optimize=True)
    icon(512).save(OUT / "icon@2x.png", optimize=True)
    for dark in (False, True):
        prefix = "dark_" if dark else ""
        logo(256, dark).save(OUT / f"{prefix}logo.png", optimize=True)
        logo(512, dark).save(OUT / f"{prefix}logo@2x.png", optimize=True)
    print("written to", OUT)


if __name__ == "__main__":
    main()
