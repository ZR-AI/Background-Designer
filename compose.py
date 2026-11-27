"""把抠好的主播直接贴到直播间背景上：定位 + 收边 + 一点点接触阴影。

不做调色、不加轮廓光、不叠光晕 —— 人像保持原样。
"""
import os

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))


def host_box(w, h, side="center", pose="stand", aspect="portrait", framing="close"):
    """主播位的几何（相对画布），前端引导线用同一套。

    close  = 中近景（默认）：头顶约 13%，身体在画面下沿被裁掉
    medium = 中景：头顶约 19–20%，脚到 93%
    full   = 远景全身
    """
    if aspect == "landscape":
        cx = {"left": 0.26, "center": 0.5, "right": 0.74}[side]
        if framing == "full":
            floor = 0.90
            hh = 0.62 if pose == "stand" else 0.54
            top = floor - hh
            bottom = floor
        elif framing == "close":
            top = 0.13 if pose == "stand" else 0.15
            bottom = 1.14
            hh = bottom - top
        else:                                   # medium：中景，头顶约 20%
            top = 0.20 if pose == "stand" else 0.26
            bottom = 0.94
            hh = bottom - top
    else:
        cx = {"left": 0.30, "center": 0.5, "right": 0.70}[side]
        if framing == "full":
            floor = 0.905
            hh = 0.615 if pose == "stand" else 0.545
            top = floor - hh
            bottom = floor
        elif framing == "close":
            top = 0.135 if pose == "stand" else 0.155
            bottom = 1.16
            hh = bottom - top
        else:
            top = 0.195 if pose == "stand" else 0.245
            bottom = 0.935
            hh = bottom - top
    return {"cx": cx, "top": top, "bottom": bottom, "h": hh}


