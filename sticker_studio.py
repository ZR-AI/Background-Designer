"""Generate editable sets of transparent livestream graphics without product inputs."""

from io import BytesIO
import json
import logging
import os
from pathlib import Path
import random
import re
import shutil
from tempfile import TemporaryDirectory
import threading
import time
import uuid
from zipfile import ZipFile

import cv2
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response
import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFont, ImageOps

import openai_scene
import runninghub_scene
import sticker_fonts
import sticker_typography
from layered_materials import _banner_font


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "out" / "sticker-studio"
SCENE_JOBS = ROOT / "out" / "jobs"
EXAMPLES = ROOT / "static" / "sticker-presets"
BRUSH_FONT = ROOT / "static" / "sticker-fonts" / "MaShanZheng-Regular.ttf"
SIZE = (1440, 2560)
BUILTIN_BATCH = "builtin"
SCENE_BATCH = "scene"
NONE_BATCH = "none"
_BUILTIN_LOCK = threading.Lock()
_SCENE_DELETE_HOOKS = []
router = APIRouter()
log = logging.getLogger(__name__)


def register_scene_delete_hook(callback):
    _SCENE_DELETE_HOOKS.append(callback)

STYLES = {
    "winter": {
        "name": "冬日绒语",
        "font": "Sans", "title": "#724528", "ink": "#654229", "outline": "#fff6de",
        "swatch": "#a9b9dc", "accent": "#dcc6a7",
    },
    "rose": {
        "name": "玫瑰缎带",
        "font": "Serif", "title": "#742738", "ink": "#72293a", "outline": "#fff2ef",
        "swatch": "#e3a7b8", "accent": "#d9abc6",
    },
    "citrus": {
        "name": "柑橘汽水",
        "font": "Sans", "title": "#a33819", "ink": "#803816", "outline": "#fff6c9",
        "swatch": "#f0be61", "accent": "#bad391",
    },
}

_INSPIRATIONS = (
    "手作织物", "复古银饰与缎带", "糖果珐琅", "纸艺叠层", "透明玻璃雕边", "陶瓷釉彩",
    "东方窗格与宣纸", "海滨水彩", "运动撞色", "几何灯箱", "珍珠贝母", "植物剪纸",
)
_TYPE_TREATMENTS = {
    "pearl": ("珍珠", "贝母", "缎带", "银饰", "珠光"),
    "watercolor": ("水彩", "海滨", "晕染", "水痕"),
    "geometric": ("几何", "灯箱", "霓虹", "运动", "玻璃雕边"),
    "fabric": ("织物", "绒", "布艺"),
    "paper": ("宣纸", "纸艺", "剪纸", "窗格"),
    "enamel": ("珐琅", "糖果", "汽水", "釉彩", "陶瓷"),
}
_DESIGN_FIELDS = {
    "name": {"type": "string", "description": "概括这套视觉风格的简短中文名称"},
    "prompt": {"type": "string", "description": "这套素材的造型、配色、材质、装饰和光感，无可见文字"},
    "font": {"type": "string", "enum": ["Sans", "Serif"]},
    "swatch": {"type": "string", "description": "渐变顶部所用的主色，格式 #RRGGBB"},
    "accent": {"type": "string", "description": "渐变底部所用的辅助色，格式 #RRGGBB"},
    "ink": {"type": "string", "description": "可在浅色底板上阅读的深色文字色，格式 #RRGGBB"},
}

# The deck uses 9:16 coordinates. Each export keeps the original component shape.
PLACEMENT = {
    "headline": (.05, .035, .95, .195),
    "subhead": (.18, .20, .82, .268),
    "coupon": (.035, .406, .255, .575),
    "cards": (.737, .321, .97, .645),
    "footer": (.025, .872, .975, .985),
}
COMPONENTS = {
    "scene_bg": "背景底图",
    "headline": "顶部主标题",
    "subhead": "副横幅",
    "coupon": "左侧贴片",
    "cards": "右侧三格卡",
    "scene_fg": "底部商品展台",
    "footer": "底栏",
}
_SCENE_COMPONENT_SLOTS = ("scene_bg", "headline", "subhead", "scene_fg", "coupon", "cards")
_SCENE_TOP_PLACEMENT = {
    "headline": (.05, .045, .95, .205),
    "subhead": (.16, .205, .84, .275),
}
_GUIDE_PLACEMENT = {
    "headline": (.09, .05, .91, .21),
    "subhead": (.20, .27, .80, .36),
    "coupon": (.08, .52, .36, .67),
    "cards": (.65, .44, .92, .76),
    "footer": (.07, .84, .93, .96),
}
_CARD_COPY_AREAS = {
    "card_top": (.15, .125, .85, .315),
    "card_middle": (.15, .385, .85, .605),
    "card_bottom": (.15, .695, .85, .905),
}
_SIDE_COPY_AREAS = {"coupon": (.16, .17, .84, .83), **_CARD_COPY_AREAS}
FIELDS = {
    "headline": ("顶部主标题", 60),
    "subhead": ("副横幅", 80),
    "coupon": ("左侧贴片", 100),
    "card_top": ("右侧卡片 · 上", 100),
    "card_middle": ("右侧卡片 · 中", 100),
    "card_bottom": ("右侧卡片 · 下", 100),
    "footer": ("底栏", 100),
}

