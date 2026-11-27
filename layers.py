import os
"""把整图拆成两层：前景=台面+台面商品；背景=其余（层架商品留在背景）。"""
import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np, sam3
from PIL import Image
from scipy import ndimage

COUNTER_PROMPT = "the display counter with the cabinet below it"

def split(src, out_fg, out_bg, tag="ly"):
    rgb = np.asarray(Image.open(src).convert("RGB"))
    H, W, _ = rgb.shape
    # 1) 台面+柜体
    o1 = f"shots/gen/{tag}_counter.png"
    sam3.run(src, COUNTER_PROMPT, o1, crop=False)
    m_cnt = np.asarray(Image.open(o1).convert("RGBA"))[..., 3]
    if (m_cnt > 60).mean() < 0.02:
        raise RuntimeError("counter mask empty")
    # 2) 台面上的商品（DS 现写词）
    p = sam3.ds_segment_prompt(src, intent="keep_products")
    o2 = f"shots/gen/{tag}_prod.png"
    m_all = np.zeros((H, W), np.uint8)
    try:
        sam3.run(src, p, o2, crop=False)
        m_all = np.asarray(Image.open(o2).convert("RGBA"))[..., 3]
    except Exception as e:
        print("product mask fail", str(e)[:60], flush=True)
    # 3) 只保留“台面高度以下”的商品，避免把层架商品算进前景
    rows = np.where((m_cnt > 60).any(1))[0]
    top = int(rows.min()) if len(rows) else H
    keep = np.zeros_like(m_all)
    keep[max(0, top - 6):, :] = 255
    m_prod = np.minimum(m_all, keep)
    A = np.maximum(m_cnt, m_prod)
    A = ndimage.binary_closing(A > 60, iterations=3)
    A = ndimage.binary_fill_holes(A).astype(np.uint8) * 255
    Image.fromarray(np.dstack([rgb, A]).astype(np.uint8), "RGBA").save(out_fg)
    Image.fromarray(np.dstack([rgb, (255 - A)]).astype(np.uint8), "RGBA").save(out_bg)
    return out_fg, out_bg, {"counter": float((m_cnt > 60).mean()), "prod": float((m_prod > 60).mean()),
                            "fg": float((A > 0).mean()), "prompt": p}

if __name__ == "__main__":
    src, tag = sys.argv[1], sys.argv[2]
    fg, bg, info = split(src, f"shots/gen/{tag}_fg.png", f"shots/gen/{tag}_bg.png", tag=tag)
    print(fg, bg, info)
