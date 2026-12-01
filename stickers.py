"""三类贴片：顶部横幅 / 到手价牌 / 通用合规宣传卡。

贴片本身由模型生成（绿幕 → 透明 PNG，空白无字），文字由代码绘制，支持多语言。
"""
import os
import threading

import chroma
import rh_h3
import sticker_fonts

FB = sticker_fonts.script_font("cjk")[0]
FR = sticker_fonts.script_font("cjk", regular=True)[0]

PROMPTS = {
    "banner": ("生成一张电商贴片底板（纯绿幕抠图），后续由程序在上面写字。\n"
               "核心：一块空白的横幅牌，圆角矩形，配色 {pal}，边缘一圈细金线。\n"
               "画面：正对镜头，无透视，边缘清晰，表面哑光带轻微高光。\n"
               "背景：纯绿幕 #00b140，均匀无渐变。\n"
               "禁止：任何文字、字母、数字、图标、logo、水印；斜放或透视。"),
    "price": ("生成一张电商价签底板（纯绿幕抠图），后续由程序在上面写字。\n"
              "核心：一块空白的价签牌，圆角标签形状，配色 {pal}，边缘一圈细金线。\n"
              "画面：正对镜头，边缘清晰，表面哑光。\n"
              "背景：纯绿幕 #00b140，均匀无渐变。\n"
              "禁止：任何文字、数字、图标、logo、水印；斜放或透视。"),
    "promo": ("生成一张电商宣传卡底板（纯绿幕抠图），后续由程序在上面写字。\n"
              "核心：一张空白的宣传卡，圆角矩形，配色 {pal}，细金线边框。\n"
              "画面：正对镜头，边缘清晰，表面哑光。\n"
              "背景：纯绿幕 #00b140，均匀无渐变。\n"
              "禁止：任何文字、字母、图标、logo、水印；斜放或透视。"),
}

SIZES = {"banner": (1536, 512), "price": (1024, 640), "promo": (1024, 640)}


PALETTES = {
    "food": ["warm terracotta and gold", "olive green and cream", "rust orange and beige"],
    "beauty": ["soft rose and cream", "sage green and ivory", "dusty blue and pearl"],
    "tech": ["deep navy and silver", "charcoal and mint", "cool grey and cyan"],
    "fashion": ["ivory and warm brass", "dusty pink and stone", "off-white and navy"],
    "jewelry": ["deep burgundy and gold", "emerald and champagne", "black and pearl"],
    "home": ["olive and sand", "clay and off-white", "grey-blue and linen"],
    "baby": ["pale blue and cream", "mint and butter", "soft lilac and white"],
    "tea": ["dark walnut and brass", "sage and kraft", "forest green and cream"],
}


def palette_for(category, seed=None):
    import random as _r
    pool = PALETTES.get(category) or ["warm red and gold", "deep teal and cream",
                                      "charcoal and silver", "dusty rose and ivory"]
    if seed is None:
        return pool[0]
    return _r.Random(str(seed)).choice(pool)


def generate(pid, category, out_dir):
    """生成三张贴片（透明 PNG），返回 {kind: path}。"""
    os.makedirs(out_dir, exist_ok=True)
    out = {}
    pal = palette_for(category)

    def one(kind, seed):
        raw = os.path.join(out_dir, f"{pid}_st_{kind}_raw.png")
        fin = os.path.join(out_dir, f"{pid}_st_{kind}.png")
        if os.path.exists(fin):
            out[kind] = fin
            return
        w, h = SIZES[kind]
        try:
            rh_h3.run(PROMPTS[kind].format(pal=pal), raw, width=w, height=h, seed=seed, verbose=False, retries=4)
            im, _ = chroma.key_green(raw, fin)
            out[kind] = fin
        except Exception as e:
            print("sticker fail", kind, str(e)[:120])

    th = [threading.Thread(target=one, args=(k, 7100 + i * 13)) for i, k in enumerate(PROMPTS)]
    [t.start() for t in th]
    [t.join() for t in th]
    return out


def _font(size, bold=True, path=None):
    from PIL import ImageFont
    return ImageFont.truetype(path or (FB if bold else FR), max(10, int(size)))


def _fit(draw, text, max_w, size, bold=True, path=None):
    f = _font(size, bold, path)
    while draw.textlength(text, font=f) > max_w and size > 12:
        size *= 0.94
        f = _font(size, bold, path)
    return f


