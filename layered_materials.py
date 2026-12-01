"""用本地背景、H3 商品前景和独立横幅组装直播素材。"""

import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import uuid

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFilter, ImageFont, ImageOps

import i18n
from live_materials import MATTE_COLORS, _deepseek
import sticker_fonts


MODE = "layered"
BACKGROUND_DIR = Path(__file__).resolve().parent / "uploads" / "backgrounds"
ASSETS = {
    "backgrounds": ("background.png", "原背景"),
    "foregrounds": ("foreground.png", "透明商品前景"),
    "banners": ("banner.png", "顶部商品横幅"),
    "reference_composites": ("reference_composite.png", "全能参考融合图"),
    "composites": ("composite.png", "完整整图"),
}


def save_background(file, filename):
    try:
        with Image.open(file) as source:
            if source.width < 64 or source.height < 64 or source.width * source.height > 25_000_000:
                raise ValueError("背景图每边至少 64 像素，总像素数最多 2500 万")
            image = ImageOps.exif_transpose(source).convert("RGBA")
    except (OSError, Image.DecompressionBombError):
        raise ValueError("无法读取背景图，请选择有效的图片文件") from None

    background_id = uuid.uuid4().hex
    name = Path((filename or "").replace("\\", "/")).stem[:150] or "背景图"
    BACKGROUND_DIR.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=BACKGROUND_DIR) as temporary:
        entry = Path(temporary) / background_id
        entry.mkdir()
        image.save(entry / "image.png")
        (entry / "info.json").write_text(json.dumps({"name": name}, ensure_ascii=False), encoding="utf-8")
        entry.rename(BACKGROUND_DIR / background_id)
    return background_entry(background_id)


def background_path(background_id):
    if isinstance(background_id, str) and re.fullmatch(r"[0-9a-f]{32}", background_id):
        path = BACKGROUND_DIR / background_id / "image.png"
        if path.is_file():
            return path
    return None


def background_entry(background_id):
    path = background_path(background_id)
    if path is None:
        return None
    info = json.loads(path.with_name("info.json").read_text(encoding="utf-8"))
    return {"id": background_id, "name": info["name"], "url": f"/uploads/backgrounds/{background_id}/image.png"}


def list_backgrounds():
    files = BACKGROUND_DIR.glob("*/info.json")
    return [entry for file in sorted(files, key=lambda file: file.stat().st_mtime, reverse=True)
            if (entry := background_entry(file.parent.name))]


def design_foreground(background, products):
    plan = _deepseek([background, *products], """润色一条中文 MiniMax H3 商品前景生成提示词。
图1是用户选定的直播背景，图2起才是商品参考图。判断背景的年代风格、纹样、光源、透视、色温和主辅色。
据此设计完整低矮的横向展台和商品陈列。给出实际造型、饰面、轮廓、光影和陈列描述。底座要宽、平、连续，商品前后错落，
包装、颜色、图案和形状按各自商品参考，不从背景图取商品，不混合不同商品。避免虚构包装字样或品牌。
将展台和商品作为独立前景，可以用背景的配色和材质风格，但不复刻背景里的街景、建筑或天空。
JSON 返回 product_name（据商品如实命名）、prompt（可直接使用的完整中文提示词）、
matte_color（green、magenta、cyan 中与商品以及展台反差最大的一种）。""",
                     ("product_name", "prompt", "matte_color"))
    color = MATTE_COLORS.get(plan["matte_color"].lower(), MATTE_COLORS["green"])
    plan["prompt"] = (
        f"{plan['prompt']}\n"
        "H3 的 <Picture 1> 起均是商品参考图，按图还原包装。只画横向低矮展台与商品，不画人物或宣传文字。"
        "展台以近正视角横贯构图，台身平直完整，底面平齐。整组左右留窄边，四周与衬底完全分开。"
        f"轮廓外统一填均匀的{color}纯色，不能有纹理、渐变、场景、地面或外部投影。"
    )
    return plan


def design_banner(background, products, lang, price):
    language = i18n.info(lang)[0]
    plan = _deepseek([background, *products], f"""给直播整图最顶部设计独立商品横幅。图1只决定视觉风格，图2起是实际商品图。
用{language}写简短的单行商品标题，读者能看出商品是什么。商品信息应来自图片，不编造功效、品牌、折扣或卖点。
为横幅选两种背景色，一个较深的底色和一个识别度高的装饰色，两色贴合图1的视觉氛围并呼应商品。
返回 JSON，title 是原文标题（无价格、引号、换行或说明），base 和 accent 是 #RRGGBB 十六进制色。
""", ("title", "base", "accent"))
    title = " ".join(plan["title"].split()).strip("「」『』“”\"《》 ")
    if not title:
        raise RuntimeError("DeepSeek 未生成有效的横幅标题")
    localized_price = i18n.texts(lang, price=price)["price"]
    return {**plan, "title": f"{title}  {localized_price}" if localized_price else title}


