"""Seedream AI apps for livestream assets and an optional DeepSeek planner."""

import base64
from io import BytesIO
import json
from math import gcd
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

import cv2
import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageOps
import requests
from scipy import ndimage

import live_materials
import matte
from openai_scene import OpenAISceneError
import rh_h3
import rh_published
import vision


TEXT_APP = "2121561281105850370"
IMAGE_APP = "2120340341193793538"
_IMAGE_NODES = tuple(str(i) for i in range(2, 12))
_SCREENS = ("#00FF00", "#FF00FF", "#0000FF")


def ready():
    return bool(rh_h3.all_keys())


def birefnet_ready():
    """Return True when local GPU/CPU BiRefNet matting is configured and present on disk."""
    py = os.environ.get("BREFNET_PY", "").strip()
    weight = os.environ.get("BREFNET_WEIGHT", "").strip()
    mod = os.environ.get("BREFNET_MODULE", "").strip()
    return bool(py and weight and mod and Path(py).is_file() and Path(weight).is_file() and Path(mod).is_dir())


def _neutral_backdrop(references):
    """Choose pure white (#FFFFFF) or soft light gray (#E2E6EC) for studio BiRefNet matting."""
    # Exclude the trailing style-backdrop reference when multiple refs are supplied.
    product_refs = references[:-1] if len(references) > 1 else references
    chunks = []
    for data, _ in product_refs:
        try:
            with Image.open(BytesIO(data)) as source:
                preview = source.convert("RGB")
            preview.thumbnail((64, 64), Image.Resampling.LANCZOS)
            arr = np.asarray(preview, dtype=np.uint8)
            # Sample central 70% to avoid existing white e-commerce margins in product photos
            h, w = arr.shape[:2]
            cy0, cy1 = max(0, int(h * 0.15)), max(1, int(h * 0.85))
            cx0, cx1 = max(0, int(w * 0.15)), max(1, int(w * 0.85))
            chunks.append(arr[cy0:cy1, cx0:cx1].reshape(-1, 3))
        except Exception:
            continue
    if chunks:
        rgb = np.concatenate(chunks, axis=0)
        hsv = cv2.cvtColor(rgb.reshape(1, -1, 3), cv2.COLOR_RGB2HSV)[0]
        bright_white = (hsv[:, 2] >= 215) & (hsv[:, 1] <= 32)
        if float(bright_white.mean()) >= 0.55:
            return "#E2E6EC", "均匀浅中性灰影棚底 #E2E6EC"
    return "#FFFFFF", "均匀纯白影棚底 #FFFFFF"


def _studio_plain_cutout(image):
    """Fast CPU Lab-plane + gradient-barrier border-connected cutout for 3D sticker-showcase foregrounds.

    Preserves light/cream 3D sticker arch backplates that salient-object models (like BiRefNet)
    often mistake for studio wall background, while cleanly stripping studio floor shadows and
    never touching interior product colors.
    """
    rgb = np.asarray(image.convert("RGB"), dtype=np.uint8)
    h, w = rgb.shape[:2]
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)

    ys, xs = np.mgrid[0:h, 0:w]
    bmask = np.zeros((h, w), dtype=bool)
    bmask[:10, :] = True
    bmask[-10:, :] = True
    bmask[:, :10] = True
    bmask[:, -10:] = True

    # Fit a smooth 2D studio backdrop surface (linear in x, quadratic in y) with
    # 2-pass trimmed least squares to tolerate studio wall-to-floor lighting sweep.
    by, bx = ys[bmask], xs[bmask]
    xn = bx.astype(np.float32) / w
    yn = by.astype(np.float32) / h
    A = np.stack([np.ones_like(xn, dtype=np.float32), xn, yn, yn * yn], axis=1)
    border_lab = lab[bmask]
    inliers = np.ones(len(bx), dtype=bool)
    coefs = []
    resid = np.zeros(len(bx), dtype=np.float32)
    for _ in range(2):
        coefs = []
        fitted = np.zeros_like(border_lab)
        for c in range(3):
            coef, _, _, _ = np.linalg.lstsq(A[inliers], border_lab[inliers, c], rcond=None)
            coefs.append(coef)
            fitted[:, c] = A @ coef
        resid = np.linalg.norm(border_lab - fitted, axis=1)
        inliers = resid < max(10.0, float(np.percentile(resid, 85)) + 3.0)
    if float(np.percentile(resid, 75)) > 20.0:
        raise OpenAISceneError("RunningHub 结果边框不够均匀，无法分离纯底贴片橱窗。")

    xn_f = xs.astype(np.float32) / w
    yn_f = ys.astype(np.float32) / h
    bg_plane = np.zeros_like(lab)
    for c, coef in enumerate(coefs):
        bg_plane[..., c] = coef[0] + coef[1] * xn_f + coef[2] * yn_f + coef[3] * (yn_f * yn_f)

    dist_plane = np.linalg.norm(lab - bg_plane, axis=2)
    ab_dist = np.hypot(lab[..., 1] - bg_plane[..., 1], lab[..., 2] - bg_plane[..., 2])
    l_diff = bg_plane[..., 0] - lab[..., 0]

    lab_blur = cv2.GaussianBlur(lab, (3, 3), 0.8)
    gx = np.sqrt(sum(cv2.Sobel(lab_blur[..., c], cv2.CV_32F, 1, 0, ksize=3) ** 2 for c in range(3)))
    gy = np.sqrt(sum(cv2.Sobel(lab_blur[..., c], cv2.CV_32F, 0, 1, ksize=3) ** 2 for c in range(3)))
    grad = np.hypot(gx, gy)

    bg_cand = (
        ((dist_plane < 15.0) & (grad < 28.0))
        | ((ab_dist < 4.5) & (l_diff > -16.0) & (l_diff < 92.0) & (grad < 15.0))
    )
    _, labels = cv2.connectedComponents(bg_cand.astype(np.uint8), connectivity=8)
    edge_ids = (
        set(np.unique(labels[0, :]))
        | set(np.unique(labels[-1, :]))
        | set(np.unique(labels[:, 0]))
        | set(np.unique(labels[:, -1]))
    )
    edge_ids.discard(0)
    bg_mask = np.isin(labels, list(edge_ids))

    for _ in range(3):
        near = ndimage.binary_dilation(bg_mask, iterations=1)
        peel = near & (~bg_mask) & (
            ((dist_plane < 22.0) & (l_diff > -14.0))
            | ((ab_dist < 5.5) & (l_diff > -12.0) & (l_diff < 85.0))
        )
        if not peel.any():
            break
        bg_mask |= peel

    fg = ~bg_mask
    fg = ndimage.binary_fill_holes(fg)
    fg = ndimage.binary_opening(fg, structure=np.ones((3, 3)))
    lab_fg, n = ndimage.label(fg)
    if n > 1:
        sizes = ndimage.sum(fg, lab_fg, range(1, n + 1))
        keep = [i + 1 for i, sz in enumerate(sizes) if sz >= max(64.0, float(sizes.max()) * 0.015)]
        fg = np.isin(lab_fg, keep)

    fg_ratio = float(fg.mean())
    if fg_ratio < 0.04 or fg_ratio > 0.90:
        raise OpenAISceneError("RunningHub 纯底前景分离异常，正在重试或切换抠图方式。")

    alpha = np.where(fg, 255, 0).astype(np.uint8)
    alpha = cv2.GaussianBlur(alpha, (0, 0), 0.9)
    return Image.fromarray(np.dstack([rgb, alpha]), "RGBA")


