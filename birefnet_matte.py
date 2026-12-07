"""用本地 BiRefNet 抠图（在 runninghub conda 环境下跑，输出 RGBA PNG）。"""
import sys, os
# BiRefNet 是可选依赖：把 matting_module 的路径用 BREFNET_MODULE 指定
sys.path.insert(0, os.environ.get("BREFNET_MODULE", ""))
import numpy as np
import torch
from PIL import Image
from torchvision import transforms
from birefnet_utils import check_state_dict
from models.birefnet import BiRefNet

WEIGHT = os.environ.get(
    "BREFNET_WEIGHT",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "BiRefNet-general-epoch_244.pth"))
_ENGINE = None

_MIN_CUDA_FREE_BYTES = int(os.environ.get("BREFNET_MIN_CUDA_GB", "6")) * 1024 * 1024 * 1024


def _pick_device():
    pref = os.environ.get("BREFNET_DEVICE", "auto").strip().lower()
    if pref == "cpu":
        return "cpu"
    if not torch.cuda.is_available():
        return "cpu"
    if pref == "cuda":
        return "cuda"
    try:
        free_bytes, _ = torch.cuda.mem_get_info()
        if free_bytes >= _MIN_CUDA_FREE_BYTES:
            return "cuda"
    except Exception:
        pass
    return "cpu"


def engine():
    global _ENGINE
    if _ENGINE is None:
        dev = _pick_device()
        m = BiRefNet(bb_pretrained=False)
        sd = check_state_dict(torch.load(WEIGHT, map_location="cpu"))
        m.load_state_dict(sd)
        try:
            m.to(dev).eval()
        except RuntimeError as err:
            if dev == "cuda" and "out of memory" in str(err).lower():
                torch.cuda.empty_cache()
                dev = "cpu"
                m.to(dev).eval()
            else:
                raise
        _ENGINE = (m, dev)
    return _ENGINE


def _infer_mask(im, size=1024):
    global _ENGINE
    m, dev = engine()
    tf = transforms.Compose([transforms.Resize((size, size)), transforms.ToTensor(),
                             transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225])])
    tensor = tf(im).unsqueeze(0)
    try:
        with torch.no_grad():
            pred = m(tensor.to(dev))[-1].sigmoid().cpu()[0, 0].numpy()
    except RuntimeError as err:
        if dev == "cuda" and "out of memory" in str(err).lower():
            torch.cuda.empty_cache()
            dev = "cpu"
            m = m.to(dev).eval()
            _ENGINE = (m, dev)
            with torch.no_grad():
                pred = m(tensor)[-1].sigmoid().cpu()[0, 0].numpy()
        else:
            raise
    return pred


def matte(src, dst, size=1024):
    im = Image.open(src).convert("RGB")
    pred = _infer_mask(im, size=size)
    alpha = Image.fromarray((np.clip(pred, 0, 1) * 255).astype(np.uint8)).resize(im.size, Image.LANCZOS)
    out = im.convert("RGBA"); out.putalpha(alpha)
    # 抹掉原图上的大字号文字（宣传海报标题），避免带进抠图
    try:
        import subprocess, tempfile, os
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            tmp = f.name
        im.save(tmp)
        res = subprocess.run(["tesseract", tmp, "stdout", "-l", "chi_sim+eng", "--psm", "11", "tsv"],
                             capture_output=True, text=True, timeout=60)
        os.unlink(tmp)
        W, H = im.size
        a = np.asarray(out).copy()
        for line in res.stdout.splitlines()[1:]:
            parts = line.split("\t")
            if len(parts) < 12:
                continue
            try:
                conf = float(parts[10])
                x, y, w, h = int(parts[6]), int(parts[7]), int(parts[8]), int(parts[9])
            except ValueError:
                continue
            if conf < 70 or h < H * 0.03:      # 只看大字号的块（海报标题级）
                continue
            pad = int(h * 0.15)
            a[max(0, y - pad):min(H, y + h + pad), max(0, x - pad):min(W, x + w + pad), 3] = 0
        out = Image.fromarray(a, "RGBA")
    except Exception:
        pass
    # 去掉零碎残留（比如海报上的孤立文字），只保留主要连通块
    from scipy import ndimage
    a = np.asarray(out).copy()
    solid = a[..., 3] > 128
    lab, n = ndimage.label(solid)
    if n > 1:
        sizes = ndimage.sum(solid, lab, range(1, n + 1))
        keep = [i + 1 for i, sz in enumerate(sizes) if sz >= sizes.max() * 0.08]
        a[..., 3] = np.where(np.isin(lab, keep), a[..., 3], 0)
        out = Image.fromarray(a, "RGBA")
    bb = out.getbbox()
    if bb: out = out.crop(bb)
    # 切掉贴边的细长残留（海报文字、杂点）：逐行/列看宽度占比，低于主体 15% 的边缘条直接裁掉
    try:
        a = np.asarray(out).copy()
        solid = a[..., 3] > 128
        rows = solid.sum(1); cols = solid.sum(0)
        rmax, cmax = rows.max(), cols.max()
        t = 0
        while t < len(rows) * 0.25 and rows[t] < rmax * 0.15: t += 1
        b = len(rows) - 1
        while b > len(rows) * 0.75 and rows[b] < rmax * 0.15: b -= 1
        l = 0
        while l < len(cols) * 0.25 and cols[l] < cmax * 0.15: l += 1
        r = len(cols) - 1
        while r > len(cols) * 0.75 and cols[r] < cmax * 0.15: r -= 1
        if t > 0 or b < len(rows) - 1 or l > 0 or r < len(cols) - 1:
            out = out.crop((l, t, r + 1, b + 1))
            print("trim", (l, t, r + 1, b + 1), flush=True)
    except Exception:
        pass
    out.save(dst)
    return dst

