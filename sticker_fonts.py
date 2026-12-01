"""Script-aware multilingual font selection, shaping, and baseline-aligned rendering.

Supports Chinese (SC/TC), Japanese, Korean, English, Vietnamese, Thai, Malay/Indonesian,
Filipino/Tagalog, Singaporean (EN/ZH/MS/TA), Southeast Asian scripts (Khmer, Myanmar, Lao),
and Russian/Cyrillic — including mixed-language text on the same line.
"""

from functools import lru_cache
from pathlib import Path
import unicodedata

from PIL import ImageFont


ROOT = Path(__file__).resolve().parent
BUNDLED_DIR = ROOT / "static" / "sticker-fonts"
NOTO_CJK_DIR = Path("/usr/share/fonts/opentype/noto")
DEJAVU_BOLD = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
DEJAVU_SERIF_BOLD = Path("/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf")


def _pick(*candidates):
    for path, index in candidates:
        p = Path(path)
        if p.is_file():
            return str(p), index
    return str(DEJAVU_BOLD), 0


def script_font(script, *, serif=False, regular=False, brush=False):
    """Return the preferred (font_path, font_index) for a Unicode script."""
    weight = "Regular" if regular else "Bold"
    if script == "thai":
        if serif:
            return _pick(
                (BUNDLED_DIR / "NotoSerifThai-Bold.ttf", 0),
                (BUNDLED_DIR / "NotoSansThai-Bold.ttf", 0),
            )
        return _pick((BUNDLED_DIR / "NotoSansThai-Bold.ttf", 0))
    if script == "khmer":
        return _pick((BUNDLED_DIR / "NotoSansKhmer-Bold.ttf", 0))
    if script == "myanmar":
        return _pick((BUNDLED_DIR / "NotoSansMyanmar-Bold.ttf", 0))
    if script == "lao":
        return _pick((BUNDLED_DIR / "NotoSansLao-Bold.ttf", 0), (DEJAVU_BOLD, 0))
    if script == "tamil":
        return _pick((BUNDLED_DIR / "NotoSansTamil-Bold.ttf", 0))
    if script in ("cjk", "japanese", "korean"):
        cjk_idx = {"japanese": 0, "korean": 1, "cjk": 2}[script]
        if brush and script == "cjk":
            brush_path = BUNDLED_DIR / "MaShanZheng-Regular.ttf"
            if brush_path.is_file():
                return str(brush_path), 0
        family = "Serif" if serif else "Sans"
        return _pick(
            (NOTO_CJK_DIR / f"Noto{family}CJK-{weight}.ttc", cjk_idx),
            (NOTO_CJK_DIR / f"Noto{family}CJK-Bold.ttc", cjk_idx),
            (NOTO_CJK_DIR / "NotoSansCJK-Bold.ttc", cjk_idx),
        )
    # Latin, Vietnamese, Malay, Filipino, English, Russian/Cyrillic, digits, currency symbols
    if serif:
        return _pick(
            (BUNDLED_DIR / f"NotoSerif-{weight}.ttf", 0),
            (BUNDLED_DIR / "NotoSerif-Bold.ttf", 0),
            (DEJAVU_SERIF_BOLD, 0),
            (DEJAVU_BOLD, 0),
        )
    return _pick(
        (BUNDLED_DIR / f"NotoSans-{weight}.ttf", 0),
        (BUNDLED_DIR / "NotoSans-Bold.ttf", 0),
        (DEJAVU_BOLD, 0),
    )


def lang_font(lang, *, serif=False):
    """Return the best primary (font_path, font_index) for an i18n language code."""
    code = (lang or "zh").strip()
    if code == "th":
        return script_font("thai", serif=serif)
    if code == "km":
        return script_font("khmer")
    if code == "my":
        return script_font("myanmar")
    if code == "lo":
        return script_font("lao")
    if code == "ta":
        return script_font("tamil")
    if code == "ja":
        return script_font("japanese", serif=serif)
    if code == "ko":
        return script_font("korean", serif=serif)
    if code in ("zh", "zh-TW"):
        idx = 3 if code == "zh-TW" else 2
        family = "Serif" if serif else "Sans"
        return _pick(
            (NOTO_CJK_DIR / f"Noto{family}CJK-Bold.ttc", idx),
            (NOTO_CJK_DIR / "NotoSansCJK-Bold.ttc", idx),
        )
    return script_font("latin", serif=serif)


@lru_cache(maxsize=256)
def _load_font(path, index, size):
    return ImageFont.truetype(path, max(1, int(size)), index=int(index))


@lru_cache(maxsize=64)
def _notdef_mask(path, index):
    font = _load_font(path, index, 28)
    return bytes(font.getmask("\U0010FFFF"))


@lru_cache(maxsize=4096)
def _has_glyph(path, index, char):
    if char.isspace() or unicodedata.category(char) in ("Cf", "Cc"):
        return True
    font = _load_font(path, index, 28)
    try:
        mask = bytes(font.getmask(char))
    except OSError:
        return False
    return bool(mask) and mask != _notdef_mask(path, index)


