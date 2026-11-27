"""商品层：生成 N 个单件候选 → 挑最好的一张 → 复制排列成陈列图。"""
import os
import threading

import numpy as np

import chroma
import ocr
import rh_h3
from PIL import Image, ImageFilter

# 所有商品候选统一追加的禁止项
PROHIBIT = ("\n颜色与形态：商品的颜色、材质、纹理、包装图案全部沿用参考图，不要重新设计；"
            "不要把包装正面的图案/文字替换成纯色块或黑色屏幕。"
            "\n禁止：改变商品的摆放姿态（原来是平放就保持平放、原来是直立就保持直立），"
            "只允许调整件数与拍摄角度；"
            "画面中出现任何与商品无关的文字、字母、数字、屏幕 UI、说明文字、水印；"
            "不得把提示词内容画成画面元素。")

# 按 MiniMax H3 官方手册的写法：参考素材说明 + 核心创意 + 保留项/禁止项
REF_NOTE = ("<Picture 1> 是这件商品的参考图（锁物体：包装形状、比例、主色、标签排版与图形，"
            "以及它在画面中的摆放姿态，全部沿用参考图）。")

UNIT_PROMPTS = [
    ("three", 3,
     REF_NOTE +
     "生成一张电商商品图：画面中恰好 3 件完全相同的该商品，保持与参考图相同的摆放姿态，"
     "按前后错开排列（1 件在前、2 件在其左右后方），3 件同尺寸、正面朝向镜头、互不遮挡。"
     "纯绿幕背景（#00b140），均匀无渐变、无地面、无投影、无其他物体。"
     "相机与商品同高，柔和棚拍光从前方偏左。真实商业摄影质感，50mm。"
     "禁止：第 4 件商品、任何道具、桌面、人物、手、文字、水印。",
     False),
    ("pair", 2,
     REF_NOTE +
     "生成一张电商商品图：画面中恰好 2 件完全相同的该商品，保持与参考图相同的摆放姿态，左右并排，"
     "2 件同尺寸、正面朝向镜头、互不遮挡。纯绿幕背景（#00b140），均匀无渐变、无地面、无投影。"
     "相机与商品同高，柔和棚拍光。真实商业摄影质感，50mm。"
     "禁止：第 3 件商品、任何道具、桌面、人物、文字。",
     False),
    ("front", 1,
     REF_NOTE +
     "生成一张电商商品图：画面中只有 1 件该商品，保持与参考图相同的摆放姿态，正面朝向镜头，居中。"
     "纯绿幕背景（#00b140），均匀无渐变、无地面、无投影。相机与商品同高，柔和棚拍光。"
     "真实商业摄影质感，50mm。禁止：其他商品、道具、桌面、人物、手、文字。",
     True),
    ("angle", 1,
     REF_NOTE +
     "生成一张电商商品图：画面中只有 1 件该商品，保持与参考图相同的摆放姿态，"
     "只把相机水平方向转动约 30 度，形成侧面视角（能看到侧面厚度）。"
     "纯绿幕背景（#00b140），均匀无渐变、无地面、无投影。相机与商品同高。"
     "真实商业摄影质感，50mm。禁止：其他商品、道具、人物、文字。",
     True),
]


def color_profile(im):
    """主色占比：黄 / 绿 / 蓝紫（去掉白底与绿幕后的比例）。"""
    import numpy as np
    a = np.asarray(im.convert("RGB")).astype(int).reshape(-1, 3)
    a = a[~((a > 235).all(1))]                                  # 去白底
    a = a[~((a[:, 1] > 100) & (a[:, 1] > a[:, 0] + 55) & (a[:, 1] > a[:, 2] + 55))]  # 去绿幕
    if len(a) == 0:
        return (0.0, 0.0, 0.0)
    r, g, b = a[:, 0], a[:, 1], a[:, 2]
    yellow = ((r > 150) & (g > 120) & (b < 120)).mean()
    green = ((g > 110) & (g > r + 20) & (b < 160) & (r < 160)).mean()
    blue = ((b > 110) & (b > r + 30) & (b > g + 20)).mean()
    return (float(yellow), float(green), float(blue))


def color_deviation(ref_prof, cand_prof):
    """三个色带占比的总偏差（0~1 越大越不像）。"""
    return sum(abs(a - b) for a, b in zip(ref_prof, cand_prof))