def _top_studio_cutout(image):
    """Top-border-only Lab-plane flood-fill cutout for full-bleed livestream tables.

    Samples and floods strictly from the top studio backdrop above the counter & products,
    so the full-width tabletop and front desk apron touching left, right, and bottom edges
    remain 100% solid (alpha=255) with zero edge gaps or missing corners.
    """
    rgb = np.asarray(image.convert("RGB"), dtype=np.uint8)
    h, w = rgb.shape[:2]
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)

    ys, xs = np.mgrid[0:h, 0:w]
    top_band = max(12, round(h * 0.02))
    side_h = max(top_band, round(h * 0.22))
    bmask = np.zeros((h, w), dtype=bool)
    bmask[:top_band, :] = True
    bmask[:side_h, :10] = True
    bmask[:side_h, -10:] = True

    by, bx = ys[bmask], xs[bmask]
    xn = bx.astype(np.float32) / w
    yn = by.astype(np.float32) / h
    A = np.stack([np.ones_like(xn, dtype=np.float32), xn, yn], axis=1)
    border_lab = lab[bmask]
    inliers = np.ones(len(bx), dtype=bool)
    coefs = []
    resid = np.zeros(len(bx), dtype=np.float32)
    for _ in range(2):
        coefs = []
        fitted = np.zeros_like(border_lab)
        for c in range(3):
            coef, _, _, _ = np.linalg.lstsq(A[inliers], border_lab[inliers, c], rcond=None)
            coefs.append(coef)
            fitted[:, c] = A @ coef
        resid = np.linalg.norm(border_lab - fitted, axis=1)
        inliers = resid < max(10.0, float(np.percentile(resid, 85)) + 3.0)
    if float(np.percentile(resid, 75)) > 20.0:
        raise OpenAISceneError("RunningHub 桌台图顶部背景不够均匀，无法精准分离。")

    xn_f = xs.astype(np.float32) / w
    yn_f = ys.astype(np.float32) / h
    bg_plane = np.zeros_like(lab)
    for c, coef in enumerate(coefs):
        bg_plane[..., c] = coef[0] + coef[1] * xn_f + coef[2] * yn_f

    dist_plane = np.linalg.norm(lab - bg_plane, axis=2)
    ab_dist = np.hypot(lab[..., 1] - bg_plane[..., 1], lab[..., 2] - bg_plane[..., 2])
    l_diff = bg_plane[..., 0] - lab[..., 0]

    lab_blur = cv2.GaussianBlur(lab, (3, 3), 0.8)
    gx = np.sqrt(sum(cv2.Sobel(lab_blur[..., c], cv2.CV_32F, 1, 0, ksize=3) ** 2 for c in range(3)))
    gy = np.sqrt(sum(cv2.Sobel(lab_blur[..., c], cv2.CV_32F, 0, 1, ksize=3) ** 2 for c in range(3)))
    grad = np.hypot(gx, gy)

    bg_cand = (
        ((dist_plane < 16.0) & (grad < 28.0))
        | ((ab_dist < 4.8) & (l_diff > -40.0) & (l_diff < 95.0) & (grad < 16.0))
    )
    _, labels = cv2.connectedComponents(bg_cand.astype(np.uint8), connectivity=8)
    # Seed strictly from the top border so the full-width counter below is never entered from bottom/sides.
    top_ids = set(int(v) for v in np.unique(labels[0, :]))
    top_ids.discard(0)
    bg_mask = np.isin(labels, list(top_ids))

    for _ in range(3):
        near = ndimage.binary_dilation(bg_mask, iterations=1)
        peel = near & (~bg_mask) & (
            ((dist_plane < 24.0) & (l_diff > -35.0))
            | ((ab_dist < 5.5) & (l_diff > -35.0) & (l_diff < 85.0))
        )
        if not peel.any():
            break
        bg_mask |= peel

    fg = ~bg_mask
    fg = ndimage.binary_fill_holes(fg)
    fg = ndimage.binary_opening(fg, structure=np.ones((3, 3)))
    lab_fg, n = ndimage.label(fg)
    if n > 1:
        sizes = ndimage.sum(fg, lab_fg, range(1, n + 1))
        keep = [i + 1 for i, sz in enumerate(sizes) if sz >= max(64.0, float(sizes.max()) * 0.015)]
        fg = np.isin(lab_fg, keep)

    fg_ratio = float(fg.mean())
    bottom_solid = float(fg[-3:, :].mean())
    if fg_ratio < 0.12 or fg_ratio > 0.90 or bottom_solid < 0.80:
        raise OpenAISceneError("RunningHub 全宽桌台分离异常或底边未铺满，正在重试。")

    alpha = np.where(fg, 255, 0).astype(np.uint8)
    alpha = cv2.GaussianBlur(alpha, (0, 0), 0.9)
    # Keep bottom-most and side-lower solid desk edges crisp without feather fade
    alpha[-2:, :] = np.where(fg[-2:, :], 255, alpha[-2:, :])
    return Image.fromarray(np.dstack([rgb, alpha]), "RGBA")