def render(img, paths, texts):
    """贴三张空白贴片并写字。texts: title/subtitle/price/price_label/promo_title/promo_sub"""
    from PIL import Image, ImageDraw
    base = img.convert("RGBA")
    W, H = base.size
    d = ImageDraw.Draw(base)

    fpath = texts.get("font")
    rtl = bool(texts.get("rtl"))

    def put(kind, w_ratio, x_ratio, y_ratio):
        p = paths.get(kind)
        if not p or not os.path.exists(p):
            return None
        im = Image.open(p).convert("RGBA")
        w = int(W * w_ratio)
        h = int(im.height * w / im.width)
        im = im.resize((w, h), Image.LANCZOS)
        x, y = int(W * x_ratio), int(H * y_ratio)
        base.alpha_composite(im, (x, y))
        return (x, y, w, h)

    b = put("banner", 0.84, 0.08, 0.022)
    if b:
        x, y, w, h = b
        t = texts.get("title", "")
        if t:
            f = _fit(d, t, w * 0.86, h * 0.42, path=fpath)
            tw = d.textlength(t, font=f)
            d.text((x + (w - tw) / 2, y + h * 0.14), t, font=f, fill=(255, 255, 255, 255), direction="rtl" if rtl else "ltr")
        sub = texts.get("subtitle", "")
        if sub:
            fs = _fit(d, sub, w * 0.8, h * 0.2, path=fpath)
            sw = d.textlength(sub, font=fs)
            d.text((x + (w - sw) / 2, y + h * 0.60), sub, font=fs, fill=(255, 232, 200, 235), direction="rtl" if rtl else "ltr")

    pr = put("price", 0.30, 0.05, 0.775)
    if pr:
        x, y, w, h = pr
        val = texts.get("price", "")
        if val:
            f = _fit(d, val, w * 0.55, h * 0.44, path=fpath)
            d.text((x + w * 0.12, y + h * 0.16), val, font=f, fill=(255, 236, 186, 255))
        lab = texts.get("price_label", "")
        if lab:
            fl = _fit(d, lab, w * 0.32, h * 0.20, path=fpath)
            d.text((x + w * 0.12, y + h * 0.64), lab, font=fl, fill=(255, 240, 215, 235))

    pm = put("promo", 0.26, 0.68, 0.30)
    if pm:
        x, y, w, h = pm
        t = texts.get("promo_title", "")
        if t:
            f = _fit(d, t, w * 0.78, h * 0.17, path=fpath)
            tw = d.textlength(t, font=f)
            d.text((x + (w - tw) / 2, y + h * 0.28), t, font=f, fill=(255, 248, 235, 255))
        sub = texts.get("promo_sub", "")
        if sub:
            fs = _fit(d, sub, w * 0.78, h * 0.10, bold=False, path=fpath)
            sw = d.textlength(sub, font=fs)
            d.text((x + (w - sw) / 2, y + h * 0.54), sub, font=fs, fill=(255, 238, 210, 220))

    return base.convert("RGB")


LOC_PROMPTS = {
    "banner": ("A wide modern e-commerce promo banner sticker on a flat chroma green background (#00b140). "
               "Style: {style}. Panel in {pal}. "
               "The banner reads exactly: {t1} on the first line, {t2} on the second line, in bold white letters. "
               "Text perfectly spelled, crisp, centred, no other text, no logo. Straight-on, photorealistic render."),
    "price": ("A modern e-commerce price badge sticker on a flat chroma green background (#00b140). "
              "Style: {style}. Tag in {pal}. The badge reads exactly: {t1} large, and {t2} in smaller text below it, "
              "in bold white letters. Text perfectly spelled, centred, no other text. Straight-on."),
    "promo": ("A modern e-commerce promo card sticker on a flat chroma green background (#00b140). "
              "Style: {style}. Card in {pal}. The card reads exactly: {t1} on the first line, {t2} on the second line, in white. "
              "Text perfectly spelled, centred, no other text. Straight-on."),
}


def generate_localized(pid, category, lang, texts, out_dir, style_brief=None, tag=""):
    """按语言生成带文字的贴片（文字由模型直接写）。"""
    import os as _os
    _os.makedirs(out_dir, exist_ok=True)
    pal = palette_for(category)
    sb = style_brief or {}
    style = ", ".join([x for x in (sb.get("material"), sb.get("shape"), sb.get("color"), sb.get("detail")) if x]) \
            or "soft gradient card, thin keyline, soft drop shadow"
    t1 = {"banner": texts.get("title", ""), "price": texts.get("price", ""), "promo": texts.get("promo_title", "")}
    t2 = {"banner": texts.get("subtitle", ""), "price": texts.get("price_label", ""), "promo": texts.get("promo_sub", "")}
    out = {}

    def one(kind, seed):
        fin = _os.path.join(out_dir, f"{pid}_st_{kind}_{lang}{tag}.png")
        if _os.path.exists(fin):
            out[kind] = fin
            return
        raw = _os.path.join(out_dir, f"{pid}_st_{kind}_{lang}{tag}_raw.png")
        w, h = (1536, 640) if kind == "banner" else (1024, 640)
        ok = False
        for attempt in range(3):
            try:
                rh_h3.run(LOC_PROMPTS[kind].format(pal=pal, style=style, t1=t1[kind], t2=t2[kind]), raw,
                          width=w, height=h, seed=seed + attempt * 37, verbose=False, retries=3)
                im, _ = chroma.key_green(raw, fin)
                ar = im.width / max(1, im.height)
                # 横幅应明显偏宽；接近方形说明模型把字放大裁切了，重试
                if kind != "banner" or ar >= 2.0:
                    out[kind] = fin
                    ok = True
                    break
            except Exception as e:
                print("loc sticker retry", kind, str(e)[:80])
        if not ok:
            print("loc sticker give up", kind)

    th = [threading.Thread(target=one, args=(k, 6200 + i * 31)) for i, k in enumerate(LOC_PROMPTS)]
    [t.start() for t in th]
    [t.join() for t in th]
    return out


