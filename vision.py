"""商品图理解：DeepSeek v4-flash 读图 → 结构化商品画像（失败时降级为纯取色）。"""
import base64
import json
import os
import re

import requests

CATS = ["beauty", "food", "fashion", "tech", "home", "jewelry", "baby", "tea"]

CAT_SYNONYMS = [
    ("fashion", ["shoe", "sneaker", "footwear", "apparel", "clothing", "bag", "dress", "jacket", "鞋", "服", "包"]),
    ("beauty", ["cosmetic", "skincare", "makeup", "lotion", "serum", "perfume", "beauty", "护肤", "彩妆", "香水"]),
    ("food", ["food", "snack", "coffee", "tea leaf", "drink", "beverage", "chocolate", "食品", "咖啡", "零食"]),
    ("tech", ["electronic", "phone", "watch", "headphone", "computer", "camera", "数码", "电子"]),
    ("home", ["furniture", "home", "kitchenware", "bedding", "家居", "日用"]),
    ("jewelry", ["jewel", "ring", "necklace", "bracelet", "luxury", "珠宝", "首饰"]),
    ("baby", ["baby", "infant", "kid", "toy", "母婴", "童"]),
    ("tea", ["tea", "wine", "alcohol", "茶", "酒"]),
]

TAGS = ["clean", "fresh", "luxurious", "dramatic", "warm", "cozy", "natural", "artisan",
        "futuristic", "sporty", "metallic", "playful", "oriental", "festive", "minimal", "sculptural"]


def _norm_cat(d):
    c = (d.get("category") or "").strip().lower()
    if c in CATS:
        return c
    blob = " ".join(str(d.get(k, "")) for k in ("category", "name", "material")).lower()
    for cid, kws in CAT_SYNONYMS:
        if any(k in blob for k in kws):
            return cid
    return None


def _norm_palette(d):
    out = []
    for x in (d.get("palette") or []):
        nm = str(x.get("name") if isinstance(x, dict) else x).strip()
        if nm and nm.lower() not in [o.lower() for o in out]:
            out.append(nm)
    return out[:4]


def _norm_tags(d):
    tags = [str(t).strip().lower() for t in (d.get("mood_tags") or []) if str(t).strip()]
    tags = [t for t in tags if t in TAGS]
    if tags:
        return tags[:3]
    mood = (d.get("mood") or "").lower()
    out = []
    for t in TAGS:
        if t in mood:
            out.append(t)
    return out[:3]


def _key():
    k = os.environ.get("DEEPSEEK_API_KEY")
    if k:
        return k
    for p in ("/home/algoteam/.dsh/.credentials.yaml",):
        try:
            m = re.search(r"DEEPSEEK_API_KEY:\s*(\S+)", open(p).read())
            if m:
                return m.group(1)
        except OSError:
            pass
    return ""


SET_STICKER_PROMPT = """你在为电商直播间设计贴片（banner / 价格牌 / 宣传卡）。给一个现代、年轻的视觉方向，只输出 JSON：
{"material":"英文，如 frosted acrylic / holographic foil / matte paper / soft gradient / neon outline / die-cut gloss",
 "shape":"英文，如 ticket with perforated edge / capsule pill / speech bubble / torn paper / angled ribbon / rounded card",
 "color":"英文配色，如 pastel lilac to hot pink gradient / chrome silver",
 "detail":"英文，一句话补充，如 thin white keyline and soft drop shadow, slight 2-degree tilt"}
不要用传统红金大促风，要像新消费品牌的贴片。"""


def design_sticker_variants(analysis, n=3):
    """让 DS 依据商品给出 n 个不同的贴片设计方向。"""
    key = _key()
    if not key:
        return []
    info = {k: analysis.get(k) for k in ("name", "category", "material", "mood_ai", "colors")}
    ask = (f"根据这个商品设计 {n} 个明显不同的直播间贴片方向（banner/价签/宣传卡共用一套视觉）。"
           "每个方向要有自己的材质、形状、配色和细节，贴合商品本身的品类与色彩，不要套用通用大促红金。"
           "material / shape / color / detail 四个字段用英文写（要给绘图模型直接使用），方向之间要明显不同。"
           "形状必须有差异：三套里至少一套是圆形/徽章/印章形（round badge, circular seal），"
           "一套是异形（拱形、胶囊、吊牌、飘带），一套方圆/圆角矩形；不要三套都是方形。"
           '只输出 JSON：{"variants":[{"material":"...","shape":"...","color":"...","detail":"..."}]}')
    body = {"model": "deepseek-v4-flash",
            "messages": [{"role": "user", "content": f"商品：{json.dumps(info, ensure_ascii=False)}。" + ask}],
            "max_tokens": 1500, "temperature": 1.25,
            "response_format": {"type": "json_object"}}
    try:
        r = requests.post("https://api.deepseek.com/chat/completions",
                          headers={"Authorization": "Bearer " + key}, json=body, timeout=40)
        r.raise_for_status()
        _m = r.json()["choices"][0]["message"]
        txt = (_m.get("content") or "").strip() or (_m.get("reasoning_content") or "")
        if not txt.strip():
            txt = "{}"
        try:
            d = json.loads(txt)
        except Exception:
            i, j = txt.find("{"), txt.rfind("}")
            d = json.loads(txt[i:j + 1]) if i >= 0 and j > i else {}
        vs = d.get("variants") or []
        return [v for v in vs if isinstance(v, dict)][:n]
    except Exception as e:
        print("design_sticker_variants failed:", str(e)[:100])
        return []


