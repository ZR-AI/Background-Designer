"""按商品规划两层前景：承托层（base）+ 商品陈列层（goods），都出绿幕再抠成透明 PNG。

每层有多个形态原型，按品类 / 气质 / 颜色挑，不是固定一张桌子。
"""
import hashlib

# ---------------------------------------------------------------- 承托层
BASE_MAT = {
    "beauty": ["white honed stone", "pale travertine", "frosted acrylic"],
    "food": ["warm oak wood", "dark walnut", "woven rattan"],
    "fashion": ["pale limewashed wood", "brushed steel", "linen-covered"],
    "tech": ["dark brushed metal", "black stone", "matte lacquer"],
    "home": ["light oak wood", "terracotta ceramic", "woven rattan"],
    "jewelry": ["black marble", "polished brass", "velvet-covered"],
    "baby": ["pale birch wood", "painted white wood", "soft cotton-covered"],
    "tea": ["dark walnut", "stone", "lacquered wood"],
}

# 承托层：先定好"好看的材质组合"，再按品类挑，避免随机组合出丑东西
COMBOS = {
    "travertine_walnut": dict(
        top="thick honed travertine with visible pores and a satin sheen",
        front="solid walnut with visible grain",
        trim="a thin brushed-brass trim line under the counter edge"),
    "white_stone_fluted": dict(
        top="white honed stone with a soft matte finish",
        front="fluted plaster with fine vertical ribs",
        trim="a recessed shadow gap under the counter edge"),
    "dark_slats": dict(
        top="black stone with subtle veining",
        front="narrow walnut slats with dark gaps between them",
        trim="a slim brass edge"),
    "terrazzo_oak": dict(
        top="pale terrazzo with fine aggregate",
        front="pale oak with visible grain and mitred edges",
        trim="a brass toe-kick line"),
    "marble_metal": dict(
        top="grey marble with soft veining",
        front="brushed stainless steel panels",
        trim="a shadow gap"),
    "limewash_panel": dict(
        top="limewashed plaster with a chalky texture",
        front="oak panels with recessed seams",
        trim="a warm brass strip"),
    "acrylic_glow": dict(
        top="white stone with a glossy edge",
        front="frosted acrylic panels with a warm LED glow behind them",
        trim="an aluminium edge"),
}

BASE_WIDTH = {k: 1.15 for k in COMBOS}

# 品类偏好（按调性排，不是随机）
BASE_BY_CAT = {
    "beauty": ["white_stone_fluted", "acrylic_glow", "marble_metal"],
    "food": ["travertine_walnut", "terrazzo_oak", "limewash_panel"],
    "fashion": ["limewash_panel", "marble_metal", "terrazzo_oak"],
    "tech": ["marble_metal", "dark_slats", "acrylic_glow"],
    "home": ["terrazzo_oak", "limewash_panel", "travertine_walnut"],
    "jewelry": ["dark_slats", "marble_metal", "travertine_walnut"],
    "baby": ["limewash_panel", "white_stone_fluted", "terrazzo_oak"],
    "tea": ["travertine_walnut", "dark_slats", "limewash_panel"],
}

# ---------------------------------------------------------------- 商品层
GOODS_STYLE = {
    "hero": "one hero product standing at the front, slightly larger, with a few smaller companions behind it",
    "fan": "a fan-shaped arrangement of the products, all standing upright and overlapping slightly",
    "gift": "the products packed into an open gift box with tissue paper and a ribbon",
    "tower": "a stacked tower of the products, balanced and slightly offset",
    "basket": "the products gathered in a shallow basket with a folded cloth",
    "row": "a neat row of the products standing side by side",
    "spill": "the products tumbling across an invisible surface with petals and scattered leaves around them",
}

CAT_GOODS = {
    "beauty": "unbranded skincare packaging: frosted glass bottles, matte tubes and cream jars",
    "food": "unbranded food packaging: kraft boxes, glass jars and stand-up pouches",
    "fashion": "unbranded apparel display: folded garments, a shoe box and a canvas tote",
    "tech": "unbranded tech packaging: matte boxes, a small device and an aluminium cylinder",
    "home": "unbranded homeware: a ceramic mug, folded towels and a small vase",
    "jewelry": "unbranded jewelry packaging: small velvet boxes, a tray and a silk pouch",
    "baby": "unbranded baby products: a bottle, a folded blanket and a soft toy",
    "tea": "unbranded tea packaging: tin canisters, a ceramic cup and a paper bag",
}


def _pick(options, key):
    h = int(hashlib.md5(key.encode()).hexdigest(), 16)
    return options[h % len(options)]


def _colors(a, n=2):
    names = [c["name"] for c in (a.get("colors") or [])][:n]
    return " and ".join(names) if names else "neutral tones"