def paste(img, paths):
    """只贴图，不再画字。"""
    from PIL import Image
    base = img.convert("RGBA")
    W, H = base.size
    # 按目标高度排版，避免横幅压到主播头顶
    # (最大高度, 最大宽度, x, y)
    layout = {"banner": (0.115, 0.86, None, 0.012), "price": (0.105, 0.52, 0.045, None),
              "promo": (0.088, 0.30, "right", 0.30)}
    for kind, (hr, wr, xr, yr) in layout.items():
        p = paths.get(kind)
        if not p or not os.path.exists(p):
            continue
        im = Image.open(p).convert("RGBA")
        h = int(H * hr)
        w = max(1, int(im.width * h / im.height))
        if w > W * wr:                      # 太宽的贴片按宽度收敛，避免被画布裁掉
            w = int(W * wr)
            h = max(1, int(im.height * w / im.width))
        im = im.resize((w, h), Image.LANCZOS)
        if xr == "right":
            x = W - w - int(W * 0.04)
        else:
            x = int(W * xr) if xr is not None else (W - w) // 2
        y = int(H * yr) if yr is not None else int(H * 0.835)
        base.alpha_composite(im, (x, y))
    return base.convert("RGB")


def render_hybrid(img, banner_path, plates, texts, pos=None):
    """横幅用模型生成的带字贴片；价签/宣传卡用空白底板 + 排版文字。"""
    from PIL import Image, ImageDraw
    base = img.convert("RGBA")
    W, H = base.size
    rtl = bool(texts.get("rtl"))
    fp = texts.get("font")

    pos_out = {}
    dx_b, dy_b = (pos or {}).get("banner", (0, 0))
    if banner_path and os.path.exists(banner_path):
        im = Image.open(banner_path).convert("RGBA")
        h = int(H * 0.115)
        w = max(1, int(im.width * h / im.height))
        if w > W * 0.86:
            w = int(W * 0.86); h = max(1, int(im.height * w / im.width))
        im = im.resize((w, h), Image.LANCZOS)
        bx, by = (W - w) // 2 + int(W * dx_b), int(H * 0.012) + int(H * dy_b)
        base.alpha_composite(im, (bx, by))
        pos_out["banner"] = {"x": bx / W, "y": by / H, "w": w / W, "h": h / H}

    d = ImageDraw.Draw(base)

    def plate(kind, hmax, wmax, x, y):
        dx, dy = (pos or {}).get(kind, (0, 0))
        p = plates.get(kind)
        if not p or not os.path.exists(p):
            return None
        im = Image.open(p).convert("RGBA")
        h = int(H * hmax); w = max(1, int(im.width * h / im.height))
        if w > W * wmax:
            w = int(W * wmax); h = max(1, int(im.height * w / im.width))
        im = im.resize((w, h), Image.LANCZOS)
        px = (x if isinstance(x, int) else W - w - int(W * 0.04)) + int(W * dx)
        py = y + int(H * dy)
        base.alpha_composite(im, (px, py))
        pos_out[kind] = {"x": px / W, "y": py / H, "w": w / W, "h": h / H}
        return (px, py, w, h)

    pr = plate("price", 0.085, 0.42, int(W * 0.045), int(H * 0.845))
    if pr:
        x, y, w, h = pr
        val = texts.get("price", "")
        lab = texts.get("price_label", "")
        long_price = not any(ch.isdigit() for ch in val)
        if lab and long_price:
            lab = ""
        if lab:
            f2 = _fit(d, lab, w * 0.45, h * 0.17, path=fp)
            d.text((x + w * 0.11, y + h * 0.14), lab, font=f2,
                   fill=(255, 240, 214, 230), direction="rtl" if rtl else "ltr")
        if long_price:
            f1 = _fit(d, val, w * 0.8, h * 0.3, path=fp)
            tw = d.textlength(val, font=f1)
            d.text((x + (w - tw) / 2, y + h * 0.34), val, font=f1, fill=(255, 252, 240, 255),
                   direction="rtl" if rtl else "ltr")
        else:
            f1 = _fit(d, val, w * 0.6, h * 0.46, path=fp)
            d.text((x + w * 0.09, y + h * 0.36), val, font=f1, fill=(255, 252, 240, 255),
                   direction="rtl" if rtl else "ltr")

    pm = plate("promo", 0.082, 0.26, "right", int(H * 0.31))
    if pm:
        x, y, w, h = pm
        t = texts.get("promo_title", "")
        s = texts.get("promo_sub", "")
        if t:
            f1 = _fit(d, t, w * 0.8, h * 0.2, path=fp)
            tw = d.textlength(t, font=f1)
            d.text((x + (w - tw) / 2, y + h * 0.3), t, font=f1, fill=(255, 252, 245, 255),
                   direction="rtl" if rtl else "ltr")
        if s:
            f2 = _fit(d, s, w * 0.8, h * 0.12, bold=False, path=fp)
            sw = d.textlength(s, font=f2)
            d.text((x + (w - sw) / 2, y + h * 0.58), s, font=f2, fill=(255, 244, 224, 230),
                   direction="rtl" if rtl else "ltr")

    if pos is not None:
        pos.clear(); pos.update(pos_out)
    return base.convert("RGB")