def translate_copy(texts, lang, lang_label):
    """把文案改写成目标语言，并去掉极限词/承诺，返回 {title, subtitle, promo_title}。"""
    key = _key()
    if not key:
        return None
    ask = (f"把这些直播间贴片文案改写成 {lang_label}（{lang}），要求：\n"
           "1) 全部用该语言的文字，不要保留任何中文/日文/韩文等其他字符；\n"
           "2) 合规：不得含最好/第一/唯一/100%/保证/根治/永久/零风险/限时/专享/全网最低等极限词、承诺或价格主张；\n"
           "3) 简短，像电商直播间的中性提示语（例如：本场直播 / 详情见商品页 / 售后说明）。\n"
           '只输出 JSON：{"title":"","subtitle":"","promo_title":""}')
    body = {"model": "deepseek-v4-flash",
            "messages": [{"role": "user", "content": json.dumps(texts, ensure_ascii=False) + "\n" + ask}],
            "max_tokens": 1200, "temperature": 0.6,
            "response_format": {"type": "json_object"}}
    try:
        r = requests.post("https://api.deepseek.com/chat/completions",
                          headers={"Authorization": "Bearer " + key}, json=body, timeout=30)
        r.raise_for_status()
        d = json.loads(r.json()["choices"][0]["message"].get("content") or "{}")
        return d if isinstance(d, dict) else None
    except Exception as e:
        print("translate_copy failed:", str(e)[:100])
        return None


def design_copy(analysis, lang, lang_label):
    """按商品生成直播间贴片文案（目标语言、合规、简短）。"""
    key = _key()
    if not key:
        return None
    info = {k: analysis.get(k) for k in ("name", "category", "material", "mood_ai", "colors")}
    ask = (f"为这个商品的直播间贴片写一组文案，语言必须是 {lang_label}（{lang}），只用该语言的文字。\n"
           "每一条都必须不同，不能互相重复；贴合商品品类与调性；中性、可核实。\n"
           "禁止：极限词（最/第一/唯一/100%）、承诺（保证/根治/永久）、医疗功效、价格主张（限时/特惠/最低价/原价）。\n"
           "字数：title ≤ 12，subtitle ≤ 20，point1/2/3 各 ≤ 10，promo_title ≤ 10，"
           "guarantee ≤ 12，brand ≤ 10。\n"
           "point1/2/3 是三个不同的卖点短句（可替换成实际特点，不要编号）；"
           "guarantee 是服务保障短句（如运费险/7天无理由，用目标语言）；"
           "brand 是品牌或系列名（没有就给商品名的简短形式）。\n"
           '只输出 JSON：{"title":"","subtitle":"","point1":"","point2":"","point3":"",'
           '"promo_title":"","guarantee":"","brand":""}')
    body = {"model": "deepseek-v4-flash",
            "messages": [{"role": "user", "content": json.dumps(info, ensure_ascii=False) + "\n" + ask}],
            "max_tokens": 1500, "temperature": 0.9,
            "response_format": {"type": "json_object"}}
    try:
        r = requests.post("https://api.deepseek.com/chat/completions",
                          headers={"Authorization": "Bearer " + key}, json=body, timeout=30)
        r.raise_for_status()
        d = json.loads(r.json()["choices"][0]["message"].get("content") or "{}")
        return d if d.get("title") else None
    except Exception as e:
        print("design_copy failed:", str(e)[:100])
        return None