def despill(im, strength=0.85):
    """只去掉边缘一圈的绿色残留，不动主体颜色。"""
    import numpy as np
    a = np.asarray(im).astype(np.float32)
    rgb, al = a[..., :3], a[..., 3]
    edge = (al > 8) & (al < 250)
    try:
        from scipy.ndimage import binary_dilation
        edge = binary_dilation(edge, iterations=2)
    except Exception:
        pass
    g = rgb[..., 1]
    over = np.clip(g - np.maximum(rgb[..., 0], rgb[..., 2]), 0, None) * strength
    rgb[..., 1] = np.where(edge, g - over, g)
    out = np.concatenate([np.clip(rgb, 0, 255), al[..., None]], axis=2).astype(np.uint8)
    return Image.fromarray(out, "RGBA")


def has_black_block(im, min_frac=0.008, dark_cut=30, light_mean=110, min_fill=0.85):
    """检测浅色商品上被画出来的“黑块”（模型把标签画成屏幕/空洞）。"""
    import numpy as np
    from scipy import ndimage
    a = np.asarray(im.convert("RGBA")).astype(int)
    op = a[..., 3] > 200
    if op.sum() < 500:
        return False
    lum = a[..., :3].mean(2)
    if lum[op].mean() < light_mean:
        return False
    black = (lum < dark_cut) & op
    lab, n = ndimage.label(black)
    if n == 0:
        return False
    sizes = ndimage.sum(black, lab, range(1, n + 1))
    k = int(np.argmax(sizes)) + 1
    m = (lab == k)
    frac = m.sum() / op.sum()
    if frac < min_frac:
        return False
    ys, xs = np.where(m)
    h = ys.max() - ys.min() + 1
    w = xs.max() - xs.min() + 1
    fill = m.sum() / max(1, h * w)
    return fill >= min_fill and 0.4 <= (w / max(1, h)) <= 2.5


def count_units(im, min_gap=0.02):
    """粗略估计横向排列的商品件数（按透明通道的列投影找间隔）。"""
    import numpy as np
    a = np.asarray(im.getchannel("A"))
    mask = (a > 40).astype(np.uint8)
    if mask.sum() == 0:
        return 0
    cols = mask.sum(axis=0)
    th = max(2, int(mask.sum(axis=0).max() * 0.03))
    on = cols > th
    runs, cur = 0, False
    gap = 0
    for v in on:
        if v:
            if not cur:
                runs += 1
                cur = True
            gap = 0
        else:
            gap += 1
            if gap > max(3, int(im.width * min_gap)):
                cur = False
    return runs


def estimate_units(im):
    """按外接框宽高比粗估件数：竖立单件通常 <0.8，并排多件 >1.0。"""
    bb = im.getbbox()
    if not bb:
        return 0
    w, h = bb[2] - bb[0], bb[3] - bb[1]
    r = w / max(1, h)
    if r >= 1.5:
        return 3
    if r >= 1.0:
        return 2
    return 1


def quality(im):
    """候选打分：面积够大、竖立、居中、不贴边。"""
    bb = im.getbbox()
    if not bb:
        return -1
    x0, y0, x1, y1 = bb
    w, h = x1 - x0, y1 - y0
    if w < 60 or h < 60:
        return -1
    ar = h / max(1, w)
    fill = (w * h) / (im.width * im.height)
    cx = (x0 + x1) / 2 / im.width
    score = 0.0
    score += 2.0 if 1.05 <= ar <= 3.4 else -1.0          # 直立
    score += min(fill, 0.6) * 4                           # 主体够大
    score += (1 - abs(cx - 0.5) * 2) * 1.2                # 居中
    if x0 <= 1 or x1 >= im.width - 1: score -= 1.0        # 贴边裁切
    if y1 >= im.height - 1: score -= 0.6
    return score


