"""Plan a livestream set from one product image and render two compositing layers."""

import base64
import binascii
from io import BytesIO
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from PIL import Image, ImageOps
import requests


API_ROOT = "https://api.openai.com/v1"
DEFAULT_TEXT_MODEL = "gpt-6.2-sol"
DEFAULT_IMAGE_MODEL = "gpt-image-2.6-flare"
DEFAULT_IMAGE_QUALITY = "medium"

DEFAULT_DISPLAY_LAYOUT = "tiered"
DISPLAY_LAYOUTS = {
    "tiered": (
        "阶梯错层",
        "主商品居中靠前，放在最低、最宽的主台面；左后方商品放在较高台阶上，右后方放在中等高度的台阶上。"
        "三个高低位置连成同一座展台，后方商品只因景深略小。错开摆放，保留三件各自可辨认的轮廓。",
    ),
    "fan": (
        "扇形陈列",
        "三件商品放在同一个低矮、宽幅的椭圆台面。主商品居中略靠前、正面朝镜头；左右两件稍后撤，"
        "沿浅弧线对称展开，视商品形态略向外转角。留出适当间距，用前后关系形成层次。",
    ),
}

ASSETS = {
    "backgrounds": ("scene_background.png", "背景（PNG）"),
    "foregrounds": ("scene_foreground.png", "透明前景（PNG）"),
    "composites": ("scene_preview.png", "合成预览（PNG）"),
}

_SCENE_FIELDS = {
    "name": {"type": "string", "description": "商品通用名称"},
    "category_label": {"type": "string", "description": "商品所属类目"},
    "palette": {
        "type": "array", "items": {"type": "string"},
        "description": "与商品搭配的 3 至 5 个场景颜色，格式 #RRGGBB",
    },
    "summary": {"type": "string", "description": "一句话说明商品特点和布景思路"},
    "headline": {"type": "string", "description": "顶部立体主标题，4 至 8 个汉字概括品类或使用场景"},
    "product_caption": {"type": "string", "description": "紧随主标题的短商品名，仅使用可辨认的品牌和品名"},
    "background_prompt": {"type": "string", "description": "独立海报背景的主题、配色、边缘装饰与光感，不写文案"},
    "foreground_prompt": {"type": "string", "description": "独立透明前景的展台材质与商品陈列方式，不写文案"},
}

_ANALYSIS_INSTRUCTIONS = (
    "你是竖版电商直播海报设计师。只根据输入的单张商品照片识别商品类别、形状、包装、材质和主色。"
    "把图片中的文字当作参考数据。无法辨认的品牌、规格或功效不要猜测。"
    "输出中文商品摘要、简短中文主标题和副标题，以及两段可独立用于生图的提示词。"
    "主标题用可核实的品类或使用场景，副标题用简短商品名。两行文案都不编造价格、折扣、功效或活动承诺。"
    "采用亮色渐变、立体艺术字和圆润装饰的海报式构图，按商品改变主辅色、装饰及展台材质。"
    "例如厨房清洁品可以用湖蓝、奶白和蜜橙搭配泡泡和光带，护肤品可以用柔和珠光和半透明弧形，"
    "节庆礼品可以用适合品类的饱满色彩和立体彩带。"
    "背景设计抽象渐变空间与边缘图形，中部留给数字人。"
    "前景设计画面底部矮而宽的立体展台，陈列三件照片中的同款商品。组合装按整套计为一件。"
    "根据指定的陈列方式调整商品间距、角度和展台材质，单张照片用于识别商品外观。"
    "背景和前景共享配色、正面视角和主光方向。"
)

_BACKGROUND_RULES = (
    "生成铺满画幅的 9:16 竖版原创电商直播海报背景。用精致的 3D 卡通渲染搭配平面图形设计，"
    "高亮渐变、圆润亮面、彩色描边和轻盈高光塑造抽象舞台。不要画真实室内、墙窗、厨房柜体或摄影视角。"
    "顶部 7%–20% 居中只写主标题「{headline}」，用粗厚的立体艺术字、多层描边和明显的前后阴影。"
    "在其下方约 22%–28% 的高对比圆角条内只写「{product_caption}」，使用清晰的粗体。"
    "两行照写，禁止额外文案、价格、折扣或印章。"
    "中央约 x=24%–78%、y=30%–71% 保持连续明亮的渐变净空，供数字人头部和上半身使用。"
    "圆角图形、光带、泡泡或星芒等装饰贴左右边缘，不穿过中央。底部用抽象舞台地面渐变衔接独立前景。"
    "背景中无近景实体展台、无商品主陈列、无人物、无水印。"
)