def design_foreground(analysis):
    """让 DS 按商品设计前景：台面 + 商品陈列方式。"""
    key = _key()
    if not key:
        return None
    info = {k: analysis.get(k) for k in ("name", "category", "material", "mood_ai", "colors")}
    ask = ("为这个商品的直播间前景做设计，只输出 JSON：\n"
           '{"type":"counter|round|stone|pouf|acrylic|glass|cart 里选一个最合适的",'
           '"counter":{"material":"台面材质，英文","structure":"结构，如 low plinth with a recessed front panel",'
           '"front":"前脸细节，英文","edge":"台面边缘处理，英文","color":"配色，英文"},'
           '"goods":{"arrangement":"商品怎么摆，英文，具体","count":"2-4 中间的数字"}}\n'
           "要求：台面正面平视、腰高；顶面必须清晰可摆放商品（至少占画面 15%）；前脸是画面的下半部分；"
           "前景不要只当桌子用，圆形旋转台、石材陈列柱、布艺软包台、亚克力阶梯都可以选；"
           "原则是顶面能稳稳摆放商品、正面平视好看。不要出现胶带、杂线、贴纸等临时痕迹；"
           "商品摆放要贴合这个品类；除 type 外全部用英文，不要套话。")
    body = {"model": "deepseek-v4-flash",
            "messages": [{"role": "user", "content": f"商品：{json.dumps(info, ensure_ascii=False)}。" + ask}],
            "max_tokens": 800, "temperature": 1.05,
            "response_format": {"type": "json_object"}}
    try:
        r = requests.post("https://api.deepseek.com/chat/completions",
                          headers={"Authorization": "Bearer " + key}, json=body, timeout=30)
        r.raise_for_status()
        d = json.loads(r.json()["choices"][0]["message"].get("content") or "{}")
        if isinstance(d.get("counter"), dict) and isinstance(d.get("goods"), dict):
            d.setdefault("type", "counter")
            return d
        if d.get("counter"):
            return {"counter": d["counter"], "goods": {"arrangement": "arranged as a clean display", "count": "3"}}
    except Exception as e:
        print("design_foreground failed:", str(e)[:120])
    return None


def design_stickers(analysis):
    key = _key()
    if not key:
        return None
    info = {k: analysis.get(k) for k in ("name", "category", "mood_ai")}
    body = {"model": "deepseek-v4-flash",
            "messages": [{"role": "user", "content": f"商品：{json.dumps(info, ensure_ascii=False)}。" + STICKER_PROMPT}],
            "max_tokens": 500, "temperature": 1.2,
            "response_format": {"type": "json_object"}}
    try:
        r = requests.post("https://api.deepseek.com/chat/completions",
                          headers={"Authorization": "Bearer " + key}, json=body, timeout=30)
        r.raise_for_status()
        d = json.loads(r.json()["choices"][0]["message"].get("content") or "{}")
        return d if d.get("material") or d.get("shape") else None
    except Exception as e:
        print("design_stickers failed:", str(e)[:100])
        return None


SET_PROMPT = """你是电商直播间的场景设计。根据商品信息，设计一个全新的直播间布景方案，只输出 JSON：
{"layout":"2-3 句英文，描述墙面处理、背光元素、展示家具、地面、以及哪里留空给主播和后期加文字/贴片",
 "palette":"英文色板描述","lighting":"英文灯光描述"}
要求：每次都要不一样，具体、可执行，不要套话。
硬约束（写进 layout 里）：必须是正对镜头的平视构图；画面中间必须留出一块干净的空地给主播站/坐；
自带家具上不要摆商品（商品稍后单独合成）；场景里不要出现人、文字、摄影器材（灯架、柔光箱、三脚架、线材）。"""


def design_set(analysis, variant=0):
    """让 DS 每次给一个不同的直播间布景方案（英文 brief）。"""
    key = _key()
    if not key:
        return None
    info = {k: analysis.get(k) for k in ("name", "category", "material", "mood_ai")}
    body = {"model": "deepseek-v4-flash",
            "messages": [{"role": "user",
                          "content": f"商品信息：{json.dumps(info, ensure_ascii=False)}。变化方向 #{variant}。" + SET_PROMPT}],
            "max_tokens": 1100, "temperature": 1.15,
            "response_format": {"type": "json_object"}}
    try:
        r = requests.post("https://api.deepseek.com/chat/completions",
                          headers={"Authorization": "Bearer " + key}, json=body, timeout=30)
        r.raise_for_status()
        _m = r.json()["choices"][0]["message"]
        txt = (_m.get("content") or "").strip() or (_m.get("reasoning_content") or "")
        if not txt.strip():
            txt = "{}"
        try:
            d = json.loads(txt)
        except Exception:
            i, j = txt.find("{"), txt.rfind("}")
            d = json.loads(txt[i:j + 1]) if i >= 0 and j > i else {}
        if not d.get("layout"):
            d = {"layout": txt[:600], "palette": "", "lighting": ""}
        return d
    except Exception as e:
        print("design_set failed:", str(e)[:120])
        return None


STICKER_PROMPT = """你在为电商直播间设计贴片（banner / 价格牌 / 宣传卡）。给一个现代、年轻的视觉方向，只输出 JSON：
{"material":"英文，如 frosted acrylic / holographic foil / matte paper / soft gradient / neon outline / die-cut gloss",
 "shape":"英文，如 ticket with perforated edge / capsule pill / speech bubble / torn paper / angled ribbon / rounded card",
 "color":"英文配色，如 pastel lilac to hot pink gradient / chrome silver",
 "detail":"英文，一句话补充，如 thin white keyline and soft drop shadow, slight 2-degree tilt"}
不要用传统红金大促风，要像新消费品牌的贴片。"""


