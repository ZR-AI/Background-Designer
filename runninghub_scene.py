"""Seedream AI apps for livestream assets and an optional DeepSeek planner."""

import base64
from io import BytesIO
import json
from math import gcd
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import cv2
import numpy as np
from PIL import Image, ImageColor, ImageOps
import requests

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
    return bool((rh_h3.API_KEY or "").strip())


def has_planner():
    return bool(vision._key())


def plan(content, instructions, fields):
    try:
        return live_materials._deepseek_json(
            content, f"{instructions}\n只输出一个 JSON 对象，字段定义如下："
            f"{json.dumps(fields, ensure_ascii=False)}",
        )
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
    for data, _ in references:
        with Image.open(BytesIO(data)) as source:
            preview = source.convert("RGB")
        preview.thumbnail((48, 48))
        samples.extend(np.asarray(preview).reshape(-1, 3).tolist())
    if not samples:
        return _SCREENS[0]
    pixels = np.array(samples, dtype=np.float32)
    return min(_SCREENS, key=lambda color: np.count_nonzero(
        np.linalg.norm(pixels - ImageColor.getrgb(color), axis=1) < 105,
    ))


def _transparent(image, color):
    alpha = image.getchannel("A")
    if alpha.histogram()[0] >= alpha.width * alpha.height * .05 and alpha.getextrema()[1] > 144:
        return image
    pixels = np.asarray(image.convert("RGB"), dtype=np.float32)
    border = np.concatenate((pixels[0], pixels[-1], pixels[:, 0], pixels[:, -1]))
    distances = np.linalg.norm(border - ImageColor.getrgb(color), axis=1)
    border_center = np.median(border, axis=0)
    stable = np.linalg.norm(border - border_center, axis=1)
    if (distances < 100).mean() < .82 or np.median(stable) > 24:
        raise OpenAISceneError("RunningHub 结果没有可抠出的均匀色幕，请尝试重新生成。")
    return matte.remove_plain_bg(image, tol=38, crop=False)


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


def _studio_screen(guide, palette):
    preview = guide.copy()
    preview.thumbnail((96, 96), Image.Resampling.LANCZOS)
    pixels = np.asarray(preview)
    samples = [ImageColor.getrgb(color) for color in palette]
    rgb = np.concatenate((pixels[pixels[..., 3] >= 192, :3], np.array(samples, dtype=np.uint8).reshape(-1, 3)))
    if not len(rgb):
        return _SCREENS[0]
    hsv = cv2.cvtColor(rgb.reshape(1, -1, 3), cv2.COLOR_RGB2HSV)
    return min(_SCREENS, key=lambda color: np.count_nonzero(_chroma_masks(hsv, color)[1]))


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
    # A broad RGB-distance flood fill retains shaded screen patches that touch
    # the stickers. Key them by hue regardless of connectivity, then include
    # the weakly tinted pixels within a narrow ring around those patches.
    radius = min(30, max(6, round(max(image.size) * .02)))
    distance_to_key = cv2.distanceTransform((~core).astype(np.uint8), cv2.DIST_L2, 3)
    alpha[core | ((distance_to_key <= 3) & fringe) | ((distance_to_key <= radius) & shadow)] = 0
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
            if references:
                upload = rh_published.ComfyWorkflowClient(rh_h3.API_KEY).upload_media
                files = []
                for index, (data, mime) in enumerate(references, 1):
                    suffix = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}[mime]
                    path = folder / f"reference_{index:02d}{suffix}"
                    path.write_bytes(data)
                    files.append(upload(str(path))["fileName"])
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
            rh_published.run_app(app_id, values, str(output), timeout=240, queue_wait=60)
            with Image.open(output) as source:
                image = source.convert("RGBA")
            if diagnostic_path is not None:
                shutil.copyfile(output, diagnostic_path)
    except (requests.RequestException, OSError, RuntimeError, ValueError, KeyError) as error:
        detail = str(error).replace(rh_h3.API_KEY, "[已隐藏]") if isinstance(error, RuntimeError) else ""
        raise OpenAISceneError(f"RunningHub 生图失败。{detail[:200]}") from None
    return image


def render(prompt, size, *, references=(), cutout=False, palette=()):
    color = _screen(references, palette) if cutout else None
    if color:
        prompt += (
            f"\n本次输出使用色幕抠图。覆盖上面关于透明画布的描述：主体以外全部填纯色 {color}，"
            "该纯色贯穿画面的四边、角落和各个主体之间的空白，均匀无光影、无渐变、无棋盘格。"
            "主体保持原配色，外侧不要阴影、假透明图案或色幕反光。"
        )
    image = _execute(prompt, size, references)
    return _transparent(image, color) if color else image