def _soft_shadow(w, h, alpha=0.30):
    sh = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(sh)
    d.ellipse([0, 0, w - 1, h - 1], fill=int(255 * alpha))
    return sh.filter(ImageFilter.GaussianBlur(max(2, h // 5)))


def compose(bg_path, host_path, side="center", pose="stand", aspect="portrait",
            scale=1.0, out_path=None, guide=False, shadow=True, framing="close",
            fg_base=None, fg_base_h=None, fg_goods=None, fg_goods_h=0.40, fg_goods_lift=0.08,
            fg_goods_dx=0.0, fg_goods_dy=0.0, pos_out=None):
    bg = Image.open(bg_path).convert("RGBA")
    W, H = bg.size
    host = Image.open(host_path).convert("RGBA")

    g = host_box(W, H, side, pose, aspect, framing)
    target_h = int(H * g["h"] * scale)
    ratio = target_h / host.height
    nw, nh = max(1, int(host.width * ratio)), target_h
    host = host.resize((nw, nh), Image.LANCZOS)

    # 收掉 1px 绿幕边缘 + 极轻羽化（为了不出黑边，不动人像颜色）
    a = host.getchannel("A").filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(0.6))
    host.putalpha(a)

    cx = int(W * g["cx"])
    bottom = int(H * g["bottom"])
    left = cx - nw // 2
    top = bottom - nh

    if shadow:
        sw = int(nw * 0.55)
        sh_h = max(8, int(H * 0.008))
        sh = _soft_shadow(sw, sh_h, 0.42)
        layer = Image.new("RGBA", bg.size, (0, 0, 0, 0))
        layer.paste((0, 0, 0, 255), (cx - sw // 2, bottom - sh_h // 2), sh)
        bg = Image.alpha_composite(bg, layer)

    bg.paste(host, (left, top), host)

    # 前景第 1 层：承托物（桌/台/架/推车/托盘）
    base_h = 0
    if fg_base and os.path.exists(fg_base):
        # 承托层高度对齐腰线，宽度按比例铺满再居中裁切
        if fg_base_h is None:
            waist = 0.42 if pose == "sit" else 0.55
            # 桌面层高度：只到腰线略下，别把整个画面下半部分都占满
            fg_base_h = max(0.10, min(0.25, 1.0 - (g["top"] + waist * g["h"]) - 0.06))
        b = Image.open(fg_base).convert("RGBA")
        # 找台面前边缘（水平方向亮度突变最强的一行），商品要坐在这一行上
        try:
            _g = np.asarray(b.convert("L").resize((160, max(16, int(b.height * 160 / b.width))))).astype(np.float32)
            _gy = np.abs(np.diff(_g, axis=0)).mean(axis=1)
            # 台面前沿一般在台面层高度的 12%–55% 之间；太靠下会误判成桌体阴影缝
            lo = max(1, int(len(_gy) * 0.12))
            hi = max(lo + 2, int(len(_gy) * 0.55))
            seg = _gy[lo:hi]
            edge_src = lo + int(np.argmax(seg)) if len(seg) else int(len(_gy) * 0.3)
            edge_frac = edge_src / max(1, len(_gy))
        except Exception:
            edge_frac = 0.32
        bh = max(1, int(H * fg_base_h))
        bw = max(1, int(b.width * bh / b.height))
        b = b.resize((bw, bh), Image.LANCZOS)
        # 让台面吃一点场景的环境色（很轻，只为不"贴"）
        _scene = np.asarray(bg.convert("RGB").crop((0, max(0, H - bh - 200), W, max(1, H - bh))).resize((24, 24)))
        _tint = np.clip(_scene.reshape(-1, 3).mean(0) / 128.0, 0.88, 1.12)
        _arr = np.asarray(b.convert("RGB")).astype(np.float32) * (1 + (_tint - 1) * 0.55)
        # 上亮下暗 + 两侧轻微暗角，去掉"平涂渲染感"
        _g = np.linspace(1.04, 0.80, b.height)[:, None, None]
        _x = np.abs(np.linspace(-1, 1, b.width))[None, :, None]
        _vig = 1.0 - 0.10 * (_x ** 2)
        _arr = _arr * _g * _vig
        b = Image.fromarray(np.dstack([np.clip(_arr, 0, 255).astype(np.uint8),
                                       np.asarray(b.getchannel("A"))]), "RGBA")
        bg.paste(b, ((W - bw) // 2, H - bh), b)
        base_h = bh

    # 前景第 2 层：商品陈列，压在承托物上面
    if fg_goods and os.path.exists(fg_goods):
        g2 = Image.open(fg_goods).convert("RGBA")
        # 商品底部接触阴影
        _a = np.asarray(g2.getchannel("A")).astype(np.float32) / 255.0
        _h = max(6, int(g2.height * 0.06))
        _feet = Image.fromarray((_a[-_h:] * 255).astype(np.uint8)).resize(
            (max(1, int(g2.width * 1.05)), _h), Image.LANCZOS).filter(ImageFilter.GaussianBlur(6))
        # 商品层按台面高度缩放（横竖屏都合适），不按画面宽度
        gh = max(1, int(max(base_h, H * 0.2) * fg_goods_h))
        gw = max(1, int(g2.width * gh / g2.height))
        # 横宽/平放的扁平商品（宽高比大）再收一档，避免撑满画面
        wide = (g2.width / max(1, g2.height)) > 1.6
        max_w = int(W * (0.58 if wide else 0.78))
        if gw > max_w:
            gh = max(1, int(gh * max_w / gw))
            gw = max_w
        g2 = g2.resize((gw, gh), Image.LANCZOS)
        y = H - base_h + int(base_h * edge_frac) - gh + int(base_h * fg_goods_lift) + int(H * fg_goods_dy)
        gx = int((W - gw) // 2 + W * fg_goods_dx)
        _sh = Image.new("RGBA", (g2.width, _h + 6), (0, 0, 0, 0))
        _sh.paste((8, 6, 4, 255), (0, 3), _feet.point(lambda v: int(v * 0.55)))
        bg.alpha_composite(_sh, (gx, max(0, y + gh - _h // 2)))
        bg.paste(g2, (gx, max(0, y)), g2)
        if pos_out is not None:
            pos_out["goods"] = {"x": gx / W, "y": max(0, y) / H, "w": gw / W, "h": gh / H}

    out = bg.convert("RGB")

    if guide:
        from PIL import ImageFont
        d = ImageDraw.Draw(out, "RGBA")
        try:
            fnt = ImageFont.truetype("/home/algoteam/.fonts/NotoSansSC-Regular.otf", max(18, W // 58))
        except OSError:
            fnt = None
        sx, sy, sw2, sh2 = W * 0.05, H * 0.06, W * 0.90, H * 0.78
        d.rectangle([sx, sy, sx + sw2, sy + sh2], outline=(255, 255, 255, 150), width=2)
        d.rectangle([sx + 2, sy + 2, sx + 74, sy + 28], fill=(0, 0, 0, 110))
        d.text((sx + 10, sy + 6), "安全区", font=fnt, fill=(255, 255, 255, 220))

        d.line([0, top, W, top], fill=(226, 178, 92, 170), width=2)
        ty = max(0, top - 30)
        d.rectangle([8, ty, 108, ty + 24], fill=(0, 0, 0, 120))
        d.text((14, ty + 3), "头顶留白", font=fnt, fill=(226, 178, 92, 240))

        if bottom < H - 8:
            d.line([0, bottom, W, bottom], fill=(226, 178, 92, 170), width=2)
            by = min(H - 26, bottom + 6)
            d.rectangle([8, by, 122, by + 24], fill=(0, 0, 0, 120))
            d.text((14, by + 3), "脚下地面线", font=fnt, fill=(226, 178, 92, 240))

    if out_path:
        out.save(out_path, quality=95)
    return out, {"left": left, "top": top, "w": nw, "h": nh, "cx": cx, "bottom": bottom}