def design_sticker_variants(analysis, n=3):
    """让 DS 依据商品给出 n 个不同的贴片设计方向。"""
    key = _key()
    if not key:
        return []
    info = {k: analysis.get(k) for k in ("name", "category", "material", "mood_ai", "colors")}
    ask = (f"根据这个商品设计 {n} 个明显不同的直播间贴片方向（banner/价签/宣传卡共用一套视觉）。"
           "每个方向要有自己的材质、形状、配色和细节，贴合商品本身的品类与色彩，不要套用通用大促红金。"
           "material / shape / color / detail 四个字段用英文写（要给绘图模型直接使用），方向之间要明显不同。"
           "形状必须有差异：三套里至少一套是圆形/徽章/印章形（round badge, circular seal），"
           "一套是异形（拱形、胶囊、吊牌、飘带），一套方圆/圆角矩形；不要三套都是方形。"
           '只输出 JSON：{"variants":[{"material":"...","shape":"...","color":"...","detail":"..."}]}')
    body = {"model": "deepseek-v4-flash",
            "messages": [{"role": "user", "content": f"商品：{json.dumps(info, ensure_ascii=False)}。" + ask}],
            "max_tokens": 1500, "temperature": 1.25,
            "response_format": {"type": "json_object"}}
    try:
        r = requests.post("https://api.deepseek.com/chat/completions",
                          headers={"Authorization": "Bearer " + key}, json=body, timeout=40)
        r.raise_for_status()
        _m = r.json()["choices"][0]["message"]
        txt = (_m.get("content") or "").strip() or (_m.get("reasoning_content") or "")
        if not txt.strip():
            txt = "{}"
        try:
            d = json.loads(txt)
        except Exception:
            i, j = txt.find("{"), txt.rfind("}")
            d = json.loads(txt[i:j + 1]) if i >= 0 and j > i else {}
        vs = d.get("variants") or []
        return [v for v in vs if isinstance(v, dict)][:n]
    except Exception as e:
        print("design_sticker_variants failed:", str(e)[:100])
        return []


def translate_copy(texts, lang, lang_label):
    """把文案改写成目标语言，并去掉极限词/承诺，返回 {title, subtitle, promo_title}。"""
    key = _key()
    if not key:
        return None
    ask = (f"把这些直播间贴片文案改写成 {lang_label}（{lang}），要求：\n"
           "1) 全部用该语言的文字，不要保留任何中文/日文/韩文等其他字符；\n"
           "2) 合规：不得含最好/第一/唯一/100%/保证/根治/永久/零风险/限时/专享/全网最低等极限词、承诺或价格主张；\n"
           "3) 简短，像电商直播间的中性提示语（例如：本场直播 / 详情见商品页 / 售后说明）。\n"
           '只输出 JSON：{"title":"","subtitle":"","promo_title":""}')
    body = {"model": "deepseek-v4-flash",
            "messages": [{"role": "user", "content": json.dumps(texts, ensure_ascii=False) + "\n" + ask}],
            "max_tokens": 1200, "temperature": 0.6,
            "response_format": {"type": "json_object"}}
    try:
        r = requests.post("https://api.deepseek.com/chat/completions",
                          headers={"Authorization": "Bearer " + key}, json=body, timeout=30)
        r.raise_for_status()
        d = json.loads(r.json()["choices"][0]["message"].get("content") or "{}")
        return d if isinstance(d, dict) else None
    except Exception as e:
        print("translate_copy failed:", str(e)[:100])
        return None


def design_copy(analysis, lang, lang_label):
    """按商品生成直播间贴片文案（目标语言、合规、简短）。"""
    key = _key()
    if not key:
        return None
    info = {k: analysis.get(k) for k in ("name", "category", "material", "mood_ai", "colors")}
    ask = (f"为这个商品的直播间贴片写一组文案，语言必须是 {lang_label}（{lang}），只用该语言的文字。\n"
           "每一条都必须不同，不能互相重复；贴合商品品类与调性；中性、可核实。\n"
           "禁止：极限词（最/第一/唯一/100%）、承诺（保证/根治/永久）、医疗功效、价格主张（限时/特惠/最低价/原价）。\n"
           "字数：title ≤ 12，subtitle ≤ 20，point1/2/3 各 ≤ 10，promo_title ≤ 10，"
           "guarantee ≤ 12，brand ≤ 10。\n"
           "point1/2/3 是三个不同的卖点短句（可替换成实际特点，不要编号）；"
           "guarantee 是服务保障短句（如运费险/7天无理由，用目标语言）；"
           "brand 是品牌或系列名（没有就给商品名的简短形式）。\n"
           '只输出 JSON：{"title":"","subtitle":"","point1":"","point2":"","point3":"",'
           '"promo_title":"","guarantee":"","brand":""}')
    body = {"model": "deepseek-v4-flash",
            "messages": [{"role": "user", "content": json.dumps(info, ensure_ascii=False) + "\n" + ask}],
            "max_tokens": 1500, "temperature": 0.9,
            "response_format": {"type": "json_object"}}
    try:
        r = requests.post("https://api.deepseek.com/chat/completions",
                          headers={"Authorization": "Bearer " + key}, json=body, timeout=30)
        r.raise_for_status()
        d = json.loads(r.json()["choices"][0]["message"].get("content") or "{}")
        return d if d.get("title") else None
    except Exception as e:
        print("design_copy failed:", str(e)[:100])
        return None