def _banner_font(lang):
    spec = sticker_fonts.lang_font(lang)
    if spec and os.path.isfile(spec[0]):
        return spec
    preferred = i18n.info(lang)[1]
    if os.path.isfile(preferred):
        return preferred, 0
    try:
        family = {
            "zh": "Noto Sans CJK SC", "zh-TW": "Noto Sans CJK TC", "ja": "Noto Sans CJK JP",
            "ko": "Noto Sans CJK KR", "th": "Noto Sans Thai", "ar": "Noto Sans Arabic",
        }.get(lang, "Noto Sans")
        spec = f"{family}:style=Bold:lang={lang}"
        match = subprocess.check_output(
            ["fc-match", "-f", "%{file}\n%{index}", spec], text=True, timeout=5,
        ).splitlines()
        if len(match) == 2 and os.path.isfile(match[0]):
            return match[0], int(match[1])
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return i18n.F_LAT, 0


def render_banner(plan, lang, size, path):
    width, height = size
    band_height = max(12, min(round(height * .15), round(width * .28)))
    banner = Image.new("RGBA", (width, band_height))
    draw = ImageDraw.Draw(banner)
    color_pattern = r"#[0-9a-fA-F]{6}"
    base = ImageColor.getrgb(plan["base"]) if re.fullmatch(color_pattern, plan["base"]) else (87, 30, 28)
    accent = ImageColor.getrgb(plan["accent"]) if re.fullmatch(color_pattern, plan["accent"]) else (242, 194, 113)
    light = sum(value * weight for value, weight in zip(base, (.299, .587, .114))) >= 150
    ink = (22, 16, 18) if light else (255, 249, 226)
    margin = max(2, round(width * .035))
    edge = max(1, band_height // 35)
    draw.rounded_rectangle((margin, 0, width - margin - 1, band_height - 1),
                           radius=band_height // 5, fill=base, outline=accent, width=edge)
    font_spec = _banner_font(lang)
    font_size = max(8, round(band_height * .48))
    while True:
        x0, y0, x1, y1 = sticker_fonts.measure_bbox(plan["title"], font_spec, font_size)
        if (x1 - x0 <= width * .82 and y1 - y0 <= band_height * .7) or font_size <= 6:
            break
        font_size = max(6, round(font_size * .87))
    sticker_fonts.draw_runs(
        draw, ((width - x1 - x0) / 2, (band_height - y1 - y0) / 2),
        plan["title"], font_spec, font_size, fill=ink,
    )
    banner.save(path)


def design_composite(background, foreground):
    polished = _deepseek([background, foreground], """润色全能参考工作流的中文合成提示词，只返回 JSON 的 prompt。
图1是原始背景，图2是准备好底部位置与尺寸的商品前景参考，白色衬底仅用于看清轮廓，图3与图1相同。
保留图1的画幅、构图及主体，图2中展台贴住底边并横贯左右边沿，结合实际画面描述两者接触处的透视、色温、接触阴影与反光。
保持商品件数、外形、包装和陈列关系，画面中央留给主播。只融合背景、展台和商品，不加人物、横幅、贴片、文字或水印。""",
                         ("prompt",))["prompt"]
    return (
        "图1是底图，图3与图1相同。仅把图2的商品和展台融合进图1底部，"
        "去掉图2衬底，展台底边贴齐画面底边并横贯画面。沿用图1画幅和构图。"
        "保留中央和顶部可用空间，不添标题、贴片或人物。\n" + polished
    )


def place_foreground(path, size):
    with Image.open(path) as source:
        image = source.convert("RGBA")
    mask = image.getchannel("A").point(lambda value: 255 if value >= 128 else 0)
    bounds = mask.getbbox()
    if not bounds or image.getchannel("A").getextrema()[0] == 255:
        raise RuntimeError("H3 未生成可用的透明展台前景")

    left, top, right, bottom = bounds
    # 用底座下缘的实际宽度对齐画布两侧，裁掉透明留边。
    last_rows = max(top, bottom - max(1, (bottom - top) // 20))
    base_bounds = mask.crop((left, last_rows, right, bottom)).getbbox()
    if base_bounds and base_bounds[2] - base_bounds[0] >= (right - left) * .9:
        left, right = left + base_bounds[0], left + base_bounds[2]
    image = image.crop((left, top, right, bottom))
    width, height = size
    layer_height = min(max(1, round(image.height * width / image.width)), round(height * .45))
    layer = Image.new("RGBA", size)
    layer.alpha_composite(image.resize((width, layer_height), Image.Resampling.LANCZOS),
                          (0, height - layer_height))
    return layer


def assemble(background, foreground, reference, banner, output):
    with Image.open(background) as source:
        base = source.convert("RGBA")
    with Image.open(foreground) as source:
        lower = source.convert("RGBA")
    with Image.open(reference) as source:
        blended = ImageOps.fit(source.convert("RGBA"), base.size, Image.Resampling.LANCZOS)
    with Image.open(banner) as source:
        upper = source.convert("RGBA")

    # 只在展台和商品的轮廓附近取融合图的光影，固定原底图和商品像素的位置。
    alpha = lower.getchannel("A")
    radius = max(3, min(19, round(base.width / 100) | 1))
    edge = ImageChops.subtract(alpha.filter(ImageFilter.MaxFilter(radius)), alpha)
    edge = edge.filter(ImageFilter.GaussianBlur(radius / 6)).point(lambda value: round(value * .45))
    base = Image.composite(blended, base, edge)
    base.alpha_composite(lower)
    base.alpha_composite(upper, (0, 0))
    with TemporaryDirectory(dir=output.parent) as temporary:
        path = Path(temporary) / output.name
        base.save(path)
        path.replace(output)
    return base.size