SHEET_PROMPT = """原创电商直播素材底板，竖版 9:16，输出真正透明的 PNG。以下坐标均为整张图的百分比：
1. 标题牌 x=9–91%，y=5–21%，一个浅色宽横牌。
2. 副标题条 x=20–80%，y=27–36%，一个浅色窄横条。
3. 左侧券牌 x=8–36%，y=52–67%，一个接近方形的浅色贴片。
4. 右侧资讯卡 x=65–92%，y=44–76%，一张浅色竖长底板，分成高度相等的三格。三格用连续的外框相连。
5. 底栏 x=7–93%，y=84–96%，宽横条，浅色表面。
这五个底板都是正面视角，各自边缘完整，彼此之间有宽阔透明间距。每个板的中央及卡片每格
中央留出足够宽且平整的浅色文字区，纹理和装饰主要在边缘。所有装饰与底板相连。
所有底板留空，不画任何文字、字母、数字、印章、商品、人像、悬浮配件、水印或背景纹理。
五个底板周围以及画面间隙均为真实透明 alpha=0，无棋盘格。"""

_REFERENCE_SHEET_PROMPT = """参考图是一张竖版 9:16 直播素材排版稿。把五件无字组件重新设计成同一套成熟的电商运营视觉。
沿用参考图的布局、留白和尺寸关系：从上到下依次是宽主标题牌、窄副横幅、一左一右两件侧卡、宽底栏。
右侧是有连续外框的竖版三格卡，左侧是单格券牌。保留宽阔间隔和画布外沿的空白。
主标题牌用更丰富的装饰边框建立主次，副横幅收细，五件共享同一套材质、光向和装饰母题。
在组件边缘表现材质层次和细节，中央牌面用浅色留白供后期排版，不写任何文字或数字。
所有物件正面平视，背景没有任何投影、图案、水印或景物，装饰和阴影只出现在组件的实体轮廓内。"""


def _tint(color, white):
    channels = ImageColor.getrgb(color)
    return "#" + "".join(f"{round(value * (1 - white) + 255 * white):02x}" for value in channels)


def _gradient_colors(style):
    return [_tint(style["swatch"], .34), _tint(style["swatch"], .89), _tint(style["accent"], .40)]


def _gradient(style, size):
    width, height = size
    stops = np.array([ImageColor.getrgb(color) for color in _gradient_colors(style)])
    positions = (np.arange(height) + .5) / height
    rows = np.stack([np.interp(positions, (0, .52, 1), channel) for channel in stops.T], axis=1)
    return Image.fromarray(rows.round().astype(np.uint8)[:, None, :]).resize((width, height), Image.Resampling.NEAREST)


def _style_color(value):
    color = value.strip()
    if re.fullmatch(r"(?:[0-9a-f]{3}|[0-9a-f]{6})", color, re.I):
        color = "#" + color
    channels = ImageColor.getrgb(color)
    if len(channels) != 3:
        raise ValueError("Expected an opaque color")
    return "#" + "".join(f"{channel:02x}" for channel in channels)


def _normalize_style(raw):
    if not isinstance(raw, dict) or any(
        not isinstance(raw.get(key), str) or not raw[key].strip() for key in _DESIGN_FIELDS
    ):
        raise ValueError("贴片风格缺少必要字段。")
    style = {key: raw[key].strip() for key in _DESIGN_FIELDS}
    font = style["font"].casefold()
    if "sans" in font or "黑体" in font:
        style["font"] = "Sans"
    elif "serif" in font or "宋体" in font:
        style["font"] = "Serif"
    else:
        raise ValueError("贴片字体无法识别。")
    try:
        for key in ("swatch", "accent", "ink"):
            style[key] = _style_color(style[key])
    except ValueError:
        raise ValueError("贴片颜色无法识别。") from None
    style["name"] = style["name"][:24]
    style.update(title=style["ink"], outline=_tint(style["swatch"], .86))
    return style


def _plan_styles(directions, provider):
    prompt = "按顺序为以下三个方向设计套装：" + "、".join(directions)
    instructions = (
        "你为电商直播设计三套可复用的无字贴片底板。每个方向设计一套，"
        "明确主副色、轮廓、材质、少量边角装饰和光感，气质与配色之间要有明显区别。"
        "为每套提出一个能辨识主题的装饰母题，主标题用精致的多层边框，"
        "副标题和小卡沿用同一材质并简化装饰。避免五个外观相同的通用矩形边框。"
        "每套包含主标题牌、副横幅、左侧贴片、右侧三格卡和底部横栏。"
        "牌面浅色平整且不透底，阴影与反光只能出现在板面之内，文案由后续排版。"
        "给出两种彼此协调的背景渐变色和对比清楚的深色字色。"
        "font 字段只填 Sans 或 Serif，swatch、accent、ink 只填单个 #RRGGBB 十六进制颜色值。"
        "prompt 只描述五件板件上的装饰与材质，排除画布背景、透明方式、外部光晕和实际排版文字。"
    )
    fields = {"styles": {"type": "array", "items": {
        "type": "object", "properties": _DESIGN_FIELDS, "required": list(_DESIGN_FIELDS),
        "additionalProperties": False,
    }}}
    if provider == "runninghub":
        example = (
            '\n只返回 JSON。styles 里填三套实际设计，字段值必须是字符串。以下只演示一套的数据格式，'
            '请根据本批方向另行设计：{"styles":[{"name":"柔光缎面","prompt":"浅色缎面配细金边",'
            '"font":"Serif","swatch":"#E6AED1","accent":"#B8B6DE","ink":"#542446"}]}'
        )
        result = runninghub_scene.plan([{"type": "text", "text": prompt + example}], instructions, fields)
    else:
        result = openai_scene._structured_plan(
            [{"type": "input_text", "text": prompt}], instructions=instructions,
            schema_name="sticker_studio_styles", fields=fields, task="贴片风格设计",
        )
    plan = result.get("styles")
    if not isinstance(plan, list) or len(plan) != len(directions):
        raise openai_scene.OpenAISceneError("没有返回三套完整的贴片风格。")
    styles = []
    names = set()
    for raw in plan:
        try:
            style = _normalize_style(raw)
            if style["name"] in names:
                raise ValueError("返回了重复的贴片主题。")
            names.add(style["name"])
        except ValueError as error:
            style = {"error": str(error)}
        styles.append(style)
    return styles