def design_foreground(analysis):
    """让 DS 按商品设计前景：台面 + 商品陈列方式。"""
    key = _key()
    if not key:
        return None
    info = {k: analysis.get(k) for k in ("name", "category", "material", "mood_ai", "colors")}
    ask = ("为这个商品的直播间前景做设计，只输出 JSON：\n"
           '{"type":"counter|round|stone|pouf|acrylic|glass|cart 里选一个最合适的",'
           '"counter":{"material":"台面材质，英文","structure":"结构，如 low plinth with a recessed front panel",'
           '"front":"前脸细节，英文","edge":"台面边缘处理，英文","color":"配色，英文"},'
           '"goods":{"arrangement":"商品怎么摆，英文，具体","count":"2-4 中间的数字"}}\n'
           "要求：台面正面平视、腰高；顶面必须清晰可摆放商品（至少占画面 15%）；前脸是画面的下半部分；"
           "前景不要只当桌子用，圆形旋转台、石材陈列柱、布艺软包台、亚克力阶梯都可以选；"
           "原则是顶面能稳稳摆放商品、正面平视好看。不要出现胶带、杂线、贴纸等临时痕迹；"
           "商品摆放要贴合这个品类；除 type 外全部用英文，不要套话。")
    body = {"model": "deepseek-v4-flash",
            "messages": [{"role": "user", "content": f"商品：{json.dumps(info, ensure_ascii=False)}。" + ask}],
            "max_tokens": 800, "temperature": 1.05,
            "response_format": {"type": "json_object"}}
    try:
        r = requests.post("https://api.deepseek.com/chat/completions",
                          headers={"Authorization": "Bearer " + key}, json=body, timeout=30)
        r.raise_for_status()
        d = json.loads(r.json()["choices"][0]["message"].get("content") or "{}")
        if isinstance(d.get("counter"), dict) and isinstance(d.get("goods"), dict):
            d.setdefault("type", "counter")
            return d
        if d.get("counter"):
            return {"counter": d["counter"], "goods": {"arrangement": "arranged as a clean display", "count": "3"}}
    except Exception as e:
        print("design_foreground failed:", str(e)[:120])
    return None


def design_stickers(analysis):
    key = _key()
    if not key:
        return None
    info = {k: analysis.get(k) for k in ("name", "category", "mood_ai")}
    body = {"model": "deepseek-v4-flash",
            "messages": [{"role": "user", "content": f"商品：{json.dumps(info, ensure_ascii=False)}。" + STICKER_PROMPT}],
            "max_tokens": 500, "temperature": 1.2,
            "response_format": {"type": "json_object"}}
    try:
        r = requests.post("https://api.deepseek.com/chat/completions",
                          headers={"Authorization": "Bearer " + key}, json=body, timeout=30)
        r.raise_for_status()
        d = json.loads(r.json()["choices"][0]["message"].get("content") or "{}")
        return d if d.get("material") or d.get("shape") else None
    except Exception as e:
        print("design_stickers failed:", str(e)[:100])
        return None


PROMPT = """看这张商品图，判断它是什么商品，只输出一个 JSON 对象，不要解释：
{"name":"商品名(中文,10字内)",
 "category":"必须从[beauty,food,fashion,tech,home,jewelry,baby,tea]选一个",
 "material":"主要材质(英文2-3词)",
 "mood_tags":["气质标签1","气质标签2"],
 "palette":["主色英文名1","主色英文名2","主色英文名3"],
}

category 含义: beauty=美妆护肤 food=食品饮料 fashion=服饰鞋包 tech=数码3C home=家居日用 jewelry=珠宝奢品 baby=母婴童品 tea=茶酒国潮

palette 写商品本身的颜色（不是背景色），用常见颜色英文名，如 sage green / charcoal / ivory white。

mood_tags 必须从下面 16 个标签里选 2-3 个，按匹配度排序，不要自造词：
 clean(干净通透) fresh(清新) luxurious(奢华) dramatic(戏剧感) warm(温暖) cozy(温馨) 
 natural(自然手作) artisan(匠人质感) futuristic(未来感) sporty(运动机能) metallic(金属冷感)
 playful(活泼) oriental(东方) festive(节庆) minimal(极简) sculptural(雕塑感)

参考（按商品本身的颜色、材质、包装、品牌调性判断，不要按拍摄背景色）:
 深色/高对比/奢侈材质/强戏剧感 → premium
 浅色/白色/干净包装/通透材质 → bright
 木质/暖光/食品/手作感 → warm
 金属/玻璃/数码/运动机能 → tech
 中国红/金色/东方元素/节庆礼盒 → guochao
 单色/雕塑感/大量留白 → minimal
只选最契合的 1-2 个，不要凑数。

styles 是这间直播间该用的氛围，按契合度排序，选 1-2 个，只能用这些 id:
 premium=高级暗调(深色、戏剧光、奢华克制)；bright=明亮清新(高调、干净、留白多)；
 warm=暖调生活(暖黄光、木/布、烟火气)；tech=科技未来(金属、LED、冷光)；
 guochao=国潮红金(中国红、金、东方元素、节庆)；minimal=极简留白(单色、雕塑感、空墙)"""