VARIANT_STYLES = [
    "round badge seal with a notched rim and a ribbon tail",
    "arch-shaped plaque with a thin metal rim and a soft inner glow",
    "hanging paper tag with a punched hole and a thin string",
    "ticket shape with perforated edge and two cut corners",
    "ribbon banner with folded tails at both ends",
    "soft matte gradient card, thin white keyline, gentle drop shadow, slight tilt",
    "frosted translucent glass card with a bright inner edge, soft glow",
    "die-cut paper sticker with a white outline and a hard offset shadow",
    "bold flat colour block with a thick contrasting border, no gradient",
    "brushed metal plaque with a subtle vertical light sweep",
    "rounded card with a punch-hole corner and a thin dotted rule",
]


def generate_banners(pid, category, lang, texts, out_dir, n=3, style_briefs=None, on_done=None,
                     deadline=None):
    """并行生成 n 套横幅（不同样式），返回列表 [{style, path}]。"""
    import os as _os
    _os.makedirs(out_dir, exist_ok=True)
    pal = palette_for(category, seed=f"{pid}-{lang}")
    out = []

    points = [texts.get(k) for k in ("point1", "point2", "point3") if (texts.get(k) or "").strip()]

    def one(i):
        item = (style_briefs or VARIANT_STYLES)[i % len(style_briefs or VARIANT_STYLES)]
        if isinstance(item, dict):
            style = ", ".join([str(item.get(k)) for k in ("material", "shape", "color", "detail") if item.get(k)])
            style = style or VARIANT_STYLES[i % len(VARIANT_STYLES)]
            seed_tag = abs(hash(style)) % 5000
            roundy = any(k in str(item.get("shape","")).lower() for k in ("round","circle","circular","badge","seal","arch","tag","capsule","pill"))
        else:
            style, seed_tag = item, i * 97
            roundy = False
        # 每条横幅用不同的卖点文案，避免全站同一句
        line1 = points[i % len(points)] if points else texts['title']
        line2 = texts['title'] if points else texts['subtitle']
        if points and line1 == texts.get('title'):
            line1, line2 = texts['title'], (points[(i + 1) % len(points)])
        fin = _os.path.join(out_dir, f"{pid}_bn_{lang}_{i}.png")
        raw = _os.path.join(out_dir, f"{pid}_bn_{lang}_{i}_raw.png")
        prompt = (
            "生成一张电商直播间的贴片素材（纯绿幕抠图），后续叠加到画面顶部。\n"
            f"核心：一张空的促销横幅牌，形状按这个设计执行——{style}（说圆形就做圆形、说拱形就做拱形，不要默认矩形），"
            f"配色 {pal}。\n"
            "画面：牌面正对镜头，没有透视变形，边缘清晰，柔光从上方打下来，有材质质感。"
            f"牌面文字（上排 / 下排）：{line1} / {line2}\n"
            "白色粗体、居中、完整可读；牌面上只有这两行字，不要画任何说明性文字。\n"
            "背景：纯绿幕 #00b140，均匀无渐变。\n"
            "禁止：任何其他文字、数字、价格标签、徽章、图标、logo、水印；斜放或透视；投影落地。"
        )
        import time as _t
        for a in range(3):
            if deadline and _t.time() > deadline:
                print("banner deadline", i, flush=True)
                break
            try:
                rh_h3.run(prompt, raw, width=1536, height=512, seed=9100 + seed_tag + i * 13 + a * 31,
                          verbose=False, retries=3)
                im, _ = chroma.key_green(raw, fin)
                ar = im.width / max(1, im.height)
                if ar >= 1.8:
                    out.append({"i": i, "style": style, "path": fin})
                    print("banner ok", i, flush=True)
                    if on_done:
                        try: on_done(i, fin)
                        except Exception: pass
                    return
            except Exception as e:
                print("banner retry", i, str(e)[:60], flush=True)
        print("banner fail", i, flush=True)

    th = [threading.Thread(target=one, args=(i,)) for i in range(n)]
    [t.start() for t in th]
    [t.join() for t in th]
    return sorted(out, key=lambda x: x["i"])