def generate_units(pid, ref_path, out_dir, n=4, size=1024, color_hint=None, allow_cjk=False,
                   ref_profile=None):
    """生成不同数量/角度的候选，返回 [{path, key, count, need_copy, score}]。"""
    os.makedirs(out_dir, exist_ok=True)
    cands = []

    def one(i, key, count, desc, need_copy):
        fin = os.path.join(out_dir, f"{pid}_cand_{key}.png")
        import time as _t
        _t.sleep(i * 5)          # 错峰提交，避免平台队列打满
        for attempt in range(3):
            try:
                rh_h3.run(desc + PROHIBIT.format(color=color_hint or "参考图主色"), fin, image_path=ref_path, width=size, height=size,
                          seed=6600 + i * 37 + attempt * 211, verbose=False, retries=6)
                im, _ = chroma.key_green(fin, fin)
                im = despill(im)
                prof = color_profile(im)
                dev = color_deviation(ref_profile, prof) if ref_profile else 0.0
                if ref_profile and dev > 0.25:
                    print("cand color-reject", key, attempt, round(dev, 2), flush=True)
                    continue
                if has_black_block(im):
                    print("cand black-block reject", key, attempt, flush=True)
                    continue
                bad_txt, hits = ocr.has_bad_text(im, allow_cjk=allow_cjk)
                if bad_txt:
                    print("cand text-reject", key, attempt, hits, flush=True)
                    continue
                try:
                    import vision
                    cmp = vision.compare_product(ref_path, fin)
                    if cmp.get("score", 60) < 50:
                        print("cand fidelity-reject", key, attempt, cmp.get("score"),
                              str(cmp.get("issues", []))[:60], flush=True)
                        continue
                    fid = cmp.get("score", 60)
                    chk = vision.check_product(fin, count)
                    if not chk.get("ok"):
                        print("cand ds-reject", key, attempt, str(chk.get("reason", ""))[:60], flush=True)
                        continue
                except Exception as _e:
                    print("ds check err", str(_e)[:60], flush=True)
                im.save(fin)
                sc = quality(im)
                det = estimate_units(im)
                cands.append({"path": fin, "key": key, "count": count, "need_copy": need_copy,
                              "score": sc, "detected": det, "fidelity": fid, "color_dev": dev})
                print("cand ok", key, attempt, round(sc, 2), flush=True)
                return
            except Exception as e:
                print("cand fail", key, str(e)[:80], flush=True)
        print("cand give-up", key, flush=True)

    th = [threading.Thread(target=one, args=(i, *UNIT_PROMPTS[i])) for i in range(min(n, len(UNIT_PROMPTS)))]
    [t.start() for t in th]
    [t.join() for t in th]
    # 以“实测件数”优先：真的画出了 2~3 件才直接用，否则走复制补齐
    cands.sort(key=lambda c: (-(c["detected"] if c["detected"] >= 2 else 0), -c["score"]))
    return cands


