"""Typeset editable Chinese wording with a finish suited to the sticker."""

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFilter
import numpy as np

import sticker_fonts
from sticker_text_layout import fit_mask


# Face stops mix the dark ink with the sticker's material color. Returning to a
# darker value below the thin highlight produces a bevel without eroding strokes.
_FINISHES = {
    "pearl": {
        "face": ((0, .30), (.24, .14), (.42, .34), (.51, .11), (.77, .02), (1, .18)),
        "rim": (.40, .23), "depth": .046, "glint": .49, "cloud": .035,
    },
    "watercolor": {
        "face": ((0, .40), (.30, .21), (.64, .07), (1, .26)),
        "rim": (.53, .07), "depth": .024, "glint": .18, "cloud": .36,
    },
    "geometric": {
        "face": ((0, .38), (.31, .25), (.43, .08), (.63, .03), (1, .29)),
        "rim": (.45, .35), "depth": .065, "glint": .63, "cloud": 0,
    },
    "fabric": {
        "face": ((0, .27), (.35, .14), (.75, .03), (1, .12)),
        "rim": (.60, .12), "depth": .033, "glint": .26, "cloud": .12,
    },
    "paper": {
        "face": ((0, .24), (.45, .21), (1, .04)),
        "rim": (.58, .18), "depth": .056, "glint": .30, "cloud": .06,
    },
    "enamel": {
        "face": ((0, .48), (.26, .33), (.43, .08), (.69, .08), (1, .34)),
        "rim": (.49, .21), "depth": .050, "glint": .55, "cloud": 0,
    },
    "classic": {
        "face": ((0, .29), (.38, .19), (.63, .04), (1, .12)),
        "rim": (.60, .14), "depth": .034, "glint": .32, "cloud": 0,
    },
}


def _mix(first, second, amount):
    return tuple(round(a + (b - a) * amount) for a, b in zip(first, second))


def _edges(size, title, finish):
    if finish is None:
        return max(1, round(size * (.042 if title else .022))), 0
    rim = max(1, round(size * (.036 if title else .018)))
    depth = max(1, round(size * finish["depth"] * (1 if title else .52)))
    return rim, depth


def _fit(text, font_spec, width, height, title, finish):
    best = None
    lower = 1
    upper = max(1, round(min(width * .58, height * 1.14)))
    while lower <= upper:
        size = (lower + upper) // 2
        x0, y0, x1, y1 = sticker_fonts.measure_bbox(text, font_spec, size)
        rim, depth = _edges(size, title, finish)
        # The full finish must fit inside the text zone, including its shadow.
        pad = rim + depth + 2
        if x1 - x0 + 2 * pad <= width and y1 - y0 + 2 * pad <= height:
            best = (size, (x0, y0, x1, y1), rim, depth)
            lower = size + 1
        else:
            upper = size - 1
    return best


def _shift(mask, offset):
    shifted = Image.new("L", mask.size)
    shifted.paste(mask, offset)
    return shifted


def _coat(canvas, color, mask, opacity=1):
    layer = Image.new("RGBA", canvas.size, color)
    layer.putalpha(mask if opacity == 1 else mask.point(lambda value: round(value * opacity)))
    canvas.alpha_composite(layer)


def _face(mask, ink, material, finish, title):
    width, height = mask.size
    _, top, _, bottom = mask.getbbox()
    span = max(1, bottom - top - 1)
    positions = (np.arange(height) - top) / span
    stops, blends = zip(*finish["face"])
    amounts = np.interp(positions, stops, blends)[:, None]
    if finish["cloud"] and title:
        # Low-frequency pigment variation gives ink and fiber a visible texture
        # within the glyphs. A fixed seed keeps editing and exports consistent.
        samples = np.random.default_rng(527).integers(32, 224, (6, 24), dtype=np.uint8)
        clouds = Image.fromarray(samples).resize(mask.size, Image.Resampling.BICUBIC)
        amounts = amounts + (np.asarray(clouds) / 255 - .5) * finish["cloud"]
    amounts = np.clip(amounts * (1 if title else .55), 0, 1)
    start = np.asarray(ink, dtype=np.float32)
    delta = np.asarray(material, dtype=np.float32) - start
    rows = np.round(start + amounts[..., None] * delta).astype(np.uint8)
    face = Image.fromarray(rows).convert("RGBA")
    if face.width != width:
        face = face.resize((width, height), Image.Resampling.NEAREST)
    face.putalpha(mask)
    return face


