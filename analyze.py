"""商品图分析：抠图取主体色 + 品类知识库 + 直播间场景提示词构建。

注意：商品只用来决定「直播间长什么样」（品类的气质、配色、材质），
生成的画面里不出现这个商品本身。
"""
import json
import os

import numpy as np
from PIL import Image

ONNX_MATTE = "/home/algoteam/models/rmbg/birefnet_lite.onnx"

# ---------------------------------------------------------------- 颜色词表
NAMED = [
    ("black", (18, 18, 20)), ("white", (250, 250, 250)), ("off-white", (244, 242, 238)),
    ("light grey", (198, 198, 198)), ("grey", (140, 140, 140)), ("dark grey", (72, 72, 72)),
    ("red", (198, 44, 44)), ("orange", (232, 132, 52)), ("yellow", (238, 218, 96)),
    ("green", (92, 148, 92)), ("blue", (62, 112, 190)), ("purple", (132, 82, 168)),
    ("pink", (234, 160, 190)), ("brown", (118, 80, 56)), ("khaki", (190, 175, 140)), ("charcoal", (54, 56, 60)), ("graphite", (78, 80, 84)),
    ("slate grey", (112, 118, 126)), ("cool grey", (150, 154, 158)), ("silver", (190, 194, 198)),
    ("ivory white", (243, 240, 232)), ("warm white", (250, 246, 238)),
    ("cream", (238, 226, 205)), ("beige", (214, 199, 176)), ("sand", (206, 184, 148)),
    ("camel", (182, 141, 96)), ("tan leather", (160, 116, 77)), ("walnut", (108, 76, 54)),
    ("espresso brown", (74, 52, 40)), ("terracotta", (186, 104, 78)), ("rust", (160, 74, 48)),
    ("brick red", (146, 58, 50)), ("burgundy", (110, 34, 46)), ("wine red", (92, 30, 40)),
    ("coral", (238, 122, 106)), ("blush pink", (238, 196, 196)), ("rose", (214, 140, 152)),
    ("dusty rose", (196, 152, 152)), ("hot pink", (222, 62, 132)), ("magenta", (176, 38, 126)),
    ("peach", (244, 196, 160)), ("apricot", (240, 176, 120)), ("butter yellow", (242, 216, 132)),
    ("mustard", (206, 160, 52)), ("gold", (198, 160, 84)), ("brass", (176, 140, 74)),
    ("olive", (122, 122, 70)), ("sage green", (166, 176, 146)), ("mint", (176, 216, 196)),
    ("emerald", (26, 110, 78)), ("forest green", (40, 74, 56)), ("teal", (40, 120, 120)),
    ("sky blue", (150, 196, 226)), ("powder blue", (176, 200, 220)), ("cornflower", (96, 132, 200)),
    ("cobalt", (42, 74, 168)), ("navy", (28, 40, 74)), ("lilac", (196, 178, 216)),
    ("lavender", (176, 160, 206)), ("violet", (110, 76, 164)), ("plum", (86, 48, 86)),
    ("copper", (176, 106, 70)), ("champagne", (226, 206, 170)), ("pearl grey", (214, 212, 206)),
]