TABLE_ARCHETYPES = [
    ("台面用整块浅色石材，前沿做圆润倒角；桌体是竖向细格栅 + 一道金属分隔条。"),
    ("台面用深色木饰面，前沿包一圈细金属边；桌体是横向长条拼缝的哑光饰面。"),
    ("台面是与桌体同色的微水泥一体成型，边缘只留一道细缝；桌体底部内收。"),
    ("台面用浅色人字拼木饰面，前沿做 45 度切角；桌体是两扇对开的门板，中缝留黑缝。"),
    ("台面用洞石，保留自然孔洞纹理；桌体是整块洞石立面，竖向对拼两道缝。"),
    ("台面用细腻的哑光树脂，颜色与桌体同色系；桌体是整体成型的圆角柜体，正面无分缝。"),
    ("台面用深色哑光岩板，表面无光泽；桌体是圆弧转角的整体柜体，正面无分缝。"),
]


FG_TYPES = {
    "counter": "一张长方形的直播展示台（薄台面 + 完整立面）",
    "round":   "一个圆形旋转展示台（圆柱底座 + 略宽的圆台面 + 细金属包边）",
    "stone":   "一根浅色石材陈列柱（顶面平整、四角微倒角、腰高）",
    "pouf":    "一张低矮的布艺软包陈列台（绒面、顶面平整、边长约一米二）",
    "acrylic": "一组透明亚克力阶梯展示架（2–3 层、边缘磨砂、极简）",
    "glass":   "一个玻璃展示盒（方形清玻璃 + 浅色石材底座、内部中空）",
    "cart":    "一台极简金属置物推车（两层薄金属托盘 + 细金属框架、顶面平整）",
}


def _counter_prompt(desc, color, empty_note="", fg_type="counter", arch=""):
    """高级质感的直播展示台提示词（只用“桌子”这一种形态）。"""
    return (
        "生成一张电商直播间前景桌台的抠图素材（纯绿幕），后续叠加到布景上。\n"
        f"核心：一张有高级质感的直播展示桌，正面朝向镜头，配色 {color}，材质与结构：{desc}。\n"
        f"造型要点（按此执行）：{arch}\n"
        "质感要求（重点）：\n"
        "1) 台面薄（3–5cm），顶面清晰可见，占画面上部约 15–20%；"
        "顶面是真实材质——石材有细纹，木饰面有清晰木纹；"
        "**表面必须哑光（matte），不要高光斑、不要镜面反射、不要反光带**；\n"
        "2) 台面前沿做细节：倒角或圆润封边，金属包边可选；沿口只用柔和的明暗过渡，"
        "**不要一条亮反光线**；\n"
        "3) 桌体立面有层次：格栅、竖向凹槽、拼缝、或石材对拼，不要一整块白板；"
        "台面与桌体之间留一道细窄阴影缝；\n"
        "4) 桌体底部略内收，形成悬浮感；不要桌腿、不要落地；\n"
        "5) 灯光：左前方大面积柔光，整体均匀、低反差；桌面和立面都是柔和渐变，"
        "**不出现高光点、不出现环境反射**；\n"
        "6) 相机与桌面同高略高，正视图：台面前沿完全水平，左右两侧边缘完全垂直，"
        "不要斜角、不要梯形、不要三点透视、不要仰视或俯视的倾斜感；\n"
        "7) 整体像品牌快闪店/旗舰店里的陈列桌，克制、贵、不花哨。\n"
        f"{empty_note}"
        "背景：纯绿幕 #00b140，均匀无渐变、无地面、无落地投影。\n"
        "禁止：桌腿、地面、人物、手、文字、logo、水印、商品与道具；斜拍或三分之四侧；"
        "台面梯形变形；材质是纯色色块、塑料感、廉价木纹贴纸感；"
        "**任何高光反射、镜面反射、反光带、灯光倒影**。"
    )


def plan_from_brief(a, brief):
    """用 DS 给的前景方案生成 (base_id, goods_id, base_prompt, goods_prompt)。"""
    import hashlib as _h
    c = brief.get("counter") or {}
    fg_type = brief.get("type") or c.get("type") or "counter"
    _seed = str(a.get("name") or "") + str(a.get("category") or "")
    _arch = TABLE_ARCHETYPES[int(_h.md5(_seed.encode()).hexdigest(), 16) % len(TABLE_ARCHETYPES)]
    desc = ", ".join([str(c.get(k)) for k in ("material", "structure", "front", "edge") if c.get(k)])
    color = c.get("color") or _colors(a)
    base = _counter_prompt(desc or "a stone-top counter with a panelled front", color,
                           fg_type=fg_type, arch=_arch)
    return "ds_" + str(abs(hash(desc)) % 9999), "ds_goods", base, ""


def plan(a, seed_key=""):
    """返回 (base_id, goods_id, base_prompt, goods_prompt)。"""
    cat = a.get("category") or "home"
    key = (seed_key or "") + cat + str(a.get("name") or "")
    base_id = _pick(BASE_BY_CAT.get(cat, list(COMBOS)), key + "base")
    goods_id = _pick(list(GOODS_STYLE), key + "goods")
    combo = COMBOS[base_id]
    base_desc = f"a counter with a {combo['top']} top, a {combo['front']} front, and {combo['trim']}"
    base = _counter_prompt(base_desc, _colors(a))
    goods = ""
    return base_id, goods_id, base, goods


if __name__ == "__main__":
    a = {"category": "food", "name": "拼配咖啡豆",
         "colors": [{"name": "ivory white"}, {"name": "charcoal"}]}
    for k in ("", "x", "y", "z"):
        print(plan(a, k)[:2])