SET_PROMPTS = {
    "price": ("生成一张电商价签底板素材（纯绿幕抠图），后续由程序在上面写字。\n"
              "核心：一块空的价签牌，形状按这个设计执行——{style}，配色 {pal}。\n"
              "画面：正对镜头，边缘清晰，表面是干净的哑光材质，可有轻微纹理和高光。\n"
              "背景：纯绿幕 #00b140，均匀无渐变。\n"
              "禁止：任何文字、数字、手写、插画、涂鸦、印章、logo、水印；斜放或透视。"),
    "promo": ("生成一张电商宣传卡底板素材（纯绿幕抠图），后续由程序在上面写字。\n"
              "核心：一张空的宣传卡，形状按这个设计执行——{style}，配色 {pal}。\n"
              "画面：正对镜头，边缘清晰，表面干净，可有轻微纹理。\n"
              "背景：纯绿幕 #00b140，均匀无渐变。\n"
              "禁止：任何文字、数字、手写、插画、涂鸦、印章、logo、水印；斜放或透视。"),
}


def generate_set(pid, category, lang, texts, brief, out_dir, slot=0):
    """按一个设计方向生成三件贴片：横幅(带字) + 价签底板 + 宣传卡底板。"""
    import os as _os
    _os.makedirs(out_dir, exist_ok=True)
    pal = palette_for(category)
    style = ", ".join([str(brief.get(k)) for k in ("material", "shape", "color", "detail") if brief.get(k)]) \
        if isinstance(brief, dict) else str(brief or "")
    style = style or "soft matte gradient card with a thin keyline"
    tag = str(abs(hash(style)) % 9999)
    out = {}

    def banner():
        fin = _os.path.join(out_dir, f"{pid}_set{slot}_banner_{lang}.png")
        raw = fin.replace(".png", "_raw.png")
        prompt = ("A wide modern e-commerce promo banner sticker on a flat chroma green background (#00b140). "
                  f"Style: {style}. Panel in {pal}. The ONLY text on it reads: {texts['title']} on the first line "
                  f"and {texts['subtitle']} on the second line, in bold white letters, centred, perfectly spelled. "
                  "Absolutely no other text, no numbers, no badges, no logo. Straight-on.")
        import time as _t
        for a in range(3):
            if deadline and _t.time() > deadline:
                print("banner deadline", i, flush=True)
                break
            try:
                rh_h3.run(prompt, raw, width=1536, height=512, seed=9300 + int(tag[-3:]) + a * 29,
                          verbose=False, retries=3)
                im, _ = chroma.key_green(raw, fin)
                if im.width / max(1, im.height) >= 2.0:
                    out["banner"] = fin
                    print("set banner ok", slot, flush=True)
                    return
            except Exception as e:
                print("set banner retry", str(e)[:60], flush=True)

    def other(kind, seed):
        fin = _os.path.join(out_dir, f"{pid}_set{slot}_{kind}_{lang}.png")
        raw = fin.replace(".png", "_raw.png")
        try:
            rh_h3.run(SET_PROMPTS[kind].format(style=style, pal=pal), raw,
                      width=1024, height=640, seed=seed, verbose=False, retries=3)
            im, _ = chroma.key_green(raw, fin)
            out[kind] = fin
            print("set", kind, "ok", slot, flush=True)
        except Exception as e:
            print("set", kind, "fail", str(e)[:60], flush=True)

    th = [threading.Thread(target=banner),
          threading.Thread(target=other, args=("price", 9400 + slot * 7)),
          threading.Thread(target=other, args=("promo", 9500 + slot * 7))]
    [t.start() for t in th]
    [t.join() for t in th]
    return out


def _font_has_digits(path):
    """字体是否有正常数字字形（缺字时 5 和 0 会画出同一个方块）。"""
    try:
        from PIL import Image as _I, ImageDraw as _D, ImageFont as _F
        import numpy as _np
        out = []
        for ch in ("5", "0"):
            img = _I.new("L", (120, 90), 0)
            _D.Draw(img).text((4, 4), ch, font=_F.truetype(path, 56), fill=255)
            out.append((_np.asarray(img) > 0).sum())
        return out[0] != out[1] and out[0] > 40
    except Exception:
        return True


DIGIT_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def _font_for(path, text):
    """文字里有数字、而语言字体缺数字时，换成有数字的字体。"""
    if not path:
        return path
    if not any(ch.isdigit() for ch in str(text or "")):
        return path
    return path if _font_has_digits(path) else DIGIT_FONT


_COVER = {}


def _covers(path, ch):
    """该字体是否有这个字的字形（缓存）。"""
    key = (path, ch)
    if key in _COVER:
        return _COVER[key]
    try:
        from PIL import Image as _I, ImageDraw as _D, ImageFont as _F
        import numpy as _np
        f = _F.truetype(path, 40)
        a = _np.asarray((lambda im: (lambda d: (d.text((2, 2), ch, font=f, fill=255), im)[1])(_D.Draw(im)))(
            _I.new("L", (100, 60), 0)))
        b = _np.asarray((lambda im: (lambda d: (d.text((2, 2), "\uffff", font=f, fill=255), im)[1])(_D.Draw(im)))(
            _I.new("L", (100, 60), 0)))
        ok = (a > 0).sum() > 20 and not _np.array_equal(a > 0, b > 0)
    except Exception:
        ok = True
    _COVER[key] = ok
    return ok


