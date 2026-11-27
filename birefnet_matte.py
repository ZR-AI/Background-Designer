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

def engine():
    global _ENGINE
    if _ENGINE is None:
        m = BiRefNet(bb_pretrained=False)
        dev = "cuda" if torch.cuda.is_available() else "cpu"
        m.to(dev).eval()
        sd = check_state_dict(torch.load(WEIGHT, map_location="cpu"))
        m.load_state_dict(sd)
        _ENGINE = (m, dev)
    return _ENGINE

def matte(src, dst, size=1024):
    m, dev = engine()
    im = Image.open(src).convert("RGB")
    tf = transforms.Compose([transforms.Resize((size, size)), transforms.ToTensor(),
                             transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225])])
    with torch.no_grad():
        pred = m(tf(im).unsqueeze(0).to(dev))[-1].sigmoid().cpu()[0, 0].numpy()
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

if __name__ == "__main__":
    matte(sys.argv[1], sys.argv[2])
    print("ok", sys.argv[2])
