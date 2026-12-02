"""Split a generated poster background into clean backdrop, transparent headline, and transparent subhead."""

from io import BytesIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np
from PIL import Image, ImageOps

import openai_scene
from openai_scene import OpenAISceneError


ASSETS = {
    "backdrop": ("scene_backdrop.png", "无字背景底图"),
    "headline": ("scene_headline.png", "顶部主标题（透明）"),
    "subhead": ("scene_subhead.png", "副标题（透明）"),
}


def _encode_image(image, fmt="PNG", max_side=1600):
    copy = image.convert("RGB")
    if max(copy.size) > max_side:
        copy.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    buf = BytesIO()
    if fmt == "JPEG":
        copy.save(buf, "JPEG", quality=92)
        return buf.getvalue(), "image/jpeg"
    copy.save(buf, "PNG")
    return buf.getvalue(), "image/png"


def _clean_piece(piece, pad=8):
    rgba = np.array(piece.convert("RGBA"), dtype=np.uint8)
    alpha = rgba[..., 3]
    solid = (alpha >= 96).astype(np.uint8)
    if not solid.any():
        return None
    # Remove tiny stray dust specks while preserving all real characters & strokes
    num, labels, stats, _ = cv2.connectedComponentsWithStats(solid)
    if num > 1:
        max_area = int(stats[1:, cv2.CC_STAT_AREA].max())
        min_keep = max(16, int(max_area * 0.004))
        keep = np.zeros_like(solid, dtype=bool)
        for idx in range(1, num):
            if stats[idx, cv2.CC_STAT_AREA] >= min_keep:
                keep |= (labels == idx)
        # Keep anti-aliased edge pixels adjacent to kept components
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
        keep_dilated = cv2.dilate(keep.astype(np.uint8), kernel).astype(bool)
        rgba[~keep_dilated, 3] = 0
    cleaned = Image.fromarray(rgba, "RGBA")
    bounds = cleaned.getchannel("A").point(lambda v: 255 if v >= 24 else 0).getbbox()
    if not bounds:
        return None
    x0, y0, x1, y1 = bounds
    return cleaned.crop((
        max(0, x0 - pad), max(0, y0 - pad),
        min(cleaned.width, x1 + pad), min(cleaned.height, y1 + pad),
    ))


def _split_title_pair(sheet):
    """Separate upper 3D headline and lower subtitle bar from a transparent top sheet."""
    rgba = sheet.convert("RGBA")
    alpha = np.asarray(rgba.getchannel("A"), dtype=np.uint8)
    solid = alpha >= 112
    ys = np.where(solid.any(axis=1))[0]
    xs = np.where(solid.any(axis=0))[0]
    if len(ys) < 20 or len(xs) < 20:
        raise OpenAISceneError("抠出的标题图层为空或面积过小")
    top_y, bot_y = int(ys[0]), int(ys[-1]) + 1
    left_x, right_x = int(xs[0]), int(xs[-1]) + 1
    span_y = bot_y - top_y
    span_x = right_x - left_x
    if span_y < 40 or span_x < 80:
        raise OpenAISceneError("抠出的标题与副标题尺寸不足")

    row_counts = solid[top_y:bot_y, left_x:right_x].sum(axis=1)
    lo = max(1, int(span_y * 0.28))
    hi = min(span_y - 1, int(span_y * 0.80))
    band = row_counts[lo:hi]
    if not len(band):
        raise OpenAISceneError("无法在主标题与副标题之间找到分隔缝隙")

    # Prefer the widest contiguous clean gap (row occupancy <= 1% of span_x).
    gap_thresh = max(1, int(span_x * 0.01))
    is_gap = band <= gap_thresh
    if is_gap.any():
        best_start = best_len = cur_start = cur_len = 0
        for i, flag in enumerate(is_gap):
            if flag:
                if cur_len == 0:
                    cur_start = i
                cur_len += 1
                if cur_len > best_len:
                    best_start, best_len = cur_start, cur_len
            else:
                cur_len = 0
        split_y = top_y + lo + best_start + best_len // 2
    else:
        min_idx = int(np.argmin(band))
        if band[min_idx] > span_x * 0.06:
            raise OpenAISceneError("主标题与副标题粘连在一起，无法自动拆分")
        split_y = top_y + lo + min_idx

    headline = _clean_piece(rgba.crop((0, 0, rgba.width, split_y)))
    subhead = _clean_piece(rgba.crop((0, split_y, rgba.width, rgba.height)))
    if not headline or not subhead:
        raise OpenAISceneError("拆分后缺少主标题或副标题图层")
    if headline.width < headline.height * 1.15 or subhead.width < subhead.height * 1.3:
        raise OpenAISceneError("拆分出的主标题或副标题比例异常")
    return headline, subhead