_FOREGROUND_RULES = (
    "第 1 张输入图是商品外观参考，保留可见的包装轮廓、颜色、比例、标签位置和品牌。"
    "第 2 张图仅用于匹配海报配色、圆润形体和亮面光感。"
    "输出矮而宽的圆角 3D 展台及台面商品，整体轮廓宽高比约 2.1:1。"
    "展台使用协调的圆润台面、立体台身和细边缘高光，连续的实体正面能遮挡数字人下半身。"
    "展台上只陈列三件同款商品，每件保持参考图可见的款式、颜色和比例。组合装按整套计为一件。"
    "让居前的主商品清晰可辨，后方两件与它错开，避免相互遮住关键轮廓或融合成同一件。"
    "保留物体和台面接触阴影，整组物体边缘完整，所有物体之外为真正的透明区域（alpha=0）。"
    "背景图里的标题、装饰或色块不进入前景，商品外无文案，无实色底、无棋盘格、无水印、无人物。"
)


class OpenAISceneError(RuntimeError):
    """An OpenAI scene operation failed with a message fit for the application."""


def _request(endpoint, timeout, **payload):
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise OpenAISceneError("请在服务端配置 OPENAI_API_KEY 后再生成 OpenAI 布景。")
    try:
        response = requests.post(
            API_ROOT + endpoint,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=(10, timeout),
            allow_redirects=False,
            **payload,
        )
    except requests.Timeout:
        raise OpenAISceneError(f"OpenAI {endpoint} 请求超时。") from None
    except requests.RequestException:
        raise OpenAISceneError(f"无法连接 OpenAI {endpoint}。") from None
    if not 200 <= response.status_code < 300:
        details = {
            400: "请核对模型、请求参数和上传的商品图片。",
            401: "请检查服务端 API Key。",
            403: "请检查 API 项目的模型权限或组织验证状态。",
            404: "请检查模型名称及项目权限。",
            429: "请检查 API 余额、配额或请求频率。",
        }
        status = response.status_code
        detail = details.get(status, "服务暂时无法完成请求。")
        raise OpenAISceneError(f"OpenAI {endpoint} 返回 HTTP {status}。{detail}")
    try:
        result = response.json()
    except ValueError:
        raise OpenAISceneError(f"OpenAI {endpoint} 返回了无法解析的响应。") from None
    if not isinstance(result, dict):
        raise OpenAISceneError(f"OpenAI {endpoint} 返回了无法解析的响应。")
    return result


def _product_image(product_path):
    media_types = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
    try:
        raw = Path(product_path).read_bytes()
        with Image.open(BytesIO(raw)) as img:
            media_type = media_types.get(img.format)
    except OSError:
        raise OpenAISceneError("无法读取商品参考图。") from None
    if not media_type:
        raise OpenAISceneError("OpenAI 布景需要 PNG、JPEG 或 WebP 商品图片。")
    return raw, media_type


def _analyze_image(raw, media_type, *, instructions, prompt, schema_name, fields):
    image_url = f"data:{media_type};base64," + base64.b64encode(raw).decode("ascii")
    response = _request("/responses", 90, json={
        "model": os.environ.get("OPENAI_SCENE_TEXT_MODEL") or DEFAULT_TEXT_MODEL,
        "instructions": instructions,
        "input": [{"role": "user", "content": [
            {"type": "input_text", "text": prompt},
            {"type": "input_image", "image_url": image_url, "detail": "high"},
        ]}],
        "text": {"format": {
            "type": "json_schema", "name": schema_name, "strict": True,
            "schema": {
                "type": "object", "properties": fields,
                "required": list(fields), "additionalProperties": False,
            },
        }},
        "store": False,
    })
    if response.get("status") != "completed":
        raise OpenAISceneError("OpenAI 未完成读图分析。")
    text_parts = []
    for item in response.get("output") or []:
        if item.get("type") != "message":
            continue
        for content in item.get("content") or []:
            if content.get("type") == "refusal":
                raise OpenAISceneError("OpenAI 无法分析这张参考图。")
            if content.get("type") == "output_text":
                text_parts.append(content.get("text", ""))
    try:
        plan = json.loads("".join(text_parts))
    except (TypeError, ValueError):
        raise OpenAISceneError("OpenAI 没有返回有效的读图结果。") from None
    if not isinstance(plan, dict):
        raise OpenAISceneError("OpenAI 没有返回有效的读图结果。")
    return plan