def arrange(path, n=3, out_path=None, layout="row"):
    """把单个商品复制排列（保证完全一致）。"""
    src = Image.open(path).convert("RGBA")
    bb = src.getbbox()
    if bb:
        src = src.crop(bb)
    W, H = src.size
    if layout == "row":
        step = 0.72 if (W / max(1, H)) > 1.2 else 0.52     # 扁平商品留更大间距，避免糊在一起
        cw = int(W * (1.0 + step * (n - 1))); ch = int(H * 1.06)
        slots = [(1.0, 0.0, 0.0)]
        for k in range(1, n):
            slots.append((0.9, (-1) ** k * step * ((k + 1) // 2), -0.03 * ((k + 1) // 2)))
    elif layout.startswith("grid"):
        try:
            _rows, _cols = layout[4:].split("x")
            rows, cols = int(_rows), int(_cols)
        except Exception:
            rows, cols = 2, 3
        step = 0.62
        cw = int(W * (1.0 + step * (cols - 1)))
        ch = int(H * (1.0 + 0.72 * (rows - 1)))
        slots = []
        for r in range(rows):
            scale = 1.0 - 0.10 * (rows - 1 - r)          # 后排略小
            y = -(rows - 1 - r) * 0.72
            for c in range(cols):
                dx = (c - (cols - 1) / 2) * step
                slots.append((scale, dx, y))
    elif layout == "grid23":          # 两行三列（6 件）：后排略小、抬高，形成层次
        step = 0.62
        cw = int(W * (1.0 + step * 2)); ch = int(H * 2.02)
        slots = []
        for r, (scale, dy) in enumerate(((0.88, -0.46), (1.0, 0.0))):
            for c in (-1, 0, 1):
                slots.append((scale, c * step, dy))
    else:  # fan
        cw = int(W * 1.85); ch = int(H * 1.08)
        slots = [(1.0, 0.0, 0.0), (0.84, -0.34, -0.01), (0.84, 0.34, -0.01)]
    canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    base = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    for s, dx, dy in slots:
        im = src.resize((max(1, int(W * s)), max(1, int(H * s))), Image.LANCZOS)
        x = int(cw / 2 - im.width / 2 + dx * W)
        y = int(ch - im.height - 6 + dy * H)
        base.alpha_composite(im, (x, y))
    # 底部柔和接触阴影
    a = np.asarray(base.getchannel("A")).astype(np.float32) / 255.0
    h = max(8, int(ch * 0.02))
    feet = Image.fromarray((a[-h:] * 255).astype(np.uint8)).resize((int(cw * 0.6), h), Image.LANCZOS)
    shadow = Image.new("RGBA", feet.size, (12, 9, 6, 0))
    shadow.putalpha(feet.filter(ImageFilter.GaussianBlur(5)).point(lambda v: int(v * 0.45)))
    canvas.alpha_composite(shadow, (int(cw * 0.2), ch - h - 2))
    canvas.alpha_composite(base, (0, 0))
    if out_path:
        canvas.save(out_path)
    return canvas


def dominant_color(path):
    """取商品主色：以画面中心区域的像素中位数为准（商品通常居中），排除绿幕。"""
    import numpy as np
    from PIL import Image as _I
    im = _I.open(path).convert("RGB")
    w, h = im.size
    # 取中心 40% 区域（商品主体所在）
    box = (int(w * 0.30), int(h * 0.30), int(w * 0.70), int(h * 0.70))
    a = np.asarray(im.crop(box)).reshape(-1, 3).astype(int)
    keep = []
    for r, g, b in a:
        if g > 90 and g > r + 30 and g > b + 30:      # 绿幕
            continue
        keep.append((r, g, b))
    if not keep:
        keep = [tuple(x) for x in a]
    med = np.median(np.array(keep), axis=0).astype(int)
    return "#%02X%02X%02X" % tuple(med)


CLEAN_PROMPT = (
    "对 <Picture 1> 做背景替换：保留画面里商品本身的形状、颜色、材质、细节和配件，尽量不要重画商品；"
    "只把商品背后的背景换成纯绿幕 #00b140，均匀无渐变、无地面、无投影。\n"
    "商品主体颜色必须与参考图保持一致，不要改变色相与饱和度。"
    "商品上原有的文字、logo 保留原样，不要新增任何文字。\n"
    "{color_note}"
    "禁止：改变商品颜色、改变形状、新增或删除配件、生成画面文字、水印。"
)


def clean_reference(pid, ref_path, out_dir, color_note=""):
    """把用户上传的商品图重画成一张干净主图（绿幕），作为后续生成的参考。"""
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, f"{pid}_refclean.png")
    try:
        rh_h3.run(CLEAN_PROMPT.format(color_note=color_note), out, image_path=ref_path, width=1024, height=1024,
                  seed=6100, verbose=False, retries=6)
        im, _ = chroma.key_green(out, out)
        im = despill(im)
        im.save(out)
        return out
    except Exception as e:
        print("clean_reference fail", str(e)[:80])
        return None


def _rgb2hsv(a):
    import numpy as np
    a = a.astype(np.float32) / 255.0
    mx, mn = a.max(2), a.min(2)
    d = mx - mn
    h = np.zeros_like(mx)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    m = d > 1e-6
    idx = (mx == r) & m; h[idx] = ((g - b)[idx] / d[idx]) % 6
    idx = (mx == g) & m; h[idx] = ((b - r)[idx] / d[idx]) + 2
    idx = (mx == b) & m; h[idx] = ((r - g)[idx] / d[idx]) + 4
    h = h * 60
    s = np.where(mx > 0, d / np.maximum(mx, 1e-6), 0)
    return h, s, mx


def _hsv2rgb(h, s, v):
    import numpy as np
    h6 = (np.asarray(h) % 360) / 60.0
    i = np.floor(h6).astype(int) % 6
    f = h6 - np.floor(h6)
    p = v * (1 - s); q = v * (1 - f * s); t = v * (1 - (1 - f) * s)
    out = np.zeros(v.shape + (3,), np.float32)
    pairs = [(v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q)]
    for k, (rr, gg, bb) in enumerate(pairs):
        m = (i == k); out[m] = np.stack([rr[m], gg[m], bb[m]], 1)
    return out


def color_transfer(img, target_rgb, sat_boost=1.9, hue_pull=1.0, largest_only=True):
    """把商品层里“低饱和中性像素”朝参考主色拉回；默认只染最大的一块（商品主体），
    避免把白色配件/面板一起染色。"""
    import numpy as np
    from scipy import ndimage
    a = np.asarray(img.convert("RGBA")).astype(np.float32)
    al = a[..., 3]
    h, s, v = _rgb2hsv(a[..., :3])
    _h, _s, _v = _rgb2hsv(np.array([[target_rgb]], dtype=np.uint8))
    th, ts = float(_h[0][0]), float(_s[0][0])
    base = (al > 10) & (s < 0.32) & (v > 0.30) & (v < 0.97)
    mask = base
    if largest_only:
        lab, n = ndimage.label(base)
        if n > 1:
            sizes = ndimage.sum(base, lab, range(1, n + 1))
            mask = (lab == (int(np.argmax(sizes)) + 1))
        mask = ndimage.binary_dilation(mask, iterations=1) & (al > 10)
    dh = ((th - h + 180) % 360) - 180
    h2 = np.where(mask, h + dh * hue_pull, h)
    s2 = np.where(mask, np.clip(s * sat_boost + ts * 0.45, 0, 0.6), s)
    v2 = np.where(mask, np.clip(v * 1.08, 0, 1), v)
    rgb2 = _hsv2rgb(h2, s2, v2)
    out = np.concatenate([np.clip(rgb2 * 255, 0, 255), al[..., None]], 2).astype(np.uint8)
    return Image.fromarray(out, "RGBA")


def _circ_mean_hue(h, w):
    import numpy as np
    ang = np.deg2rad(h)
    return float(np.rad2deg(np.arctan2((np.sin(ang) * w).sum(), (np.cos(ang) * w).sum())) % 360)


def _med_sat_rgb(img):
    """最饱和的 10% 像素的中位色（避开白底/浅色背景）。"""
    import numpy as np
    im = img if hasattr(img, "convert") else Image.open(img)
    a = np.asarray(im.convert("RGBA")).astype(int)
    m = (a[..., 3] > 200) if (a[..., 3] < 250).any() else np.ones(a.shape[:2], bool)
    px = a[..., :3][m]
    px = px[~((px > 235).all(1))]
    if len(px) < 50:
        return None
    mx, mn = px.max(1), px.min(1)
    idx = np.argsort(mx - mn)[-max(50, len(px) // 10):]
    return np.median(px[idx], axis=0)


def dominant_hue(img):
    """主色相（0–360），用最饱和像素的中位色计算。"""
    import numpy as np
    c = _med_sat_rgb(img)
    if c is None:
        return None
    h, _s, _v = _rgb2hsv(c.reshape(1, 1, 3).astype(np.uint8))
    return float(h[0][0])


def hue_match(img, target_hue, strength=1.0):
    """把图片整体色相旋转到目标主色相（保持明度/饱和度）。"""
    import numpy as np
    cur = dominant_hue(img)
    if cur is None or target_hue is None:
        return img
    delta = ((target_hue - cur + 180) % 360) - 180
    if abs(delta) < 6 or abs(delta) > 60:      # 偏差过大说明识别错了，宁可不改
        return img
    a = np.asarray(img.convert("RGBA")).astype(np.float32)
    al = a[..., 3]
    h, s, v = _rgb2hsv(a[..., :3])
    h2 = (h + delta * strength) % 360
    rgb = _hsv2rgb(h2, s, v)
    out = np.concatenate([np.clip(rgb * 255, 0, 255), al[..., None]], 2).astype(np.uint8)
    print("hue_match", round(cur, 1), "->", round(target_hue, 1), "delta", round(delta, 1), flush=True)
    return Image.fromarray(out, "RGBA")


def color_distance(img_a, img_b):
    """两张图主色（最饱和 10% 的中位色）的 RGB 距离，0~441。"""
    import numpy as np
    ca, cb = _med_sat_rgb(img_a), _med_sat_rgb(img_b)
    if ca is None or cb is None:
        return 999.0
    return float(np.sqrt(((ca - cb) ** 2).sum()))


def hue_match_selective(img, target_hue, window=40, s_min=0.12):
    """只把「接近当前主色相」的像素转回去，其它颜色（金色、白色）不动。"""
    import numpy as np
    cur = dominant_hue(img)
    if cur is None or target_hue is None:
        return img
    delta = ((target_hue - cur + 180) % 360) - 180
    if abs(delta) < 6 or abs(delta) > 90:      # 偏差太小没必要 / 太大说明识别错了
        return img
    a = np.asarray(img.convert("RGBA")).astype(np.float32)
    al = a[..., 3]
    h, s, v = _rgb2hsv(a[..., :3])
    d = np.abs(((h - cur + 180) % 360) - 180)
    mask = (d < window) & (s > s_min) & (al > 10)
    h2 = np.where(mask, (h + delta) % 360, h)
    rgb = _hsv2rgb(h2, s, v)
    out = np.concatenate([np.clip(rgb * 255, 0, 255), al[..., None]], 2).astype(np.uint8)
    print("hue_fix", round(cur, 1), "->", round(target_hue, 1), "delta", round(delta, 1), flush=True)
    return Image.fromarray(out, "RGBA")
