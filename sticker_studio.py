"""Generate editable sets of transparent livestream graphics without product inputs."""

import base64
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import logging
import math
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
from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFont, ImageOps

import live_materials
import openai_scene
import runninghub_scene
import sticker_fonts
import sticker_typography
from layered_materials import _banner_font


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "out" / "sticker-studio"
PRODUCT_UPLOADS = OUTPUT / "_uploads"
SCENE_JOBS = ROOT / "out" / "jobs"
EXAMPLES = ROOT / "static" / "sticker-presets"
BRUSH_FONT = ROOT / "static" / "sticker-fonts" / "MaShanZheng-Regular.ttf"
SIZE = (1440, 2560)
MAX_PRODUCT_IMAGES = 5
MAX_STYLE_NOTE = 120
BUILTIN_BATCH = "builtin"
SCENE_BATCH = "scene"
NONE_BATCH = "none"
_BUILTIN_LOCK = threading.Lock()
_TRANSLATE_LOCK = threading.Lock()
_TRANSLATE_CACHE = OrderedDict()
_SCENE_DELETE_HOOKS = []
_MAX_WORKERS = max(1, min(8, int(os.environ.get("STUDIO_MAX_WORKERS", "5"))))
_JOB_EXECUTOR = ThreadPoolExecutor(max_workers=_MAX_WORKERS, thread_name_prefix="studio-job")
_QUEUE_LOCK = threading.Lock()
_PENDING_JOBS = []
_RUNNING_JOBS = set()
router = APIRouter()
log = logging.getLogger(__name__)

TRANSLATE_LANGS = {
    "zh": ("汉语（原文）", "Simplified Chinese"),
    "en": ("英语 · English", "natural, punchy e-commerce livestream English"),
    "sg": ("新加坡语 · Singapore (EN/ZH)", "Singapore e-commerce livestream English (concise retail phrasing suitable for Singapore TikTok/Shopee)"),
    "vi": ("越南语 · Tiếng Việt", "natural Vietnamese for e-commerce livestream stickers"),
    "th": ("泰语 · ไทย", "concise, natural Thai for e-commerce livestream stickers"),
    "ms": ("马来语 · Bahasa Melayu", "natural Bahasa Melayu for Malaysian e-commerce livestream stickers"),
    "fil": ("菲律宾语 · Filipino / Taglish", "natural Filipino / Taglish for Philippine e-commerce livestream stickers"),
    "id": ("印尼语 · Bahasa Indonesia（东南亚）", "natural Bahasa Indonesia for Indonesian e-commerce livestream stickers"),
    "km": ("高棉语 · ភាសាខ្មែរ（东南亚）", "concise, natural Khmer (Cambodian) for e-commerce livestream stickers"),
    "my": ("缅甸语 · မြန်မာ（东南亚）", "concise, natural Burmese (Myanmar) for e-commerce livestream stickers"),
    "lo": ("老挝语 · ລາວ（东南亚）", "concise, natural Lao for e-commerce livestream stickers"),
    "zh-TW": ("繁体中文 · 繁體中文（东亚）", "idiomatic Traditional Chinese (Taiwan/HK e-commerce phrasing)"),
    "ja": ("日语 · 日本語（东亚）", "concise, natural Japanese for e-commerce livestream graphics"),
    "ko": ("韩语 · 한국어（东亚）", "concise, natural Korean for e-commerce livestream graphics"),
    "ru": ("俄语 · Русский", "concise, punchy Russian for e-commerce livestream graphics"),
}
_MOVABLE_SLOTS = ("scene_fg", "headline", "subhead", "coupon", "cards", "footer")
DEFAULT_FOREGROUND_LAYOUT = "full_table"
FOREGROUND_MODES = {
    "hanging": {
        "label": "贴片橱窗 · 自然悬挂",
        "option_label": "贴片橱窗 · 自然悬挂（布艺/服饰/挂件）",
        "render_kind": "foreground",
        "allow_bottom_touch": False,
        "tall_box": True,
        "sticker_framed": True,
        "default_count": 3,
        "rule": (
            "打造一块横宽 3D 立体贴片风格的商品橱窗组件（完全无任何文字、数字或按钮）："
            "后方衬以与本套贴片同材质、同配色、同边角装饰母题的立体圆角/拱形装饰背框，背框内上方嵌入一根完整独立、两端清晰收口于背框内部的短原木或简约金属挂钩条，"
            "让抹布、毛巾、围裙、衣物、包包、厨具挂件等软质商品自然垂挂在挂钩上。"
            "【织物与挂架硬性要求】布料/毛巾/织物必须受重力自然下垂、呈现真实的柔软褶皱、圆润折边与松软垂感，严禁硬折成三角形纸板或僵硬立在桌面上；"
            "整块贴片背框与短挂钩条必须完整留在画布内部、四周留白，严禁任何边框或横杆被画布左右边缘截断。"
        ),
    },
    "floor_ground": {
        "label": "贴片橱窗 · 落地大件",
        "option_label": "贴片橱窗 · 落地大件（家电/整箱/家具）",
        "render_kind": "foreground_ground",
        "allow_bottom_touch": True,
        "tall_box": True,
        "sticker_framed": True,
        "default_count": 1,
        "rule": (
            "专为大号物品（家电、电压力锅、风扇、吸尘器、行李箱、椅柜、大桶装或整箱商品等）设计的横宽 3D 立体贴片橱窗组件（完全无任何文字、数字或按钮）："
            "底部为稳重低矮的同色系圆弧立体贴片底座，后方衬以与本套贴片同材质、同描边和少量边角装饰的宽幅圆角/拱形立体背板。"
            "【大件真实体量要求】商品按真实大体积比例稳立在低矮贴片底座上，顶部轮廓可略微破框而出增强立体感；绝不使用高桌面或把大件缩小复制成三件玩具，以 1 件主推为主。"
        ),
    },
    "basket_drape": {
        "label": "贴片橱窗 · 篮筐软陈列",
        "option_label": "贴片橱窗 · 篮筐软陈列（毛巾/零食/生鲜）",
        "render_kind": "foreground",
        "allow_bottom_touch": True,
        "tall_box": False,
        "sticker_framed": True,
        "default_count": 3,
        "rule": (
            "横宽 3D 立体贴片风格的商品橱窗组件（完全无任何文字、数字或按钮）："
            "后方为与本套贴片同材质、同配色的多层圆角/拱形立体装饰背框，前方承接同色系低矮立体贴片底座，底座上居中放置浅藤编篮、磨砂陶瓷浅托盘或礼盒浅盘，"
            "适合抹布/毛巾卷、棉柔巾、零食曲奇、水果生鲜与日用软包。布艺或软质商品应柔软卷起、蓬松叠放或有一角自然柔和垂出篮沿，严禁硬折成僵硬几何三角。"
        ),
    },
    "tiered": {
        "label": "贴片橱窗 · 阶梯错层",
        "option_label": "贴片橱窗 · 阶梯错层（瓶罐/礼盒/小件）",
        "render_kind": "foreground",
        "allow_bottom_touch": True,
        "tall_box": False,
        "sticker_framed": True,
        "default_count": 3,
        "rule": (
            "横宽 3D 立体贴片风格的商品橱窗组件（类似高端电商活动橱窗贴片，但完全无任何文字、数字、价格牌或 GO 按钮）："
            "后方为与本套贴片同材质、同描边与同边角装饰母题的多层拱形/圆角立体装饰背板，前方衔接同色系精致低矮 3D 阶梯错层台座。"
            "适合护肤品瓶罐、彩妆、数码 3C、礼盒、小家电与瓶装饮品，商品高低错落稳立在阶梯台上，顶部适度突破背框轮廓增强立体橱窗层次感。"
        ),
    },
    "fan": {
        "label": "贴片橱窗 · 扇形展开",
        "option_label": "贴片橱窗 · 扇形展开（多色/多件小品）",
        "render_kind": "foreground",
        "allow_bottom_touch": True,
        "tall_box": False,
        "sticker_framed": True,
        "default_count": 3,
        "rule": (
            "横宽 3D 立体贴片风格的商品橱窗组件（完全无任何文字、数字、价格标签或按钮）："
            "后方为与本套贴片同风格的圆弧立体装饰背框，底部衔接低矮宽幅浅弧形立体贴片展台，两侧点缀少量与贴片呼应的立体装饰元素。"
            "主商品居中略靠前正对镜头，左右多色或多件商品沿浅弧对称展开，画面饱满精致。"
        ),
    },
    "full_table": {
        "label": "全宽直播桌台",
        "option_label": "全宽直播桌台（占满底部无空隙）",
        "render_kind": "foreground_table",
        "allow_bottom_touch": True,
        "tall_box": False,
        "sticker_framed": False,
        "full_bleed": True,
        "default_count": 4,
        "rule": (
            "面向坐姿数字人/坐姿主播的绝对正视水平全宽直播桌台视角：镜头 100% 正对桌台正前方平视拍摄（严格 0° 水平一点正视图），"
            "桌面的前缘线条、后缘线条必须与画布底边完全水平平行（左右高度完全一致），严禁任何斜拍、侧拍或 30°/45° 斜角透视！"
            "平直稳重、柜身高度充裕的现代直播展示桌台横贯整个画面下半部分（桌台正面柜体+桌面占据画布下半约 46%~54% 高度），"
            "桌台台面与正面柜体必须 100% 顶满画布最左边缘、最右边缘和最底边缘，左右和底部绝对不能出现任何空隙、圆角内缩、桌腿或悬空底座。"
            "【多件横向陈列硬性要求】严禁只在桌子正中间孤零零摆 1 件商品！必须将 3~5 件同款商品（或多图全部商品）沿宽阔水平桌面的左、中、右大范围横向铺开陈列（覆盖桌面约 70%~85% 宽度），"
            "做自然的前后错落、轻微角度变化或主次分组摆放，还原真实丰富的电商直播间带货桌面；桌面上只直接摆放商品本体，严禁在商品背后额外加画框、立体背板或橱窗框。"
            "台面与商品上方区域留白干净用于抠出透明区域让坐姿主播自然坐在桌台后方；"
            "桌台正面材质与配色呼应本套主题（如哑光奶白、浅木纹、磨砂石纹或柔和主题色），正面保持纯净平整，严禁印任何品牌 Logo、文字、数字标号或贴纸。"
        ),
    },
    "floating_clean": {
        "label": "纯商品无展台",
        "option_label": "纯商品无展台（仅手动可选）",
        "render_kind": "foreground_square",
        "allow_bottom_touch": False,
        "tall_box": True,
        "sticker_framed": False,
        "default_count": 2,
        "rule": (
            "纯商品主体高清组合展示，严禁绘制任何桌子、展台、立体背框、木块、挂架、篮筐或底座道具。"
            "只按商品真实物理形态与体量自然错落组合（软质商品保持自然平叠或轻盈卷叠，大件保留单件完整立体感，小件可 2~3 件错落），"
            "边缘干净清晰、仅保留商品之间轻微接触阴影，方便自由拖放叠加到任意背景中。"
        ),
    },
}
_AUTO_FOREGROUND_MODES = ("hanging", "floor_ground", "basket_drape", "tiered", "fan")
_VALID_DISPLAY_LAYOUTS = ("auto", *FOREGROUND_MODES, openai_scene.MIXED_DISPLAY_LAYOUT)