# ---------------------------------------------------------------- 品类 → 直播间气质
CATEGORIES = {
    "beauty": {
        "label": "美妆护肤", "label_en": "beauty and skincare",
        "set": "a modern beauty studio with a smooth curved plaster arch niche, fluted glass side panel, "
               "a floating travertine console, sheer draped fabric, a few sculptural ceramic vases and dried pampas",
        "materials": "matte plaster, travertine stone, fluted glass, soft linen drapes",
        "lighting": "soft diffused key light from above, warm practical glow strips hidden behind the arch, "
                    "gentle shadow falloff, clean skin-friendly light",
        "mood": "clean, luminous, premium skincare campaign",
        "palette_bias": ["warm white", "cream", "blush pink", "sage green", "champagne"],
    },
    "food": {
        "label": "食品零食", "label_en": "food and snacks",
        "set": "a warm artisan kitchen set with oak open shelving, handmade ceramic jars and bowls, "
               "a tiled backsplash, linen runner, hanging dried herbs and a small brass pendant lamp",
        "materials": "oak wood, handmade ceramic, glazed tile, linen",
        "lighting": "warm golden key light, cozy practical lamps, rich appetizing contrast",
        "mood": "warm, homemade, appetizing, generous",
        "palette_bias": ["cream", "camel", "terracotta", "olive", "walnut"],
    },
    "fashion": {
        "label": "服饰鞋包", "label_en": "fashion apparel and bags",
        "set": "a minimal fashion studio with a full-height curtain backdrop, a clothing rail with empty wooden hangers, "
               "a full-length leaning mirror, a low stone bench and a tall dried branch arrangement",
        "materials": "raw linen curtain, matte stone, pale wood, brushed steel",
        "lighting": "large softbox light, cool neutral fill, crisp fabric texture, quiet editorial shadows",
        "mood": "quiet luxury, editorial, confident",
        "palette_bias": ["warm white", "charcoal", "beige", "slate grey"],
    },
    "tech": {
        "label": "数码 3C", "label_en": "consumer electronics",
        "set": "a dark technology studio with backlit vertical LED light bars, a wall of matte dark panels, "
               "a brushed metal console, translucent acrylic plinths and a faint haze in the air",
        "materials": "brushed aluminium, matte black panels, frosted acrylic, dark stone floor",
        "lighting": "cool LED rim light in amber and cyan, dramatic low-key lighting, glossy floor reflections",
        "mood": "premium, futuristic, high-contrast",
        "palette_bias": ["charcoal", "black", "silver", "cobalt"],
    },
    "home": {
        "label": "家居日用", "label_en": "home and daily living",
        "set": "a cozy living-room set with a linen sofa, a low oak coffee table, potted greenery, "
               "woven baskets, a floor lamp and a textured plaster wall",
        "materials": "linen, oak, rattan, boucle, warm plaster",
        "lighting": "warm afternoon light through a sheer curtain, soft lamp glow, gentle shadows",
        "mood": "calm, lived-in, comforting",
        "palette_bias": ["cream", "beige", "sage green", "camel"],
    },
    "jewelry": {
        "label": "珠宝奢品", "label_en": "jewelry and luxury",
        "set": "a dark luxury salon with deep velvet drapery, thin brass frame panels, a black marble console, "
               "a sculptural pedestal and focused pin spots",
        "materials": "deep velvet, black marble, polished brass, smoked glass",
        "lighting": "focused warm pin spots, deep shadows, subtle specular highlights, jewel-box atmosphere",
        "mood": "opulent, intimate, mysterious",
        "palette_bias": ["black", "burgundy", "gold", "charcoal"],
    },
    "baby": {
        "label": "母婴童品", "label_en": "baby and kids",
        "set": "a soft pastel family set with rounded arch shelves, plush rug, cloud-shaped wall decor, "
               "a low cushioned bench and a basket of folded blankets",
        "materials": "boucle, cotton, pale wood, soft felt",
        "lighting": "very soft even daylight, pastel bounce light, no harsh shadows",
        "mood": "gentle, safe, tender",
        "palette_bias": ["ivory white", "powder blue", "blush pink", "butter yellow"],
    },
    "tea": {
        "label": "茶酒国潮", "label_en": "tea, wine and Chinese heritage",
        "set": "a modern Chinese tea room with a walnut lattice screen, a low stone tea table, "
               "celadon ceramics, a hanging scroll-free wall, and a single branch in a tall vase",
        "materials": "walnut, celadon ceramic, stone, raw silk",
        "lighting": "warm lantern glow, soft top light, calm and grounded shadows",
        "mood": "oriental, restrained, poetic",
        "palette_bias": ["walnut", "cream", "terracotta", "olive"],
    },
}

STYLE_PRESETS = {
    "premium": ("高级暗调", "premium dark editorial mood, deep shadows, cinematic contrast, restrained props"),
    "bright": ("明亮清新", "bright airy daylight mood, high-key exposure, plenty of clean negative space"),
    "warm": ("暖调生活", "warm cozy mood, golden hour glow, soft textures, inviting domestic feel"),
    "tech": ("科技未来", "cool futuristic mood, LED accents, glossy surfaces, subtle atmospheric haze"),
    "guochao": ("国潮红金", "modern Chinese festive mood, lacquer red and antique gold accents, understated luxury"),
    "minimal": ("极简留白", "minimalist gallery mood, monochrome palette, one sculptural prop, lots of empty wall"),
}