def _split_sheet(sheet):
    alpha = np.asarray(sheet.getchannel("A"))
    error = "素材图需要五块互相分离的透明底板"
    if np.count_nonzero(alpha == 0) < alpha.size * .20:
        raise openai_scene.OpenAISceneError(error)
    _, labels, stats, _ = cv2.connectedComponentsWithStats((alpha >= 176).astype(np.uint8))
    objects = [
        (*map(int, row[:4]), index)
        for index, row in enumerate(stats[1:], 1) if row[4] >= alpha.size * .006
    ]
    if len(objects) != len(PLACEMENT):
        raise openai_scene.OpenAISceneError(error)
    objects.sort(key=lambda rect: rect[1] + rect[3] / 2)
    headline, subhead, side_a, side_b, footer = objects
    coupon, cards = sorted((side_a, side_b), key=lambda rect: rect[0])
    if any(w < h * 2 for _, _, w, h, _ in (headline, subhead, footer)) or (
        cards[3] < cards[2] * 1.1 or (coupon[0] + coupon[2]) > cards[0]
    ):
        raise openai_scene.OpenAISceneError("素材图的横幅或侧卡未生成在可裁切位置")
    padding = max(1, round(sheet.width * .008))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * padding + 1, 2 * padding + 1))
    for slot, (x, y, w, h, index) in zip(PLACEMENT, (headline, subhead, coupon, cards, footer)):
        left, top = max(0, x - padding), max(0, y - padding)
        right, bottom = min(sheet.width, x + w + padding), min(sheet.height, y + h + padding)
        area = np.s_[top:bottom, left:right]
        nearby = cv2.dilate((labels[area] == index).astype(np.uint8), kernel)
        plate = sheet.crop((left, top, right, bottom))
        plate.putalpha(Image.fromarray(alpha[area] * nearby))
        yield slot, plate


def _layout_guide(index):
    """Show the required five silhouettes on a common vertical reference canvas."""
    reference = tuple(STYLES)[index]
    width, height = (720, 1280)
    guide = Image.new("RGBA", (width, height))
    with Image.open(EXAMPLES / f"{reference}.webp") as preset:
        for slot, plate in _split_sheet(preset.convert("RGBA")):
            left, top, right, bottom = _GUIDE_PLACEMENT[slot]
            neutral = ImageOps.grayscale(plate).convert("RGBA")
            neutral.putalpha(plate.getchannel("A"))
            neutral = ImageOps.contain(
                neutral, (round((right - left) * width), round((bottom - top) * height)),
                Image.Resampling.LANCZOS,
            )
            guide.alpha_composite(neutral, (
                round(((left + right) * width - neutral.width) / 2),
                round(((top + bottom) * height - neutral.height) / 2),
            ))
    return guide


def _generate_sheet(prompt):
    response = openai_scene._request("/images/generations", 240, json={
        "model": os.environ.get("OPENAI_SCENE_IMAGE_MODEL") or openai_scene.DEFAULT_IMAGE_MODEL,
        "quality": os.environ.get("OPENAI_SCENE_IMAGE_QUALITY") or openai_scene.DEFAULT_IMAGE_QUALITY,
        "size": f"{SIZE[0]}x{SIZE[1]}",
        "background": "transparent",
        "output_format": "png",
        "prompt": prompt,
    })
    return openai_scene._generated_image(response)


def _type_treatment(style, direction):
    for detail in (direction, style.get("name", ""), style.get("prompt", "")):
        for treatment, nuances in _TYPE_TREATMENTS.items():
            if any(word in detail for word in nuances):
                return treatment
    return "classic"


def _brush_supports(text):
    if not BRUSH_FONT.is_file():
        return False
    cjk_chars = {ch for ch in text if "\u4e00" <= ch <= "\u9fff"}
    if not cjk_chars:
        return False
    font = ImageFont.truetype(str(BRUSH_FONT), 32)
    missing = bytes(font.getmask("\U0010FFFF"))
    return all(bytes(font.getmask(char)) != missing for char in cjk_chars)


def _font(style, *, heading="", treatment=None):
    if heading and treatment in ("watercolor", "paper") and _brush_supports(heading):
        return str(BRUSH_FONT), 0
    family = "Serif" if heading and treatment in ("pearl", "watercolor", "paper") else style["font"]
    weight = "Regular" if heading and treatment == "pearl" else "Bold"
    source = Path(f"/usr/share/fonts/opentype/noto/Noto{family}CJK-{weight}.ttc")
    return (str(source), 2) if source.is_file() else _banner_font("zh")


def _text(image, text, area, style, font_spec, title, treatment=None, *, flow=None):
    if treatment or flow:
        sticker_typography.draw_text(image, text, area, style, font_spec, title, treatment, flow=flow)
        return
    width, height = image.size
    left, top, right, bottom = [round(f * n) for f, n in zip(area, (width, height, width, height))]
    available_width, available_height = right - left, bottom - top
    draw = ImageDraw.Draw(image)
    for size in range(max(1, round(min(available_width * .55, available_height * .95))), 0, -2):
        stroke = max(1, round(size * (.042 if title else .022)))
        x0, y0, x1, y1 = sticker_fonts.measure_bbox(text, font_spec, size, stroke_width=stroke)
        if x1 - x0 <= available_width and y1 - y0 <= available_height:
            sticker_fonts.draw_runs(
                draw,
                ((left + right - x0 - x1) / 2, (top + bottom - y0 - y1) / 2),
                text, font_spec, size,
                fill=style["title" if title else "ink"],
                stroke_width=stroke, stroke_fill=style["outline"],
            )
            return