def _birefnet_cutout(image, *, despill_hex=None):
    """Run local BiRefNet in an on-demand subprocess so GPU VRAM is freed immediately."""
    py = os.environ.get("BREFNET_PY", "").strip()
    script = str(Path(__file__).resolve().with_name("birefnet_matte.py"))
    with TemporaryDirectory(prefix="birefnet-") as temporary:
        src = Path(temporary) / "input.png"
        dst = Path(temporary) / "output.png"
        image.convert("RGB").save(src, "PNG")
        cmd = [py, script, str(src), str(dst), "--mode", "foreground", "--no-crop"]
        if despill_hex:
            cmd.extend(["--despill", despill_hex])
        env = os.environ.copy()
        if env.get("BREFNET_DEVICE", "auto").strip().lower() == "cpu":
            env["CUDA_VISIBLE_DEVICES"] = ""
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=240, env=env)
        if res.returncode != 0 or not dst.is_file():
            detail = (res.stderr or res.stdout or "").strip()[-180:]
            raise OpenAISceneError(f"本机 BiRefNet 语义抠图失败：{detail or '无输出'}")
        with Image.open(dst) as cut:
            result = cut.convert("RGBA")
    alpha = np.asarray(result)[..., 3]
    if (alpha < 16).mean() < 0.05:
        raise OpenAISceneError("BiRefNet 抠图未分离出背景，请尝试重新生成。")
    if (alpha > 128).mean() < 0.02:
        raise OpenAISceneError("BiRefNet 抠图后主体缺失，请尝试重新生成。")
    return result


def has_planner():
    return bool(vision._key())


def _unwrap_plan(result, fields):
    if not isinstance(result, dict):
        return result
    cleaned = dict(result)
    for key, spec in fields.items():
        if key not in cleaned or not isinstance(spec, dict):
            continue
        expected = spec.get("type")
        val = cleaned[key]
        if expected == "string" and isinstance(val, dict):
            for candidate in ("value", "text", "description", "type"):
                if isinstance(val.get(candidate), str) and val[candidate].strip():
                    cleaned[key] = val[candidate]
                    break
            else:
                parts = [v.strip() for v in val.values() if isinstance(v, str) and v.strip()]
                if parts:
                    cleaned[key] = "；".join(parts)
        elif expected == "number" and isinstance(val, dict):
            for candidate in ("value", "type"):
                if isinstance(val.get(candidate), (int, float)) and not isinstance(val.get(candidate), bool):
                    cleaned[key] = val[candidate]
                    break
    return cleaned


def plan(content, instructions, fields):
    try:
        result = live_materials._deepseek_json(
            content, f"{instructions}\n只输出一个扁平 JSON 对象，每个字段直接填写实际值，"
            f"不要套用 {{\"type\": ...}} 等 schema 包装。字段定义如下："
            f"{json.dumps(fields, ensure_ascii=False)}",
        )
        return _unwrap_plan(result, fields)
    except (requests.RequestException, TypeError, KeyError, IndexError, ValueError, RuntimeError):
        raise OpenAISceneError("DeepSeek 设计方案失败，请检查密钥、模型权限或服务状态。") from None


def plan_image(raw, media_type, *, instructions, prompt, schema_name, fields, additional_images=()):
    content = [{"type": "text", "text": prompt}]
    for index, (data, mime) in enumerate(((raw, media_type), *additional_images), 1):
        encoded = base64.b64encode(data).decode("ascii")
        content.append({"type": "text", "text": f"参考图 {index}"})
        content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}})
    return plan(content, instructions, fields)