# ---------------------------------------------------------------- 颜色名 → 色值
NAME_HEX = {name: "#%02x%02x%02x" % c for name, c in NAMED}


def _match_color(name):
    n = (name or "").strip().lower()
    if not n:
        return None
    if n in NAME_HEX:
        return n
    for k in NAME_HEX:
        if k in n or n in k:
            return k
    parts = [p for p in n.split() if len(p) > 2]
    for k in NAME_HEX:
        if any(p in k for p in parts):
            return k
    return None


def colors_from_names(names):
    """DS 给的颜色名 → 色板（name/hex），取前 4 个。"""
    out, seen = [], set()
    for raw in (names or []):
        if isinstance(raw, dict):
            nm = str(raw.get("name") or raw.get("color") or "").strip()
            hx = str(raw.get("hex") or "").strip()
        else:
            nm, hx = str(raw).strip(), ""
        key = _match_color(nm)
        label = key or nm.lower()
        if not label or label in seen:
            continue
        seen.add(label)
        out.append({"name": label, "hex": hx if hx.startswith("#") else NAME_HEX.get(key, "#8a8a8a"),
                    "share": 1.0 / max(1, len(names or [1]))})
        if len(out) >= 4:
            break
    return out


def palette_phrase(colors, bias):
    names = []
    for c in colors:
        if c["name"] not in names:
            names.append(c["name"])
    for b in bias:
        if len(names) >= 3:
            break
        if b not in names:
            names.append(b)
    names = names[:3]
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + " with " + names[-1] + " accents"


def fast_mask(img: Image.Image) -> np.ndarray:
    """快速主体 mask（GrabCut，CPU 约 0.2–0.5s），用于取色足够。"""
    import cv2
    im = img.convert("RGB")
    if max(im.size) > 640:
        im = im.copy()
        im.thumbnail((640, 640), Image.LANCZOS)
    arr = np.asarray(im)
    h, w = arr.shape[:2]
    mask = np.zeros((h, w), np.uint8)
    bgd, fgd = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
    rect = (max(1, int(w * 0.05)), max(1, int(h * 0.05)),
            max(2, int(w * 0.90)), max(2, int(h * 0.90)))
    try:
        cv2.grabCut(arr, mask, rect, bgd, fgd, 3, cv2.GC_INIT_WITH_RECT)
        m = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
    except Exception:
        m = np.zeros((h, w), np.uint8)
    ratio = float((m > 127).mean())
    if ratio < 0.03 or ratio > 0.92:      # 抠失败，退回中心椭圆
        yy, xx = np.mgrid[0:h, 0:w]
        m = (((xx - w / 2) / (w * 0.38)) ** 2 + ((yy - h / 2) / (h * 0.42)) ** 2 < 1).astype(np.uint8) * 255
    return np.asarray(Image.fromarray(m).resize(img.size, Image.NEAREST))



TAG_STYLE = {
    "clean": "bright", "fresh": "bright", "airy": "bright",
    "luxurious": "premium", "dramatic": "premium", "elegant": "premium",
    "warm": "warm", "cozy": "warm", "natural": "warm", "artisan": "warm",
    "futuristic": "tech", "sporty": "tech", "metallic": "tech", "energetic": "tech",
    "playful": "bright", "oriental": "guochao", "festive": "guochao",
    "minimal": "minimal", "sculptural": "minimal", "calm": "minimal",
}

STYLE_KEYWORDS = [
    ("premium", ["dark", "luxury", "luxurious", "elegant", "premium", "moody", "sophisticated",
                 "cinematic", "dramatic", "opulent", "high-end", "black", "gold"]),
    ("bright", ["bright", "clean", "fresh", "airy", "light", "pure", "white", "soft", "clear",
                "luminous", "transparent", "gentle", "hygienic"]),
    ("warm", ["warm", "cozy", "cosy", "natural", "earthy", "homey", "rustic", "artisan", "wood",
              "organic", "homemade", "heartwarming", "appetizing"]),
    ("tech", ["tech", "technological", "futuristic", "modern", "metallic", "sleek", "digital",
              "sporty", "athletic", "bold", "energetic", "dynamic", "mechanical", "precision"]),
    ("guochao", ["chinese", "oriental", "festive", "traditional", "heritage", "ceremonial",
                 "auspicious", "red", "lacquer", "antique"]),
    ("minimal", ["minimal", "minimalist", "simple", "sculptural", "quiet", "monochrome",
                 "zen", "calm", "understated", "restrained", "blank"]),
]