def split_background(background_path, plan, output_dir, *, renderer=None, diagnostic_dir=None, progress=None):
    """Split scene_background.png into text-free backdrop + transparent headline & subhead."""
    with Image.open(background_path) as src:
        bg_image = src.convert("RGB")
    size = bg_image.size
    headline_text = ((plan or {}).get("headline") or "").strip()
    subhead_text = ((plan or {}).get("product_caption") or "").strip()
    palette = (plan or {}).get("palette") or ()
    diag = Path(diagnostic_dir) if diagnostic_dir is not None else None

    full_ref = _encode_image(bg_image, fmt="JPEG", max_side=1600)
    top_h = max(64, round(size[1] * 0.34))
    top_crop = bg_image.crop((0, 0, size[0], top_h))
    top_ref = _encode_image(top_crop, fmt="PNG", max_side=1600)

    title_hint = f"「{headline_text}」" if headline_text else "顶部立体大字"
    sub_hint = f"「{subhead_text}」" if subhead_text else "下方圆角副标题条"

    backdrop_prompt = (
        f"参考第 1 张 9:16 竖版电商直播海报，完整去除顶部的主标题立体字{title_hint}和下方的圆角副标题条{sub_hint}，"
        "同时清除标题落到背景上的投影和外发光。用周围原有的亮色渐变、斜射光束与柔和质感无缝补全原文字所在区域，"
        "画面其余全部元素（整体配色、左右漂浮光带、泡泡、星芒装饰和底部抽象舞台地面）与第 1 张图保持完全一致。"
        "输出一张干净、无任何文字、字母、数字、标题牌或水印的纯净竖版海报背景底图。"
    )
    titles_prompt = (
        f"从第 1 张参考图中精确提取两件相互分离的顶部文字组件："
        f"上方是立体艺术字主标题{title_hint}，下方是独立的圆角条副标题{sub_hint}。"
        "完整保留两者的原文字内容、字体造型、配色、多层立体描边、质感和高光，不得修改、删减或增加任何字符。"
        "完全去除原图中的海报背景渐变、光束、圆环、泡泡和星芒装饰，只在两件组件之间留出宽阔清晰的水平空白间隔，"
        "所有物体之外为真正的透明区域（alpha=0），无实色底、无棋盘格、无水印。"
    )

    if progress:
        progress("split_bg")
    if renderer:
        clean_bg = openai_scene._call_renderer(
            renderer, backdrop_prompt, size, references=[full_ref],
            cutout=False, palette=palette,
            diagnostic_path=(diag / "backdrop_raw.png") if diag else None,
            kind="backdrop",
        )
    else:
        settings = {
            "model": os.environ.get("OPENAI_SCENE_IMAGE_MODEL") or openai_scene.DEFAULT_IMAGE_MODEL,
            "quality": os.environ.get("OPENAI_SCENE_IMAGE_QUALITY") or openai_scene.DEFAULT_IMAGE_QUALITY,
            "size": f"{size[0]}x{size[1]}",
            "output_format": "png",
            "background": "opaque",
        }
        resp = openai_scene._request(
            "/images/edits", 240,
            data={**settings, "prompt": backdrop_prompt},
            files=[("image[]", ("background.jpg", *full_ref))],
        )
        clean_bg = openai_scene._generated_image(resp)
    backdrop = ImageOps.fit(clean_bg.convert("RGB"), size, Image.Resampling.LANCZOS)

    if progress:
        progress("split_titles")
    last_error = None
    headline_img = subhead_img = None
    for attempt in range(1, 3):
        try:
            if renderer:
                attempt_diag = None
                if diag:
                    attempt_diag = diag / ("titles_raw.png" if attempt == 1 else f"titles_raw_retry{attempt}.png")
                sheet = openai_scene._call_renderer(
                    renderer, titles_prompt, (1536, 1024), references=[top_ref],
                    cutout=True, palette=palette,
                    diagnostic_path=attempt_diag,
                    kind="titles",
                    retries=0,
                )
            else:
                resp = openai_scene._request(
                    "/images/edits", 240,
                    data={
                        "model": os.environ.get("OPENAI_SCENE_IMAGE_MODEL") or openai_scene.DEFAULT_IMAGE_MODEL,
                        "quality": os.environ.get("OPENAI_SCENE_IMAGE_QUALITY") or openai_scene.DEFAULT_IMAGE_QUALITY,
                        "size": "1536x1024",
                        "output_format": "png",
                        "background": "transparent",
                        "prompt": titles_prompt,
                    },
                    files=[("image[]", ("top_crop.png", *top_ref))],
                )
                sheet = openai_scene._generated_image(resp)
            headline_img, subhead_img = _split_title_pair(sheet)
            break
        except OpenAISceneError as error:
            last_error = error
    if headline_img is None or subhead_img is None:
        raise last_error or OpenAISceneError("拆分主标题与副标题失败")

    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    paths = {
        "backdrop": output / ASSETS["backdrop"][0],
        "headline": output / ASSETS["headline"][0],
        "subhead": output / ASSETS["subhead"][0],
    }
    with TemporaryDirectory(prefix=".split-", dir=output) as staging:
        backdrop.save(Path(staging) / paths["backdrop"].name)
        headline_img.save(Path(staging) / paths["headline"].name)
        subhead_img.save(Path(staging) / paths["subhead"].name)
        for path in paths.values():
            (Path(staging) / path.name).replace(path)
    return paths
