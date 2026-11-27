import os
"""分开生成前景/背景：背景色按商品主色自动挑（通用，不做单品拟合）。"""
import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np, rh_h3
from PIL import Image
from scipy import ndimage
import _autobg2 as AB          # product_colors / pick / CANDIDATES

BG_P=("生成一张直播间背景图（竖屏 9:16）。画面里没有人、没有桌子、没有展台。\n"
      "场景：一面浅色墙，墙上装两层层架，层架上摆着 <Picture 1> 里的商品若干件；"
      "墙的下半部分留出干净空位（方便后期叠加人物），地面只露一点；"
      "一侧放一盆小绿植或一个小矮柜作为陈设。\n"
      "视角：手机架在支架上，离地 1.5 米，正对墙面平视。\n"
      "灯光：正面大面积柔光，墙面亮度均匀，无光斑、无暗角。\n"
      "质感：手机直出，轻微噪点，明亮。禁止：人物、文字、字母、数字、logo、水印、灯具入画。\n"
      "商品颜色形状以 <Picture 1> 为准。")

def pick_bg(ref_path):
    cols = AB.product_colors(ref_path)
    best, rows = AB.pick(cols)
    d, key, label = best
    rgb = AB.CANDIDATES[key][1]
    return key, label, rgb, d, cols, rows

def fg_prompt(color_label, mode="hang"):
    if mode == "hang":
        place=("台面上：左边一个桌面立式木挂架，挂着 <Picture 1> 里的商品 3 件；"
               "右边把同款商品叠放一摞；中间留空。")
    elif mode == "stand":
        place=("台面上：左右各立一排 <Picture 1> 里的商品，正面朝外，中间留空。")
    elif mode == "roll":
        place=("台面上：左右各立几卷 <Picture 1> 里的商品，前面横放一卷做层次，中间留空。")
    else:
        place=("台面上：把 <Picture 1> 里的商品分两摞摆在左右两侧，中间留空。")
    return ("生成一张直播间前景展示台的抠图素材：一层台面 + 台面下方柜体，没有桌腿、没有地面。\n"
            "相机与台面同高、完全平视，只看到薄薄的水平前沿和柜体立面，看不到台面顶面。\n"
            f"{place}\n"
            "台面与柜体为木饰面。"
            f"背景：均匀的{color_label}纯色背景，无渐变、无投影、无暗角。\n"
            "商品的颜色、形状、包装图案一律以 <Picture 1> 为准，不要改色。\n"
            "禁止：桌腿、地面、人物、文字、logo、水印、灯具。")

def key_bg(src, dst, tol=95):
    im=Image.open(src).convert("RGBA"); a=np.asarray(im).astype(np.float32)
    H,W,_=a.shape
    k=max(8,int(min(H,W)*0.04))
    corners=np.concatenate([a[:k,:k,:3].reshape(-1,3), a[:k,W-k:,:3].reshape(-1,3),
                            a[H-k:,:k,:3].reshape(-1,3), a[H-k:,W-k:,:3].reshape(-1,3)],0)
    bg=np.median(corners,0)
    d=np.linalg.norm(a[...,:3]-bg,axis=2)
    al=np.clip((d-tol)/(tol*0.6),0,1)*255
    al=ndimage.median_filter(al.astype(np.uint8),3)
    al=ndimage.binary_fill_holes(al>60).astype(np.uint8)*255
    out=Image.fromarray(np.dstack([a[...,:3].astype(np.uint8),al]),"RGBA")
    bb=out.getbbox()
    if bb: out=out.crop(bb)
    out.save(dst); return dst

def gen_fg(ref_path, tag, mode="hang", w=1536, h=1024):
    key,label,rgb,dist,cols,rows = pick_bg(ref_path)
    print(f"{tag}: 主色{[c for c,_ in cols[:4]]} -> 背景 {key} {label} 距离 {dist:.0f}", flush=True)
    p = fg_prompt(label, mode)
    raw=f"shots/gen/{tag}_fgraw.png"
    for k in range(3):
        try:
            rh_h3.run(p, raw, image_path=ref_path, width=w, height=h, seed=62000+k*29, verbose=False, retries=4)
            break
        except Exception as e:
            print("fg retry", str(e)[:40], flush=True)
    out=f"shots/gen/{tag}_fg.png"
    key_bg(raw, out)
    return out, key

def gen_bg(ref_path, tag, w=1080, h=1920):
    out=f"shots/gen/{tag}_bg.png"
    for k in range(3):
        try:
            rh_h3.run(BG_P, out, image_path=ref_path, width=w, height=h, seed=63000+k*23, verbose=False, retries=4)
            break
        except Exception as e:
            print("bg retry", str(e)[:40], flush=True)
    return out