def _char_font(fp, ch):
    for cand in (fp, DIGIT_FONT):
        if cand and _covers(cand, ch):
            return cand
    return fp or DIGIT_FONT


def _draw_mixed(d, text, size, cy, W, fp, rtl=False, fill=(0, 0, 0, 255), stroke_w=0, stroke_fill=None):
    """逐字选字体：语言字体缺字形时自动降级（如泰文缺数字、中文缺 ₽）。"""
    runs, cur_f, cur_t = [], None, ""
    for ch in str(text):
        f = _char_font(fp, ch)
        if f != cur_f and cur_t:
            runs.append((cur_t, cur_f)); cur_t = ""
        cur_f = f; cur_t += ch
    if cur_t:
        runs.append((cur_t, cur_f))
    segs = [(t, _font(size, True, f)) for t, f in runs]
    total = sum(d.textlength(t, font=f) for t, f in segs)
    x = (W - total) / 2
    for t, f in segs:
        kw = {"stroke_width": stroke_w} if stroke_w else {}
        if stroke_fill and stroke_w:
            kw["stroke_fill"] = stroke_fill
        d.text((x, cy), t, font=f, fill=fill, direction="rtl" if rtl else "ltr", **kw)
        x += d.textlength(t, font=f)


def _text_color(im, y0, y1):
    """按目标区域的平均亮度选字色：浅底用深字，深底用白字。"""
    import numpy as _np
    a = _np.asarray(im.convert("RGB")).astype(float)
    y_a = int(im.height * y0); y_b = max(int(im.height * y1), y_a + 2)
    band = a[y_a:y_b]
    if band.size == 0:
        return (255, 252, 240, 255), (255, 240, 214, 235)
    lum = band.mean()
    if lum > 150:
        return (32, 30, 28, 255), (60, 56, 52, 225)
    return (255, 252, 240, 255), (255, 240, 214, 235)


def render_piece(kind, plate_path, texts, out_path):
    """把价签/宣传卡做成带文字的透明 PNG（用于图层叠加）。"""
    from PIL import Image, ImageDraw
    if not plate_path or not os.path.exists(plate_path):
        return None
    im = Image.open(plate_path).convert("RGBA")
    W, H = im.size
    d = ImageDraw.Draw(im)
    fp = texts.get("font"); rtl = bool(texts.get("rtl"))
    if kind == "price":
        val = texts.get("price", ""); lab = texts.get("price_label", "")
        long_price = not any(ch.isdigit() for ch in val)
        c1, _c = _text_color(im, 0.30, 0.66)
        f1 = _fit(d, val, W * 0.72, H * 0.30, path=_font_for(fp, val))
        _draw_mixed(d, val, f1.size, H * 0.36, W, fp, rtl=rtl, fill=c1)
        if lab and not long_price:
            c2, _c2 = _text_color(im, 0.32, 0.40)
            f2 = _fit(d, lab, W * 0.6, H * 0.13, path=fp)
            lw = d.textlength(lab, font=f2)
            d.text(((W - lw) / 2, H * 0.18), lab, font=f2, fill=c2,
                   direction="rtl" if rtl else "ltr")
    else:
        t = texts.get("promo_title", ""); sb = texts.get("promo_sub", "")
        c1, c2 = _text_color(im, 0.30, 0.62)
        if t:
            f1 = _fit(d, t, W * 0.78, H * 0.20, path=fp)
            tw = d.textlength(t, font=f1)
            d.text(((W - tw) / 2, H * 0.32), t, font=f1, fill=c1,
                   direction="rtl" if rtl else "ltr")
        if sb:
            f3 = _fit(d, sb, W * 0.78, H * 0.12, bold=False, path=fp)
            sw = d.textlength(sb, font=f3)
            d.text(((W - sw) / 2, H * 0.58), sb, font=f3, fill=c2,
                   direction="rtl" if rtl else "ltr")
    im.save(out_path)
    return out_path


def render_banner_piece(plate_path, texts, out_path):
    """把「横幅底板」烘上标题/副标题（带描边，任何底色都能读），保证贴片一定有内容。"""
    from PIL import Image, ImageDraw
    if not plate_path or not os.path.exists(plate_path):
        return None
    im = Image.open(plate_path).convert("RGBA")
    W, H = im.size
    d = ImageDraw.Draw(im, "RGBA")
    fp = texts.get("font"); rtl = bool(texts.get("rtl"))
    c1, c2 = _text_color(im, 0.22, 0.78)
    dark_text = c1[0] < 128
    stroke = (255, 255, 255, 200) if dark_text else (0, 0, 0, 170)
    sw = max(1, int(H * 0.014))
    title = texts.get("title", ""); sub = texts.get("subtitle", "")
    if title:
        f1 = _fit(d, title, W * 0.80, H * 0.30, path=_font_for(fp, title))
        _draw_mixed(d, title, f1.size, H * 0.24, W, fp, rtl=rtl, fill=c1, stroke_w=sw, stroke_fill=stroke)
    if sub:
        f2 = _fit(d, sub, W * 0.76, H * 0.18, path=_font_for(fp, sub))
        _draw_mixed(d, sub, f2.size, H * 0.60, W, fp, rtl=rtl, fill=c2, stroke_w=max(1, sw - 1), stroke_fill=stroke)
    im.save(out_path)
    return out_path


