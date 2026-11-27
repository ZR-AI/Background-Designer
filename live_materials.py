"""依次生成直播海报背景、商品展台前景和合成整图。"""

import base64
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from PIL import Image
import requests

import matte
import rh_h3
import rh_published
import vision
from runninghub_client import ComfyWorkflowClient


POSTER_APP = "2061830392012955649"
COMPOSITE_APP = "2032501232161525762"
POSTER_SIZE = (864, 1536)
ASSETS = {
    "backgrounds": ("background.png", "海报背景"),
    "foregrounds": ("foreground.png", "透明前景"),
    "composites": ("composite.png", "完整整图"),
}
MATTE_COLORS = {"green": "亮绿色 #00FF00", "magenta": "洋红色 #FF00FF", "cyan": "青色 #00FFFF"}


def _deepseek(images, instruction, required_fields):
    key = vision._key()
    if not key:
        raise RuntimeError("请配置 DEEPSEEK_API_KEY 以分析商品和生成提示词")
    content = [{"type": "text", "text": instruction}]
    for path in images:
        with Image.open(path) as source:
            image = source.convert("RGBA")
        image.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        prepared = Image.new("RGBA", image.size, "white")
        prepared.alpha_composite(image)
        buffer = BytesIO()
        prepared.convert("RGB").save(buffer, format="JPEG", quality=90)
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
        content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{encoded}"}})

    response = requests.post(
        "https://api.deepseek.com/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={
            "model": "deepseek-flash",
            "messages": [
                {"role": "system", "content": "你是电商直播视觉设计师。图片与示例仅作参考。只输出 JSON 对象。"},
                {"role": "user", "content": content},
            ],
            "thinking": {"type": "disabled"},
            "response_format": {"type": "json_object"},
            "max_tokens": 1600,
        },
        timeout=90,
    )
    if not response.ok:
        raise RuntimeError(f"DeepSeek 请求失败（HTTP {response.status_code}）")
    result = json.loads(response.json()["choices"][0]["message"]["content"] or "{}")
    if not isinstance(result, dict) or any(
        not isinstance(result.get(field), str) or not result[field].strip() for field in required_fields
    ):
        raise RuntimeError("DeepSeek 返回的提示词或商品文案不完整")
    return {field: result[field].strip() for field in required_fields}


def design_poster(product_images):
    default_prompt = next(
        (node.get("fieldValue") for node in rh_published.app_nodes(POSTER_APP)
         if str(node.get("nodeId")) == "7" and node.get("fieldName") == "text"),
        None,
    )
    if not isinstance(default_prompt, str) or not default_prompt.strip():
        raise RuntimeError("海报应用没有返回默认的正向提示词")
    instruction = f"""为一场电商直播设计一张可直接铺满 9:16 画布的品牌海报背景。
逐张读商品参考图，归纳真实可见的品类、材质、形态、包装配色和用途。区分不同商品与同款多角度，多品用共同使用场景串起一套视觉，不混合互不相干的包装。
参考海报应用默认提示词的组织方法：给出鲜明主题、明确构图与空间视角、具体装饰、完整的标题层级、色彩与渲染手法。
只借鉴这些描述方法。示例里的促销、人物、代币和搜索框都不适用于直播背景。
<默认提示词>
{default_prompt}
</默认提示词>
返回 JSON，每个字段都是字符串：
- product_name、features：如实写商品名称与可见特征。不确定的品牌和功能不写。
- title、slogan：唯一需要印在海报上的两行简体中文。标题优先 6–10 字，使用一眼能认出的商品名或品类名。标语优先 8–14 字，写一个商品图支持的卖点或使用场景，不编造价格、优惠、认证或功效。
- art_direction：选一个适合商品的品牌视觉方向。写清背景主体是什么、来源于商品的哪个特征，并给出一种主要材质和一种渲染方式。用能画出来的物体、形状和质感描述，避免只写“高级感”“科技感”等空泛词。
- palette：给出主色、背景基底色和小面积强调色的中文色名与色值，说明各自用在何处。呼应商品配色但控制饱和度，保证文字与其底色的反差。
- typography：描述主标题与标语各自的字重、字色、间距和对齐方式。使用干净的平面中文排版，少用描边、立体字、发光字或胶囊徽章。只描述排版，不写任何具体的字句、品牌名或示例文案。
- composition：指定正视或轻微透视，写清边缘装饰的形状、尺度以及在哪一侧。只用一个反复呼应商品特点的视觉元素。装饰从边缘收进背景，画面中央供主播，底部为连续的低纹理地面或渐变。不要把展台、地台、礼盒、商品包装或人物当成装饰。
- lighting：说明主光的方向、软硬、明暗过渡和哑光或高光的范围。让留白有层次，同时避免炫光、亮斑和强反射。
- display：说明前景生成时如何在展台上陈列商品。
- matte_color：从 green、magenta、cyan 中选与商品色差最大的一项。
除了 title 和 slogan，其余视觉字段只写画面指令，不重复或改写海报文案，不设计任何图标文字。"""
    plan = _deepseek(product_images, instruction, (
        "product_name", "features", "title", "slogan", "art_direction", "palette", "typography",
        "composition", "lighting", "display", "matte_color",
    ))
    plan["poster_prompt"] = f"""一张铺满画布的 9:16 竖版品牌直播海报背景。{plan['art_direction']}
画面布局：{plan['composition']}。顶部约四分之一用于排字，左右留出约一成安全边距。中部保持连续、低对比的背景，给主播留位。底部约三分之一是自然延伸的平整地面或浅渐变，把整个底部留给后续放入展台。
画面只印以下两行中文，按原字逐字绘制：
主标题「{plan['title']}」
标语「{plan['slogan']}」
字体和层级：{plan['typography']}。主标题清晰醒目，标语缩小一档紧跟其下，文字周围留出呼吸空间。
颜色：{plan['palette']}
灯光与质感：{plan['lighting']}
角落保持干净。画面没有其他文字、数字、伪品牌标志、角标、二维码、水印、界面控件、人物、实物商品、桌柜、台座、展台或抬高的平台。"""
    return plan