CATEGORY_PRIOR = {
    "beauty": ["bright", "warm"], "food": ["warm", "guochao"], "fashion": ["premium", "minimal"],
    "tech": ["tech", "premium"], "home": ["warm", "minimal"], "jewelry": ["premium", "guochao"],
    "baby": ["bright", "warm"], "tea": ["guochao", "warm"],
}

COLOR_STYLE = {
    "guochao": ["red", "brick red", "wine red", "burgundy", "gold", "brass", "mustard"],
    "premium": ["black", "charcoal", "graphite", "gold", "burgundy", "wine red", "navy", "plum"],
    "bright": ["ivory white", "warm white", "pearl grey", "powder blue", "blush pink",
               "mint", "sky blue", "lavender", "butter yellow", "peach"],
    "warm": ["walnut", "camel", "terracotta", "copper", "sand", "beige", "cream", "olive"],
    "tech": ["silver", "cobalt", "slate grey", "cool grey", "teal"],
    "minimal": ["pearl grey", "ivory white", "cool grey", "slate grey", "champagne"],
}

def recommend_styles(colors, mood, category):
    """读图结果（气质标签 + 主色）→ 确定性的氛围推荐，避免模型每次给不一样。"""
    if isinstance(mood, (list, tuple)):
        tags = [str(x).strip().lower() for x in mood]
        t = " ".join(tags)
        tag_score = {k: 0.0 for k in STYLE_PRESETS}
        for tag in tags:
            sid = TAG_STYLE.get(tag)
            if sid:
                tag_score[sid] += 2.2
    else:
        t = (mood or "").lower()
        tag_score = {k: 0.0 for k in STYLE_PRESETS}
    score = {k: 0.0 for k in STYLE_PRESETS}
    hits = {k: [] for k in STYLE_PRESETS}

    for sid, kws in STYLE_KEYWORDS:
        for k in kws:
            if k in t:
                score[sid] += 1.6
                hits[sid].append(k)
                break

    prior = CATEGORY_PRIOR.get(category or "", [])
    if prior:
        score[prior[0]] += 1.7
        if len(prior) > 1:
            score[prior[1]] += 0.8

    names = [c["name"] for c in (colors or [])]
    for sid, cs in COLOR_STYLE.items():
        for c in names[:3]:
            if c in cs:
                score[sid] += 0.9
                hits[sid].append(c)

    ranked = sorted(score.items(), key=lambda kv: -kv[1])
    top = [sid for sid, sc in ranked if sc > 0][:2]
    if not top:
        top = prior[:2] or ["bright", "minimal"]
    reason_bits = []
    if hits[top[0]]:
        reason_bits.append("、".join(hits[top[0]][:2]))
    if names[:2]:
        reason_bits.append("主色 " + "/".join(names[:2]))
    reason = "；".join(reason_bits) or "按品类气质"
    return top, reason


# 按品类/气质给「场景风格」，避免背景跟商品气质不搭
SCENE_STYLE = {
    "fashion": "深灰混凝土墙面、磨砂金属板、细金属格栅、顶部轨道射灯",
    "tech":    "冷白灯带、拉丝金属板、半透明亚克力、竖向灯组",
    "beauty":  "奶白墙面、圆弧造型、软包或纱帘、柔和均匀光",
    "food":    "木饰面板、陶土质感墙、暖光、木格栅",
    "home":    "浅色木饰面、亚麻织物墙面、暖光",
    "jewelry": "深色哑光墙面、金属线条、聚光射灯",
    "baby":    "浅色墙面、圆角造型、柔和光",
    "tea":     "深木色格栅、暖黄光",
}

BOOTH_PALETTE = {
    "beauty": ("warm ivory and blush", "soft warm glow"),
    "food": ("warm terracotta and cream", "warm amber glow"),
    "fashion": ("bone white and soft taupe", "neutral white glow"),
    "tech": ("charcoal and deep teal", "cool white glow"),
    "home": ("warm sand and olive", "soft warm glow"),
    "jewelry": ("deep burgundy and brass", "warm amber glow"),
    "baby": ("soft ivory and pale blue", "gentle white glow"),
    "tea": ("dark walnut and cream", "warm lantern glow"),
}