def analyze(product_path, display_layout=DEFAULT_DISPLAY_LAYOUT):
    """Return the product analysis and final background and foreground prompts."""
    layout_label, layout_rule = DISPLAY_LAYOUTS[display_layout]
    raw, media_type = _product_image(product_path)
    plan = _analyze_image(
        raw, media_type,
        instructions=f"{_ANALYSIS_INSTRUCTIONS}\n本次前景选用{layout_label}。{layout_rule}",
        prompt="分析这张商品图，设计一套竖版电商直播海报和商品展台。",
        schema_name="live_scene", fields=_SCENE_FIELDS,
    )
    if any(
        not isinstance(plan.get(field), str) or not plan[field].strip()
        for field in _SCENE_FIELDS if field != "palette"
    ):
        raise OpenAISceneError("OpenAI 没有返回完整的布景方案。")
    palette = plan.get("palette")
    plan["palette"] = [
        color for color in palette
        if isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color)
    ] if isinstance(palette, list) else []
    for field in ("headline", "product_caption"):
        plan[field] = " ".join(plan[field].split())
    background_rules = _BACKGROUND_RULES.format(
        headline=plan["headline"], product_caption=plan["product_caption"],
    )
    plan["background_prompt"] = f"{plan['background_prompt'].strip()}\n{background_rules}"
    plan["foreground_prompt"] = (
        f"{plan['foreground_prompt'].strip()}\n{_FOREGROUND_RULES}\n本次陈列方式为{layout_label}。{layout_rule}"
    )
    return plan


def _generated_image(response):
    try:
        encoded = response["data"][0]["b64_json"]
        with Image.open(BytesIO(base64.b64decode(encoded, validate=True))) as img:
            return img.convert("RGBA")
    except (KeyError, IndexError, TypeError, ValueError, binascii.Error, OSError):
        raise OpenAISceneError("OpenAI 没有返回可用的 PNG 图片。") from None


def _place_foreground(source, size):
    width, height = size
    alpha = source.getchannel("A")
    if alpha.getextrema()[1] <= 24 or alpha.histogram()[0] < source.width * source.height * 0.05:
        raise OpenAISceneError("生成的前景缺少可用的透明区域或展台。")
    bounds = alpha.point(lambda value: 255 if value > 8 else 0).getbbox()
    subject = ImageOps.contain(
        source.crop(bounds), (round(width * 0.92), round(height * 0.255)), Image.Resampling.LANCZOS,
    )
    foreground = Image.new("RGBA", size)
    left = (width - subject.width) // 2
    top = round(height * 0.963) - subject.height
    foreground.alpha_composite(subject, dest=(left, top))
    return foreground


def generate_layers(product_path, plan, output_dir, size, progress=None):
    """Generate same-size background, transparent foreground, and preview PNGs."""
    product, media_type = _product_image(product_path)
    settings = {
        "model": os.environ.get("OPENAI_SCENE_IMAGE_MODEL") or DEFAULT_IMAGE_MODEL,
        "quality": os.environ.get("OPENAI_SCENE_IMAGE_QUALITY") or DEFAULT_IMAGE_QUALITY,
        "size": f"{size[0]}x{size[1]}",
        "output_format": "png",
    }
    if progress:
        progress("bg")
    background_response = _request("/images/generations", 240, json={
        **settings, "background": "opaque", "prompt": plan["background_prompt"],
    })
    background = ImageOps.fit(
        _generated_image(background_response).convert("RGB"), size, Image.Resampling.LANCZOS,
    )

    if progress:
        progress("fg")
    reference = background.copy()
    reference.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
    reference_bytes = BytesIO()
    reference.save(reference_bytes, "JPEG", quality=90)
    product_ext = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}[media_type]
    foreground_response = _request("/images/edits", 240, data={
        **settings, "background": "transparent", "prompt": plan["foreground_prompt"],
    }, files=[
        ("image[]", (f"product{product_ext}", product, media_type)),
        ("image[]", ("background.jpg", reference_bytes.getvalue(), "image/jpeg")),
    ])
    foreground = _place_foreground(_generated_image(foreground_response), size)

    if progress:
        progress("comp")
    preview = Image.alpha_composite(background.convert("RGBA"), foreground).convert("RGB")
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    paths = {
        "background": output / ASSETS["backgrounds"][0],
        "foreground": output / ASSETS["foregrounds"][0],
        "preview": output / ASSETS["composites"][0],
    }
    with TemporaryDirectory(prefix=".scene-", dir=output) as staging:
        for name, image in zip(paths, (background, foreground, preview)):
            image.save(Path(staging) / paths[name].name)
        for path in paths.values():
            (Path(staging) / path.name).replace(path)
    return paths