def _screen(references, palette):
    samples = [ImageColor.getrgb(color) for color in palette]
    chunks = []
    if samples:
        chunks.append(np.array(samples, dtype=np.uint8).reshape(-1, 3))
    # Prioritize product references (weight x2) and include low-saturation hues (S>=18)
    # so pastel green/blue/pink products never accidentally pick a colliding chroma screen.
    product_refs = references[:-1] if len(references) > 1 else references
    for data, _ in product_refs:
        with Image.open(BytesIO(data)) as source:
            preview = source.convert("RGB")
        preview.thumbnail((64, 64), Image.Resampling.LANCZOS)
        arr = np.asarray(preview, dtype=np.uint8).reshape(-1, 3)
        chunks.append(arr)
        chunks.append(arr)
    if len(references) > 1:
        with Image.open(BytesIO(references[-1][0])) as source:
            preview = source.convert("RGB")
        preview.thumbnail((64, 64), Image.Resampling.LANCZOS)
        chunks.append(np.asarray(preview, dtype=np.uint8).reshape(-1, 3))
    if not chunks:
        return _SCREENS[0]
    rgb = np.concatenate(chunks, axis=0)
    hsv = cv2.cvtColor(rgb.reshape(1, -1, 3), cv2.COLOR_RGB2HSV)

    def _fg_screen_score(color):
        target = np.array([[ImageColor.getrgb(color)]], dtype=np.uint8)
        hue = int(cv2.cvtColor(target, cv2.COLOR_RGB2HSV)[0, 0, 0])
        dist = np.abs(hsv[..., 0].astype(np.int16) - hue)
        dist = np.minimum(dist, 180 - dist)
        # Count both saturated fringe and pastel hue overlap (S >= 18)
        pastel_hit = int(np.count_nonzero((dist <= 24) & (hsv[..., 1] >= 18) & (hsv[..., 2] >= 35)))
        fringe_hit = int(np.count_nonzero(_chroma_masks(hsv, color)[1]))
        tinted = hsv[..., 1] >= 14
        mean_dist = int(np.mean(dist[tinted])) if np.any(tinted) else 0
        return (fringe_hit * 2 + pastel_hit, -mean_dist)

    return min(_SCREENS, key=_fg_screen_score)


def _border_connected(mask, *, allow_bottom_touch=False):
    """Keep only connected components of `mask` that touch allowed outer canvas borders."""
    num_labels, labels = cv2.connectedComponents(mask.astype(np.uint8), connectivity=8)
    if num_labels <= 1:
        return np.zeros_like(mask, dtype=bool)
    edges = [labels[0, :], labels[:, 0], labels[:, -1]]
    if not allow_bottom_touch:
        edges.append(labels[-1, :])
    border_ids = set(int(v) for e in edges for v in np.unique(e))
    border_ids.discard(0)
    if not border_ids:
        return np.zeros_like(mask, dtype=bool)
    return np.isin(labels, list(border_ids))


def _despill(rgba, color):
    """Suppress chroma screen tint on the narrow outer edge ring (<=2.2px) next to keyed-out pixels."""
    alpha = rgba[..., 3]
    fg = alpha > 16
    if not fg.any():
        return rgba
    edge = fg & (cv2.distanceTransform(fg.astype(np.uint8), cv2.DIST_L2, 3) <= 2.2)
    if not edge.any():
        return rgba
    r = rgba[..., 0].astype(np.int16)
    g = rgba[..., 1].astype(np.int16)
    b = rgba[..., 2].astype(np.int16)
    if color == "#00FF00":
        g = np.where(edge, np.minimum(g, np.maximum(r, b) + 4), g)
    elif color == "#0000FF":
        b = np.where(edge, np.minimum(b, np.maximum(r, g) + 4), b)
    elif color == "#FF00FF":
        excess = np.maximum(0, np.minimum(r, b) - g - 4)
        r = np.where(edge, r - excess, r)
        b = np.where(edge, b - excess, b)
    out = rgba.copy()
    out[..., 0] = np.clip(r, 0, 255).astype(np.uint8)
    out[..., 1] = np.clip(g, 0, 255).astype(np.uint8)
    out[..., 2] = np.clip(b, 0, 255).astype(np.uint8)
    return out


def _transparent(image, color, *, allow_bottom_touch=False):
    rgba = np.array(image.convert("RGBA"), dtype=np.uint8)
    alpha = rgba[..., 3]
    if (alpha == 0).mean() >= .05 and alpha.max() > 144:
        return image
    hsv = cv2.cvtColor(rgba, cv2.COLOR_RGB2HSV)
    core, fringe, shadow = _chroma_masks(hsv, color)
    margins = (core[0], core[:, 0], core[:, -1]) if allow_bottom_touch else (core[0], core[-1], core[:, 0], core[:, -1])
    min_mean = .65 if allow_bottom_touch else .67
    min_edge = .35 if allow_bottom_touch else .38
    if np.concatenate(margins).mean() < min_mean or any(edge.mean() < min_edge for edge in margins):
        raise OpenAISceneError("RunningHub 结果没有可抠出的均匀色幕，请尝试重新生成。")
    # Raise the saturation floor dynamically from the actual border screen so
    # glossy white/light surfaces reflecting a faint screen tint are never eaten.
    border_sat_slices = (hsv[0, :, 1], hsv[:, 0, 1], hsv[:, -1, 1]) if allow_bottom_touch else (
        hsv[0, :, 1], hsv[-1, :, 1], hsv[:, 0, 1], hsv[:, -1, 1]
    )
    border_core_sat = np.concatenate([s[m] for s, m in zip(border_sat_slices, margins)])
    if len(border_core_sat):
        sat_floor = max(90, min(122, int(np.median(border_core_sat) * .60)))
        core = core & (hsv[..., 1] >= sat_floor)
    # Restrict core chroma strictly to border-connected background regions so
    # interior pixels of similarly-colored products (e.g. green cloth on green screen)
    # are NEVER punched hollow or washed out by despill.
    bg_core = _border_connected(core, allow_bottom_touch=allow_bottom_touch)
    radius = min(30, max(6, round(max(image.size) * .02)))
    distance_to_key = cv2.distanceTransform((~bg_core).astype(np.uint8), cv2.DIST_L2, 3)
    bg_mask = bg_core | ((distance_to_key <= 3.5) & fringe) | ((distance_to_key <= radius) & shadow)
    alpha[bg_mask] = 0
    if (alpha > 128).mean() < .02:
        raise OpenAISceneError("RunningHub 结果抠图后主体缺失，请尝试重新生成。")
    rgba[..., 3] = alpha
    rgba = _despill(rgba, color)
    return Image.fromarray(rgba)