SLOGAN_STYLES = [
    ("雾霾蓝底 + 银色描边 + 细颗粒质感", "一行大字横排，字距略宽，上下留白"),
    ("莫兰迪粉底 + 奶白描边 + 柔光", "两行大字居中，圆润字形"),
    ("鼠尾草绿底 + 香槟金细线 + 哑光", "一行大字 + 下方一条细金线"),
    ("炭黑底 + 白色大字 + 荧光黄细线点缀", "两行大字左对齐，左侧一条竖向色条"),
    ("陶土橘底 + 米白描边 + 颗粒纹理", "一行大字被包在胶囊形底板上"),
    ("中国红底 + 金色描边 + 立体厚度", "两行大字，字后有一圈放射线"),
    ("米白底 + 深墨绿大字 + 细边框", "一行大字，字下有一条短横线"),
    ("深蓝底 + 米金大字 + 磨砂质感", "三行短句纵向堆叠，行距紧"),
]


HIST_PATH = None


def _hist_path():
    global HIST_PATH
    if HIST_PATH is None:
        import os as _os
        HIST_PATH = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "fg", ".sticker_hist.json")
    return HIST_PATH


def _pick_styles(total, n, key, avoid=6):
    """挑 n 个样式序号：本单不重复，且避开最近若干次用过的。"""
    import json as _j, random as _r
    path = _hist_path()
    hist = {}
    try:
        hist = _j.load(open(path))
    except Exception:
        hist = {}
    used = hist.get(key, [])[-avoid:]
    pool = [i for i in range(total) if i not in used]
    if len(pool) < n:
        pool = list(range(total))
    _r.shuffle(pool)
    picks = pool[:n]
    hist[key] = (hist.get(key, []) + picks)[-40:]
    try:
        _j.dump(hist, open(path, "w"))
    except Exception:
        pass
    return picks


def generate_slogans(pid, category, lang, texts, out_dir, n=2, deadline=None, on_done=None):
    """生成「活动标语」贴片：模型直接写大字，纯绿幕 → RGBA。"""
    import os as _os, time as _t
    _os.makedirs(out_dir, exist_ok=True)
    title = (texts.get("title") or "").strip()
    sub = (texts.get("subtitle") or "").strip()
    order = _pick_styles(len(SLOGAN_STYLES), n, "slogan")
    out = []
    _points = [texts.get(k) for k in ("point1", "point2", "point3") if (texts.get(k) or "").strip()]
    for i in range(n):
        style, layout = SLOGAN_STYLES[order[i % len(order)]]
        if i == 0:
            _t1, _t2 = title, sub
        else:
            _t1 = (sub or title)
            _t2 = _points[(i - 1) % len(_points)] if _points else (texts.get("guarantee") or "")
        fin = _os.path.join(out_dir, f"{pid}_sg_{lang}_{i}.png")
        raw = _os.path.join(out_dir, f"{pid}_sg_{lang}_{i}_raw.png")
        line2 = _t2
        prompt = (
            "生成一张电商直播间的活动标语贴片（纯绿幕抠图），后续叠加到画面里。\n"
            f"核心：一句横向排布的活动标语，{style}。\n"
            "画面：标语牌正对镜头、没有透视变形；"
            f"{layout}；边缘干净，可带轻微投影但不要落地。\n"
            f"画面文字：上排『{_t1}』"
            + (f"，下排『{line2}』" if line2 else "") + "。必须一字不差、字形完整；画面里不要出现除这两行以外的任何文字。\n"
            "背景：纯绿幕 #00b140，均匀无渐变。\n"
            "禁止：任何其他文字、数字、价格、logo、水印、二维码、多余装饰；斜放或透视。"
        )
        for a in range(2):
            if deadline and _t.time() > deadline:
                break
            try:
                rh_h3.run(prompt, raw, width=1536, height=512,
                          seed=8800 + i * 31 + a * 17, verbose=False, retries=4)
                im, _ = chroma.key_green(raw, fin)
                if im.width / max(1, im.height) < 1.4:
                    continue
                out.append({"i": i, "style": style, "path": fin})
                if on_done:
                    try: on_done(i, fin)
                    except Exception: pass
                break
            except Exception as e:
                print("slogan fail", i, str(e)[:70], flush=True)
    return out