# 按品类给「实景场景」，让背景跟商品用得上（比如清洁用品 → 厨房/阳台）
SCENE_KEYWORDS = [
    (("抹布", "清洁", "洗洁", "厨房纸", "百洁", "海绵", "拖把", "洗碗"), "kitchen_home"),
    (("洗衣", "衣物", "柔顺", "除螨", "皂"), "laundry"),
    (("沐浴", "洗发", "身体乳", "护肤", "洁面", "面膜", "牙膏"), "bath"),
    (("咖啡", "茶", "坚果", "零食", "酱", "米", "油", "锅", "餐具"), "kitchen_food"),
    (("鞋", "包", "衣服", "裤", "裙", "帽", "袜"), "closet"),
    (("手机", "耳机", "充电", "电脑", "相机", "手表", "键鼠"), "studio"),
    (("婴儿", "童", "奶瓶", "纸尿裤", "玩具"), "nursery"),
    (("首饰", "项链", "戒指", "耳环"), "jewelry_room"),
]

SCENE_LIB = {
    "home": [
        "一间明亮的家庭厨房：白色柜门、浅木台面、台面上方暖光灯带，墙上是浅色瓷砖，"
        "身后有开放搁板和挂杆（挂着抹布与清洁刷，不要有商品包装与文字），地面浅灰。",
        "一间带窗的洗衣阳台：洗衣机嵌入柜体、上方吊柜、窗边有晾晒区与几盆绿植，"
        "地面浅色防滑砖，自然光从窗口照入。",
        "一间干净的卫生间一角：浅色墙砖、镜柜、台盆台面、毛巾架挂着素色毛巾，"
        "地面浅灰，灯光柔和均匀。",
        "一家日用百货店铺的货架区：三四层浅木层板，层板下有暖光灯带，"
        "层板上摆放折叠整齐的素色织物与收纳筐（无包装文字），地面浅色水泥。",
    ],
    "food": [
        "一间家用厨房的操作区：浅木台面、白色柜门、台面上方的灯带，背后是浅色瓷砖墙，"
        "一侧有开放式调料架（瓶中不放商品包装），地面浅木地板。",
        "一家小型食品店的陈列区：木质货架、暖光灯带、几层素色纸盒与玻璃罐，地面浅色。",
        "一张靠窗的木质餐桌旁：白色墙面、纱帘、窗外绿意虚化，桌面铺素色桌布。",
    ],
    "beauty": [
        "一间柔光的梳妆区：米白墙面、化妆镜带灯圈、浅木梳妆台、旁边一束干花，地面浅色。",
        "一间浴室梳妆角：浅色墙砖、镜柜、白色台面、几瓶素色瓶罐（无标签），灯光柔和。",
        "一间带纱帘的卧室一角：米色墙面、窗帘透光、床尾一处浅木矮柜，氛围温柔。",
    ],
    "tech": [
        "一间极简工作室：深灰墙面、拉丝金属条、一张浅色工作台，顶部线性灯带，地面深色。",
        "一间数码体验店的展示墙：哑光深色背板、嵌入式灯带、悬浮展示台（不放商品），地面深灰。",
    ],
    "fashion": [
        "一间衣帽间：浅木衣柜、挂衣区挂着素色衣架、试衣镜、暖光灯带，地面浅色地板。",
        "一家服饰店的陈列区：木质货架与挂杆、叠放整齐的素色衣物、暖光射灯，地面浅灰。",
        "一间带沙发的休息区：米色布艺沙发、落地灯、纱帘，地面浅木地板。",
    ],
    "jewelry": [
        "一间高级珠宝陈列室：深色墙面、黄铜线条、聚光灯打在小展台上（展台空置），地面深色。",
    ],
    "baby": [
        "一间儿童房一角：浅色墙面、圆角矮柜、素色地毯、玩具收纳筐，光线柔和。",
    ],
    "tea": [
        "一间东方茶室：木质格栅、素色茶席、竹帘、暖黄光，地面深色木地板。",
    ],
    "kitchen_home": [
        "一间普通家庭的厨房：仿木纹橱柜、白色瓷砖墙、抽油烟机、台面上放着水壶和几个碗，"
        "墙上挂着围裙和抹布、台面边一只塑料收纳筐，暖黄吸顶灯。",
        "一间带洗衣机的阳台：洗衣机靠墙放着、上方一块木板搁着洗衣液，晾衣杆挂着毛巾，"
        "角落几个纸箱和拖把，地面浅色砖。",
        "一间家里的卫生间：白瓷砖墙、一面普通镜子、陶瓷台盆、毛巾架挂着花毛巾，"
        "台面上摆着几瓶洗护（无标签），顶部一盏暖白灯。",
    ],
    "laundry": [
        "一间洗衣房：洗衣机 + 烘干机叠放、浅木台面、上方吊柜、几瓶素色洗衣液（无标签），地面浅灰。",
        "一间带晾晒的阳台：晾衣杆、浅色窗帘、几盆绿植、地面浅色砖。",
    ],
    "bath": [
        "一间浴室梳妆台：浅色墙砖、带灯圈的化妆镜、白色台面、素色瓶罐（无标签），柔光。",
        "一间带浴缸的浴室：浅色石材墙面、浴缸边缘、素色毛巾、暖光，地面浅灰。",
    ],
    "kitchen_food": [
        "一间家用厨房操作区：仿木台面、白色柜门、后方瓷砖墙、一侧调料架，"
        "台面上摆着水壶、砧板和一袋没拆的零食，暖黄顶灯。",
        "一张靠窗木质餐桌：白色墙、纱帘、窗外绿意虚化，桌面铺素色桌布。",
        "一家小型食品店陈列区：木质货架、暖光灯带、素色纸盒与玻璃罐，地面浅色。",
    ],
    "closet": [
        "一间卧室的角落：简易布衣柜、折叠衣架挂着衣服、地上两双鞋和一个纸箱、"
        "床头一盏台灯，木纹地板贴。",
        "一家服饰店陈列区：木质挂杆与层板、叠放素色衣物、暖光射灯，地面浅灰。",
        "一间带沙发的休息区：米色布艺沙发、落地灯、纱帘，地面浅木地板。",
    ],
    "studio": [
        "一间小家电/数码小店的柜台：木质柜台、玻璃展示柜里摆着几台小设备（无品牌标识）、"
        "墙上挂着空白的价目板，头顶两根日光灯管。",
        "一间数码体验店展示墙：哑光深色背板、嵌入式灯带、空置悬浮展台，地面深灰。",
    ],
    "nursery": [
        "一间儿童房一角：浅色墙面、圆角矮柜、素色地毯、玩具收纳筐，光线柔和。",
    ],
    "jewelry_room": [
        "一间高级珠宝陈列室：深色墙面、黄铜线条、聚光灯打空置展台，地面深色。",
    ],
}


