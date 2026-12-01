"""Generate editable sets of transparent livestream graphics without product inputs."""

from io import BytesIO
import json
import logging
import os
from pathlib import Path
import random
import re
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
from layered_materials import _banner_font


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "out" / "sticker-studio"
EXAMPLES = ROOT / "static" / "sticker-presets"
SIZE = (1440, 2560)
router = APIRouter()
log = logging.getLogger(__name__)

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
FIELDS = {
    "headline": ("顶部主标题", 20),
    "subhead": ("副横幅", 32),
    "coupon": ("左侧贴片", 14),
    "card_top": ("右侧卡片 · 上", 14),
    "card_middle": ("右侧卡片 · 中", 14),
    "card_bottom": ("右侧卡片 · 下", 14),
    "footer": ("底栏", 40),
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


def _plan_styles(directions):
    plan = openai_scene._structured_plan(
        [{"type": "input_text", "text": "按顺序为以下三个方向设计套装：" + "、".join(directions)}],
        instructions=(
            "你为电商直播设计三套可复用的无字透明贴片。每个方向设计一套，"
            "明确主副色、轮廓、材质、少量边角装饰和光感，气质与配色之间要有明显区别。"
            "每套包含主标题牌、副横幅、左侧贴片、右侧三格卡和底部横栏。"
            "牌面浅色平整，文案由后续排版。给出两种彼此协调的背景渐变色和对比清楚的深色字色。"
            "根据风格选择中文黑体 Sans 或宋体 Serif。提示词不可包含具体标语和排版文字。"
        ),
        schema_name="sticker_studio_styles",
        fields={"styles": {"type": "array", "items": {
            "type": "object", "properties": _DESIGN_FIELDS, "required": list(_DESIGN_FIELDS),
            "additionalProperties": False,
        }}},
        task="贴片风格设计",
    ).get("styles")
    if not isinstance(plan, list) or len(plan) != len(directions):
        raise openai_scene.OpenAISceneError("OpenAI 没有返回三套完整的贴片风格。")
    for style in plan:
        if (
            not isinstance(style, dict)
            or any(not isinstance(style.get(key), str) or not style[key].strip() for key in _DESIGN_FIELDS)
            or style["font"] not in ("Sans", "Serif")
            or any(not re.fullmatch(r"#[0-9a-fA-F]{6}", style[key]) for key in ("swatch", "accent", "ink"))
        ):
            raise openai_scene.OpenAISceneError("OpenAI 返回的贴片风格或配色无效。")
        style["name"] = style["name"].strip()[:24]
        style.update(title=style["ink"], outline=_tint(style["swatch"], .86))
    if len({style["name"] for style in plan}) != len(directions):
        raise openai_scene.OpenAISceneError("OpenAI 返回了重复的贴片主题。")
    return plan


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


def _font(style):
    source = Path(f"/usr/share/fonts/opentype/noto/Noto{style['font']}CJK-Bold.ttc")
    return (str(source), 2) if source.is_file() else _banner_font("zh")


def _text(image, text, area, style, font_spec, title):
    width, height = image.size
    left, top, right, bottom = [round(f * n) for f, n in zip(area, (width, height, width, height))]
    available_width, available_height = right - left, bottom - top
    draw = ImageDraw.Draw(image)
    for size in range(max(1, round(min(available_width * .55, available_height * .95))), 0, -2):
        font = ImageFont.truetype(font_spec[0], size, index=font_spec[1])
        stroke = max(1, round(size * (.042 if title else .022)))
        x0, y0, x1, y1 = draw.textbbox((0, 0), text, font=font, stroke_width=stroke)
        if x1 - x0 <= available_width and y1 - y0 <= available_height:
            draw.text(
                ((left + right - x0 - x1) / 2, (top + bottom - y0 - y1) / 2),
                text, font=font, fill=style["title" if title else "ink"],
                stroke_width=stroke, stroke_fill=style["outline"],
            )
            return


def _render(folder, style, copy, size=SIZE):
    layers = {}
    overlay = Image.new("RGBA", size)
    font = _font(style) if any(copy.values()) else None
    for slot, (left, top, right, bottom) in PLACEMENT.items():
        with Image.open(folder / f"{slot}.png") as source:
            plate = ImageOps.contain(source, (
                round((right - left) * size[0]), round((bottom - top) * size[1]),
            ), Image.Resampling.LANCZOS)
        if slot == "cards":
            for field, y in zip(("card_top", "card_middle", "card_bottom"), (.28, .525, .79)):
                if copy.get(field):
                    _text(plate, copy[field], (.14, y - .09, .86, y + .09), style, font, False)
        elif copy.get(slot):
            inset = (.15, .26, .85, .74) if slot == "headline" else (.17, .27, .83, .73)
            if slot == "footer":
                inset = (.12, .32, .88, .68)
            _text(plate, copy[slot], inset, style, font, slot == "headline")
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
    if job["source"] == "openai":
        try:
            directions = job["directions"]
            styles = _plan_styles(directions)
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
            kit.update(design=style, name=style["name"], swatch=style["swatch"])
        job["phase"] = "rendering"
    for index, kit in enumerate(job["kits"]):
        kit["status"] = "running"
        _save_job(folder, job)
        style_id = kit["id"]
        style = kit.get("design") or STYLES[style_id]
        try:
            if job["source"] == "openai":
                direction = directions[index]
                prompt = (f"{SHEET_PROMPT}\n视觉方向：{direction}。{style['prompt']}\n"
                          f"主色 {style['swatch']}，辅助色 {style['accent']}，牌面保持低饱和浅色。")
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
                if job["source"] == "openai":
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
    if not re.fullmatch(r"[0-9a-f]{32}", job_id):
        raise HTTPException(404, "找不到该批素材")
    return OUTPUT / job_id


@router.get("/sticker-studio", include_in_schema=False)
def page():
    return FileResponse(ROOT / "static" / "sticker_studio.html", headers={"Cache-Control": "no-store"})


@router.get("/api/sticker-studio/config")
def config():
    return {"source": _source(), "fields": FIELDS}


def _load_job(folder):
    try:
        return json.loads((folder / "job.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise HTTPException(404, "找不到该批素材") from None


@router.post("/api/sticker-studio/jobs", status_code=202)
def start(previous_id: str | None = None):
    job_id = uuid.uuid4().hex
    folder = _job_folder(job_id)
    source = _source()
    if source == "openai":
        excluded = set()
        if previous_id and re.fullmatch(r"[0-9a-f]{32}", previous_id):
            previous = _job_folder(previous_id) / "job.json"
            if previous.is_file():
                excluded.update(_load_job(previous.parent).get("directions", []))
        directions = random.sample([item for item in _INSPIRATIONS if item not in excluded], 3)
        kits = [{"id": f"kit-{i}", "name": f"风格 {i}", "swatch": "#dedbd2"} for i in range(1, 4)]
    else:
        directions = []
        kits = [
            {"id": key, "name": style["name"], "swatch": style["swatch"]}
            for key, style in STYLES.items()
        ]
    for kit in kits:
        kit["status"] = "queued"
    job = {
        "id": job_id, "status": "running", "source": source, "created": time.time(),
        "phase": "planning" if source == "openai" else "rendering",
        "directions": directions, "kits": kits,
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
def render(job_id: str, style_id: str, copy: dict, format: str = "preview"):
    job_folder = _job_folder(job_id)
    job = _load_job(job_folder)
    kit = next((kit for kit in job["kits"] if kit["id"] == style_id), None)
    style = (kit or {}).get("design") or STYLES.get(style_id)
    folder = job_folder / style_id
    if not kit or not style or not (folder / "preview.png").is_file():
        raise HTTPException(404, "这套素材还未生成")
    if format not in ("preview", "overlay", "gradient", "zip"):
        raise HTTPException(400, "未知的导出格式")
    for key, value in copy.items():
        if key not in FIELDS or not isinstance(value, str) or len(value) > FIELDS[key][1]:
            raise HTTPException(400, "文案格式或长度超出对应组件的限制")
    copy = {key: " ".join(value.split()) for key, value in copy.items()}
    overlay, layers = _render(folder, style, copy)
    if format == "preview":
        overlay.thumbnail((540, 960), Image.Resampling.LANCZOS)
        return Response(_png(overlay), media_type="image/png", headers={"Cache-Control": "no-store"})
    if format == "overlay":
        return Response(_png(overlay), media_type="image/png", headers={
            "Content-Disposition": f'attachment; filename="{style_id}-overlay.png"',
        })
    gradient = _gradient(style, overlay.size)
    composite = gradient.copy()
    composite.paste(overlay, mask=overlay.getchannel("A"))
    if format == "gradient":
        return Response(_png(composite), media_type="image/png", headers={
            "Content-Disposition": f'attachment; filename="{style_id}-gradient.png"',
        })
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        for slot, plate in layers.items():
            archive.writestr(f"components/{slot}.png", _png(plate))
            archive.write(folder / f"{slot}.png", f"blank-components/{slot}.png")
        archive.writestr("overlay.png", _png(overlay))
        archive.writestr("white-preview.png", _png(_white(overlay)))
        archive.writestr("gradient-background.png", _png(gradient))
        archive.writestr("gradient-preview.png", _png(composite))
    return Response(data.getvalue(), media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{style_id}-sticker-kit.zip"',
    })
