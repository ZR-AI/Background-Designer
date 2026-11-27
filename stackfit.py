"""把「商品堆叠透明图」贴到前景层的台面上（自动找台面顶线、等比缩放、加接触阴影）。"""
import numpy as np
from PIL import Image, ImageFilter

def table_top(fg_rgba, thresh=0.55, min_run=0.12):
    a = np.asarray(fg_rgba.convert("RGBA"))[..., 3]
    H, W = a.shape
    row = (a > 60).mean(1)
    big = row >= thresh
    blocks, start, prev = [], None, False
    for y, v in enumerate(big):
        if v and not prev: start = y
        if not v and prev and start is not None: blocks.append((start, y - 1))
        prev = v
    if prev and start is not None: blocks.append((start, H - 1))
    blocks = [b for b in blocks if (b[1] - b[0]) >= H * min_run]
    return blocks[-1][0] if blocks else int(H * 0.62)

def paste(fg_path, stack_path, out_path, width_ratio=0.32, dx=0.0, shadow=True):
    """把 stack 贴到 fg 的台面上，返回 out_path。"""
    fg = Image.open(fg_path).convert("RGBA")
    W, H = fg.size
    st = Image.open(stack_path).convert("RGBA")
    bb = st.getbbox()
    if bb: st = st.crop(bb)
    tw = max(40, int(W * width_ratio))
    sc = tw / st.width
    st = st.resize((tw, max(1, int(st.height * sc))), Image.LANCZOS)
    ty = table_top(fg)
    x = int((W - st.width) / 2 + W * dx)
    y = ty - st.height + int(H * 0.004)      # 底边压在台面顶线上
    canvas = fg.copy()
    if shadow:
        sh = Image.new("L", (st.width, st.height), 0)
        sh.paste(st.getchannel("A"), (0, 0))
        sh = sh.filter(ImageFilter.GaussianBlur(max(6, int(H * 0.012))))
        sh = sh.point(lambda v: int(v * 0.30))
        off = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        off.paste(Image.new("RGBA", st.size, (20, 16, 12, 255)), (x + int(W * 0.004), y + int(H * 0.006)), sh)
        canvas = Image.alpha_composite(canvas, off)
    canvas.paste(st, (x, y), st)
    canvas.save(out_path)
    return out_path

def composite(bg_path, fg_path, host_path, out_path, host_h_ratio=0.58):
    bg = Image.open(bg_path).convert("RGBA").resize(Image.open(fg_path).size, Image.LANCZOS)
    fg = Image.open(fg_path).convert("RGBA")
    W, H = fg.size
    host = Image.open(host_path).convert("RGBA")
    hh = int(H * host_h_ratio); sc = hh / host.height
    host = host.resize((int(host.width * sc), hh), Image.LANCZOS)
    canvas = bg.copy()
    canvas.paste(host, ((W - host.width) // 2, int(H * 0.80) - host.height), host)
    canvas.paste(fg, (0, 0), fg)
    canvas.convert("RGB").save(out_path, quality=94)
    return out_path
