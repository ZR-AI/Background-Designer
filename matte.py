"""纯色背景抠图：保留原图像素，只把靠近边框、和边框颜色接近的连通区域变透明。"""
import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage


def _edge_barrier(a, thresh=26):
    """用梯度做屏障：背景扩散遇到商品轮廓就停，避免吃进商品内部的浅色区域。"""
    g = np.asarray(Image.fromarray(a.astype(np.uint8)).convert("L")).astype(np.float32)
    gx = ndimage.sobel(g, axis=1)
    gy = ndimage.sobel(g, axis=0)
    mag = np.hypot(gx, gy)
    mag = ndimage.gaussian_filter(mag, 1.2)
    return mag > thresh


def remove_plain_bg(path, out_path=None, tol=30, feather=1.2, *, crop=True):
    if isinstance(path, Image.Image):
        im = path.convert("RGB")
    else:
        with Image.open(path) as image:
            im = image.convert("RGB")
    a = np.asarray(im).astype(np.float32)
    border = np.concatenate([a[0, :, :], a[-1, :, :], a[:, 0, :], a[:, -1, :]], axis=0)
    bg = np.median(border, axis=0)
    dist = np.sqrt(((a - bg) ** 2).sum(2))
    barrier = _edge_barrier(a)                    # 商品轮廓
    cand = (dist < tol) & (~barrier)              # 背景候选：接近边框颜色且不在轮廓上
    lab, n = ndimage.label(cand)
    edge_ids = set(lab[0, :]) | set(lab[-1, :]) | set(lab[:, 0]) | set(lab[:, -1])
    edge_ids.discard(0)
    bgmask = np.isin(lab, list(edge_ids))
    alpha = np.where(bgmask, 0, 255).astype(np.uint8)
    # 收边：把紧贴透明区、且颜色仍接近背景的像素也抹掉（去掉商品周围的背景残留光晕）
    for _ in range(3):
        near = ndimage.binary_dilation(alpha == 0, iterations=1)
        peel = near & (dist < max(tol * 1.8, tol + 12))
        if not peel.any():
            break
        alpha[peel] = 0
    # 边缘羽化，避免锯齿
    if feather:
        am = Image.fromarray(alpha).filter(ImageFilter.GaussianBlur(feather))
        alpha = np.asarray(am)
    rgba = np.dstack([np.asarray(im), alpha])
    out = Image.fromarray(rgba, "RGBA")
    bb = out.getbbox()
    if crop and bb:
        out = out.crop(bb)
    # 残余判断：紧贴不透明区外缘、颜色仍接近背景的像素占比（越高说明背景没抠干净）
    try:
        op = alpha > 200
        edge_ring = op & ndimage.binary_dilation(~op, iterations=3)
        bglike = edge_ring & (dist < tol * 2.2)
        residue = float(bglike.sum()) / max(1, int(edge_ring.sum()))
    except Exception:
        residue = 0.0
    out.info["residue"] = residue
    # 缺口检测：被填满后的 alpha 与原 alpha 的差（内部/边缘被吃掉的空洞）
    try:
        op = alpha > 128
        filled = ndimage.binary_fill_holes(op)
        notch = float((filled & ~op).sum()) / max(1, int(filled.sum()))
    except Exception:
        notch = 0.0
    out.info["notch"] = notch
    if out_path:
        out.save(out_path)
    return out


def uniformity(path):
    """边框颜色的稳定程度（越小越像纯色背景），用于判断适不适合本地抠图。"""
    a = np.asarray(Image.open(path).convert("RGB")).astype(np.float32)
    border = np.concatenate([a[0, :, :], a[-1, :, :], a[:, 0, :], a[:, -1, :]], axis=0)
    return float(np.median(np.sqrt(((border - np.median(border, 0)) ** 2).sum(1))))