def _char_script(char):
    code = ord(char)
    if 0x0E00 <= code <= 0x0E7F:
        return "thai"
    if 0x0E80 <= code <= 0x0EFF:
        return "lao"
    if 0x1780 <= code <= 0x17FF or 0x19E0 <= code <= 0x19FF:
        return "khmer"
    if 0x1000 <= code <= 0x109F or 0xAA60 <= code <= 0xAA7F:
        return "myanmar"
    if 0x0B80 <= code <= 0x0BFF:
        return "tamil"
    if 0xAC00 <= code <= 0xD7AF or 0x1100 <= code <= 0x11FF or 0x3130 <= code <= 0x318F:
        return "korean"
    if 0x3040 <= code <= 0x30FF or 0x31F0 <= code <= 0x31FF:
        return "japanese"
    if (
        0x4E00 <= code <= 0x9FFF
        or 0x3400 <= code <= 0x4DBF
        or 0xF900 <= code <= 0xFAFF
        or 0x3000 <= code <= 0x303F
        or 0xFF00 <= code <= 0xFFEF
    ):
        return "cjk"
    if char.isspace() or unicodedata.category(char).startswith(("P", "S")):
        # Neutral characters stay with adjacent runs unless they are special currency glyphs
        if char in "₱₽₫₩฿€£$¥":
            return "thai" if char == "฿" else "latin"
        return "neutral"
    return "latin"


def _spec_style(primary_spec):
    path = str(primary_spec[0]) if primary_spec else ""
    name = Path(path).name.lower()
    brush = "mashanzheng" in name
    serif = ("serif" in name) or brush
    regular = ("regular" in name) and not brush
    return serif, regular, brush


def _fallback_chain(serif, regular):
    return (
        script_font("latin", serif=serif, regular=regular),
        script_font("cjk", serif=serif, regular=regular),
        script_font("thai", serif=serif),
        script_font("khmer"),
        script_font("myanmar"),
        script_font("lao"),
        script_font("tamil"),
        (str(DEJAVU_BOLD), 0),
    )


def _resolve_char_font(char, script, primary_spec, serif, regular, brush):
    preferred = script_font(script, serif=serif, regular=regular, brush=brush)
    if _has_glyph(preferred[0], preferred[1], char):
        return preferred
    if primary_spec and _has_glyph(primary_spec[0], primary_spec[1], char):
        return primary_spec
    for candidate in _fallback_chain(serif, regular):
        if _has_glyph(candidate[0], candidate[1], char):
            return candidate
    return primary_spec or preferred


def segment_runs(text, primary_spec):
    """Split a single line into contiguous (substring, font_spec) runs for shaping."""
    if not text:
        return []
    serif, regular, brush = _spec_style(primary_spec)

    # First determine concrete script for each character, letting neutral spaces/punctuation
    # inherit the previous or next strong script so shaping stays unbroken.
    raw_scripts = [_char_script(ch) for ch in text]
    first_strong = next((s for s in raw_scripts if s != "neutral"), "latin")
    resolved_scripts = []
    prev = first_strong
    for idx, sc in enumerate(raw_scripts):
        if sc == "neutral":
            if unicodedata.category(text[idx]).startswith("M") and resolved_scripts:
                resolved_scripts.append(resolved_scripts[-1])
            else:
                resolved_scripts.append(prev)
        else:
            resolved_scripts.append(sc)
            prev = sc

    runs = []
    cur_spec = None
    cur_chars = []
    for ch, sc in zip(text, resolved_scripts):
        # Combining marks must stay in the exact same run as their base character.
        if cur_spec is not None and unicodedata.category(ch).startswith("M"):
            cur_chars.append(ch)
            continue
        spec = _resolve_char_font(ch, sc, primary_spec, serif, regular, brush)
        if spec == cur_spec:
            cur_chars.append(ch)
        else:
            if cur_chars:
                runs.append(("".join(cur_chars), cur_spec))
            cur_spec = spec
            cur_chars = [ch]
    if cur_chars:
        runs.append(("".join(cur_chars), cur_spec))
    return runs


def measure_bbox(text, primary_spec, size, *, stroke_width=0):
    """Return baseline-relative (x0, y0, x1, y1) bounding box for a single-line string."""
    if not text:
        return (0, 0, 0, 0)
    runs = segment_runs(text, primary_spec)
    cursor_x = 0.0
    min_x = min_y = None
    max_x = max_y = None
    for part, (path, index) in runs:
        font = _load_font(path, index, size)
        try:
            rx0, ry0, rx1, ry1 = font.getbbox(part, anchor="ls", stroke_width=stroke_width)
            advance = font.getlength(part)
        except ValueError:
            rx0, ry0, rx1, ry1 = font.getbbox(part, stroke_width=stroke_width)
            advance = rx1 - rx0
        gx0, gx1 = cursor_x + rx0, cursor_x + rx1
        if min_x is None:
            min_x, min_y, max_x, max_y = gx0, ry0, gx1, ry1
        else:
            min_x = min(min_x, gx0)
            min_y = min(min_y, ry0)
            max_x = max(max_x, gx1)
            max_y = max(max_y, ry1)
        cursor_x += advance
    if min_x is None:
        return (0, 0, 0, 0)
    return (int(round(min_x)), int(round(min_y)), int(round(max_x)), int(round(max_y)))


def draw_runs(draw, position, text, primary_spec, size, *, fill=255, stroke_width=0, stroke_fill=None):
    """Draw a single-line string across script runs aligned on a shared baseline."""
    if not text:
        return
    x, y = position
    cursor_x = float(x)
    for part, (path, index) in segment_runs(text, primary_spec):
        font = _load_font(path, index, size)
        kwargs = {"font": font, "fill": fill, "anchor": "ls"}
        if stroke_width:
            kwargs["stroke_width"] = stroke_width
            if stroke_fill is not None:
                kwargs["stroke_fill"] = stroke_fill
        draw.text((cursor_x, y), part, **kwargs)
        cursor_x += font.getlength(part)