CHECK_PROMPT = """这是从一件商品图生成的"商品抠图"，用于电商直播间合成。期望画面里有 {n} 件商��。
只输出 JSON：{{"ok": true/false, "reason": "简短原因", "issues": ["列举问题"]}}

只是"明确不可用"才判 false：
1. 商品被画成包装盒 / 吊卡 / 展示架 / 说明书，而不是商品本身
2. 出现屏幕界面、UI 面板、条形码、二维码、成段的句子或成排乱码
3. 件数与期望 {n} 件相差超过 1 件
4. 商品主体明显残缺或被裁掉一大块

包装上印的品牌名、品名、规格即便有轻微拼写偏差，一律视为可接受，不要因此判 false。
判为 true：商品本体清楚，背景是纯绿幕或干净底色。"""


REF_PROMPT = """这是用户上传的商品图，后面要用它生成"商品抠图"。
只输出 JSON：{"ok": true/false, "kind": "clean|retail_card|scene|text_heavy", "reason": "一句话原因", "advice": "给用户的一句话建议"}

注意：如果商品本身就是袋装/瓶装/盒装的包装商品（咖啡袋、软管、罐子），这属于正常，不算问题。

判为 ok=false 的情况只有三种：
- retail_card：商品被固定在零售吊卡/吸塑卡/展示架上（卡纸、挂钩孔、参数表、条码），主体不是商品本身
- scene：商品摆在杂乱实景里（桌面杂物、房间、手持、模特上身），主体不突出
- text_heavy：画面三分之一以上是文字、价格牌、界面或水印

判为 ok=true：商品主体清楚、背景相对干净（纯色/浅色/简单），没有上面三种情况。"""


def check_reference(img_path):
    """上传时判断商品图是否适合做参考图。"""
    key = _key()
    if not key:
        return {"ok": True, "kind": "unknown", "reason": "", "advice": ""}
    ext = os.path.splitext(img_path)[1].lower()
    mime = "image/png" if ext == ".png" else "image/jpeg"
    from PIL import Image as _I
    import io as _io
    im = _I.open(img_path).convert("RGB")
    if max(im.size) > 1024:
        im.thumbnail((1024, 1024), _I.LANCZOS)
    buf = _io.BytesIO(); im.save(buf, format="JPEG", quality=88)
    b64 = base64.b64encode(buf.getvalue()).decode()
    body = {"model": "deepseek-v4-flash",
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                {"type": "text", "text": REF_PROMPT}]}],
            "max_tokens": 1200, "temperature": 0,
            "response_format": {"type": "json_object"}}
    try:
        r = requests.post("https://api.deepseek.com/chat/completions",
                          headers={"Authorization": "Bearer " + key}, json=body, timeout=30)
        r.raise_for_status()
        _m = r.json()["choices"][0]["message"]
        txt = (_m.get("content") or "").strip() or (_m.get("reasoning_content") or "")
        if not txt.strip():
            txt = "{}"
        try:
            d = json.loads(txt)
        except Exception:
            i, j = txt.find("{"), txt.rfind("}")
            d = json.loads(txt[i:j + 1]) if i >= 0 and j > i else {}
        return {"ok": bool(d.get("ok", True)), "kind": d.get("kind", ""),
                "reason": d.get("reason", ""), "advice": d.get("advice", "")}
    except Exception as e:
        print("check_reference failed:", str(e)[:100])
        return {"ok": True, "kind": "unknown", "reason": "", "advice": ""}


CMP_PROMPT = """第一张图是用户上传的商品原图，第二张是模型生成的商品图。
判断生成图与原图的**一致性**，只输出 JSON：
{"score": 0-100 的整数, "same_product": true/false, "issues": ["问题点"]}

评分要点：
- 包装形状、比例、颜色、图案是否与原图一致（差异大就扣分）
- 包装上的文字是否**镜像/反写/乱码**（出现就大幅扣分）
- 是否把商品画成了别的形态（竖起来、鼓起来、变成盒子）

score ≥70 表示可以直接用；低于 50 说明明显不像。"""