def _infer_auto_foreground_mode(product_name="", product_summary=""):
    """Fallback category matcher when DeepSeek omits or returns floating_clean under auto mode."""
    text = f"{product_name} {product_summary}"
    if any(k in text for k in ("抹布", "洗碗布", "毛巾", "浴巾", "围裙", "衣物", "上衣", "外套", "裙", "裤", "袜", "织物", "挂件", "围巾", "窗帘")):
        return "hanging"
    if any(k in text for k in ("家电", "压力锅", "电饭", "空气炸锅", "微波炉", "烤箱", "风扇", "吸尘器", "洗衣机", "冰箱", "行李箱", "椅", "柜", "整箱", "大桶", "饮水机", "净化器")):
        return "floor_ground"
    if any(k in text for k in ("零食", "饼干", "曲奇", "糖果", "坚果", "水果", "生鲜", "即抛", "湿巾", "抽纸", "棉柔巾", "软包")):
        return "basket_drape"
    return "tiered"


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
_PRODUCT_DIRECTIONS = {
    1: ("商品本色主打质感",),
    3: ("本色高契合质感", "轻盈通透氛围", "醒目直播促销活力"),
}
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
    "cards": "右侧贴片",
    "scene_fg": "商品前景",
    "footer": "底栏",
}
DEFAULT_LEFT_ROWS = 1
DEFAULT_RIGHT_ROWS = 3
_VALID_SIDE_ROWS = (1, 2, 3, 4)
_LEFT_FIELD_KEYS = ("coupon", "coupon_2", "coupon_3", "coupon_4")
_RIGHT_FIELD_KEYS = ("card_top", "card_middle", "card_bottom", "card_4")
_ROW_INSETS = {
    1: ((.16, .17, .84, .83),),
    2: ((.15, .10, .85, .44), (.15, .56, .85, .90)),
    3: ((.15, .125, .85, .315), (.15, .385, .85, .605), (.15, .695, .85, .905)),
    4: ((.15, .08, .85, .24), (.15, .30, .85, .46), (.15, .54, .85, .70), (.15, .76, .85, .92)),
}
_SIDE_PLACEMENT_H = {
    "coupon": {
        1: (.035, .406, .255, .575),
        2: (.030, .365, .260, .615),
        3: (.030, .321, .263, .645),
        4: (.028, .295, .263, .685),
    },
    "cards": {
        1: (.745, .406, .965, .575),
        2: (.740, .365, .970, .615),
        3: (.737, .321, .970, .645),
        4: (.737, .295, .972, .685),
    },
}
_SIDE_PLACEMENT_V = {
    "coupon": {
        1: (.030, .370, .195, .615),
        2: (.028, .370, .298, .620),
        3: (.025, .370, .365, .620),
        4: (.025, .370, .405, .620),
    },
    "cards": {
        1: (.805, .370, .970, .615),
        2: (.702, .370, .972, .620),
        3: (.635, .370, .975, .620),
        4: (.595, .370, .975, .620),
    },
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
_GUIDE_SIDE_Y = {
    1: (.52, .67),
    2: (.47, .71),
    3: (.44, .76),
    4: (.41, .79),
}
_CARD_COPY_AREAS = {
    "card_top": (.15, .125, .85, .315),
    "card_middle": (.15, .385, .85, .605),
    "card_bottom": (.15, .695, .85, .905),
    "card_4": (.15, .76, .85, .92),
}
_SIDE_COPY_AREAS = {
    "coupon": (.16, .17, .84, .83),
    "coupon_2": (.15, .56, .85, .90),
    "coupon_3": (.15, .695, .85, .905),
    "coupon_4": (.15, .76, .85, .92),
    **_CARD_COPY_AREAS,
}
_VALID_DIRECTION_KEYS = set(_SIDE_COPY_AREAS) | {"coupon", "cards"}
FIELDS = {
    "headline": ("顶部主标题", 60),
    "subhead": ("副横幅", 80),
    "coupon": ("左侧贴片 · 第 1 格", 100),
    "coupon_2": ("左侧贴片 · 第 2 格", 100),
    "coupon_3": ("左侧贴片 · 第 3 格", 100),
    "coupon_4": ("左侧贴片 · 第 4 格", 100),
    "card_top": ("右侧贴片 · 第 1 格", 100),
    "card_middle": ("右侧贴片 · 第 2 格", 100),
    "card_bottom": ("右侧贴片 · 第 3 格", 100),
    "card_4": ("右侧贴片 · 第 4 格", 100),
    "footer": ("底栏", 100),
}


def _clamp_side_rows(value, default):
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return n if n in _VALID_SIDE_ROWS else default


def _side_rows(style, slot):
    if slot == "coupon":
        return _clamp_side_rows((style or {}).get("left_rows"), DEFAULT_LEFT_ROWS)
    if slot == "cards":
        return _clamp_side_rows((style or {}).get("right_rows"), DEFAULT_RIGHT_ROWS)
    return 1


def _side_field_names(slot, rows):
    keys = _LEFT_FIELD_KEYS if slot == "coupon" else _RIGHT_FIELD_KEYS
    return keys[:_clamp_side_rows(rows, DEFAULT_LEFT_ROWS if slot == "coupon" else DEFAULT_RIGHT_ROWS)]


def _slot_direction(slot, copy_directions, rows):
    if slot not in ("coupon", "cards"):
        return "horizontal"
    direct = copy_directions.get(slot)
    if direct in ("horizontal", "vertical"):
        return direct
    for field in _side_field_names(slot, rows):
        if copy_directions.get(field) == "vertical":
            return "vertical"
    return "horizontal"


def _slot_placement(slot, style, *, rotated=False):
    if slot in ("coupon", "cards"):
        rows = _side_rows(style, slot)
        table = _SIDE_PLACEMENT_V if rotated else _SIDE_PLACEMENT_H
        return table[slot][rows]
    return PLACEMENT[slot]


def _side_row_desc(rows, side_label):
    if rows == 1:
        return f"{side_label}是单格浅色贴片"
    return f"{side_label}是有连续外框的竖向 {rows} 格连体卡片（内部用清晰横隔线均分成高度相等的 {rows} 格浅色文字区）"


def _sheet_rules(source, left_rows=DEFAULT_LEFT_ROWS, right_rows=DEFAULT_RIGHT_ROWS):
    left_desc = _side_row_desc(left_rows, "左侧")
    right_desc = _side_row_desc(right_rows, "右侧")
    if source == "runninghub":
        return (
            "参考图是一张竖版 9:16 直播素材排版稿。把五件无字组件重新设计成同一套成熟的电商运营视觉。\n"
            "沿用参考图的布局、留白、格数和尺寸关系：从上到下依次是宽主标题牌、窄副横幅、一左一右两件侧卡、宽底栏。\n"
            f"严格遵守侧卡格数：{left_desc}；{right_desc}。保留宽阔间隔和画布外沿的空白。\n"
            "主标题牌用更丰富的装饰边框建立主次，副横幅收细，五件共享同一套材质、光向和装饰母题。\n"
            "在组件边缘表现材质层次和细节，中央牌面及每个小格中央用浅色留白供后期排版，不写任何文字或数字。\n"
            "所有物件正面平视，背景没有任何投影、图案、水印或景物，装饰和阴影只出现在组件的实体轮廓内。"
        )
    ly0, ly1 = _GUIDE_SIDE_Y[left_rows]
    ry0, ry1 = _GUIDE_SIDE_Y[right_rows]
    return (
        "原创电商直播素材底板，竖版 9:16，输出真正透明的 PNG。以下坐标均为整张图的百分比：\n"
        "1. 标题牌 x=9–91%，y=5–21%，一个浅色宽横牌。\n"
        "2. 副标题条 x=20–80%，y=27–36%，一个浅色窄横条。\n"
        f"3. 左侧贴片 x=8–35%，y={round(ly0*100)}–{round(ly1*100)}%，{left_desc}。\n"
        f"4. 右侧贴片 x=65–92%，y={round(ry0*100)}–{round(ry1*100)}%，{right_desc}。\n"
        "5. 底栏 x=7–93%，y=84–96%，宽横条，浅色表面。\n"
        "这五个底板都是正面视角，各自边缘完整，彼此之间有宽阔透明间距。每个板的中央及卡片每格\n"
        "中央留出足够宽且平整的浅色文字区，纹理和装饰主要在边缘。所有装饰与底板相连。\n"
        "所有底板留空，不画任何文字、字母、数字、印章、商品、人像、悬浮配件、水印或背景纹理。\n"
        "五个底板周围以及画面间隙均为真实透明 alpha=0，无棋盘格。"
    )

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

_PRODUCT_BACKDROP_RULES = (
    "生成铺满画幅的 9:16 竖版原创电商直播海报背景。用精致的 3D 卡通渲染搭配平面图形设计，"
    "高亮渐变、圆润亮面、彩色描边和轻盈高光塑造抽象舞台。不要画真实室内、墙窗、厨房柜体或摄影视角。"
    "顶部约 y=0%–28% 保持干净柔和的亮色渐变净空，留给独立贴片主副标题使用，不要画标题、文字、横幅或牌匾。"
    "中央约 x=24%–78%、y=30%–71% 保持连续明亮的渐变净空，供数字人头部和上半身使用。"
    "圆角图形、光带、泡泡、星芒或与商品品类呼应的轻盈立体装饰贴左右边缘，不穿过中央。"
    "底部用抽象舞台地面渐变与柔和光晕衔接前景。"
    "背景中严格无任何文字、字母、数字、近景实体展台、商品主陈列、人物或水印。"
)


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
    bg_prompt = raw.get("background_prompt")
    if isinstance(bg_prompt, str) and bg_prompt.strip():
        style["background_prompt"] = bg_prompt.strip()[:420]
    fg_prompt = raw.get("foreground_prompt")
    if isinstance(fg_prompt, str) and fg_prompt.strip():
        style["foreground_prompt"] = fg_prompt.strip()[:420]
    fg_mode = raw.get("foreground_mode")
    if isinstance(fg_mode, str) and fg_mode.strip() in FOREGROUND_MODES:
        style["foreground_mode"] = fg_mode.strip()
    fg_count = raw.get("foreground_count")
    if isinstance(fg_count, (int, float)) and not isinstance(fg_count, bool):
        style["foreground_count"] = max(1, min(5, int(round(fg_count))))
    style.update(title=style["ink"], outline=_tint(style["swatch"], .86))
    return style


def _plan_styles(directions, provider, *, style_note=""):
    count = len(directions)
    count_label = "一套" if count == 1 else f"{count}套"
    prompt = f"按顺序为以下 {count} 个方向设计套装：" + "、".join(directions)
    if style_note:
        prompt += f"\n用户补充风格偏好：{style_note}（请在上述方向基础上贴合该气质与配色）。"
    instructions = (
        f"你为电商直播设计{count_label}可复用的无字贴片底板。每个方向设计一套，"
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
            f'\n只返回 JSON。styles 数组必须严格包含 {count} 套实际设计，字段值必须是字符串。以下只演示一套的数据格式，'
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
    if not isinstance(plan, list) or len(plan) < count:
        raise openai_scene.OpenAISceneError(f"没有返回 {count} 套完整的贴片风格。")
    styles = []
    names = set()
    for idx, raw in enumerate(plan[:count], 1):
        try:
            style = _normalize_style(raw)
            if style["name"] in names:
                style["name"] = f"{style['name'][:20]}·{idx}"
            names.add(style["name"])
        except ValueError as error:
            style = {"error": str(error)}
        styles.append(style)
    return styles


def _plan_product_styles(
    product_images, directions, provider, *, style_note="",
    include_backdrop=False, include_foreground=False,
    display_layout=DEFAULT_FOREGROUND_LAYOUT,
):
    count = len(directions)
    count_label = "一套" if count == 1 else f"{count}套"
    mixed = len(product_images) > 1
    locked_mode = display_layout if display_layout in FOREGROUND_MODES else None
    prompt = (
        f"请仔细观察上传的 {len(product_images)} 张商品参考图，识别商品品类、材质软硬度、真实体量尺寸、包装主副色与品牌气质，"
        f"并按顺序为以下 {count} 个方向设计贴片套装：" + "、".join(directions) + "。"
    )
    if style_note:
        prompt += f"\n用户补充风格偏好：{style_note}（请优先结合商品特色与该风格偏好）。"
    backdrop_instruction = (
        "同时为每套设计一段独立的 9:16 海报抽象舞台背景描述（background_prompt）："
        "采用亮色渐变、3D 圆润亮面装饰与贴左右边缘的光带/泡泡/星芒/几何图形，中部和顶部留干净亮色净空，"
        "与同套贴片共享配色与光感，不写任何文案、不画商品和人物。"
        if include_backdrop else ""
    )
    foreground_instruction = ""
    if include_foreground:
        auto_mode_guide = "；".join(
            f"{key}（{FOREGROUND_MODES[key]['option_label']}）" for key in _AUTO_FOREGROUND_MODES
        )
        multi_note = (
            "同时按参考图顺序逐一识别每张商品并填写 products，前景方案必须覆盖全部参考商品、不混用品牌与外观。"
            if mixed else ""
        )
        if locked_mode:
            spec = FOREGROUND_MODES[locked_mode]
            foreground_instruction = (
                f"{multi_note}同时为每套设计透明商品前景方案（foreground_prompt），"
                f"用户已指定陈列形态 foreground_mode 必须填 \"{locked_mode}\"（{spec['label']}），"
                f"并按商品真实体量填写合理展示件数 foreground_count（1~3的整数）。{spec['rule']}"
            )
        else:
            foreground_instruction = (
                f"{multi_note}同时为每套设计「立体贴片式商品橱窗」透明前景方案（foreground_mode、foreground_count、foreground_prompt）："
                "所有前景都必须带有与同套贴片完全一致风格的 3D 无字立体装饰背框/底座（严禁任何文字、数字、价格标签或按钮），"
                f"必须先判断商品材质软硬和真实尺寸，严格从以下 5 种贴片橱窗形态中选择最符合该商品品类的一种填入 foreground_mode（绝对禁止填 floating_clean）：{auto_mode_guide}。"
                "【核心品类匹配原则】1) 抹布、毛巾、围裙、衣物、布艺等软质商品严禁硬折成三角或僵硬立在桌面上，应优先选 hanging（贴片背框内嵌短木钉/挂钩自然垂挂）或 basket_drape（贴片背框+浅篮筐柔软叠放）；"
                "2) 大号物品（家电、电压力锅、风扇、吸尘器、行李箱、椅柜、大桶/整箱装等）严禁摆上高桌或缩小成玩具，必须选 floor_ground（低矮圆弧贴片底座+立体背框，foreground_count 填 1）；"
                "3) 瓶罐、护肤品、礼盒、小家电、小零食盒等中小型硬质商品选 tiered（贴片背框+阶梯错层台）或 fan（贴片背框+扇形宽台）；"
                "4) 生成多套时，每套都必须带与同套贴片风格一致的无字 3D 立体背框/底座，且符合商品的真实物理形态。"
                "按商品体量填写合理件数 foreground_count（大件填 1，中小件或套装填 2~3）。"
            )
    instructions = (
        f"你为电商直播设计{count_label}与上传商品高度匹配的、可复用无字贴片底板。"
        "首先识别简洁准确的中文商品名（product_name，2到10个字）并用一句话总结商品配色与质感（product_summary）。"
        "随后按指定方向分别设计一套贴片：吸取商品包装的主副色调、材质语言与品类呼应的少量边角装饰母题，"
        "主标题牌用精致的多层边框，副标题、左侧贴片、右侧三格卡和底部横栏沿用同一材质并简化装饰。"
        f"{backdrop_instruction}{foreground_instruction}"
        "多套方案之间必须在材质表现、边框轮廓和视觉氛围上明显拉开差异，同时都与该商品和谐搭配。"
        "严格禁止把商品本体、商品剪影、包装瓶盒或人物画进贴片底板中，也不要画任何文字或数字。"
        "牌面中央保持低饱和浅色平整区域供后期多语言文字排版，阴影与反光只能出现在板件轮廓之内。"
        "给出两种与商品和谐协调的背景渐变色（swatch、accent）和对比清楚的深色字色（ink）。"
        "font 字段只填 Sans 或 Serif，swatch、accent、ink 只填单个 #RRGGBB 十六进制颜色值。"
        "prompt 只描述五件板件上的造型、配色、材质与边角装饰母题，排除画布背景、透明方式、外部光晕、商品本体和文字。"
    )
    item_fields = dict(_DESIGN_FIELDS)
    if include_backdrop:
        item_fields["background_prompt"] = {
            "type": "string",
            "description": "该套风格对应的 9:16 3D 亮面海报抽象舞台背景的主题、配色、贴边装饰与光感，不写文案、不画商品和人物",
        }
    if include_foreground:
        locked_is_table = locked_mode == "full_table"
        locked_is_plain = locked_mode == "floating_clean"
        item_fields["foreground_mode"] = {
            "type": "string",
            "enum": [locked_mode] if locked_mode else list(_AUTO_FOREGROUND_MODES),
            "description": "前景陈列原型键值",
        }
        item_fields["foreground_count"] = {
            "type": "integer",
            "description": "合理展示件数（1至3，大件商品填1，中小件或套装填2或3）",
        }
        if locked_is_table:
            fg_field_desc = (
                "高挑全宽直播桌台（材质与配色呼应本套主题、台面宽阔平整、正面无文字无Logo）以及 3~5 件商品沿桌面左中右横向错落铺开陈列的摆放与光影描述；"
                "严禁只在中间放 1 件，也严禁在桌面上额外添加立体画框、拱形背板、橱窗框或任何文字"
            )
            fg_count_desc = "桌面陈列商品件数（全宽直播桌台填 3 至 5，铺开陈列禁止只填 1）"
        elif locked_is_plain:
            fg_field_desc = "纯商品主体组合摆放与光影质感描述，严禁任何桌子、展台、背框或文字"
            fg_count_desc = "合理展示件数（1至3，大件商品填1，中小件或套装填2或3）"
        else:
            fg_field_desc = "无字 3D 贴片式商品橱窗前景的立体背框造型、装饰母题、商品摆放/垂挂姿势与材质配色描述，严禁任何文字和按钮"
            fg_count_desc = "合理展示件数（1至3，大件商品填1，中小件或套装填2或3）"
        item_fields["foreground_count"]["description"] = fg_count_desc
        item_fields["foreground_prompt"] = {
            "type": "string",
            "description": fg_field_desc,
        }
    fields = {
        "product_name": {"type": "string", "description": "简短中文商品名称（2-10字）"},
        "product_summary": {"type": "string", "description": "一句话概括商品的配色、材质和视觉气质"},
        "styles": {"type": "array", "items": {
            "type": "object", "properties": item_fields, "required": list(item_fields),
            "additionalProperties": False,
        }},
    }
    if include_foreground and mixed:
        fields["products"] = openai_scene._PRODUCTS_FIELD
    first_raw, first_mime = product_images[0]
    additional = tuple(product_images[1:])
    if provider == "runninghub":
        bg_sample = ',"background_prompt":"浅青薄荷与奶白高亮渐变抽象舞台，左右边缘飘浮半透明水波光带、清透泡泡和星芒"' if include_backdrop else ""
        sample_mode = locked_mode or "hanging"
        if locked_mode == "full_table":
            fg_sample_text = "哑光浅米白配原木纹理的高挑全宽直播桌台横贯画面下半部，正面简洁平整无字，四件同款商品沿宽阔水平桌面左、中、右横向错落铺开陈列（左右分组+前排主推，层次丰富），桌面上只放商品本体，无背后画框或橱窗"
            fg_sample_count = 4
        elif locked_mode == "floating_clean":
            fg_sample_text = "两件商品本体自然错落组合，干净柔和商业布光，无任何展台底座或背框"
            fg_sample_count = 2
        else:
            fg_sample_text = "与贴片同款的浅米白配浅青描边无字 3D 拱形立体背框，边角点缀水珠与叶脉，框内上方嵌入完整短木钉挂钩条，三块多色柔软抹布自然垂挂呈现松软褶皱"
            fg_sample_count = 3
        fg_sample = (
            f',"foreground_mode":"{sample_mode}","foreground_count":{fg_sample_count},'
            f'"foreground_prompt":"{fg_sample_text}"'
            if include_foreground else ""
        )
        prod_sample = ',"products":[{"name":"商品1","appearance":"包装颜色与造型"}]' if (include_foreground and mixed) else ""
        example = (
            f'\n只返回扁平 JSON。styles 数组必须严格包含 {count} 套实际设计，字段值必须是字符串（foreground_count 为整数）。'
            f'格式示例：{{"product_name":"鱼鳞抹布","product_summary":"多色柔和网眼织物，轻盈柔软"{prod_sample},'
            '"styles":[{"name":"柔织清新","prompt":"浅米白柔光边框配细浅青描边与水珠叶脉装饰",'
            f'"font":"Sans","swatch":"#CDEAE3","accent":"#F2DFC9","ink":"#2E524B"{bg_sample}{fg_sample}}}]}}'
        )
        result = runninghub_scene.plan_image(
            first_raw, first_mime, instructions=instructions, prompt=prompt + example,
            schema_name="sticker_studio_product_styles", fields=fields, additional_images=additional,
        )
    else:
        result = openai_scene._analyze_image(
            first_raw, first_mime, instructions=instructions, prompt=prompt,
            schema_name="sticker_studio_product_styles", fields=fields, additional_images=additional,
        )
    product_name = str(result.get("product_name") or "").strip()[:16] or "商品定制"
    product_summary = str(result.get("product_summary") or "").strip()[:120]
    raw_products = result.get("products")
    products = []
    if isinstance(raw_products, list):
        for item in raw_products:
            if isinstance(item, dict) and isinstance(item.get("name"), str) and isinstance(item.get("appearance"), str):
                name_val = item["name"].strip()
                app_val = item["appearance"].strip()
                if name_val and app_val:
                    products.append({"name": name_val, "appearance": app_val})
    plan = result.get("styles")
    if not isinstance(plan, list) or len(plan) < count:
        raise openai_scene.OpenAISceneError(f"没有返回 {count} 套完整的商品定制贴片风格。")
    styles = []
    names = set()
    for idx, raw in enumerate(plan[:count], 1):
        try:
            style = _normalize_style(raw)
            if locked_mode:
                style["foreground_mode"] = locked_mode
            elif include_foreground and style.get("foreground_mode") not in _AUTO_FOREGROUND_MODES:
                style["foreground_mode"] = _infer_auto_foreground_mode(product_name, product_summary)
            if style["name"] in names:
                style["name"] = f"{style['name'][:20]}·{idx}"
            names.add(style["name"])
        except ValueError as error:
            style = {"error": str(error)}
        styles.append(style)
    return product_name, product_summary, products, styles


def _split_sheet(sheet, *, left_rows=DEFAULT_LEFT_ROWS, right_rows=DEFAULT_RIGHT_ROWS):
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
    bad_banners = any(w < h * 2 for _, _, w, h, _ in (headline, subhead, footer))
    bad_overlap = (coupon[0] + coupon[2]) > cards[0]
    bad_tall = (
        (right_rows >= 3 and cards[3] < cards[2] * 1.05)
        or (left_rows >= 3 and coupon[3] < coupon[2] * 1.05)
    )
    if bad_banners or bad_overlap or bad_tall:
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


def _draw_multicell_guide(box_w, box_h, rows):
    """Draw a clean neutral multi-row connected sticker frame silhouette for 1-4 rows."""
    plate = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(plate)
    pad = max(4, round(min(box_w, box_h) * 0.03))
    radius = max(14, round(box_w * 0.12))
    border_w = max(5, round(box_w * 0.04))
    draw.rounded_rectangle(
        (pad, pad, box_w - pad - 1, box_h - pad - 1),
        radius=radius, fill=(236, 236, 236, 255), outline=(146, 146, 146, 255), width=border_w,
    )
    inner_x0 = pad + border_w + max(4, round(box_w * 0.03))
    inner_x1 = box_w - pad - border_w - max(4, round(box_w * 0.03))
    inner_y0 = pad + border_w + max(4, round(box_h * 0.02))
    inner_y1 = box_h - pad - border_w - max(4, round(box_h * 0.02))
    cell_gap = max(6, round(box_h * 0.035)) if rows > 1 else 0
    total_h = inner_y1 - inner_y0 - cell_gap * (rows - 1)
    cell_h = max(12, total_h / rows)
    cell_r = max(8, round(min(inner_x1 - inner_x0, cell_h) * 0.16))
    for idx in range(rows):
        cy0 = round(inner_y0 + idx * (cell_h + cell_gap))
        cy1 = round(cy0 + cell_h)
        draw.rounded_rectangle(
            (inner_x0, cy0, inner_x1, cy1),
            radius=cell_r, fill=(248, 248, 248, 255), outline=(176, 176, 176, 255), width=2,
        )
        if idx < rows - 1:
            div_y = round(cy1 + cell_gap / 2)
            draw.line([(pad + border_w, div_y), (box_w - pad - border_w, div_y)], fill=(150, 150, 150, 255), width=max(3, border_w // 2))
    return plate


def _layout_guide(index, *, left_rows=DEFAULT_LEFT_ROWS, right_rows=DEFAULT_RIGHT_ROWS):
    """Show the required five silhouettes (with custom 1-4 row side cards) on a vertical reference canvas."""
    reference = tuple(STYLES)[index % len(STYLES)]
    width, height = (720, 1280)
    guide = Image.new("RGBA", (width, height))
    with Image.open(EXAMPLES / f"{reference}.webp") as preset:
        preset_plates = dict(_split_sheet(preset.convert("RGBA")))
    for slot in PLACEMENT:
        if slot == "coupon":
            ly0, ly1 = _GUIDE_SIDE_Y[left_rows]
            left, top, right, bottom = (.08, ly0, .35, ly1)
            box = (round((right - left) * width), round((bottom - top) * height))
            if left_rows == 1 and "coupon" in preset_plates:
                plate = preset_plates["coupon"]
                neutral = ImageOps.grayscale(plate).convert("RGBA")
                neutral.putalpha(plate.getchannel("A"))
                neutral = ImageOps.contain(neutral, box, Image.Resampling.LANCZOS)
            else:
                neutral = _draw_multicell_guide(box[0], box[1], left_rows)
        elif slot == "cards":
            ry0, ry1 = _GUIDE_SIDE_Y[right_rows]
            left, top, right, bottom = (.65, ry0, .92, ry1)
            box = (round((right - left) * width), round((bottom - top) * height))
            if right_rows == 3 and "cards" in preset_plates:
                plate = preset_plates["cards"]
                neutral = ImageOps.grayscale(plate).convert("RGBA")
                neutral.putalpha(plate.getchannel("A"))
                neutral = ImageOps.contain(neutral, box, Image.Resampling.LANCZOS)
            else:
                neutral = _draw_multicell_guide(box[0], box[1], right_rows)
        else:
            left, top, right, bottom = _GUIDE_PLACEMENT[slot]
            plate = preset_plates[slot]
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


def _generate_backdrop(prompt, style, provider, *, diagnostic_path=None):
    full_prompt = (
        f"{prompt}\n{_PRODUCT_BACKDROP_RULES}\n"
        f"主色 {style['swatch']}，辅助色 {style['accent']}，整体明亮通透，与同色系贴片协调统一。"
    )
    if provider == "runninghub":
        image = runninghub_scene.render(
            full_prompt, SIZE, references=(), cutout=False,
            palette=(style["swatch"], style["accent"]),
            diagnostic_path=diagnostic_path,
        )
    else:
        response = openai_scene._request("/images/generations", 240, json={
            "model": os.environ.get("OPENAI_SCENE_IMAGE_MODEL") or openai_scene.DEFAULT_IMAGE_MODEL,
            "quality": os.environ.get("OPENAI_SCENE_IMAGE_QUALITY") or openai_scene.DEFAULT_IMAGE_QUALITY,
            "size": f"{SIZE[0]}x{SIZE[1]}",
            "background": "opaque",
            "output_format": "png",
            "prompt": full_prompt,
        })
        image = openai_scene._generated_image(response)
    return ImageOps.fit(image.convert("RGB"), SIZE, Image.Resampling.LANCZOS), full_prompt


def _crop_full_bleed_table(source):
    """Crop a full-bleed livestream table strictly to its solid horizontal edge-to-edge span."""
    rgba = source.convert("RGBA")
    alpha = np.asarray(rgba)[..., 3]
    solid = alpha > 128
    ys = np.where(solid.any(axis=1))[0]
    if not len(ys):
        return rgba
    top_y = int(ys[0])
    bottom_y = int(ys[-1]) + 1
    # Find the horizontal span that is solid across the bottom 12% desk fascia
    band_h = max(8, round((bottom_y - top_y) * 0.12))
    bottom_band = solid[max(top_y, bottom_y - band_h):bottom_y, :]
    col_cov = bottom_band.mean(axis=0)
    solid_cols = np.where(col_cov >= 0.60)[0]
    if len(solid_cols) >= max(32, round(rgba.width * 0.65)):
        # Trim 2px inward from detected left/right edge to eliminate anti-alias feather slivers
        x0 = min(int(solid_cols[0]) + 2, rgba.width - 1)
        x1 = max(x0 + 16, int(solid_cols[-1]) - 1)
    else:
        xs = np.where(solid.any(axis=0))[0]
        x0, x1 = (int(xs[0]), int(xs[-1]) + 1) if len(xs) else (0, rgba.width)
    return rgba.crop((x0, top_y, x1, bottom_y))


def _place_foreground_image(source, size, *, tall_box=False, full_bleed=False):
    width, height = size
    alpha = source.getchannel("A")
    if alpha.getextrema()[1] <= 24 or alpha.histogram()[0] < source.width * source.height * 0.05:
        raise openai_scene.OpenAISceneError("生成的前景缺少可用的透明区域或商品主体。")
    if full_bleed:
        cropped = _crop_full_bleed_table(source)
        target_h = max(16, round(cropped.height * (width / max(1, cropped.width))))
        subject = cropped.resize((width, target_h), Image.Resampling.LANCZOS)
        max_h = round(height * 0.52)
        if subject.height > max_h:
            # Find the tabletop horizon row (>=85% opaque across full width) and
            # only trim excess blank desk fascia strictly below the tabletop + min apron.
            sa = np.asarray(subject)[..., 3] > 128
            full_rows = np.where(sa.mean(axis=1) >= 0.85)[0]
            table_y = int(full_rows[0]) if len(full_rows) else int(subject.height * 0.55)
            min_apron = round(height * 0.24)
            safe_keep_h = min(subject.height, max(max_h, table_y + min_apron))
            if safe_keep_h < subject.height:
                subject = subject.crop((0, 0, width, safe_keep_h))
        foreground = Image.new("RGBA", size)
        foreground.alpha_composite(subject, dest=(0, max(0, height - subject.height)))
        return foreground
    bounds = alpha.point(lambda value: 255 if value > 8 else 0).getbbox()
    max_w = round(width * (0.90 if tall_box else 0.92))
    max_h = round(height * (0.34 if tall_box else 0.255))
    subject = ImageOps.contain(source.crop(bounds), (max_w, max_h), Image.Resampling.LANCZOS)
    foreground = Image.new("RGBA", size)
    left = (width - subject.width) // 2
    bottom_y = round(height * (0.955 if tall_box else 0.963))
    foreground.alpha_composite(subject, dest=(left, max(0, bottom_y - subject.height)))
    return foreground


def _sticker_style_ref(plates):
    """Compose the kit's freshly generated headline + footer plates on white as a visual style reference."""
    canvas = Image.new("RGB", (1024, 680), "#ffffff")
    chosen = [plates[s] for s in ("headline", "footer") if s in plates]
    if not chosen:
        chosen = list(plates.values())[:2]
    if not chosen:
        return None
    slots = [(40, 40, 944, 300), (40, 380, 944, 240)]
    for plate, (x, y, bw, bh) in zip(chosen, slots):
        fitted = ImageOps.contain(plate.convert("RGBA"), (bw, bh), Image.Resampling.LANCZOS)
        px = x + (bw - fitted.width) // 2
        py = y + (bh - fitted.height) // 2
        canvas.paste(fitted, (px, py), mask=fitted.getchannel("A"))
    buf = BytesIO()
    canvas.save(buf, "JPEG", quality=92)
    return buf.getvalue(), "image/jpeg"


def _generate_foreground(
    prompt, style, product_images, reference_bg, provider, *,
    display_layout=DEFAULT_FOREGROUND_LAYOUT, products=(), diagnostic_path=None,
    sticker_plates=None,
):
    count = len(product_images)
    mixed = count > 1
    fg_mode = style.get("foreground_mode")
    if fg_mode not in FOREGROUND_MODES:
        fg_mode = display_layout if display_layout in FOREGROUND_MODES else "tiered"
    spec = FOREGROUND_MODES[fg_mode]
    sticker_framed = bool(spec.get("sticker_framed", False))
    full_bleed = bool(spec.get("full_bleed", False))
    sticker_ref = _sticker_style_ref(sticker_plates) if (sticker_framed and sticker_plates) else None
    display_count = style.get("foreground_count") or spec["default_count"]
    if full_bleed and not mixed:
        display_count = max(3, min(5, display_count))
    style_ref_desc = (
        "最后一张图是本套已生成的 3D 直播贴片视觉参考，请严格沿用它的边框立体厚度、圆角/拱形层次、材质光感、配色渐变和少量边角装饰元素，"
        "打造一块与整套贴片风格高度统一的无字 3D 立体贴片橱窗背框与底座，将商品自然陈列其中（绝不照抄空白长条排版，也绝不画任何文字或按钮）。"
        if sticker_ref is not None
        else (
            "最后一张图是严格 0° 水平的正视全宽桌台几何位置模板：必须严格对齐模板中完全水平的桌面前后横线与桌台高度（绝不把桌台画斜或侧拍），"
            "只将模板色块渲染成与本套配色协调的高级真实材质桌台（表面无任何文字或 Logo）。"
            if full_bleed
            else "最后一张图仅用于匹配整体配色和主光方向，严禁复制背景图中的图案或装饰。"
        )
    )
    if mixed:
        ref_lines = "\n".join(
            f"- 参考图 {index}：{item['name']}，{item['appearance']}"
            for index, item in enumerate(products, 1)
        ) if products else f"- 共 {count} 张商品参考图，请完整保留每件商品的外观与品牌标识。"
        fg_refs = (
            f"第 1 到第 {count} 张输入图分别是 {count} 种商品，{style_ref_desc}"
            "每种参考商品都至少出现一件，分别按对应原图忠实还原颜色、材质纹理、包装、轮廓和可见标识。"
            "保持各商品可辨认，禁止遗漏、合并或把一件商品的包装、品牌和图案移到另一件上。"
            f"\n商品与参考图的对应关系如下\n{ref_lines}"
        )
    else:
        if full_bleed:
            count_phrase = (
                f"必须在宽阔桌面上沿左、中、右横向铺开陈列 {display_count} 件参考图中的同款商品（覆盖桌面约 70%~85% 宽度，前后错落、轻微角度变化或左右分组摆放，主次分明、互不完全遮挡），"
                "严禁只在桌子正中间孤零零摆 1 件商品！"
            )
        else:
            count_phrase = (
                "只展示 1 件核心主商品（若原图本身是组合套装，则按完整一套自然呈现），严禁强行复制出多件迷你副本。"
                if display_count == 1
                else f"自然展示约 {display_count} 件参考图中的同款商品（若原图本身含多色/组合装，则自然呈现对应配色组合），主次分明、避免互相遮挡关键轮廓。"
            )
        fg_refs = (
            "第 1 张输入图是商品外观参考，忠实保留原图的材质肌理、颜色、比例、花纹和可见标识。"
            f"{style_ref_desc}"
            f"{count_phrase}"
        )
    common_rules = (
        "正面平视微俯商业产品精修视角，光影自然立体、真实还原商品材质触感与重量感。"
        "整组主体边缘完整清晰，所有物体之外为真正的透明区域（alpha=0）。"
        "【严禁无中生有写字】立体贴片背框、底座、飘带及整个画面除商品原包装自带标识外，严禁出现任何促销文字、汉字、英文、数字、价格标签、优惠券或 GO 按钮图标；无水印、无人物、无手部、无实色底、无棋盘格。"
    )
    full_prompt = (
        f"{prompt.strip()}\n"
        f"陈列方式：{spec['label']}。{spec['rule']}\n"
        f"{fg_refs}\n{common_rules}\n"
        f"整体色调与材质细节呼应本套贴片设计（{style.get('prompt', '')}），主副色为 {style['swatch']} 和 {style['accent']}，精致通透。"
    )
    if sticker_ref is not None:
        tail_ref = sticker_ref
    elif full_bleed:
        # Use a strictly 0-degree horizontal front-facing geometric counter guide
        # tinted with the kit's palette so Seedream locks into frontal orthographic framing.
        tail_ref = runninghub_scene.full_table_guide((1024, 1024), (style["swatch"], style["accent"]))
    else:
        ref_copy = reference_bg.convert("RGB")
        ref_copy.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        ref_buf = BytesIO()
        ref_copy.save(ref_buf, "JPEG", quality=90)
        tail_ref = (ref_buf.getvalue(), "image/jpeg")
    if provider == "runninghub":
        generated = runninghub_scene.render(
            full_prompt, SIZE, references=[*product_images, tail_ref],
            cutout=True, palette=(style["swatch"], style["accent"]),
            diagnostic_path=diagnostic_path,
            kind=spec["render_kind"],
            allow_bottom_touch=spec["allow_bottom_touch"],
            sticker_style_ref=(sticker_ref is not None),
            full_bleed_bottom=full_bleed,
        )
    else:
        extensions = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
        files = []
        for index, (raw, media_type) in enumerate(product_images, 1):
            name = "product" if count == 1 else f"product_{index:02d}"
            files.append(("image[]", (f"{name}{extensions.get(media_type, '.jpg')}", raw, media_type)))
        files.append(("image[]", ("style_ref.jpg", *tail_ref)))
        response = openai_scene._request("/images/edits", 240, data={
            "model": os.environ.get("OPENAI_SCENE_IMAGE_MODEL") or openai_scene.DEFAULT_IMAGE_MODEL,
            "quality": os.environ.get("OPENAI_SCENE_IMAGE_QUALITY") or openai_scene.DEFAULT_IMAGE_QUALITY,
            "size": f"{SIZE[0]}x{SIZE[1]}",
            "background": "transparent",
            "output_format": "png",
            "prompt": full_prompt,
        }, files=files)
        generated = openai_scene._generated_image(response)
    placed = _place_foreground_image(generated, SIZE, tall_box=spec["tall_box"], full_bleed=full_bleed)
    return placed, full_prompt, fg_mode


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


def _bg_file(folder, style):
    if style.get("is_scene"):
        return _scene_bg_file(folder)
    return folder / "backdrop.png"


def _fg_file(folder, style):
    if style.get("is_scene"):
        return folder / "scene_foreground.png"
    return folder / "foreground.png"


def _composite_clipped(canvas, layer, dest):
    """Alpha-composite layer onto canvas safely even if dest is partially outside bounds."""
    x, y = dest
    cw, ch = canvas.size
    lw, lh = layer.size
    sx0 = max(0, -x)
    sy0 = max(0, -y)
    dx0 = max(0, x)
    dy0 = max(0, y)
    w = min(lw - sx0, cw - dx0)
    h = min(lh - sy0, ch - dy0)
    if w <= 0 or h <= 0:
        return
    patch = layer if (sx0 == 0 and sy0 == 0 and w == lw and h == lh) else layer.crop((sx0, sy0, sx0 + w, sy0 + h))
    canvas.alpha_composite(patch, (dx0, dy0))


def _layout_params(layout_overrides, slot):
    spec = (layout_overrides or {}).get(slot)
    if not isinstance(spec, dict):
        return 0.0, 0.0, 1.0
    dx = max(-0.85, min(0.85, float(spec.get("dx", 0.0))))
    dy = max(-0.85, min(0.85, float(spec.get("dy", 0.0))))
    scale = max(0.35, min(2.2, float(spec.get("scale", 1.0))))
    return dx, dy, scale


def _fg_layer_image(folder, style, size, *, has_footer=False, transform=(0.0, 0.0, 1.0)):
    """Load and place a transparent product foreground cleanly above footer (or flush bottom for full_table)."""
    with Image.open(_fg_file(folder, style)) as source:
        rgba = source.convert("RGBA")
    bounds = rgba.getchannel("A").getbbox()
    cutout = rgba.crop(bounds) if bounds else rgba
    width, height = size
    fg_mode = style.get("foreground_mode")
    mode_spec = FOREGROUND_MODES.get(fg_mode, {})
    tall_box = bool(mode_spec.get("tall_box"))
    full_bleed = bool(mode_spec.get("full_bleed"))
    dx, dy, scale = transform
    if full_bleed:
        base_h = max(16, round(cutout.height * (width / max(1, cutout.width))))
        base_placed = cutout.resize((width, base_h), Image.Resampling.LANCZOS)
        max_h = round(height * 0.54)
        if base_placed.height > max_h:
            sa = np.asarray(base_placed)[..., 3] > 128
            full_rows = np.where(sa.mean(axis=1) >= 0.85)[0]
            table_y = int(full_rows[0]) if len(full_rows) else int(base_placed.height * 0.55)
            safe_h = min(base_placed.height, max(max_h, table_y + round(height * 0.24)))
            if safe_h < base_placed.height:
                base_placed = base_placed.crop((0, 0, width, safe_h))
        cx0 = width / 2
        cy0 = height - base_placed.height / 2
        if abs(scale - 1.0) > 1e-4:
            placed = base_placed.resize(
                (max(12, round(base_placed.width * scale)), max(12, round(base_placed.height * scale))),
                Image.Resampling.LANCZOS,
            )
        else:
            placed = base_placed
        cx = cx0 + dx * width
        cy = cy0 + dy * height
        canvas = Image.new("RGBA", size)
        _composite_clipped(canvas, placed, (round(cx - placed.width / 2), round(cy - placed.height / 2)))
        geom = (cx0 / width, cy0 / height, base_placed.width / width, base_placed.height / height)
        return canvas, placed, geom
    if has_footer:
        max_w = round(width * (0.86 if tall_box else 0.88))
        max_h = round(height * (0.29 if tall_box else 0.225))
        bottom_y = round(height * 0.868)
    else:
        max_w = round(width * (0.90 if tall_box else 0.92))
        max_h = round(height * (0.34 if tall_box else 0.255))
        bottom_y = round(height * (0.955 if tall_box else 0.963))
    base_placed = ImageOps.contain(cutout, (max_w, max_h), Image.Resampling.LANCZOS)
    cx0 = width / 2
    cy0 = max(0, bottom_y - base_placed.height) + base_placed.height / 2
    if abs(scale - 1.0) > 1e-4:
        placed = ImageOps.contain(
            cutout,
            (max(12, round(max_w * scale)), max(12, round(max_h * scale))),
            Image.Resampling.LANCZOS,
        )
    else:
        placed = base_placed
    cx = cx0 + dx * width
    cy = cy0 + dy * height
    canvas = Image.new("RGBA", size)
    _composite_clipped(canvas, placed, (round(cx - placed.width / 2), round(cy - placed.height / 2)))
    geom = (cx0 / width, cy0 / height, base_placed.width / width, base_placed.height / height)
    return canvas, placed, geom


def _scene_layer_image(folder, slot, size, *, transform=(0.0, 0.0, 1.0)):
    """Load a full-canvas RGBA layer, cropped cutout, and normalized default geometry from an AI scene job."""
    width, height = size
    dx, dy, scale = transform
    if slot in ("headline", "subhead"):
        filename = "scene_headline.png" if slot == "headline" else "scene_subhead.png"
        left, top, right, bottom = _SCENE_TOP_PLACEMENT[slot]
        base_box = (round((right - left) * width), round((bottom - top) * height))
        with Image.open(folder / filename) as source:
            rgba = source.convert("RGBA")
        base_plate = ImageOps.contain(rgba, base_box, Image.Resampling.LANCZOS)
        cx0 = (left + right) * width / 2
        cy0 = (top + bottom) * height / 2
        if abs(scale - 1.0) > 1e-4:
            plate = ImageOps.contain(
                rgba,
                (max(12, round(base_box[0] * scale)), max(12, round(base_box[1] * scale))),
                Image.Resampling.LANCZOS,
            )
        else:
            plate = base_plate
        cx = cx0 + dx * width
        cy = cy0 + dy * height
        canvas = Image.new("RGBA", size)
        _composite_clipped(canvas, plate, (round(cx - plate.width / 2), round(cy - plate.height / 2)))
        geom = (cx0 / width, cy0 / height, base_plate.width / width, base_plate.height / height)
        return canvas, plate, geom
    if slot in ("coupon", "cards"):
        with Image.open(folder / "stickers" / "scene_stickers.png") as source:
            raw = source.convert("RGBA")
        if raw.size != size:
            raw = raw.resize(size, Image.Resampling.LANCZOS)
        arr = np.array(raw, dtype=np.uint8)
        mid = width // 2
        if slot == "coupon":
            arr[:, mid:, 3] = 0
        else:
            arr[:, :mid, 3] = 0
        half = Image.fromarray(arr, "RGBA")
        bounds = half.getchannel("A").getbbox()
        if not bounds:
            return half, half, (0.5, 0.5, 0.0, 0.0)
        bx0, by0, bx1, by1 = bounds
        cutout = half.crop(bounds)
        cx0 = (bx0 + bx1) / 2
        cy0 = (by0 + by1) / 2
        if abs(scale - 1.0) > 1e-4:
            scaled = cutout.resize(
                (max(12, round(cutout.width * scale)), max(12, round(cutout.height * scale))),
                Image.Resampling.LANCZOS,
            )
        else:
            scaled = cutout
        cx = cx0 + dx * width
        cy = cy0 + dy * height
        canvas = Image.new("RGBA", size)
        _composite_clipped(canvas, scaled, (round(cx - scaled.width / 2), round(cy - scaled.height / 2)))
        geom = (cx0 / width, cy0 / height, cutout.width / width, cutout.height / height)
        return canvas, scaled, geom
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
    if slot == "scene_bg":
        return base_kit if (folder / "backdrop.png").is_file() else None
    if slot == "scene_fg":
        return base_kit if (folder / "foreground.png").is_file() else None
    return base_kit if slot in PLACEMENT else None


def _render(folder, style, copy, size=SIZE, *, typography="art", direction="",
            copy_directions=None, component_overrides=None, layout_overrides=None,
            return_meta=False, return_stickers_overlay=False):
    layers = {}
    meta = []
    overlay = Image.new("RGBA", size)
    stickers_overlay = Image.new("RGBA", size) if return_stickers_overlay else None
    copy_directions = copy_directions or {}
    component_overrides = component_overrides or {}
    layout_overrides = layout_overrides or {}
    base_kit = (folder, style, direction)
    width, height = size

    # Composite product booth foreground first; lift cleanly above footer when both are active.
    has_footer = _resolve_slot("footer", base_kit, component_overrides) is not None
    fg_source = _resolve_slot("scene_fg", base_kit, component_overrides)
    if fg_source is not None:
        fg_transform = _layout_params(layout_overrides, "scene_fg")
        fg_canvas, fg_cutout, fg_geom = _fg_layer_image(
            fg_source[0], fg_source[1], size, has_footer=has_footer, transform=fg_transform,
        )
        overlay.alpha_composite(fg_canvas)
        layers["scene_fg"] = fg_cutout
        if return_meta and fg_geom[2] > 0 and fg_geom[3] > 0:
            meta.append(("scene_fg", fg_cutout, fg_geom))

    for slot in PLACEMENT:
        resolved = _resolve_slot(slot, base_kit, component_overrides)
        if resolved is None:
            continue
        dx, dy, scale = _layout_params(layout_overrides, slot)
        source_folder, source_style, source_direction = resolved
        if source_style.get("is_scene"):
            scene_canvas, scene_cutout, scene_geom = _scene_layer_image(
                source_folder, slot, size, transform=(dx, dy, scale),
            )
            overlay.alpha_composite(scene_canvas)
            if stickers_overlay is not None:
                stickers_overlay.alpha_composite(scene_canvas)
            layers[slot] = scene_cutout
            if return_meta and scene_geom[2] > 0 and scene_geom[3] > 0:
                meta.append((slot, scene_cutout, scene_geom))
            continue
        is_side = slot in ("coupon", "cards")
        rows = _side_rows(source_style, slot) if is_side else 1
        plate_dir = _slot_direction(slot, copy_directions, rows) if is_side else "horizontal"
        rotated = is_side and plate_dir == "vertical"
        left, top, right, bottom = _slot_placement(slot, source_style, rotated=rotated)
        base_box = (round((right - left) * width), round((bottom - top) * height))
        with Image.open(source_folder / f"{slot}.png") as raw_source:
            source = raw_source.transpose(Image.Transpose.ROTATE_90) if rotated else raw_source
            base_plate = ImageOps.contain(source, base_box, Image.Resampling.LANCZOS)
            if abs(scale - 1.0) > 1e-4:
                plate = ImageOps.contain(
                    source,
                    (max(16, round(base_box[0] * scale)), max(16, round(base_box[1] * scale))),
                    Image.Resampling.LANCZOS,
                )
            else:
                plate = base_plate
        if is_side:
            field_specs = list(zip(_side_field_names(slot, rows), _ROW_INSETS[rows]))
        else:
            field_specs = [(slot, None)]
        for field, base_inset in field_specs:
            text = copy.get(field)
            if not text:
                continue
            treatment = _type_treatment(source_style, source_direction) if typography == "art" else None
            title = slot == "headline"
            font = _font(source_style, heading=text if title and treatment else "", treatment=treatment)
            flow = None
            if is_side:
                if rotated:
                    x0, y0, x1, y1 = base_inset
                    # Map horizontal cell inset under 90-degree CCW rotation: (x, y) -> (y, 1 - x)
                    inset = (y0, 1.0 - x1, y1, 1.0 - x0)
                    flow = "vertical"
                else:
                    inset = base_inset
                    flow = "horizontal"
            elif title:
                inset = (.15, .26, .85, .74)
            elif slot == "footer":
                inset = (.12, .32, .88, .68)
            else:
                inset = (.17, .27, .83, .73)
            _text(plate, text, inset, source_style, font, title, treatment, flow=flow)
        cx0 = (left + right) * width / 2
        cy0 = (top + bottom) * height / 2
        cx = cx0 + dx * width
        cy = cy0 + dy * height
        dest = (round(cx - plate.width / 2), round(cy - plate.height / 2))
        _composite_clipped(overlay, plate, dest)
        if stickers_overlay is not None:
            _composite_clipped(stickers_overlay, plate, dest)
        layers[slot] = plate
        if return_meta:
            geom = (cx0 / width, cy0 / height, base_plate.width / width, base_plate.height / height)
            meta.append((slot, plate, geom))
    if return_meta:
        return overlay, layers, meta
    if return_stickers_overlay:
        return overlay, layers, stickers_overlay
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


def _load_product_refs(folder):
    ref_dir = folder / "product_refs"
    if not ref_dir.is_dir():
        return []
    images = []
    for path in sorted(ref_dir.glob("ref_*.jpg")):
        images.append((path.read_bytes(), "image/jpeg"))
    return images


def _run(folder, job):
    source = job["source"]
    mode = job.get("mode") or "random"
    include_backdrop = bool(job.get("include_backdrop")) and mode == "product"
    include_foreground = bool(job.get("include_foreground")) and mode == "product"
    display_layout = job.get("display_layout") or DEFAULT_FOREGROUND_LAYOUT
    style_note = (job.get("style_note") or "").strip()
    guide_indices = job.get("guide_indices") or list(range(len(job["kits"])))
    product_images = []
    if source != "example":
        try:
            directions = job["directions"]
            if mode == "product":
                product_images = _load_product_refs(folder)
                if not product_images:
                    raise openai_scene.OpenAISceneError("商品参考图已丢失，请重新上传。")
                product_name, product_summary, products, styles = _plan_product_styles(
                    product_images, directions, source,
                    style_note=style_note,
                    include_backdrop=include_backdrop,
                    include_foreground=include_foreground,
                    display_layout=display_layout,
                )
                job["product_name"] = product_name
                job["product_summary"] = product_summary
                if products:
                    job["products"] = products
            else:
                styles = _plan_styles(directions, source, style_note=style_note)
        except Exception as error:
            if not isinstance(error, openai_scene.OpenAISceneError):
                log.exception("Sticker studio planning failed for %s", job["id"])
                error = "贴片风格设计失败，请检查服务端日志"
            for kit in job["kits"]:
                kit.update(status="error", error=str(error))
            job["status"] = "error"
            _save_job(folder, job)
            return
        product_prefix = job.get("product_name") or ""
        for kit, style in zip(job["kits"], styles):
            if "error" in style:
                kit.update(status="error", error=style["error"])
            else:
                display_name = style["name"]
                if mode == "product" and product_prefix and product_prefix not in display_name:
                    display_name = f"{product_prefix} · {display_name}"[:28]
                kit.update(design=style, name=display_name, swatch=style["swatch"])
        job["phase"] = "rendering"
        _save_job(folder, job)
    for index, kit in enumerate(job["kits"]):
        if kit["status"] == "error":
            continue
        kit["status"] = "running"
        _save_job(folder, job)
        style_id = kit["id"]
        style = kit.get("design") or STYLES[style_id]
        left_rows = _clamp_side_rows(job.get("left_rows"), DEFAULT_LEFT_ROWS)
        right_rows = _clamp_side_rows(job.get("right_rows"), DEFAULT_RIGHT_ROWS)
        style["left_rows"] = left_rows
        style["right_rows"] = right_rows
        try:
            backdrop_image = None
            backdrop_prompt_text = ""
            foreground_image = None
            foreground_prompt_text = ""
            if source != "example":
                direction = directions[index]
                rules = _sheet_rules(source, left_rows=left_rows, right_rows=right_rows)
                if mode == "product":
                    summary = job.get("product_summary") or ""
                    product_line = f"商品风格定制：{job.get('product_name') or '商品'}"
                    if summary:
                        product_line += f"（{summary}）"
                    note_line = f"风格偏好：{style_note}。" if style_note else ""
                    prompt = (
                        f"{rules}\n{product_line}。视觉方向：{direction}。{note_line}{style['prompt']}\n"
                        f"主色 {style['swatch']}，辅助色 {style['accent']}，牌面保持低饱和浅色平整，"
                        "严禁在底板中绘制商品本体、瓶盒、人像或任何文字。"
                    )
                else:
                    note_line = f"风格偏好：{style_note}。" if style_note else ""
                    prompt = (
                        f"{rules}\n视觉方向：{direction}。{note_line}{style['prompt']}\n"
                        f"主色 {style['swatch']}，辅助色 {style['accent']}，牌面保持低饱和浅色。"
                    )
                if source == "runninghub":
                    diagnostics = folder / "diagnostics" / style_id
                    diagnostics.mkdir(parents=True, exist_ok=True)
                    guide_idx = guide_indices[index] if index < len(guide_indices) else index
                    sheet = runninghub_scene.render_studio(
                        prompt, SIZE, guide=_layout_guide(guide_idx, left_rows=left_rows, right_rows=right_rows),
                        palette=(style["swatch"], style["accent"]),
                        diagnostic_path=diagnostics / "source.png",
                    )
                else:
                    sheet = _generate_sheet(prompt)
                split_plates = dict(_split_sheet(sheet, left_rows=left_rows, right_rows=right_rows))
                if include_backdrop:
                    bg_desc = style.get("background_prompt") or (
                        f"{job.get('product_name') or '商品'}主题电商直播海报背景（{job.get('product_summary') or direction}），"
                        f"{style['prompt']}"
                    )
                    if style_note:
                        bg_desc = f"{bg_desc}。风格偏好：{style_note}"
                    bg_diag = (folder / "diagnostics" / style_id / "backdrop.png") if source == "runninghub" else None
                    backdrop_image, backdrop_prompt_text = _generate_backdrop(
                        bg_desc, style, source, diagnostic_path=bg_diag,
                    )
                if include_foreground and product_images:
                    fg_desc = style.get("foreground_prompt") or (
                        f"{job.get('product_name') or '商品'}无字 3D 贴片式商品橱窗前景，与{style['name']}贴片风格统一"
                    )
                    ref_bg = backdrop_image if backdrop_image is not None else _gradient(style, SIZE)
                    fg_diag = (folder / "diagnostics" / style_id / "foreground.png") if source == "runninghub" else None
                    foreground_image, foreground_prompt_text, resolved_fg_mode = _generate_foreground(
                        fg_desc, style, product_images, ref_bg, source,
                        display_layout=display_layout,
                        products=job.get("products") or (),
                        diagnostic_path=fg_diag,
                        sticker_plates=split_plates,
                    )
                    style["foreground_mode"] = resolved_fg_mode
            else:
                with Image.open(EXAMPLES / f"{style_id}.webp") as example:
                    sheet = example.convert("RGBA")
                split_plates = dict(_split_sheet(sheet))
            with TemporaryDirectory(prefix="kit-", dir=folder) as temp:
                staging = Path(temp) / "plates"
                staging.mkdir()
                for slot, plate in split_plates.items():
                    plate.save(staging / f"{slot}.png")
                if backdrop_image is not None:
                    backdrop_image.save(staging / "backdrop.png")
                    if backdrop_prompt_text:
                        (staging / "backdrop-prompt.txt").write_text(backdrop_prompt_text, encoding="utf-8")
                if foreground_image is not None:
                    foreground_image.save(staging / "foreground.png")
                    if foreground_prompt_text:
                        (staging / "foreground-prompt.txt").write_text(foreground_prompt_text, encoding="utf-8")
                preview, _ = _render(staging, style, {}, (360, 640))
                preview.save(staging / "preview.png")
                # The source prompts for bundled examples are kept with their assets.
                if source != "example":
                    (staging / "prompt.txt").write_text(prompt, encoding="utf-8")
                staging.replace(folder / style_id)
            done_update = {
                "status": "done",
                "preview": f"/out/sticker-studio/{job['id']}/{style_id}/preview.png",
                "left_rows": left_rows,
                "right_rows": right_rows,
            }
            if backdrop_image is not None:
                done_update["background_url"] = f"/out/sticker-studio/{job['id']}/{style_id}/backdrop.png"
                done_update["has_ai_backdrop"] = True
            if foreground_image is not None:
                done_update["foreground_url"] = f"/out/sticker-studio/{job['id']}/{style_id}/foreground.png"
                done_update["has_foreground"] = True
                fg_mode = style.get("foreground_mode") or ""
                if fg_mode in FOREGROUND_MODES:
                    done_update["foreground_mode"] = fg_mode
                    done_update["foreground_mode_label"] = FOREGROUND_MODES[fg_mode]["label"]
            kit.update(done_update)
        except openai_scene.OpenAISceneError as error:
            kit.update(status="error", error=str(error))
        except Exception:
            log.exception("Sticker studio job failed for %s/%s", job["id"], style_id)
            kit.update(status="error", error="无法生成这套素材，请检查服务端日志")
        _save_job(folder, job)
    job["status"] = "done" if any(kit["status"] == "done" for kit in job["kits"]) else "error"
    _save_job(folder, job)


def _source():
    return "runninghub"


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
        "source": "runninghub", "fields": FIELDS, "side_copy_fields": list(_SIDE_COPY_AREAS),
        "components": COMPONENTS,
        "max_product_images": MAX_PRODUCT_IMAGES,
        "max_style_note": MAX_STYLE_NOTE,
        "foreground_modes": {
            "auto": "AI 智能匹配（推荐）",
            **{code: spec["option_label"] for code, spec in FOREGROUND_MODES.items()},
        },
        "translate_languages": {code: label for code, (label, _) in TRANSLATE_LANGS.items()},
        "translate_ready": runninghub_scene.has_planner(),
        "providers": {"runninghub": runninghub_scene.ready() and runninghub_scene.has_planner()},
    }


@router.post("/api/sticker-studio/translate")
def translate_copy(payload: dict):
    target_lang = payload.get("target_lang")
    texts = payload.get("texts")
    force_zh = bool(payload.get("force"))
    if not isinstance(target_lang, str) or target_lang not in TRANSLATE_LANGS:
        raise HTTPException(400, "不支持的目标语言")
    if not isinstance(texts, dict):
        raise HTTPException(400, "文案格式无效")
    clean_texts = {}
    for key, value in texts.items():
        if key not in FIELDS or not isinstance(value, str):
            continue
        limit = FIELDS[key][1]
        if key in _SIDE_COPY_AREAS:
            text = "\n".join(" ".join(line.split()) for line in value.splitlines()).strip()
        else:
            text = " ".join(value.split())
        if text:
            clean_texts[key] = text[:limit]
    if not clean_texts or (target_lang == "zh" and not force_zh):
        return {"target_lang": target_lang, "translations": clean_texts, "cached": True}
    if not runninghub_scene.has_planner():
        raise HTTPException(503, "请在服务端配置 DEEPSEEK_API_KEY 以启用自动翻译")
    cache_key = (target_lang, tuple(sorted(clean_texts.items())))
    with _TRANSLATE_LOCK:
        cached = _TRANSLATE_CACHE.get(cache_key)
        if cached is not None:
            _TRANSLATE_CACHE.move_to_end(cache_key)
            return {"target_lang": target_lang, "translations": dict(cached), "cached": True}
    lang_label, lang_desc = TRANSLATE_LANGS[target_lang]
    limits = {k: FIELDS[k][1] for k in clean_texts}
    instruction = (
        "你是资深跨境电商直播间视觉文案本地化专家。请将输入的直播贴片短文案准确、地道地翻译成目标语言，"
        "用于直接排版在直播间主标题牌、副横幅、券牌、三格卖点卡和底栏上。\n"
        "严格遵守：\n"
        "1. 若某条文案已是目标语言，保持其自然表达并仅做必要润色；若为中文或其他语种，则准确译为目标语言；\n"
        "2. 表达简短有力、符合目标市场直播电商日常促销口语，避免生硬机翻；\n"
        "3. 严格保留每个字段原有的换行符（\\n）结构，以及阿拉伯数字、品牌英文名和折扣力度；\n"
        "4. 每条译文尽量精炼紧凑，严格不超过给定字符上限；\n"
        "5. 只返回一个扁平 JSON 对象，键名与输入 texts 完全一致，值为纯字符串，不要附加任何解释或引号外文本。"
    )
    prompt = (
        f"目标语言：{lang_label}（{lang_desc}）。\n"
        f"各字段最大字符数限制：{json.dumps(limits, ensure_ascii=False)}\n"
        f"待翻译文案 JSON：{json.dumps(clean_texts, ensure_ascii=False)}"
    )
    try:
        raw = live_materials._deepseek_json(prompt, instruction)
    except Exception as error:
        log.warning("DeepSeek translation failed (%s): %s", target_lang, error)
        raise HTTPException(502, "DeepSeek 自动翻译失败，请稍后重试") from None
    translations = {}
    for key, src_text in clean_texts.items():
        val = raw.get(key)
        if not isinstance(val, str) or not val.strip():
            translations[key] = src_text
            continue
        limit = FIELDS[key][1]
        if key in _SIDE_COPY_AREAS:
            cleaned = "\n".join(" ".join(line.split()) for line in val.splitlines()).strip()
        else:
            cleaned = " ".join(val.split())
        translations[key] = cleaned[:limit]
    with _TRANSLATE_LOCK:
        _TRANSLATE_CACHE[cache_key] = dict(translations)
        _TRANSLATE_CACHE.move_to_end(cache_key)
        while len(_TRANSLATE_CACHE) > 400:
            _TRANSLATE_CACHE.popitem(last=False)
    return {"target_lang": target_lang, "translations": translations, "cached": False}


def _cleanup_stale_uploads():
    if not PRODUCT_UPLOADS.is_dir():
        return
    cutoff = time.time() - 24 * 3600
    for child in PRODUCT_UPLOADS.iterdir():
        try:
            if child.is_dir() and child.stat().st_mtime < cutoff:
                shutil.rmtree(child, ignore_errors=True)
        except OSError:
            continue


@router.post("/api/sticker-studio/product-images")
async def upload_product_images(files: list[UploadFile] = File(...)):
    if not files:
        raise HTTPException(400, "请至少上传一张商品图")
    if len(files) > MAX_PRODUCT_IMAGES:
        raise HTTPException(400, f"最多支持上传 {MAX_PRODUCT_IMAGES} 张商品图")
    _cleanup_stale_uploads()
    upload_id = uuid.uuid4().hex
    folder = PRODUCT_UPLOADS / upload_id
    folder.mkdir(parents=True, exist_ok=True)
    saved = []
    try:
        for index, upload in enumerate(files, 1):
            raw = await upload.read()
            if not raw or len(raw) > 20 * 1024 * 1024:
                raise HTTPException(400, "单张商品图不能为空且需小于 20MB")
            try:
                with Image.open(BytesIO(raw)) as img:
                    img = ImageOps.exif_transpose(img)
                    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                        rgba = img.convert("RGBA")
                        canvas = Image.new("RGB", rgba.size, "white")
                        canvas.paste(rgba, mask=rgba.getchannel("A"))
                        rgb = canvas
                    else:
                        rgb = img.convert("RGB")
                    rgb.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
                    filename = f"ref_{index:02d}.jpg"
                    rgb.save(folder / filename, "JPEG", quality=90)
            except HTTPException:
                raise
            except Exception:
                raise HTTPException(400, f"无法读取第 {index} 张商品图，请确认图片格式") from None
            saved.append({
                "name": upload.filename or filename,
                "url": f"/out/sticker-studio/_uploads/{upload_id}/{filename}",
            })
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return {"upload_id": upload_id, "images": saved}


def _run_queued(folder, job):
    job_id = job["id"]
    with _QUEUE_LOCK:
        if job_id in _PENDING_JOBS:
            _PENDING_JOBS.remove(job_id)
        _RUNNING_JOBS.add(job_id)
    try:
        job["status"] = "running"
        job["phase"] = "planning"
        _save_job(folder, job)
        _run(folder, job)
    finally:
        with _QUEUE_LOCK:
            _RUNNING_JOBS.discard(job_id)
            if job_id in _PENDING_JOBS:
                _PENDING_JOBS.remove(job_id)


def _queue_snapshot(job_id):
    with _QUEUE_LOCK:
        pos = (_PENDING_JOBS.index(job_id) + 1) if job_id in _PENDING_JOBS else 0
        is_live = (job_id in _RUNNING_JOBS) or (pos > 0)
        return {
            "queue_position": pos,
            "running_count": len(_RUNNING_JOBS),
            "queued_count": len(_PENDING_JOBS),
            "max_workers": _MAX_WORKERS,
            "is_live": is_live,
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
            if slot == "scene_bg":
                if not (source_folder / "backdrop.png").is_file():
                    raise HTTPException(400, "该贴片素材没有配套的 AI 场景底板")
            elif slot == "scene_fg":
                if not (source_folder / "foreground.png").is_file():
                    raise HTTPException(400, "该贴片素材没有配套的透明商品展台前景")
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
    mode = job.get("mode") or "random"
    product_thumb = ""
    if mode == "product" and (folder / "product_refs" / "ref_01.jpg").is_file():
        product_thumb = f"/out/sticker-studio/{folder.name}/product_refs/ref_01.jpg"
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
        has_ai_backdrop = (directory / "backdrop.png").is_file()
        has_foreground = (directory / "foreground.png").is_file()
        fg_mode = style.get("foreground_mode") or ""
        fg_mode_label = FOREGROUND_MODES[fg_mode]["label"] if fg_mode in FOREGROUND_MODES else ""
        yield {
            "id": style_id, "batch_id": folder.name, "name": kit["name"],
            "source": job["source"], "mode": mode,
            "product_name": job.get("product_name") or "",
            "product_thumb": product_thumb,
            "style_note": job.get("style_note") or "",
            "display_layout": job.get("display_layout") or "",
            "foreground_mode": fg_mode,
            "foreground_mode_label": fg_mode_label,
            "left_rows": _side_rows(style, "coupon"),
            "right_rows": _side_rows(style, "cards"),
            "created": job.get("created"), "status": "done",
            "swatch": style["swatch"], "gradient": _gradient_colors(style),
            "preview": f"/out/sticker-studio/{folder.name}/{style_id}/preview.png",
            "background_url": f"/out/sticker-studio/{folder.name}/{style_id}/backdrop.png" if has_ai_backdrop else "",
            "has_ai_backdrop": has_ai_backdrop,
            "foreground_url": f"/out/sticker-studio/{folder.name}/{style_id}/foreground.png" if has_foreground else "",
            "has_foreground": has_foreground,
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
    generated = []
    if OUTPUT.is_dir():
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
        "kits": generated,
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
    if job.get("status") in ("running", "queued"):
        raise HTTPException(409, "该批素材正在生成或排队中，请稍后再删除")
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
def active_batch(client_id: str | None = None):
    """Return only the calling client's active (queued/running) batch IDs to avoid cross-device hijacking."""
    clean_client = (client_id or "").strip()
    if not clean_client or not re.fullmatch(r"[0-9A-Za-z_-]{8,64}", clean_client):
        return {"id": None, "ids": []}
    matched = []
    now = time.time()
    for metadata in OUTPUT.glob("*/job.json"):
        folder = metadata.parent
        if not re.fullmatch(r"[0-9a-f]{32}", folder.name):
            continue
        try:
            mtime = metadata.stat().st_mtime
            snap = _queue_snapshot(folder.name)
            if not snap["is_live"] and now - mtime > 16 * 60:
                continue
            job = _load_job(folder)
            if job.get("client_id") != clean_client:
                continue
            if job.get("status") in ("running", "queued") and snap["is_live"]:
                matched.append((job.get("created") or mtime, folder.name))
        except (HTTPException, OSError, ValueError, KeyError, TypeError):
            continue
    matched.sort(key=lambda pair: pair[0], reverse=True)
    ids = [jid for _, jid in matched]
    return {"id": ids[0] if ids else None, "ids": ids}


@router.post("/api/sticker-studio/jobs", status_code=202)
def start(
    previous_id: str | None = None,
    provider: str | None = None,
    count: int = 1,
    product_upload_id: str | None = None,
    style_note: str | None = None,
    include_backdrop: bool = True,
    include_foreground: bool = True,
    display_layout: str = DEFAULT_FOREGROUND_LAYOUT,
    left_rows: int = DEFAULT_LEFT_ROWS,
    right_rows: int = DEFAULT_RIGHT_ROWS,
    client_id: str | None = None,
):
    source = provider or "runninghub"
    if source != "runninghub":
        raise HTTPException(400, "当前仅支持 RunningHub + DeepSeek")
    if count not in (1, 3):
        raise HTTPException(400, "单次生成数量仅支持 1 套或 3 套")
    if left_rows not in _VALID_SIDE_ROWS or right_rows not in _VALID_SIDE_ROWS:
        raise HTTPException(400, "左右侧贴片行数仅支持 1 至 4 行")
    if display_layout not in _VALID_DISPLAY_LAYOUTS:
        raise HTTPException(400, "商品陈列方式无效")
    if not (runninghub_scene.ready() and runninghub_scene.has_planner()):
        raise HTTPException(503, "请在服务端配置 RH_API_KEY 和 DEEPSEEK_API_KEY")
    clean_note = (style_note or "").strip()[:MAX_STYLE_NOTE]
    clean_client = (client_id or "").strip()
    if clean_client and not re.fullmatch(r"[0-9A-Za-z_-]{8,64}", clean_client):
        clean_client = ""
    upload_refs = []
    if product_upload_id:
        if not re.fullmatch(r"[0-9a-f]{32}", product_upload_id):
            raise HTTPException(400, "商品图上传标识无效，请重新上传")
        upload_dir = PRODUCT_UPLOADS / product_upload_id
        upload_refs = sorted(upload_dir.glob("ref_*.jpg")) if upload_dir.is_dir() else []
        if not upload_refs:
            raise HTTPException(404, "商品图已过期或不存在，请重新上传")
    job_id = uuid.uuid4().hex
    folder = _job_folder(job_id)
    folder.mkdir(parents=True)
    mode = "product" if upload_refs else "random"
    use_backdrop = bool(include_backdrop) and mode == "product"
    use_foreground = bool(include_foreground) and mode == "product"
    effective_layout = DEFAULT_FOREGROUND_LAYOUT if display_layout == openai_scene.MIXED_DISPLAY_LAYOUT else display_layout
    if mode == "product":
        ref_dir = folder / "product_refs"
        ref_dir.mkdir()
        for src in upload_refs[:MAX_PRODUCT_IMAGES]:
            shutil.copy2(src, ref_dir / src.name)
        directions = list(_PRODUCT_DIRECTIONS[count])
    else:
        excluded = set()
        if previous_id and re.fullmatch(r"[0-9a-f]{32}", previous_id):
            previous = _job_folder(previous_id) / "job.json"
            if previous.is_file():
                excluded.update(_load_job(previous.parent).get("directions", []))
        pool = [item for item in _INSPIRATIONS if item not in excluded]
        if len(pool) < count:
            pool = list(_INSPIRATIONS)
        directions = random.sample(pool, count)
    guide_indices = random.sample(range(len(STYLES)), count)
    job = {
        "id": job_id, "status": "queued", "source": source, "mode": mode,
        "client_id": clean_client,
        "include_backdrop": use_backdrop,
        "include_foreground": use_foreground,
        "display_layout": effective_layout if mode == "product" else "",
        "left_rows": left_rows,
        "right_rows": right_rows,
        "style_note": clean_note, "count": count, "created": time.time(),
        "phase": "queued", "directions": directions, "guide_indices": guide_indices,
        "kits": [
            {"id": f"kit-{i}", "name": f"风格 {i}", "swatch": "#dedbd2", "status": "queued"}
            for i in range(1, count + 1)
        ],
    }
    _save_job(folder, job)
    with _QUEUE_LOCK:
        _PENDING_JOBS.append(job_id)
    _JOB_EXECUTOR.submit(_run_queued, folder, job)
    snap = _queue_snapshot(job_id)
    return {"id": job_id, "queue_position": snap["queue_position"], "running_count": snap["running_count"]}


@router.get("/api/sticker-studio/jobs/{job_id}")
def status(job_id: str):
    folder = _job_folder(job_id)
    job = _load_job(folder)
    for kit in job["kits"]:
        style = kit.get("design") or STYLES.get(kit["id"])
        if style:
            kit["gradient"] = _gradient_colors(style)
            kit["left_rows"] = _side_rows(style, "coupon")
            kit["right_rows"] = _side_rows(style, "cards")
        if kit.get("status") == "done":
            if (folder / kit["id"] / "backdrop.png").is_file():
                kit["background_url"] = f"/out/sticker-studio/{job_id}/{kit['id']}/backdrop.png"
                kit["has_ai_backdrop"] = True
            if (folder / kit["id"] / "foreground.png").is_file():
                kit["foreground_url"] = f"/out/sticker-studio/{job_id}/{kit['id']}/foreground.png"
                kit["has_foreground"] = True
                fg_mode = (style or {}).get("foreground_mode") or ""
                if fg_mode in FOREGROUND_MODES:
                    kit["foreground_mode"] = fg_mode
                    kit["foreground_mode_label"] = FOREGROUND_MODES[fg_mode]["label"]
    snap = _queue_snapshot(job_id)
    job["queue_position"] = snap["queue_position"]
    job["running_count"] = snap["running_count"]
    job["queued_count"] = snap["queued_count"]
    job["max_workers"] = snap["max_workers"]
    if job["status"] in ("running", "queued") and not snap["is_live"]:
        job["status"] = "interrupted"
    return job


def _parse_layout_overrides(raw_layout):
    if not isinstance(raw_layout, dict):
        raise HTTPException(400, "组件位置排版格式无效")
    parsed = {}
    for slot, spec in raw_layout.items():
        if slot not in _MOVABLE_SLOTS or not isinstance(spec, dict):
            raise HTTPException(400, "组件位置参数无效")
        try:
            dx = float(spec.get("dx", 0.0))
            dy = float(spec.get("dy", 0.0))
            scale = float(spec.get("scale", 1.0))
        except (TypeError, ValueError):
            raise HTTPException(400, "组件坐标或缩放值无效") from None
        if not all(math.isfinite(v) for v in (dx, dy, scale)):
            raise HTTPException(400, "组件坐标或缩放值无效")
        parsed[slot] = {
            "dx": max(-0.85, min(0.85, dx)),
            "dy": max(-0.85, min(0.85, dy)),
            "scale": max(0.35, min(2.2, scale)),
        }
    return parsed


def _parse_render_payload(raw_payload):
    copy = raw_payload
    copy_directions = {}
    component_sources = {}
    layout_overrides = {}
    render_fields = {"copy", "directions", "components", "layout"}
    if copy.keys() & render_fields:
        if copy.keys() - render_fields:
            raise HTTPException(400, "未知的文案排版字段")
        copy_directions = copy.get("directions", {})
        component_sources = copy.get("components", {})
        layout_overrides = copy.get("layout", {})
        copy = copy.get("copy", {})
    if not isinstance(copy, dict) or not isinstance(copy_directions, dict):
        raise HTTPException(400, "文案或排版设置格式无效")
    if not isinstance(component_sources, dict):
        raise HTTPException(400, "组件搭配格式无效")
    if any(key not in _VALID_DIRECTION_KEYS or value not in ("horizontal", "vertical")
           for key, value in copy_directions.items()):
        raise HTTPException(400, "未知的贴片排版方向")
    for key, value in copy.items():
        if key not in FIELDS or not isinstance(value, str) or len(value) > FIELDS[key][1]:
            raise HTTPException(400, "文案格式或长度超出对应组件的限制")
    cleaned_copy = {
        key: "\n".join(" ".join(line.split()) for line in value.splitlines()).strip()
        if key in _SIDE_COPY_AREAS else " ".join(value.split())
        for key, value in copy.items()
    }
    return cleaned_copy, copy_directions, component_sources, _parse_layout_overrides(layout_overrides)


@router.post("/api/sticker-studio/jobs/{job_id}/{style_id}/layers")
def render_layers(job_id: str, style_id: str, copy: dict, typography: str = "art"):
    folder, style, direction = _load_kit(job_id, style_id)
    if typography not in ("art", "plain"):
        raise HTTPException(400, "未知的文案样式")
    cleaned_copy, copy_directions, component_sources, _ = _parse_render_payload(copy)
    overrides = _component_overrides(component_sources, (job_id, style_id), (folder, style, direction))
    preview_size = (540, 960)
    _, _, meta = _render(
        folder, style, cleaned_copy, size=preview_size,
        typography=typography, direction=direction,
        copy_directions=copy_directions, component_overrides=overrides,
        return_meta=True,
    )
    items = []
    for slot, cutout, (cx, cy, w, h) in meta:
        encoded = base64.b64encode(_png(cutout)).decode("ascii")
        items.append({
            "slot": slot,
            "label": COMPONENTS.get(slot, slot),
            "cx": round(cx, 5), "cy": round(cy, 5),
            "w": round(w, 5), "h": round(h, 5),
            "image": f"data:image/png;base64,{encoded}",
        })
    return {"width": preview_size[0], "height": preview_size[1], "layers": items}


@router.post("/api/sticker-studio/jobs/{job_id}/{style_id}/render")
def render(job_id: str, style_id: str, copy: dict, format: str = "preview", typography: str = "art"):
    folder, style, direction = _load_kit(job_id, style_id)
    if format not in ("preview", "overlay", "gradient", "zip"):
        raise HTTPException(400, "未知的导出格式")
    if typography not in ("art", "plain"):
        raise HTTPException(400, "未知的文案样式")
    cleaned_copy, copy_directions, component_sources, layout_overrides = _parse_render_payload(copy)
    overrides = _component_overrides(component_sources, (job_id, style_id), (folder, style, direction))
    base_kit = (folder, style, direction)
    if format == "zip":
        overlay, layers, stickers_overlay = _render(
            folder, style, cleaned_copy, typography=typography, direction=direction,
            copy_directions=copy_directions, component_overrides=overrides,
            layout_overrides=layout_overrides, return_stickers_overlay=True,
        )
    else:
        stickers_overlay = None
        overlay, layers = _render(
            folder, style, cleaned_copy, typography=typography, direction=direction,
            copy_directions=copy_directions, component_overrides=overrides,
            layout_overrides=layout_overrides,
        )
    if format == "preview":
        overlay.thumbnail((540, 960), Image.Resampling.LANCZOS)
        return Response(_png(overlay), media_type="image/png", headers={"Cache-Control": "no-store"})
    if format == "overlay":
        return Response(_png(overlay), media_type="image/png", headers={
            "Content-Disposition": f'attachment; filename="{style_id}-overlay.png"',
        })
    gradient_backdrop = _gradient(style, overlay.size)
    bg_source = _resolve_slot("scene_bg", base_kit, overrides)
    if bg_source is not None:
        with Image.open(_bg_file(bg_source[0], bg_source[1])) as bg_img:
            active_backdrop = ImageOps.fit(bg_img.convert("RGB"), overlay.size, Image.Resampling.LANCZOS)
    else:
        active_backdrop = gradient_backdrop
    if format == "gradient":
        composite = active_backdrop.copy()
        composite.paste(overlay, mask=overlay.getchannel("A"))
        return Response(_png(composite), media_type="image/png", headers={
            "Content-Disposition": f'attachment; filename="{style_id}-gradient.png"',
        })
    ai_bg_source = bg_source
    if ai_bg_source is None and not style.get("is_scene") and (folder / "backdrop.png").is_file():
        ai_bg_source = base_kit
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        for slot, plate in layers.items():
            archive.writestr(f"components/{slot}.png", _png(plate))
        archive.writestr("overlay.png", _png(overlay))
        archive.writestr("stickers-overlay.png", _png(stickers_overlay))
        archive.writestr("gradient-background.png", _png(gradient_backdrop))
        if ai_bg_source is not None:
            if ai_bg_source == bg_source:
                ai_backdrop = active_backdrop
            else:
                with Image.open(_bg_file(ai_bg_source[0], ai_bg_source[1])) as ai_img:
                    ai_backdrop = ImageOps.fit(ai_img.convert("RGB"), overlay.size, Image.Resampling.LANCZOS)
            archive.writestr("ai-background.png", _png(ai_backdrop))
    return Response(data.getvalue(), media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{style_id}-sticker-kit.zip"',
    })