def _chroma_masks(hsv, color):
    target = np.array([[ImageColor.getrgb(color)]], dtype=np.uint8)
    hue = int(cv2.cvtColor(target, cv2.COLOR_RGB2HSV)[0, 0, 0])
    distance = np.abs(hsv[..., 0].astype(np.int16) - hue)
    distance = np.minimum(distance, 180 - distance)
    saturation = hsv[..., 1]
    chroma = saturation.astype(np.uint16) * hsv[..., 2] // 255
    # Hue survives shadowing and color shifts that can put a key pixel far from
    # the exact RGB tuple. Chroma excludes nearby greys and pastel detail.
    core = (distance <= 19) & (saturation >= 90) & (chroma >= 18)
    fringe = (distance <= 24) & (saturation >= 42) & (chroma >= 10)
    # Dark reflections may shift toward cyan when the key is green. Limit
    # that extension to shadows around detected spill to keep blue faces.
    shadow_hue = distance <= 32
    if color == "#00FF00":
        shadow_hue |= (hsv[..., 0] >= hue) & (hsv[..., 0] <= hue + 56)
    shadow = shadow_hue & (hsv[..., 2] <= 190) & (saturation >= 100) & (chroma >= 35)
    return core, fringe, shadow


def _screen_score(hsv, color):
    overlap = int(np.count_nonzero(_chroma_masks(hsv, color)[1]))
    target = np.array([[ImageColor.getrgb(color)]], dtype=np.uint8)
    hue = int(cv2.cvtColor(target, cv2.COLOR_RGB2HSV)[0, 0, 0])
    tinted = hsv[..., 1] >= 12
    if not np.any(tinted):
        return (overlap, 0)
    hues = hsv[..., 0][tinted].astype(np.int16)
    dist = np.abs(hues - hue)
    dist = np.minimum(dist, 180 - dist)
    return (overlap, -int(np.mean(dist)))


def _studio_screen(guide, palette):
    preview = guide.copy()
    preview.thumbnail((96, 96), Image.Resampling.LANCZOS)
    pixels = np.asarray(preview)
    samples = [ImageColor.getrgb(color) for color in palette]
    rgb = np.concatenate((pixels[pixels[..., 3] >= 192, :3], np.array(samples, dtype=np.uint8).reshape(-1, 3)))
    if not len(rgb):
        return _SCREENS[0]
    hsv = cv2.cvtColor(rgb.reshape(1, -1, 3), cv2.COLOR_RGB2HSV)
    return min(_SCREENS, key=lambda color: _screen_score(hsv, color))


def _clean_chroma(image, color):
    rgba = np.array(image.convert("RGBA"), dtype=np.uint8)
    alpha = rgba[..., 3]
    hsv = cv2.cvtColor(rgba, cv2.COLOR_RGB2HSV)
    core, fringe, shadow = _chroma_masks(hsv, color)
    if (alpha == 0).mean() < .05:
        # Allow shadows and channel drift while still requiring screen color
        # around the externally visible sheet. A backdrop the model replaced
        # with a textured scene should still be rejected.
        margins = (core[0], core[-1], core[:, 0], core[:, -1])
        if np.concatenate(margins).mean() < .67 or any(edge.mean() < .38 for edge in margins):
            raise OpenAISceneError("RunningHub 返回图没有保留参考图的纯色色幕，无法提取透明贴片。")
    # Restrict core keying to border-connected chroma so interior decorations
    # (such as green leaves inside a sticker card) are never punched transparent.
    bg_core = _border_connected(core, allow_bottom_touch=False)
    radius = min(30, max(6, round(max(image.size) * .02)))
    distance_to_key = cv2.distanceTransform((~bg_core).astype(np.uint8), cv2.DIST_L2, 3)
    alpha[bg_core | ((distance_to_key <= 3) & fringe) | ((distance_to_key <= radius) & shadow)] = 0
    return Image.fromarray(rgba)