def _scene_bg_file(folder):
    clean = folder / "scene_backdrop.png"
    return clean if clean.is_file() else (folder / "scene_background.png")


def _scene_layer_image(folder, slot, size):
    """Load a full-canvas RGBA layer and cropped component cutout from an AI scene job."""
    if slot in ("headline", "subhead"):
        filename = "scene_headline.png" if slot == "headline" else "scene_subhead.png"
        left, top, right, bottom = _SCENE_TOP_PLACEMENT[slot]
        with Image.open(folder / filename) as source:
            plate = ImageOps.contain(source.convert("RGBA"), (
                round((right - left) * size[0]), round((bottom - top) * size[1]),
            ), Image.Resampling.LANCZOS)
        canvas = Image.new("RGBA", size)
        dest = (round((left + right) * size[0] / 2 - plate.width / 2),
                round((top + bottom) * size[1] / 2 - plate.height / 2))
        canvas.alpha_composite(plate, dest)
        return canvas, plate
    if slot == "scene_fg":
        with Image.open(folder / "scene_foreground.png") as source:
            layer = ImageOps.contain(source.convert("RGBA"), size, Image.Resampling.LANCZOS)
        canvas = Image.new("RGBA", size)
        canvas.alpha_composite(layer, ((size[0] - layer.width) // 2, size[1] - layer.height))
        bounds = canvas.getchannel("A").getbbox()
        return canvas, (canvas.crop(bounds) if bounds else canvas)
    if slot in ("coupon", "cards"):
        with Image.open(folder / "stickers" / "scene_stickers.png") as source:
            canvas = source.convert("RGBA")
        if canvas.size != size:
            canvas = canvas.resize(size, Image.Resampling.LANCZOS)
        arr = np.array(canvas, dtype=np.uint8)
        mid = size[0] // 2
        if slot == "coupon":
            arr[:, mid:, 3] = 0
        else:
            arr[:, :mid, 3] = 0
        half = Image.fromarray(arr, "RGBA")
        bounds = half.getchannel("A").getbbox()
        return half, (half.crop(bounds) if bounds else half)
    raise ValueError(f"Unsupported scene layer slot: {slot}")


def _resolve_slot(slot, base_kit, component_overrides):
    if slot in component_overrides:
        return component_overrides[slot]
    folder, style, direction = base_kit
    if style.get("is_scene"):
        if slot in ("scene_bg", "scene_fg"):
            return base_kit
        if slot == "headline" and (folder / "scene_headline.png").is_file():
            return base_kit
        if slot == "subhead" and (folder / "scene_subhead.png").is_file():
            return base_kit
        if slot in ("coupon", "cards") and (folder / "stickers" / "scene_stickers.png").is_file():
            return base_kit
        return None
    return base_kit if slot in PLACEMENT else None


def _render(folder, style, copy, size=SIZE, *, typography="art", direction="",
            copy_directions=None, component_overrides=None):
    layers = {}
    overlay = Image.new("RGBA", size)
    copy_directions = copy_directions or {}
    component_overrides = component_overrides or {}
    base_kit = (folder, style, direction)

    # Composite product booth foreground first so stickers/footer sit cleanly above it.
    fg_source = _resolve_slot("scene_fg", base_kit, component_overrides)
    if fg_source is not None:
        fg_canvas, fg_cutout = _scene_layer_image(fg_source[0], "scene_fg", size)
        overlay.alpha_composite(fg_canvas)
        layers["scene_fg"] = fg_cutout

    for slot, (left, top, right, bottom) in PLACEMENT.items():
        resolved = _resolve_slot(slot, base_kit, component_overrides)
        if resolved is None:
            continue
        source_folder, source_style, source_direction = resolved
        if source_style.get("is_scene"):
            scene_canvas, scene_cutout = _scene_layer_image(source_folder, slot, size)
            overlay.alpha_composite(scene_canvas)
            layers[slot] = scene_cutout
            continue
        with Image.open(source_folder / f"{slot}.png") as source:
            plate = ImageOps.contain(source, (
                round((right - left) * size[0]), round((bottom - top) * size[1]),
            ), Image.Resampling.LANCZOS)
        fields = _CARD_COPY_AREAS if slot == "cards" else (slot,)
        for field in fields:
            text = copy.get(field)
            if not text:
                continue
            treatment = _type_treatment(source_style, source_direction) if typography == "art" else None
            title = slot == "headline"
            font = _font(source_style, heading=text if title and treatment else "", treatment=treatment)
            flow = None
            if field in _SIDE_COPY_AREAS:
                inset = _SIDE_COPY_AREAS[field]
                flow = copy_directions.get(field, "horizontal")
            elif title:
                inset = (.15, .26, .85, .74)
            elif slot == "footer":
                inset = (.12, .32, .88, .68)
            else:
                inset = (.17, .27, .83, .73)
            _text(plate, text, inset, source_style, font, title, treatment, flow=flow)
        dest = (round((left + right) * size[0] / 2 - plate.width / 2),
                round((top + bottom) * size[1] / 2 - plate.height / 2))
        overlay.alpha_composite(plate, dest)
        layers[slot] = plate
    return overlay, layers


def _white(overlay):
    return Image.alpha_composite(Image.new("RGBA", overlay.size, "white"), overlay).convert("RGB")


def _png(image):
    data = BytesIO()
    image.save(data, "PNG")
    return data.getvalue()


def _save_job(folder, job):
    staging = folder / "job.tmp"
    staging.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    staging.replace(folder / "job.json")


def _run(folder, job):
    source = job["source"]
    if source != "example":
        try:
            directions = job["directions"]
            styles = _plan_styles(directions, source)
        except Exception as error:
            if not isinstance(error, openai_scene.OpenAISceneError):
                log.exception("Sticker studio planning failed for %s", job["id"])
                error = "贴片风格设计失败，请检查服务端日志"
            for kit in job["kits"]:
                kit.update(status="error", error=str(error))
            job["status"] = "error"
            _save_job(folder, job)
            return
        for kit, style in zip(job["kits"], styles):
            if "error" in style:
                kit.update(status="error", error=style["error"])
            else:
                kit.update(design=style, name=style["name"], swatch=style["swatch"])
        job["phase"] = "rendering"
    for index, kit in enumerate(job["kits"]):
        if kit["status"] == "error":
            continue
        kit["status"] = "running"
        _save_job(folder, job)
        style_id = kit["id"]
        style = kit.get("design") or STYLES[style_id]
        try:
            if source != "example":
                direction = directions[index]
                rules = _REFERENCE_SHEET_PROMPT if source == "runninghub" else SHEET_PROMPT
                prompt = (f"{rules}\n视觉方向：{direction}。{style['prompt']}\n"
                          f"主色 {style['swatch']}，辅助色 {style['accent']}，牌面保持低饱和浅色。")
                if source == "runninghub":
                    diagnostics = folder / "diagnostics" / style_id
                    diagnostics.mkdir(parents=True, exist_ok=True)
                    sheet = runninghub_scene.render_studio(
                        prompt, SIZE, guide=_layout_guide(index),
                        palette=(style["swatch"], style["accent"]),
                        diagnostic_path=diagnostics / "source.png",
                    )
                else:
                    sheet = _generate_sheet(prompt)
            else:
                with Image.open(EXAMPLES / f"{style_id}.webp") as example:
                    sheet = example.convert("RGBA")
            with TemporaryDirectory(prefix="kit-", dir=folder) as temp:
                staging = Path(temp) / "plates"
                staging.mkdir()
                for slot, plate in _split_sheet(sheet):
                    plate.save(staging / f"{slot}.png")
                preview, _ = _render(staging, style, {}, (360, 640))
                preview.save(staging / "preview.png")
                # The source prompts for bundled examples are kept with their assets.
                if source != "example":
                    (staging / "prompt.txt").write_text(prompt, encoding="utf-8")
                staging.replace(folder / style_id)
            kit.update(status="done", preview=f"/out/sticker-studio/{job['id']}/{style_id}/preview.png")
        except openai_scene.OpenAISceneError as error:
            kit.update(status="error", error=str(error))
        except Exception:
            log.exception("Sticker studio job failed for %s/%s", job["id"], style_id)
            kit.update(status="error", error="无法生成这套素材，请检查服务端日志")
        _save_job(folder, job)
    job["status"] = "done" if any(kit["status"] == "done" for kit in job["kits"]) else "error"
    _save_job(folder, job)


def _source():
    return "openai" if os.environ.get("OPENAI_API_KEY", "").strip() else "example"


def _job_folder(job_id):
    if job_id == BUILTIN_BATCH:
        return _install_builtins()
    if not re.fullmatch(r"[0-9a-f]{32}", job_id):
        raise HTTPException(404, "找不到该批素材")
    return OUTPUT / job_id


@router.get("/sticker-studio", include_in_schema=False)
def page():
    return FileResponse(ROOT / "static" / "sticker_studio.html", headers={"Cache-Control": "no-store"})


@router.get("/api/sticker-studio/config")
def config():
    return {
        "source": _source(), "fields": FIELDS, "side_copy_fields": list(_SIDE_COPY_AREAS),
        "components": COMPONENTS,
        "providers": {"openai": _source() == "openai",
                      "runninghub": runninghub_scene.ready() and runninghub_scene.has_planner()},
    }


def _load_job(folder):
    try:
        return json.loads((folder / "job.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise HTTPException(404, "找不到该批素材") from None


def _scene_folder(scene_id):
    if not re.fullmatch(r"[0-9A-Za-z_-]{4,64}", scene_id):
        raise HTTPException(404, "找不到该套 AI 自动布景素材")
    root = SCENE_JOBS.resolve()
    folder = (SCENE_JOBS / scene_id).resolve()
    if folder.parent != root or not folder.is_dir():
        raise HTTPException(404, "找不到该套 AI 自动布景素材")
    return folder


def _scene_style(job, scene_id):
    plan = job.get("scene_plan") or {}
    palette = [
        c for c in (plan.get("palette") or ())
        if isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c)
    ]
    swatch = palette[0] if palette else "#8dbad4"
    accent = next((c for c in palette[1:] if c.lower() != swatch.lower()), "#e6eef2")
    ink = "#1f2e3d"
    if palette:
        darkest = min(palette, key=lambda c: sum(ImageColor.getrgb(c)))
        if sum(ImageColor.getrgb(darkest)) < 420:
            ink = darkest
    product = (job.get("product_name") or plan.get("name") or "").strip()
    headline = (plan.get("headline") or "").strip()
    if product and headline and headline not in product:
        name = f"{product} · {headline}"
    else:
        name = product or headline or scene_id
    return {
        "name": name[:28], "font": "Sans", "swatch": swatch, "accent": accent,
        "ink": ink, "title": ink, "outline": _tint(swatch, .86), "is_scene": True,
    }


def _load_scene_kit(scene_id):
    folder = _scene_folder(scene_id)
    job = _load_job(folder)
    if job.get("scene_mode") != "openai_scene" or job.get("status") != "done":
        raise HTTPException(404, "这套 AI 自动布景素材还未完成")
    if not (folder / "scene_background.png").is_file() or not (folder / "scene_foreground.png").is_file():
        raise HTTPException(404, "这套 AI 自动布景素材缺少必要图层")
    return folder, _scene_style(job, scene_id), ""


def _load_kit(job_id, style_id):
    if job_id == SCENE_BATCH:
        return _load_scene_kit(style_id)
    if not re.fullmatch(r"[a-z0-9-]+", style_id):
        raise HTTPException(404, "找不到这套素材")
    job_folder = _job_folder(job_id)
    job = _load_job(job_folder)
    index, kit = next(((index, kit) for index, kit in enumerate(job["kits"]) if kit["id"] == style_id), (0, None))
    style = (kit or {}).get("design") or STYLES.get(style_id)
    folder = job_folder / style_id
    if not kit or kit.get("status") != "done" or not style or not (folder / "preview.png").is_file():
        raise HTTPException(404, "这套素材还未生成")
    directions = job.get("directions") or ()
    direction = directions[index] if index < len(directions) else ""
    return folder, dict(style), direction


def _component_overrides(requested, base_id, base_kit):
    overrides = {}
    kits = {base_id: base_kit}
    for slot, source in requested.items():
        if slot not in COMPONENTS or not isinstance(source, dict) or set(source) != {"batch_id", "id"}:
            raise HTTPException(400, "组件或来源格式无效")
        batch_id, kit_id = source["batch_id"], source["id"]
        if not isinstance(batch_id, str) or not isinstance(kit_id, str):
            raise HTTPException(400, "组件来源格式无效")
        if batch_id == NONE_BATCH and kit_id == NONE_BATCH:
            overrides[slot] = None
            continue
        key = (batch_id, kit_id)
        try:
            if key not in kits:
                kits[key] = _load_kit(batch_id, kit_id)
        except HTTPException:
            raise HTTPException(404, f"「{COMPONENTS[slot]}」的来源素材不可用") from None
        source_folder, source_style, _ = kits[key]
        if source_style.get("is_scene"):
            if slot not in _SCENE_COMPONENT_SLOTS:
                raise HTTPException(400, f"AI 自动布景素材不提供「{COMPONENTS[slot]}」组件")
            required_file = {
                "scene_bg": _scene_bg_file(source_folder),
                "headline": source_folder / "scene_headline.png",
                "subhead": source_folder / "scene_subhead.png",
                "scene_fg": source_folder / "scene_foreground.png",
                "coupon": source_folder / "stickers" / "scene_stickers.png",
                "cards": source_folder / "stickers" / "scene_stickers.png",
            }[slot]
            if not required_file.is_file():
                raise HTTPException(404, f"「{COMPONENTS[slot]}」的 AI 自动布景源文件不存在")
        else:
            if slot not in PLACEMENT:
                raise HTTPException(400, f"贴片素材不提供「{COMPONENTS[slot]}」组件")
            if not (source_folder / f"{slot}.png").is_file():
                raise HTTPException(404, f"「{COMPONENTS[slot]}」的源文件已失效")
        overrides[slot] = kits[key]
    return overrides


def _example_job():
    return {
        "id": BUILTIN_BATCH, "source": "example", "status": "running",
        "phase": "rendering", "created": 0,
        "kits": [
            {"id": key, "name": style["name"], "swatch": style["swatch"], "status": "queued"}
            for key, style in STYLES.items()
        ],
    }


def _install_builtins():
    folder = OUTPUT / BUILTIN_BATCH
    with _BUILTIN_LOCK:
        if not folder.is_dir():
            OUTPUT.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(prefix=".builtin-", dir=OUTPUT) as temporary:
                staging = Path(temporary) / BUILTIN_BATCH
                staging.mkdir()
                _run(staging, _example_job())
                try:
                    staging.rename(folder)
                except OSError:
                    # Concurrent server processes can share the same asset directory.
                    if not folder.is_dir():
                        raise
    return folder


def _library_kits(folder, job):
    for kit in job["kits"]:
        style_id = kit["id"]
        if kit["status"] != "done" or not (style_id in STYLES or re.fullmatch(r"kit-[1-3]", style_id)):
            continue
        style = kit.get("design") or STYLES.get(style_id)
        directory = folder / style_id
        if not style or not all(
            (directory / f"{slot}.png").is_file() for slot in (*PLACEMENT, "preview")
        ):
            continue
        yield {
            "id": style_id, "batch_id": folder.name, "name": kit["name"],
            "source": job["source"], "created": job.get("created"), "status": "done",
            "swatch": style["swatch"], "gradient": _gradient_colors(style),
            "preview": f"/out/sticker-studio/{folder.name}/{style_id}/preview.png",
        }


def _scene_library_kits():
    if not SCENE_JOBS.is_dir():
        return []
    scenes = []
    for metadata in SCENE_JOBS.glob("*/job.json"):
        folder = metadata.parent
        scene_id = folder.name
        if not re.fullmatch(r"[0-9A-Za-z_-]{4,64}", scene_id):
            continue
        try:
            job = _load_job(folder)
            if job.get("scene_mode") != "openai_scene" or job.get("status") != "done":
                continue
            if not (folder / "scene_background.png").is_file() or not (folder / "scene_foreground.png").is_file():
                continue
            has_stickers = (folder / "stickers" / "scene_stickers.png").is_file()
            has_backdrop = (folder / "scene_backdrop.png").is_file()
            has_headline = (folder / "scene_headline.png").is_file()
            has_subhead = (folder / "scene_subhead.png").is_file()
            decorated = folder / "stickers" / "scene_decorated.png"
            preview_rel = "stickers/scene_decorated.png" if decorated.is_file() else "scene_preview.png"
            if not (folder / preview_rel).is_file():
                preview_rel = "scene_background.png"
            style = _scene_style(job, scene_id)
            results = job.get("results") or []
            style_label = results[0].get("style_label", "") if results and isinstance(results[0], dict) else ""
            available_slots = (
                ["scene_bg", "scene_fg"]
                + (["headline"] if has_headline else [])
                + (["subhead"] if has_subhead else [])
                + (["coupon", "cards"] if has_stickers else [])
            )
            bg_file = "scene_backdrop.png" if has_backdrop else "scene_background.png"
            scenes.append({
                "id": scene_id, "batch_id": SCENE_BATCH, "name": style["name"],
                "source": SCENE_BATCH, "provider": job.get("image_provider") or "openai",
                "style_label": style_label,
                "created": job.get("created"), "status": "done",
                "swatch": style["swatch"], "gradient": _gradient_colors(style),
                "preview": f"/out/jobs/{scene_id}/{preview_rel}",
                "background_url": f"/out/jobs/{scene_id}/{bg_file}",
                "has_clean_bg": has_backdrop,
                "available_slots": available_slots,
            })
        except (HTTPException, OSError, ValueError, KeyError, TypeError):
            log.warning("Skipped unreadable AI scene library job %s", scene_id)
    scenes.sort(key=lambda item: item["created"] or 0, reverse=True)
    return scenes


@router.get("/api/sticker-studio/library")
def library():
    builtins = _install_builtins()
    generated = []
    for metadata in OUTPUT.glob("*/job.json"):
        folder = metadata.parent
        if not re.fullmatch(r"[0-9a-f]{32}", folder.name):
            continue
        try:
            job = _load_job(folder)
            if job.get("source") in ("openai", "runninghub"):
                generated.extend(_library_kits(folder, job))
        except (HTTPException, OSError, ValueError, KeyError, TypeError):
            log.warning("Skipped unreadable sticker library batch %s", folder.name)
    generated.sort(key=lambda kit: kit["created"] or 0, reverse=True)
    return {
        "kits": generated + list(_library_kits(builtins, _load_job(builtins))),
        "scenes": _scene_library_kits(),
    }


@router.delete("/api/sticker-studio/library/{batch_id}/{style_id}")
def delete_library_item(batch_id: str, style_id: str):
    if batch_id == BUILTIN_BATCH:
        raise HTTPException(400, "内置示例不可删除")
    if batch_id == SCENE_BATCH:
        folder = _scene_folder(style_id)
        job = _load_job(folder)
        if job.get("scene_mode") != "openai_scene":
            raise HTTPException(400, "仅支持删除 AI 自动布景素材")
        if job.get("status") == "running":
            raise HTTPException(409, "该 AI 自动布景任务正在运行中，请稍后再删除")
        shutil.rmtree(folder)
        for hook in _SCENE_DELETE_HOOKS:
            try:
                hook(style_id)
            except Exception:
                log.warning("Scene delete hook failed for %s", style_id, exc_info=True)
        return {"ok": True, "batch_id": batch_id, "id": style_id, "batch_removed": True}
    if not re.fullmatch(r"[a-z0-9-]+", style_id):
        raise HTTPException(404, "找不到这套素材")
    folder = _job_folder(batch_id)
    job = _load_job(folder)
    if job.get("status") == "running":
        raise HTTPException(409, "该批素材正在生成中，请稍后再删除")
    kit = next((item for item in job.get("kits") or [] if item.get("id") == style_id), None)
    if not kit or kit.get("status") == "deleted":
        raise HTTPException(404, "找不到这套素材")
    shutil.rmtree(folder / style_id, ignore_errors=True)
    shutil.rmtree(folder / "diagnostics" / style_id, ignore_errors=True)
    kit["status"] = "deleted"
    kit.pop("preview", None)
    remaining = [item for item in job.get("kits") or [] if item.get("status") in ("done", "running", "queued")]
    if not remaining:
        shutil.rmtree(folder, ignore_errors=True)
        return {"ok": True, "batch_id": batch_id, "id": style_id, "batch_removed": True}
    _save_job(folder, job)
    return {"ok": True, "batch_id": batch_id, "id": style_id, "batch_removed": False}


@router.get("/api/sticker-studio/active")
def active_batch():
    newest = None
    newest_mtime = 0.0
    now = time.time()
    for metadata in OUTPUT.glob("*/job.json"):
        folder = metadata.parent
        if not re.fullmatch(r"[0-9a-f]{32}", folder.name):
            continue
        try:
            mtime = metadata.stat().st_mtime
            if now - mtime > 16 * 60 or mtime <= newest_mtime:
                continue
            job = _load_job(folder)
            if job.get("status") == "running":
                newest = folder.name
                newest_mtime = mtime
        except (HTTPException, OSError, ValueError, KeyError, TypeError):
            continue
    return {"id": newest}


@router.post("/api/sticker-studio/jobs", status_code=202)
def start(previous_id: str | None = None, provider: str | None = None):
    source = provider or _source()
    if source not in ("example", "openai", "runninghub"):
        raise HTTPException(400, "生图方式无效")
    if source == "openai" and _source() != "openai":
        raise HTTPException(503, "请在服务端配置 OPENAI_API_KEY")
    if source == "runninghub" and not (runninghub_scene.ready() and runninghub_scene.has_planner()):
        raise HTTPException(503, "请在服务端配置 RH_API_KEY 和 DEEPSEEK_API_KEY")
    if source == "example":
        _install_builtins()
        return {"id": BUILTIN_BATCH}
    job_id = uuid.uuid4().hex
    folder = _job_folder(job_id)
    excluded = set()
    if previous_id and re.fullmatch(r"[0-9a-f]{32}", previous_id):
        previous = _job_folder(previous_id) / "job.json"
        if previous.is_file():
            excluded.update(_load_job(previous.parent).get("directions", []))
    directions = random.sample([item for item in _INSPIRATIONS if item not in excluded], 3)
    job = {
        "id": job_id, "status": "running", "source": source, "created": time.time(),
        "phase": "planning", "directions": directions,
        "kits": [
            {"id": f"kit-{i}", "name": f"风格 {i}", "swatch": "#dedbd2", "status": "queued"}
            for i in range(1, 4)
        ],
    }
    folder.mkdir(parents=True)
    _save_job(folder, job)
    threading.Thread(target=_run, args=(folder, job), daemon=True).start()
    return {"id": job_id}


@router.get("/api/sticker-studio/jobs/{job_id}")
def status(job_id: str):
    folder = _job_folder(job_id)
    job = _load_job(folder)
    for kit in job["kits"]:
        style = kit.get("design") or STYLES.get(kit["id"])
        if style:
            kit["gradient"] = _gradient_colors(style)
    if job["status"] == "running" and time.time() - (folder / "job.json").stat().st_mtime > 16 * 60:
        job["status"] = "interrupted"
    return job


@router.post("/api/sticker-studio/jobs/{job_id}/{style_id}/render")
def render(job_id: str, style_id: str, copy: dict, format: str = "preview", typography: str = "art"):
    folder, style, direction = _load_kit(job_id, style_id)
    if format not in ("preview", "overlay", "gradient", "zip"):
        raise HTTPException(400, "未知的导出格式")
    if typography not in ("art", "plain"):
        raise HTTPException(400, "未知的文案样式")
    copy_directions = {}
    component_sources = {}
    render_fields = {"copy", "directions", "components"}
    if copy.keys() & render_fields:
        if copy.keys() - render_fields:
            raise HTTPException(400, "未知的文案排版字段")
        copy_directions = copy.get("directions", {})
        component_sources = copy.get("components", {})
        copy = copy.get("copy", {})
    if not isinstance(copy, dict) or not isinstance(copy_directions, dict):
        raise HTTPException(400, "文案或排版设置格式无效")
    if not isinstance(component_sources, dict):
        raise HTTPException(400, "组件搭配格式无效")
    if any(key not in _SIDE_COPY_AREAS or value not in ("horizontal", "vertical")
           for key, value in copy_directions.items()):
        raise HTTPException(400, "未知的贴片排版方向")
    for key, value in copy.items():
        if key not in FIELDS or not isinstance(value, str) or len(value) > FIELDS[key][1]:
            raise HTTPException(400, "文案格式或长度超出对应组件的限制")
    copy = {
        key: "\n".join(" ".join(line.split()) for line in value.splitlines()).strip()
        if key in _SIDE_COPY_AREAS else " ".join(value.split())
        for key, value in copy.items()
    }
    overrides = _component_overrides(component_sources, (job_id, style_id), (folder, style, direction))
    base_kit = (folder, style, direction)
    overlay, layers = _render(folder, style, copy, typography=typography, direction=direction,
                              copy_directions=copy_directions, component_overrides=overrides)
    if format == "preview":
        overlay.thumbnail((540, 960), Image.Resampling.LANCZOS)
        return Response(_png(overlay), media_type="image/png", headers={"Cache-Control": "no-store"})
    if format == "overlay":
        return Response(_png(overlay), media_type="image/png", headers={
            "Content-Disposition": f'attachment; filename="{style_id}-overlay.png"',
        })
    bg_source = _resolve_slot("scene_bg", base_kit, overrides)
    if bg_source is not None:
        with Image.open(_scene_bg_file(bg_source[0])) as bg_img:
            backdrop = ImageOps.fit(bg_img.convert("RGB"), overlay.size, Image.Resampling.LANCZOS)
    else:
        backdrop = _gradient(style, overlay.size)
    composite = backdrop.copy()
    composite.paste(overlay, mask=overlay.getchannel("A"))
    if format == "gradient":
        return Response(_png(composite), media_type="image/png", headers={
            "Content-Disposition": f'attachment; filename="{style_id}-gradient.png"',
        })
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        for slot, plate in layers.items():
            archive.writestr(f"components/{slot}.png", _png(plate))
            resolved = _resolve_slot(slot, base_kit, overrides)
            if resolved and not resolved[1].get("is_scene") and (resolved[0] / f"{slot}.png").is_file():
                archive.write(resolved[0] / f"{slot}.png", f"blank-components/{slot}.png")
            else:
                archive.writestr(f"blank-components/{slot}.png", _png(plate))
        archive.writestr("overlay.png", _png(overlay))
        archive.writestr("white-preview.png", _png(_white(overlay)))
        archive.writestr("gradient-background.png", _png(backdrop))
        archive.writestr("gradient-preview.png", _png(composite))
    return Response(data.getvalue(), media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{style_id}-sticker-kit.zip"',
    })
