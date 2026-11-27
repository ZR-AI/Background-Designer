"""绿幕抠像：把生成的主播图转成带 alpha 的 PNG（去绿边、羽化、裁边）。"""
import numpy as np
import cv2
from PIL import Image


def looks_like_person(alpha):
    """粗判：物体是否向上伸到画面上半部（人/高物体），用于重试。"""
    import numpy as np
    a = np.asarray(alpha) if not hasattr(alpha, "getchannel") else np.asarray(alpha.getchannel("A"))
    h = a.shape[0]
    rows = (a > 60).mean(axis=1)
    top = np.where(rows > 0.04)[0]
    return bool(len(top) and top[0] < h * 0.42)


def trim_stray_top(rgba):
    """去掉台面层上方混进来的杂件：只保留主要那条横贯画面的台面。"""
    import numpy as np
    a = np.asarray(rgba.getchannel("A")).astype(np.float32) / 255.0
    rows = (a > 0.5).mean(axis=1)
    h = len(rows)
    top = h
    for y in range(h):
        if rows[y] > 0.55:
            # 向下连续 6 行都够宽才算台面起点
            if rows[y:y + 6].mean() > 0.5:
                top = y
                break
    if top >= h - 10:
        return rgba
    arr = np.asarray(rgba).copy()
    arr[:max(0, top - 2), :, 3] = 0
    im = Image.fromarray(arr, "RGBA")
    bbox = im.getchannel("A").point(lambda v: 255 if v > 16 else 0).getbbox()
    return im.crop(bbox) if bbox else im


def has_face(rgba):
    """检测抠像结果里有没有人脸（防止前景层被画进人）。"""
    import cv2
    import numpy as np
    a = np.asarray(rgba.getchannel("A"))
    arr = np.array(rgba.convert("RGB"), dtype=np.uint8, copy=True)
    arr[a < 120] = (128, 128, 128)
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    cas = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    faces = cas.detectMultiScale(gray, scaleFactor=1.12, minNeighbors=6,
                                 minSize=(max(24, gray.shape[1] // 24),) * 2)
    return len(faces) > 0


def key_green(path, out_path=None):
    img = cv2.imread(path, cv2.IMREAD_COLOR)          # BGR
    h, w = img.shape[:2]
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB).astype(np.float32)

    # 背景色取四角中位数
    k = max(6, min(h, w) // 40)
    corners = np.concatenate([
        rgb[:k, :k].reshape(-1, 3), rgb[:k, -k:].reshape(-1, 3),
        rgb[-k:, :k].reshape(-1, 3), rgb[-k:, -k:].reshape(-1, 3)])
    bg = np.median(corners, axis=0)

    dist = np.linalg.norm(rgb - bg, axis=2)
    # 软阈值：离背景色越远越像前景
    lo, hi = 26.0, 78.0
    a = np.clip((dist - lo) / (hi - lo), 0, 1)

    # 绿色溢出判定：g 明显高于 r、b 的像素更可能是背景
    green_excess = rgb[..., 1] - np.maximum(rgb[..., 0], rgb[..., 2])
    a = np.where((green_excess > 26) & (dist < 120), 0.0, a)

    alpha = (a * 255).astype(np.uint8)
    # 去掉孤立噪点、补小洞
    alpha = cv2.morphologyEx(alpha, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    alpha = cv2.morphologyEx(alpha, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))

    # 只保留最大连通域 + 与之相连的区域
    n, lab, stats, _ = cv2.connectedComponentsWithStats((alpha > 40).astype(np.uint8), 8)
    if n > 1:
        idx = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        keep = (lab == idx).astype(np.uint8)
        keep = cv2.dilate(keep, np.ones((9, 9), np.uint8), iterations=2)
        alpha = (alpha * keep)

    # 去绿边（despill）：把绿色压到 r、b 的均值附近
    rgb2 = rgb.copy()
    mask = (alpha > 8)
    ge = green_excess
    spill = mask & (ge > 4)
    avg = (rgb2[..., 0] + rgb2[..., 2]) / 2.0
    rgb2[..., 1] = np.where(spill, np.minimum(rgb2[..., 1], avg + 2), rgb2[..., 1])

    alpha = cv2.GaussianBlur(alpha, (0, 0), 1.0)
    rgba = np.dstack([np.clip(rgb2, 0, 255).astype(np.uint8), alpha])
    im = Image.fromarray(rgba, "RGBA")
    bbox = im.getchannel("A").point(lambda v: 255 if v > 16 else 0).getbbox()
    if bbox:
        im = im.crop(bbox)
    if out_path:
        im.save(out_path)
    return im, bg


if __name__ == "__main__":
    import sys
    im, bg = key_green(sys.argv[1], sys.argv[1].replace("raw_", "cut_").replace(".png", "_rgba.png"))
    print(im.size, "bg", bg)