def _outer_despill(rgba, color_hex):
    """Mild outer-edge-only despill (<=2px from alpha edge) for legacy chroma images."""
    if not color_hex:
        return rgba
    color_hex = color_hex.strip().upper()
    if color_hex not in ("#00FF00", "#0000FF", "#FF00FF"):
        return rgba
    from scipy import ndimage
    a = rgba[..., 3]
    fg = a > 16
    if not fg.any():
        return rgba
    # Only touch pixels within 2px of background (never interior fabric!)
    dist = ndimage.distance_transform_edt(fg)
    edge = fg & (dist <= 2.2)
    if not edge.any():
        return rgba
    out = rgba.copy()
    r = out[..., 0].astype(np.int16)
    g = out[..., 1].astype(np.int16)
    b = out[..., 2].astype(np.int16)
    if color_hex == "#00FF00":
        limit = np.maximum(r, b)
        g = np.where(edge, np.minimum(g, limit + 4), g)
    elif color_hex == "#0000FF":
        limit = np.maximum(r, g)
        b = np.where(edge, np.minimum(b, limit + 4), b)
    elif color_hex == "#FF00FF":
        excess = np.maximum(0, np.minimum(r, b) - g - 4)
        r = np.where(edge, r - excess, r)
        b = np.where(edge, b - excess, b)
    out[..., 0] = np.clip(r, 0, 255).astype(np.uint8)
    out[..., 1] = np.clip(g, 0, 255).astype(np.uint8)
    out[..., 2] = np.clip(b, 0, 255).astype(np.uint8)
    return out


def matte_foreground(src, dst, size=1024, *, despill_hex=None, crop=True):
    """Lossless semantic matting for product foregrounds (no OCR erase, no thin-tip chopping)."""
    from scipy import ndimage
    im = Image.open(src).convert("RGB")
    pred = _infer_mask(im, size=size)
    alpha_im = Image.fromarray((np.clip(pred, 0, 1) * 255).astype(np.uint8)).resize(im.size, Image.LANCZOS)
    alpha = np.asarray(alpha_im).copy()
    # Suppress faint background haze without harming soft anti-aliased edges
    alpha[alpha < 10] = 0
    # Drop tiny isolated dust specks (< 1.5% of main foreground area) while preserving multi-item groups
    solid = alpha > 64
    lab, n = ndimage.label(solid)
    if n > 1:
        sizes = ndimage.sum(solid, lab, range(1, n + 1))
        thresh = max(64.0, float(sizes.max()) * 0.015)
        keep_ids = [i + 1 for i, sz in enumerate(sizes) if sz >= thresh]
        keep_mask = np.isin(lab, keep_ids)
        # Dilate keep_mask slightly (3px) to retain soft anti-aliased boundary around kept objects
        keep_soft = ndimage.binary_dilation(keep_mask, iterations=3)
        alpha = np.where(keep_soft, alpha, 0).astype(np.uint8)
    rgba = np.dstack([np.asarray(im, dtype=np.uint8), alpha])
    if despill_hex:
        rgba = _outer_despill(rgba, despill_hex)
    out = Image.fromarray(rgba, "RGBA")
    if crop:
        bb = out.getchannel("A").point(lambda v: 255 if v > 12 else 0).getbbox()
        if bb:
            pad = 2
            bb = (max(0, bb[0] - pad), max(0, bb[1] - pad),
                  min(out.width, bb[2] + pad), min(out.height, bb[3] + pad))
            out = out.crop(bb)
    out.save(dst)
    return dst


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("src")
    parser.add_argument("dst")
    parser.add_argument("--mode", choices=("default", "foreground"), default="default")
    parser.add_argument("--size", type=int, default=1024)
    parser.add_argument("--despill", default="")
    parser.add_argument("--no-crop", action="store_true")
    args = parser.parse_args()
    if args.mode == "foreground":
        matte_foreground(args.src, args.dst, size=args.size,
                         despill_hex=args.despill or None, crop=not args.no_crop)
    else:
        matte(args.src, args.dst, size=args.size)
    print("ok", args.dst)