SPATIAL_NOTE = (
    "空间感：这是一个真实房间/小店的一角，能看到两面墙的交线，以及天花板与地面的交接。"
    "镜头在胸口高度、距背景约 2 米、手机广角（约 27mm），视角平视不仰不俯。"
    "画面上部约 18% 是天花板（含一盏灯或灯管），下部约 22% 是地面（能站人的空地）；"
    "家具按真实尺寸：台面高约 85cm、柜门宽约 60cm、凳子座高约 45cm、货架每层间距约 40cm。"
    "画面左右都必须有家具或杂物，不要把两侧留空。"
)

REAL_TONE = (
    "这是手机随手拍的真实照片：轻微噪点、白平衡偏暖或偏冷、亮度偏高略过曝、"
    "四角略暗、边缘轻微发虚，不要专业摄影棚的干净感，不要 3D 渲染感。\n"
    "生活痕迹要有：塑料凳、旧风扇、纸箱、收纳筐、挂着的抹布或围裙这类日常杂物。\n"
    "画面里绝对没有人、没有手、没有身体部位；"
    "不要任何文字、字母、数字、logo、水印；"
    "不要可辨认的商品包装，货架上只放成捆的布料或空白纸盒。"
)


def scenes_for(analysis):
    """按商品名/品类挑场景库；商品名命中关键词优先。"""
    name = str(analysis.get("name") or "") + " " + str(analysis.get("category") or "")
    for kws, key in SCENE_KEYWORDS:
        if any(k in name for k in kws):
            return SCENE_LIB.get(key) or []
    cat = analysis.get("category") or "home"
    return SCENE_LIB.get(cat) or SCENE_LIB.get("home") or []