def draw_text(image, text, area, style, font_spec, title, treatment, *, flow=None):
    """Draw exact user wording within an existing normalized copy zone."""
    width, height = image.size
    box = tuple(round(value * extent) for value, extent in zip(area, (width, height, width, height)))
    left, top, right, bottom = box
    size = (right - left, bottom - top)
    if not text.strip() or min(size) < 1:
        return
    finish = _FINISHES.get(treatment, _FINISHES["classic"]) if treatment else None
    if flow:
        wrapped = fit_mask(
            text, font_spec, size, direction=flow,
            max_size=max(1, round(min(size[0] * .75, size[1] * .98))),
            padding=lambda font_size: sum(_edges(font_size, title, finish)) + 2,
        )
        if not wrapped:
            return
        shape, font_size = wrapped
        rim, depth = _edges(font_size, title, finish)
    else:
        fitted = _fit(text, font_spec, *size, title, finish)
        if not fitted:
            return
        font_size, (x0, y0, x1, y1), rim, depth = fitted
        shape = Image.new("L", size)
        sticker_fonts.draw_runs(
            ImageDraw.Draw(shape),
            ((size[0] - x0 - x1) / 2, (size[1] - y0 - y1) / 2),
            text, font_spec, font_size, fill=255,
        )
    if shape.getbbox() is None:
        return
    border = shape.filter(ImageFilter.MaxFilter(2 * rim + 1))
    ink = ImageColor.getrgb(style["title"] if title else style["ink"])
    outline = ImageColor.getrgb(style["outline"])
    lettering = Image.new("RGBA", size)

    if not finish:
        _coat(lettering, outline, border)
        _coat(lettering, ink, shape)
    elif treatment == "watercolor":
        swatch = ImageColor.getrgb(style["swatch"])
        bleed = border.filter(ImageFilter.GaussianBlur(max(.65, rim * .64)))
        _coat(lettering, outline, bleed, .68 if title else .48)
        soft_edge = shape.filter(ImageFilter.GaussianBlur(max(.55, rim * .74)))
        _coat(lettering, _mix(ink, swatch, .45), soft_edge, .57 if title else .30)
        lettering.alpha_composite(_face(shape, ink, swatch, finish, title))
    else:
        swatch = ImageColor.getrgb(style["swatch"])
        accent = ImageColor.getrgb(style["accent"])
        material = _mix(swatch, accent, .38)
        soft_rim, shadow_mix = finish["rim"]
        edge = _mix(material, outline, soft_rim)
        contact = _mix(ink, material, shadow_mix)
        shadow = _shift(border, (0, depth + 1)).filter(ImageFilter.GaussianBlur(max(.6, rim * .54)))
        _coat(lettering, contact, shadow, .44 if title else .24)
        _coat(lettering, contact, _shift(border, (0, depth)), .75 if title else .40)
        _coat(lettering, edge, border)
        offset = max(1, round(rim * .58))
        # The light catches the upper rim and the upper interior of each stroke.
        rim_light = ImageChops.subtract(border, _shift(border, (0, offset)))
        _coat(lettering, outline, rim_light, .73 if title else .48)
        lettering.alpha_composite(_face(shape, ink, material, finish, title))
        upper = ImageChops.subtract(shape, _shift(shape, (0, offset)))
        lower = ImageChops.subtract(shape, _shift(shape, (0, -offset)))
        _coat(lettering, outline, upper, finish["glint"] * (1 if title else .63))
        _coat(lettering, _mix(ink, (16, 11, 22), .45), lower, .29 if title else .17)

    # Apply the color to existing plate pixels without changing the exported
    # silhouette or placing new opacity in a transparent part of the plate.
    original = image.crop(box)
    blended = Image.composite(lettering.convert("RGB"), original.convert("RGB"), lettering.getchannel("A"))
    blended.putalpha(original.getchannel("A"))
    image.paste(blended, (left, top))