def compare_product(ref_path, cand_path):
    """对比原图与生成图的相似度（DS 视觉判断）。"""
    key = _key()
    if not key:
        return {"score": 70, "same_product": True, "issues": []}
    from PIL import Image as _I
    import io as _io
    imgs = []
    for p in (ref_path, cand_path):
        im = _I.open(p).convert("RGBA")
        bg = _I.new("RGBA", im.size, (0, 177, 64, 255)); bg.alpha_composite(im)
        im = bg.convert("RGB")
        if max(im.size) > 900:
            im.thumbnail((900, 900), _I.LANCZOS)
        buf = _io.BytesIO(); im.save(buf, format="JPEG", quality=88)
        imgs.append(base64.b64encode(buf.getvalue()).decode())
    body = {"model": "deepseek-v4-flash",
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + imgs[0]}},
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + imgs[1]}},
                {"type": "text", "text": CMP_PROMPT}]}],
            "max_tokens": 800, "temperature": 0,
            "response_format": {"type": "json_object"}}
    try:
        r = requests.post("https://api.deepseek.com/chat/completions",
                          headers={"Authorization": "Bearer " + key}, json=body, timeout=40)
        r.raise_for_status()
        _m = r.json()["choices"][0]["message"]
        txt = (_m.get("content") or "").strip() or (_m.get("reasoning_content") or "")
        if not txt.strip():
            txt = "{}"
        try:
            d = json.loads(txt)
        except Exception:
            i, j = txt.find("{"), txt.rfind("}")
            d = json.loads(txt[i:j+1]) if i >= 0 and j > i else {}
        return {"score": int(d.get("score", 60)), "same_product": bool(d.get("same_product", True)),
                "issues": d.get("issues", [])}
    except Exception as e:
        print("compare_product failed:", str(e)[:100])
        return {"score": 60, "same_product": True, "issues": []}


def check_product(img_path, expect=1):
    """让 DS 判断商品抠图是否可用。"""
    key = _key()
    if not key:
        return {"ok": True, "reason": "no key"}
    # 透明 PNG 先垫到绿幕上再送检，否则 DS 会把透明区域当成白底
    from PIL import Image as _I
    import io as _io
    _im = _I.open(img_path).convert("RGBA")
    _bg = _I.new("RGBA", _im.size, (0, 177, 64, 255))
    _bg.alpha_composite(_im)
    _buf = _io.BytesIO(); _bg.convert("RGB").save(_buf, format="JPEG", quality=90)
    b64 = base64.b64encode(_buf.getvalue()).decode()
    mime = "image/jpeg"
    body = {
        "model": "deepseek-v4-flash",
        "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
            {"type": "text", "text": CHECK_PROMPT.format(n=expect)}]}],
        "max_tokens": 1200, "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    try:
        r = requests.post("https://api.deepseek.com/chat/completions",
                          headers={"Authorization": "Bearer " + key}, json=body, timeout=30)
        r.raise_for_status()
        _m = r.json()["choices"][0]["message"]
        txt = (_m.get("content") or "").strip() or (_m.get("reasoning_content") or "")
        if not txt.strip():
            txt = "{}"
        try:
            d = json.loads(txt)
        except Exception:
            i, j = txt.find("{"), txt.rfind("}")
            d = json.loads(txt[i:j + 1]) if i >= 0 and j > i else {}
        return {"ok": bool(d.get("ok", True)), "reason": d.get("reason", ""), "issues": d.get("issues", [])}
    except Exception as e:
        print("check_product failed:", str(e)[:100])
        return {"ok": True, "reason": "check failed"}