# 只保留“实测能画对”的墙面做法，避免模型套用固定套路
BOOTH_ARCHETYPES = [
    "两块不同颜色的哑光板材斜切拼接，斜线从左下到右上，接缝处一条细金属条。",
    "整面由竖向细木格栅组成，格栅之间一条细灯缝，通到画面两侧。",
    "上方三分之一是一条连续的横向灯带（发光条），下方是一整面纯色墙，墙面平整无纹理。",
    "墙面上下分色：下半截是深色哑光饰面，上半截是浅色，分界处一条细灯带。",
    "整面白墙，墙上挂 2-3 幅无文字的素色画框（不同尺寸、错落排布），墙脚一条洗地灯带。",
    "墙面上排列一组方形发光灯箱（3 行 4 列），灯箱之间为暗色墙面。",
    "整面浅色墙，正中贴一块拱形色块（平面贴在墙上），拱形边缘一圈细灯线。",
    "整面纯色墙，正中一个直径约占画面宽度 40% 的圆形发光环，环内柔和渐变。",
]


# 同一套原型也要拉开差异：材质 / 光 / 构图 / 景别
BOOTH_TREATMENTS = [
    ("浅色木饰面 + 米白涂料", "暖白顶光，柔和均匀", "左侧置物，右侧留空", "中景，画面下缘到地面"),
    ("微水泥 + 深色金属条", "冷白侧光，明暗对比强", "右侧置物，左侧留空", "广角，能看到天花"),
    ("洞石 + 布艺软包", "黄昏暖光，斜射", "两侧对称置物", "近景，只到腰部高度"),
    ("烤漆面板 + 拉丝金属", "夜间灯带为主光，环境偏暗", "居中对称，无侧置物", "中景"),
    ("原木格栅 + 亚麻织物", "自然日光从侧窗来", "左侧高柜、右侧矮柜", "广角"),
    ("哑光石材 + 黄铜线条", "顶部射灯打光斑", "单侧大面积置物", "近景"),
]


def build_booth_prompt(analysis, category, host_side="center", aspect="portrait", brief=None,
                       arch_index=None, treat_index=None, scene_index=None):
    """平面背景墙（正对镜头、无纵深），结构第一句就说清楚。"""
    pal, glow = BOOTH_PALETTE.get(category, BOOTH_PALETTE["home"])
    # 有商品配色就优先跟随商品（取前 2 个主要色），避免"背景跟商品没关系"
    try:
        cols = [c.get("name") for c in (analysis.get("colors") or []) if c.get("name")][:2]
        if len(cols) >= 2:
            pal = (f"light neutral base (ivory or soft grey), with {cols[0]} and {cols[1]} "
                   "used only as small accents — lamp lines, one colour block or a metal strip; "
                   "keep saturation low")
        elif cols:
            pal = (f"light neutral base with {cols[0]} used only as small accents; keep saturation low")
    except Exception:
        pass
    orient = "竖屏 9:16" if aspect == "portrait" else "横屏 16:9"
    import hashlib as _h
    if arch_index is None:
        _seed = (str(analysis.get("name") or "") + str(category) + orient)
        arch_index = int(_h.md5(_seed.encode()).hexdigest(), 16) % len(BOOTH_ARCHETYPES)
    scenes = scenes_for(analysis)
    use_scene = None
    if scenes and scene_index is not None:
        use_scene = scenes[scene_index % len(scenes)]
    arch = use_scene or BOOTH_ARCHETYPES[arch_index % len(BOOTH_ARCHETYPES)]
    mat, light, comp_side, shot = BOOTH_TREATMENTS[(treat_index if treat_index is not None else arch_index)
                                                  % len(BOOTH_TREATMENTS)]
    comp = {
        "center": "中间留出干净区域，不要放家具。",
        "left": "左侧三分之一留空，不放家具。",
        "right": "右侧三分之一留空，不放家具。",
    }.get(host_side, "")
    extra = ""
    if brief and brief.get("layout"):
        extra = "补充要求：" + brief["layout"] + " "
    parts = [
        f"生成一张电商直播间的背景图，{orient}，正面平视。",
        (f"主体是这个房间的一角：{arch}" if use_scene else f"主体就是一面背景墙，做法是：{arch}"),
        f"材质与灯光的风格倾向：{SCENE_STYLE.get(category, SCENE_STYLE['home'])}。",
    ]
    if use_scene:
        parts.append(SPATIAL_NOTE)
        parts.append(REAL_TONE)
    else:
        parts.append(f"这一张的材质：{mat}；灯光：{light}；构图：{comp_side}；景别：{shot}。")
    parts += [
        "这是一张平面背景：墙与画面平行、正对镜头，没有纵深、没有走廊、没有侧墙收缩、"
        "没有地面透视；画面底部只留约 8% 的地面作为过渡。",
        f"配色 {pal}；灯光 {glow}；{comp}{extra}",
        "禁止：画面中出现任何文字、字母、数字（包括本提示词里的任何词语，一律不要画出来）；"
        "任何人物、人脸、手、模特、假人；任何 logo、水印；"
        "任何摄影器材（灯架、柔光箱、三脚架、线缆）；任何商品、货架上的货、纸箱；"
        "走廊透视、房间纵深、家具倒影。",
    ]
    return "\n".join(parts)