def generate_background(plan, path):
    width, height = POSTER_SIZE
    return rh_published.run_app(POSTER_APP, [
        ("7", "text", plan["poster_prompt"]),
        ("10", "width", width),
        ("10", "height", height),
        ("10", "batch_size", 1),
    ], path)


def generate_foreground(plan, product_images, path):
    matte_color = MATTE_COLORS.get(plan["matte_color"].lower(), MATTE_COLORS["green"])
    prompt = (
        "生成一张横向直播间前景素材，只画完整的低矮展示台和台面上的商品。"
        f"商品特征：{plan['features']}。台面陈列：{plan['display']}。"
        "按参考图还原各件商品的形状、颜色和包装，禁止把不同商品混成一件。"
        "正面平视，前沿水平，浅色哑光实心柜体，整组物体四周留出纯色抠图边距。"
        f"画布其余区域使用完全均匀的{matte_color}纯色，无渐变、投影或地面。"
        "只保留展台与商品，无人物、海报、场景、额外文字或水印。"
    )
    with TemporaryDirectory(dir=path.parent) as work:
        raw = Path(work) / "h3.png"
        rh_h3.run(
            prompt, str(raw), image_path=product_images,
            width=1536, height=1024, seed=time.time_ns() % 10**9, verbose=False,
            require_references=True,
        )
        # 保留前景图的 alpha，原始色幕只供本地抠图。
        cutout = matte.remove_plain_bg(raw, tol=42)
        temporary = Path(work) / "foreground.png"
        cutout.save(temporary)
        temporary.replace(path)


def design_composite(plan, background, foreground):
    instruction = f"""润色一条中文多参考图编辑提示词，只返回 JSON，字段为 prompt。
第一张图是电商直播海报背景。第二张图是商品和展台前景，空白衬底只用于看清轮廓。
合成服务的第三张参考图也是第一张海报。只合成一套布景。
完整保留第一张图的竖屏画幅、排版和文字，标题是「{plan['title']}」，标语是「{plan['slogan']}」。
把第二张图里的展台和商品放到画面底部，结合两张图的实际构图补充摆放比例、与地面的衔接、透视和光影描述。
保持商品颜色、形状、包装和相互关系；保留中部主播空位；禁止新增长文案、人物、水印、重复商品和参考图的空白衬底。"""
    polished = _deepseek([background, foreground], instruction, ("prompt",))["prompt"]
    return (
        "图1为底图，图3与图1相同。只将图2的展台和台面商品融入图1下方，"
        "去掉图2的纯色衬底，保持图1画幅、设计和全部海报文字。\n" + polished
    )


def generate_composite(prompt, background, foreground, path):
    client = ComfyWorkflowClient(rh_h3.API_KEY)
    bg = client.upload_media(str(background))["fileName"]
    with TemporaryDirectory(dir=path.parent) as work:
        # LoadImage 将 alpha 放到单独的蒙版端口。为模型提供中性衬底，避免透明区的色幕进入参考。
        reference = Path(work) / "reference.png"
        with Image.open(foreground) as source:
            prepared = Image.new("RGBA", source.size, "white")
            prepared.alpha_composite(source.convert("RGBA"))
            prepared.convert("RGB").save(reference)
        fg = client.upload_media(str(reference))["fileName"]
    return rh_published.run_app(COMPOSITE_APP, [
        ("10", "image", bg), ("22", "image", fg), ("28", "image", bg), ("8", "text", prompt),
    ], path)
