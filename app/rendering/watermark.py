"""A diagonal 'Preview' mark for page images of a template the user has not paid for."""

from PIL import Image, ImageDraw, ImageFont

from app.rendering.registry import FONTS_DIR

LABEL = "PREVIEW"
OPACITY = 40  # of 255, about 16%: readable page, unmistakable mark


def apply_watermark(img: Image.Image) -> Image.Image:
    """A copy of `img` with the mark tiled diagonally across the page."""
    base = img.convert("RGBA")
    size = max(base.size) // 9
    font = ImageFont.truetype(str(FONTS_DIR / "Inter-700.ttf"), size)
    tile = Image.new("RGBA", (int(size * 5.2), int(size * 1.6)), (0, 0, 0, 0))
    ImageDraw.Draw(tile).text((size // 4, size // 6), LABEL, font=font, fill=(17, 24, 39, OPACITY))
    tile = tile.rotate(32, expand=True, resample=Image.Resampling.BICUBIC)
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    step_x, step_y = int(tile.width * 0.95), int(tile.height * 0.95)
    for y in range(-tile.height, base.height, step_y):
        for x in range(-tile.width, base.width, step_x):
            layer.paste(tile, (x, y), tile)  # paste accepts negative offsets: edges stay covered
    return Image.alpha_composite(base, layer).convert("RGB")