BURST_STYLES = [
    ("雾霾蓝底、白色粗描边、外圈放射尖角", "爆炸星形"),
    ("炭黑底、荧光黄描边、圆角方形", "圆角方形"),
    ("薄荷绿底、深绿描边、细内圈", "正圆"),
    ("陶土橘底、米白描边、爆炸边", "爆炸星形"),
    ("莫兰迪粉底、奶白描边、正圆", "椭圆形"),
    ("中国红底、金色描边、放射尖角", "爆炸星形"),
    ("米白底、深棕描边、印章质感", "圆形印章（外圈一圈细线）"),
    ("香槟金底、深色描边、立体厚度", "胶囊形"),
]


def generate_bursts(pid, category, lang, texts, out_dir, n=2, deadline=None, on_done=None):
    """生成「爆炸星 / 圆形角标」这类小贴纸，短文案 + 透明通道。"""
    import os as _os, time as _t, random as _r
    _os.makedirs(out_dir, exist_ok=True)
    _base_word = (texts.get("promo_title") or "").strip() or (texts.get("title") or "").strip()
    _alts = [texts.get(k) for k in ("promo_title", "point1", "point2", "point3", "guarantee")
             if (texts.get(k) or "").strip()]
    word = _base_word[:6]
    order = _pick_styles(len(BURST_STYLES), n, "burst")
    out = []
    for i in range(n):
        style, shape = BURST_STYLES[order[i % len(order)]]
        _w = _alts[i % len(_alts)] if _alts else _base_word
        word = (_w or _base_word)[:6]
        fin = _os.path.join(out_dir, f"{pid}_bs_{lang}_{i}.png")
        raw = _os.path.join(out_dir, f"{pid}_bs_{lang}_{i}_raw.png")
        prompt = (
            "生成一张电商直播间的促销小贴纸（纯绿幕抠图），后续叠加到画面上。\n"
            f"核心：{style}。\n"
            f"画面：外形是{shape}，正对镜头，边缘干净；正中一行大号文字：{word}\n"
            "Text on the sticker is exactly the characters above — no quotes, no brackets, "
            "no extra characters anywhere in the image.\n"
            "背景：纯绿幕 #00b140，均匀无渐变。\n"
            "禁止：其他文字、数字、价格、logo、水印、二维码；斜放或透视。"
        )
        for a in range(2):
            if deadline and _t.time() > deadline:
                break
            try:
                rh_h3.run(prompt, raw, width=768, height=768,
                          seed=9300 + i * 29 + a * 13, verbose=False, retries=4)
                im, _ = chroma.key_green(raw, fin)
                ar = im.width / max(1, im.height)
                if not (0.75 <= ar <= 1.35):
                    continue
                out.append({"i": i, "style": style, "path": fin})
                if on_done:
                    try: on_done(i, fin)
                    except Exception: pass
                break
            except Exception as e:
                print("burst fail", i, str(e)[:60], flush=True)
    return out


LOGO_STYLES = [
    ("#1F3B4D", "#E8D9B5", "circle"),     # 深蓝 + 米金，圆形
    ("#8C2F39", "#F4E3C6", "rounded"),    # 酒红 + 米白，圆角方
    ("#2E4739", "#EFE7D6", "circle"),     # 墨绿 + 米色，圆形
    ("#2B2B2B", "#F0C24B", "shield"),     # 炭黑 + 亮黄，盾形
]


def render_logo_badge(brand, out_path, style=0, size=520):
    """程序绘制品牌角标：首字母 + 品牌名，文字完全可控。"""
    from PIL import Image, ImageDraw
    bg, fg, shape = LOGO_STYLES[style % len(LOGO_STYLES)]
    S = size
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    m = int(S * 0.05)
    if shape == "circle":
        d.ellipse([m, m, S - m, S - m], fill=bg, outline=fg, width=max(3, S // 90))
    elif shape == "rounded":
        d.rounded_rectangle([m, m, S - m, S - m], radius=int(S * 0.18), fill=bg,
                            outline=fg, width=max(3, S // 90))
    else:
        pts = [(S/2, m), (S-m, S*0.30), (S*0.86, S*0.80), (S/2, S-m), (S*0.14, S*0.80), (m, S*0.30)]
        d.polygon(pts, fill=bg, outline=fg)
    word = str(brand or "BRAND").strip()
    initial = (word[:1] or "B").upper()
    fp = "/home/algoteam/.fonts/NotoSansSC-Bold.otf"
    f1 = _fit(d, initial, S * 0.34, S * 0.20, path=fp)
    tw = d.textlength(initial, font=f1)
    d.text((S/2 - tw/2, S*0.26), initial, font=f1, fill=fg)
    f2 = _fit(d, word, S * 0.60, S * 0.06, path=fp)
    tw2 = d.textlength(word, font=f2)
    d.text((S/2 - tw2/2, S*0.60), word, font=f2, fill=fg)
    d.line([(S*0.34, S*0.585), (S*0.66, S*0.585)], fill=fg, width=max(1, S//220))
    im.save(out_path)
    return out_path