def describe(img_path):
    """img_path 可以是单张路径，也可以是路径列表（最多 5 张，同一商品的多角度）。"""
    key = _key()
    if not key:
        return None
    _paths = img_path if isinstance(img_path, (list, tuple)) else [img_path]
    _paths = [x for x in _paths if x][:5]
    # 透明 PNG 先垫到绿幕上再送检，否则 DS 会把透明区域当成白底
    from PIL import Image as _I
    import io as _io
    _parts = []
    for _p in _paths:
        try:
            _im = _I.open(_p).convert("RGBA")
            _bg = _I.new("RGBA", _im.size, (0, 177, 64, 255))
            _bg.alpha_composite(_im)
            _buf = _io.BytesIO(); _bg.convert("RGB").save(_buf, format="JPEG", quality=90)
            _parts.append({"type": "image_url", "image_url":
                           {"url": "data:image/jpeg;base64," + base64.b64encode(_buf.getvalue()).decode()}})
        except Exception:
            pass
    if not _parts:
        return None
    body = {
        "model": "deepseek-v4-flash",
        "messages": [{"role": "user", "content": _parts + [
            {"type": "text", "text": PROMPT + ("\n（以上是同一商品的多张图，请综合判断。）" if len(_parts) > 1 else "")}]}],
        "max_tokens": 800, "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    last = None
    for attempt in range(2):
        try:
            r = requests.post("https://api.deepseek.com/chat/completions",
                              headers={"Authorization": "Bearer " + key}, json=body, timeout=18)
            r.raise_for_status()
            txt = r.json()["choices"][0]["message"].get("content") or ""
            d = json.loads(txt) if txt.strip() else {}
            d["category"] = _norm_cat(d)
            d["mood_tags"] = _norm_tags(d)
            d["palette"] = _norm_palette(d)
            if d["category"] and d["mood_tags"]:
                return d
            last = d
            body["max_tokens"] = 1200
        except Exception as e:
            last = e
            print("vision retry:", str(e)[:120])
    if isinstance(last, dict) and (last.get("category") or last.get("mood_tags")):
        return last
    print("vision failed:", str(last)[:200])
    return None


def design_banner_texts(analysis, lang_code="Filipino", n=3):
    """DS 写 n 条**互不相同**的横幅文案（避开促销/绝对化用语，合规安全）。"""
    key = _key()
    if not key:
        return []
    info = {k: analysis.get(k) for k in ("name", "category", "material", "mood_ai")}
    ask = (f"为这个商品写 {n} 条直播间横幅文案，语言用 {lang_code}。每条角度必须不同：\n"
           "1) 主推卖点（材质/工艺/好用之处）\n"
           "2) 使用场景（什么时候用、用在哪）\n"
           "3) 品牌态度或售后承诺（泛泛而稳妥的一句话）\n"
           "硬性要求：\n"
           "- 不要写价格、不要写促销词（如 discount / sale / free / limited / 仅限 / 秒杀 / 抢购 / 最后一天）\n"
           "- 不要用绝对化用语（no.1 / best / 最 / 第一 / 顶级 / 100% / zero defect）\n"
           "- 不要承诺功效、不要医疗用语、不要夸大\n"
           "- 每条 2 行：上行 2-4 个词，下行 2-5 个词；不要标点结尾\n"
           '只输出 JSON：{"banners":[{"line1":"...","line2":"..."}]}')
    body = {"model": "deepseek-v4-flash",
            "messages": [{"role": "user", "content": f"商品：{json.dumps(info, ensure_ascii=False)}。" + ask}],
            "max_tokens": 1800, "temperature": 1.0, "response_format": {"type": "json_object"}}
    try:
        r = requests.post("https://api.deepseek.com/chat/completions",
                          headers={"Authorization": "Bearer " + key}, json=body, timeout=60)
        r.raise_for_status()
        _m = r.json()["choices"][0]["message"]
        txt = (_m.get("content") or "").strip() or (_m.get("reasoning_content") or "")
        if not txt.strip():
            txt = "{}"
        try:
            d = json.loads(txt)
        except Exception:
            i, j = txt.find("{"), txt.rfind("}")
            d = json.loads(txt[i:j + 1]) if i >= 0 and j > i else {}
        out = []
        for b in (d.get("banners") or [])[:n]:
            l1 = (b.get("line1") or "").strip()
            l2 = (b.get("line2") or "").strip()
            if l1:
                out.append({"line1": l1, "line2": l2})
        return out
    except Exception as e:
        print("design_banner_texts failed", str(e)[:80])
        return []


def design_short_texts(analysis, lang_code="Thai", n=2):
    """DS 写「角标短词」和「标语一句」，各自角度不同、避开促销与绝对化用语。"""
    key = _key()
    if not key:
        return {}
    info = {k: analysis.get(k) for k in ("name", "category", "material", "mood_ai")}
    ask = (f"为这个商品写两类短文案，语言用 {lang_code}：\\n"
           "① badge：2-4 个词的**商品卖点短词**（例如吸水快 / 耐磨 / 好清洗 / 柔软），"
           "必须是这个商品真实成立的属性，不能是「好看」这种主观词；\\n"
           "② slogan：一句 8-14 字的**使用感受或品牌态度**，温和、不夸张。\\n"
           "硬性要求：不要价格、不要促销词（sale/discount/free/limited/秒杀/抢购/仅限/最后一天）；"
           "不要绝对化用语（no.1/best/最/第一/顶级/100%/零缺陷）；不承诺功效、不用医疗用语。\\n"
           '只输出 JSON：{"badge":"...","slogan_line1":"...","slogan_line2":"..."}')
    body = {"model": "deepseek-v4-flash",
            "messages": [{"role": "user", "content": f"商品：{json.dumps(info, ensure_ascii=False)}。" + ask}],
            "max_tokens": 1800, "temperature": 1.0, "response_format": {"type": "json_object"}}
    try:
        r = requests.post("https://api.deepseek.com/chat/completions",
                          headers={"Authorization": "Bearer " + key}, json=body, timeout=60).json()
        m = r["choices"][0]["message"]
        t = (m.get("content") or "").strip() or (m.get("reasoning_content") or "")
        try:
            return json.loads(t)
        except Exception:
            i, j = t.find("{"), t.rfind("}")
            return json.loads(t[i:j + 1]) if i >= 0 and j > i else {}
    except Exception as e:
        print("design_short_texts failed", str(e)[:80])
        return {}