def render_studio(prompt, size, *, guide, palette=(), diagnostic_path=None):
    """Use a color-keyed layout reference, then extract an RGBA sticker sheet."""
    guide = guide.convert("RGBA")
    color = _studio_screen(guide, palette)
    layout = ImageOps.contain(guide, size, Image.Resampling.LANCZOS)
    reference = Image.new("RGBA", size, color)
    reference.alpha_composite(layout, ((size[0] - layout.width) // 2, (size[1] - layout.height) // 2))
    with BytesIO() as buffer:
        reference.convert("RGB").save(buffer, "PNG")
        references = ((buffer.getvalue(), "image/png"),)
    prompt += (
        "\n将参考图视为几何模板，只重绘五个底板内部的外形细节、材质和配色。"
        f"保持参考图中五个组件的位置、大小和间隙。画布四边、底板之间和底板之外原样保留色值 {color}，"
        "用单一纯色填充，不添加光影、渐变、棋盘格、剪影、飘散配件或色幕反射。"
        "每块牌面的文字区保持浅色、平整、无字。"
    )
    if diagnostic_path is not None:
        Path(diagnostic_path).with_name("prompt.txt").write_text(prompt, encoding="utf-8")
    image = _execute(prompt, size, references, diagnostic_path=diagnostic_path)
    return _clean_chroma(image, color)


def _execute(prompt, size, references, *, diagnostic_path=None):
    if not ready():
        raise OpenAISceneError("请先在服务端配置 RH_API_KEY。")
    if len(references) > len(_IMAGE_NODES):
        raise OpenAISceneError("RunningHub 图生图最多接受十张参考图。")
    width, height = size
    try:
        with TemporaryDirectory(prefix="seedream-") as temporary:
            folder = Path(temporary)
            output = folder / "result.png"
            saved_refs = []
            for index, (data, mime) in enumerate(references, 1):
                suffix = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}[mime]
                path = folder / f"reference_{index:02d}{suffix}"
                path.write_bytes(data)
                saved_refs.append(str(path))

            def _run_with_key(key):
                if saved_refs:
                    upload = rh_published.ComfyWorkflowClient(key).upload_media
                    files = [upload(path)["fileName"] for path in saved_refs]
                    # The AI app ships with example images in its first two slots.
                    values = [(node, "image", files[i] if i < len(files) else "None")
                              for i, node in enumerate(_IMAGE_NODES)]
                    values.extend(("1", name, value) for name, value in (
                        ("prompt", prompt), ("width", width), ("height", height),
                        ("resolution", "2K"), ("outputFormat", "png"), ("watermark", "false"),
                    ))
                    app_id = IMAGE_APP
                else:
                    divisor = gcd(width, height)
                    values = [("397", "resolution", "2K"), ("416", "text", prompt),
                              ("409", "text", f"比例：{width // divisor}:{height // divisor}")]
                    app_id = TEXT_APP
                rh_published.run_app(app_id, values, str(output), timeout=240, queue_wait=0, api_key=key)

            rh_h3.with_failover(_run_with_key, queue_wait=180, sleep_seconds=8)
            with Image.open(output) as source:
                image = source.convert("RGBA")
            if diagnostic_path is not None:
                dest = Path(diagnostic_path)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(output, dest)
    except (requests.RequestException, OSError, RuntimeError, ValueError, KeyError) as error:
        detail = rh_h3.redact_keys(error) if isinstance(error, RuntimeError) else ""
        raise OpenAISceneError(f"RunningHub 生图失败。{detail[:200]}") from None
    return image


def _chroma_prompt(prompt, color, *, kind=None):
    cleaned = prompt
    for old, new in (
        ("所有物体之外为真正的透明区域（alpha=0）", f"所有物体之外全部填充均匀纯色幕 {color}"),
        ("所有物体之外为真正的透明区域(alpha=0)", f"所有物体之外全部填充均匀纯色幕 {color}"),
        ("贴片之外为真正透明 alpha=0", f"贴片之外全部填充均匀纯色幕 {color}"),
        ("正方形透明素材图", f"正方形纯色幕（{color}）素材图"),
        ("宽透明间隔", f"宽纯色幕（{color}）间隔"),
        ("独立透明前景", "独立纯色幕前景"),
        ("透明前景", "纯色幕前景"),
    ):
        cleaned = cleaned.replace(old, new)
    cleaned = re.sub(r"无实色底[、，,]?|[、，,]无实色底", "", cleaned)
    if kind == "titles":
        return (
            f"【色幕抠图硬性要求】从第 1 张参考图中只提取两件上下分离的文字组件（上方立体艺术字主标题、下方圆角副标题条），"
            "完全去除背景渐变、光束、圆环、泡泡和星芒装饰。保持原文字内容、字体造型、配色、立体描边和高光完全不变。"
            f"两件组件之间必须留出宽阔明显的水平纯色幕间隔，组件之外与画布四边、四角全部填充完全平整、单一均匀的纯色 {color}，"
            "无渐变、无光影、无落到色幕上的投影、无棋盘格，文字与牌面表面不受色幕反光污染。\n"
            + cleaned
        )
    if kind == "stickers":
        return (
            f"【色幕与排版硬性要求】第 1 张参考图是 2×2 窄长竖牌几何模板，背景为纯色幕 {color}；"
            "第 2 张参考图仅用于提取直播海报的配色、材质和光感，严禁复制海报背景、文字、人物或场景。"
            "严格保持第 1 张参考图中四块竖牌的位置、约 1:2 的窄长竖版比例和相互分离的间距，"
            "只重绘四块竖牌内部的边框造型、立体装饰、材质和颜色。每块牌面中心保留平整、连续、无文字的浅色或高对比文字区。"
            f"画布四边、四个角落、中央十字间隔及四块竖牌之外必须原样保留完全平整的单一纯色 {color}，"
            "不要光影、渐变、投影、棋盘格、散落配件或色幕反光。\n"
            + cleaned
        )
    return (
        f"【色幕抠图硬性要求】画布主体以外的全部背景必须为完全平整、单一均匀的纯色幕 {color}，"
        "一路铺满画布四边和四个角落，无渐变、无暗角、无舞台地面、无投影落到色幕上、无棋盘格。"
        "最后一张背景参考图仅用于匹配整体配色、材质光感和主光方向，严禁把参考图的渐变背景、标题或边缘装饰画进本图。"
        f"整组商品主体（及提示词明确要求的配套陈列道具；若要求无展台/无道具则只画商品本体）完整居中，"
        f"四周留出充足的 {color} 纯色边距，不顶到画布左右边缘；表面保持原本配色，不受 {color} 反光污染。\n"
        + cleaned
    )


def _quad_sticker_guide(size, color):
    """Build a 2x2 vertical-plaque geometric reference sheet on a solid chroma screen."""
    width, height = size
    canvas = Image.new("RGB", (width, height), color)
    draw = ImageDraw.Draw(canvas)
    plate_w = round(width * .19)
    plate_h = round(height * .37)
    radius = max(12, round(plate_w * .16))
    border = max(3, round(plate_w * .025))
    for cx in (width // 4, width * 3 // 4):
        for cy in (height // 4, height * 3 // 4):
            box = (cx - plate_w // 2, cy - plate_h // 2, cx + plate_w // 2, cy + plate_h // 2)
            draw.rounded_rectangle(box, radius=radius, fill="#e8e8e8", outline="#9e9e9e", width=border)
    with BytesIO() as buffer:
        canvas.save(buffer, "PNG")
        return buffer.getvalue(), "image/png"


def full_table_guide(size=(1024, 1024), palette=(), bg_hex="#7A8088"):
    """Build a strictly straight-on (0-degree horizontal) 1:1 broadcast counter geometric guide."""
    width, height = size
    canvas = Image.new("RGB", (width, height), bg_hex)
    draw = ImageDraw.Draw(canvas)

    def _blend(hex_color, target_rgb, ratio):
        try:
            r, g, b = ImageColor.getrgb(hex_color)
        except ValueError:
            r, g, b = target_rgb
        return (
            round(r * (1 - ratio) + target_rgb[0] * ratio),
            round(g * (1 - ratio) + target_rgb[1] * ratio),
            round(b * (1 - ratio) + target_rgb[2] * ratio),
        )

    swatch = palette[0] if len(palette) >= 1 else "#E8E2D8"
    accent = palette[1] if len(palette) >= 2 else swatch
    top_rgb = _blend(swatch, (248, 246, 242), 0.78)
    lip_rgb = _blend(swatch, (212, 206, 198), 0.72)
    front_rgb = _blend(accent, (232, 227, 220), 0.68)
    shadow_rgb = _blend(accent, (186, 180, 172), 0.74)

    y_back = round(height * 0.54)
    y_front = round(height * 0.65)
    y_lip = round(height * 0.668)
    # 0-degree strictly horizontal tabletop + thin bevel lip + tall flat vertical front fascia
    draw.rectangle((0, y_back, width, y_front), fill=top_rgb)
    draw.rectangle((0, y_front, width, y_lip), fill=lip_rgb)
    draw.rectangle((0, y_lip, width, height), fill=front_rgb)
    draw.line([(0, y_back), (width, y_back)], fill=lip_rgb, width=max(2, round(height * 0.002)))
    draw.line([(0, y_lip), (width, y_lip)], fill=shadow_rgb, width=max(2, round(height * 0.003)))

    with BytesIO() as buffer:
        canvas.save(buffer, "PNG")
        return buffer.getvalue(), "image/png"


def _studio_neutral_prompt(prompt, bg_hex, bg_label, *, sticker_style_ref=False, full_bleed_bottom=False):
    cleaned = prompt
    for old, new in (
        ("所有物体之外为真正的透明区域（alpha=0）", f"所有物体之外全部为平整干净的{bg_label}"),
        ("所有物体之外为真正的透明区域(alpha=0)", f"所有物体之外全部为平整干净的{bg_label}"),
        ("正方形透明素材图", f"正方形干净影棚纯底（{bg_hex}）商品静物图"),
        ("宽透明间隔", f"宽纯底（{bg_hex}）间隔"),
        ("独立透明前景", "独立棚拍商品前景"),
        ("透明前景", "棚拍商品前景"),
    ):
        cleaned = cleaned.replace(old, new)
    cleaned = re.sub(r"无实色底[、，,]?|[、，,]无实色底", "", cleaned)
    if full_bleed_bottom:
        return (
            f"【绝对正视图 0° 水平直播桌台硬性要求】1:1 正方形构图，镜头 100% 正对桌台正前方平视拍摄（严格一点正视透视，0 度完全水平）。"
            "最后一张输入图是正视全宽水平桌台的几何位置模板：严格保持模板中桌面的后缘横线、前缘横线与画布底边 100% 水平平行（左端与右端高度完全一致），"
            "绝对禁止任何 30°/45° 斜拍、侧拍视角、斜向桌边或高低倾斜的桌台！"
            "画面下半部分约 46%~54% 是高大稳重、横贯整幅画布的平直直播展示桌台（含水平桌面与平整竖直正面柜体，适配坐姿主播/数字人），"
            "台面与正面柜体必须 100% 无缝顶满画布最左边缘、最右边缘与最底边缘，左右和底边零空隙、不画桌腿、不做圆角内缩底座。"
            "【多件横向桌面陈列硬性要求】严禁只在桌子正中间孤零零摆 1 件商品！必须将多件商品（单图商品自然摆 3~5 件同款，多图商品则全部摆开）沿水平桌面的左、中、右大范围横向铺开陈列（覆盖桌面约 70%~85% 宽度，前后略错落、主次分组，占画面中段约 20%~26% 高度），"
            "桌面上只直接摆放商品本体，严禁在商品背后额外加画框、拱形框或立体背板。"
            f"商品与桌台之上的整个最上方区域（约占画布顶部 22%~30%）必须为完全平整、单一均匀的{bg_label}，一路铺满顶部边缘与左右上角，无渐变、无墙面装饰、无光斑、无暗角、无人物与手部。"
            "赋予桌台细腻高级的真实商业材质（与本套配色协调），桌台正面保持纯净平整，严禁印任何品牌 Logo、汉字、英文、数字标号或贴纸；严格忠实保留每件商品原本的色彩、材质与包装标识。\n"
            + cleaned
        )
    if sticker_style_ref:
        ref_rule = (
            "最后一张输入图是本套直播贴片的视觉风格参考：请严格沿用它的 3D 立体边框造型、材质质感、高光细节、主辅配色与少量边角装饰母题，"
            "将商品主体与同款无字 3D 立体贴片背框/橱窗底座融合成一件完整高级的电商立体商品贴片组件；"
            "严禁在背框、底座或任何位置绘制文字、汉字、英文、数字、价格标签、优惠券或 GO 按钮图标。"
        )
    else:
        ref_rule = (
            "最后一张背景参考图仅用于匹配整体氛围和主光方向，严禁把参考图的渐变背景、标题、光斑或边缘装饰画进本图。"
        )
    return (
        f"【干净纯底棚拍硬性要求】画布主体以外的全部背景必须为完全平整、单一均匀的{bg_label}，"
        "一路铺满画布四边和四个角落，无渐变、无暗角、无舞台地面、无墙地接缝、无落到背景上的重阴影或暖光斑、无棋盘格。"
        f"{ref_rule}"
        "整组主体（立体贴片橱窗背框与商品）完整居中，"
        f"四周留出充足的 {bg_hex} 纯色边距，任何背框/底座/挂架/物体都不得顶到或截断于画布四边；"
        "严格忠实保留每件商品原本的色彩、饱和度、包装标识与材质纹理。\n"
        + cleaned
    )


def render(
    prompt, size, *, references=(), cutout=False, palette=(),
    diagnostic_path=None, kind=None, retries=1, allow_bottom_touch=None,
    sticker_style_ref=False, full_bleed_bottom=False,
):
    is_table = cutout and (kind == "foreground_table" or full_bleed_bottom)
    is_fg = cutout and kind in ("foreground", "foreground_square", "foreground_ground", "foreground_table")
    use_studio_plain = is_fg and (not is_table) and sticker_style_ref
    use_birefnet = is_fg and (not is_table) and (not use_studio_plain) and birefnet_ready()
    use_neutral = is_table or use_studio_plain or use_birefnet
    color = None if use_neutral else (_screen(references, palette) if cutout else None)
    if cutout and kind == "foreground" and size[1] > size[0]:
        render_size = (1536, 1024)
    elif cutout and kind in ("foreground_square", "foreground_ground", "foreground_table"):
        render_size = (1280, 1280)
    else:
        render_size = size
    render_refs = list(references)
    if color and kind == "stickers":
        render_refs = [_quad_sticker_guide(render_size, color), *render_refs]
    if is_table:
        bg_hex, bg_label = "#7A8088", "均匀中性灰影棚底 #7A8088"
        final_prompt = _studio_neutral_prompt(prompt, bg_hex, bg_label, full_bleed_bottom=True)
    elif use_studio_plain:
        bg_hex, bg_label = "#7A8088", "均匀中性灰影棚底 #7A8088"
        final_prompt = _studio_neutral_prompt(prompt, bg_hex, bg_label, sticker_style_ref=True)
    elif use_birefnet:
        bg_hex, bg_label = _neutral_backdrop(references)
        final_prompt = _studio_neutral_prompt(prompt, bg_hex, bg_label, sticker_style_ref=False)
    elif color:
        final_prompt = _chroma_prompt(prompt, color, kind=kind)
    else:
        final_prompt = prompt
    if diagnostic_path is not None:
        diag = Path(diagnostic_path)
        diag.parent.mkdir(parents=True, exist_ok=True)
        diag.with_name(f"{diag.stem}_prompt.txt").write_text(final_prompt, encoding="utf-8")
    attempts = (1 + max(0, int(retries))) if (use_neutral or color) else 1
    bottom_touch = (kind in ("foreground", "foreground_ground", "foreground_table")) if allow_bottom_touch is None else bool(allow_bottom_touch)
    last_error = None
    for attempt in range(1, attempts + 1):
        attempt_diag = None
        if diagnostic_path is not None:
            diag = Path(diagnostic_path)
            attempt_diag = diag if attempt == 1 else diag.with_name(f"{diag.stem}_retry{attempt}{diag.suffix}")
        image = _execute(final_prompt, render_size, render_refs, diagnostic_path=attempt_diag)
        if not use_neutral and not color:
            return image
        try:
            if is_table:
                try:
                    return _top_studio_cutout(image)
                except OpenAISceneError:
                    if birefnet_ready():
                        return _birefnet_cutout(image)
                    raise
            if use_studio_plain:
                try:
                    return _studio_plain_cutout(image)
                except OpenAISceneError:
                    if birefnet_ready():
                        return _birefnet_cutout(image)
                    raise
            if use_birefnet:
                return _birefnet_cutout(image)
            return _transparent(image, color, allow_bottom_touch=bottom_touch)
        except OpenAISceneError as error:
            last_error = error
    raise last_error