def build_prompt(analysis, category, style="premium", host_side="center", aspect="portrait",
                 scene_mode="booth", brief=None, arch_index=None, treat_index=None,
                 scene_index=None):
    cat = CATEGORIES.get(category, CATEGORIES["tech"])
    style_label, style_desc = STYLE_PRESETS.get(style, STYLE_PRESETS["premium"])
    pal = palette_phrase(analysis["colors"], cat["palette_bias"])

    if host_side == "center":
        comp = ("The middle third of the frame is a completely clear standing area from the floor to the ceiling, "
                "sized for a standing person; no table, shelf, counter or prop intrudes into it, "
                "all set dressing is pushed to the left and right sides.")
    elif host_side == "left":
        comp = ("The left third of the frame is a completely clear standing area from the floor to the ceiling, "
                "sized for a standing person; no table, shelf, counter or prop intrudes into it, "
                "the set dressing is built up on the right side.")
    else:
        comp = ("The right third of the frame is a completely clear standing area from the floor to the ceiling, "
                "sized for a standing person; no table, shelf, counter or prop intrudes into it, "
                "the set dressing is built up on the left side.")

    if aspect == "landscape":
        canvas = ("Empty live-streaming room set, horizontal 16:9 interior photograph, camera at presenter chest height, "
                  "medium-wide shot showing the set from floor to ceiling. ")
        comp_note = ("The backdrop and set dressing continue across the whole width behind the presenter's area; "
                     "there is no blank white wall and no empty corner.")
    else:
        canvas = ("Empty live-streaming room set, vertical 9:16 interior photograph, camera at presenter chest height, "
                  "wide shot showing the full set from floor to ceiling. ")
        comp_note = ""
    if scene_mode == "booth":
        return (build_booth_prompt(analysis, category, host_side, aspect, brief,
                                   arch_index=arch_index, treat_index=treat_index,
                                   scene_index=scene_index),
                (STYLE_PRESETS.get(style) or STYLE_PRESETS["premium"])[0])

    extra_mood = (analysis.get("mood_ai") or "").strip()
    mood_line = f"Product character: {extra_mood}. " if extra_mood else ""
    prompt = (
        canvas +
        mood_line +
        f"Set design: {cat['set']}. "
        f"The colour story is {pal}, matching the brand identity of a {cat['label_en']} product line. "
        f"Key materials: {cat['materials']}. "
        f"Lighting: {cat['lighting']}. "
        f"Overall mood: {cat['mood']}, {style_desc}. "
        f"{comp} {comp_note} "
        "A soft transition line between the back wall and the floor. Nothing hangs from the ceiling. "
        "Every piece of furniture rests on the floor or is fixed flat to the wall; nothing floats in mid-air. "
        "The set is completely empty: no people, no presenter, no merchandise, no product on display, "
        "no shelves full of goods, no text, no logos, no watermark, no price tags. "
        "Photorealistic interior photography, 24mm lens, natural perspective, physically plausible shadows, "
        "fine detail in materials, subtle film grain, high dynamic range, professional set lighting."
    )
    return prompt, style_label


if __name__ == "__main__":
    import sys
    a = analyze_image(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "tech")
    print(json.dumps(a, ensure_ascii=False, indent=1))
    print(build_prompt(a, a["category"], "premium")[0])
