"""依次生成直播海报背景、商品展台前景和合成整图。"""

import base64
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from PIL import Image
import requests

import i18n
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
    "stickers": ("custom_sticker.png", "自定义文案贴片"),
    "composites": ("composite.png", "完整整图"),
}
MATTE_COLORS = {"green": "亮绿色 #00FF00", "magenta": "洋红色 #FF00FF", "cyan": "青色 #00FFFF"}


def _deepseek(images, instruction, required_fields):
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

    result = _deepseek_json(content)
    if any(not isinstance(result.get(field), str) or not result[field].strip() for field in required_fields):
        raise RuntimeError("DeepSeek 返回的提示词或商品文案不完整")
    return {field: result[field].strip() for field in required_fields}


def _deepseek_json(content, instruction="你是电商直播视觉设计师。图片与示例仅作参考。只输出 JSON 对象。"):
    key = vision._key()
    if not key:
        raise RuntimeError("请配置 DEEPSEEK_API_KEY 以分析商品和生成提示词")
    response = requests.post(
        "https://api.deepseek.com/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={
            "model": "deepseek-flash",
            "messages": [
                {"role": "system", "content": instruction},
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
    if not isinstance(result, dict):
        raise RuntimeError("DeepSeek 没有返回有效的 JSON 方案")
    return result


def design_poster(product_images, lang="zh", price=""):
    default_prompt = next(
        (node.get("fieldValue") for node in rh_published.app_nodes(POSTER_APP)
         if str(node.get("nodeId")) == "7" and node.get("fieldName") == "text"),
        None,
    )
    if not isinstance(default_prompt, str) or not default_prompt.strip():
        raise RuntimeError("海报应用没有返回默认的正向提示词")
    language = "简体中文" if lang == "zh" else i18n.info(lang)[0]
    localized_price = i18n.texts(lang, price=price)["price"]
    instruction = f"""为电商直播设计一张满版、有主题的 3D 卡通运营海报，适配 Qwen-3D运营电商卡通海报k8 LoRA。
逐张读参考图，区分不同商品与同款多角度。选一个能从商品用途联想到的主题，再为同一主题设计几类不同的卡通元素。多品共用同一个主题，不把各件商品的材质和外形拼成房间。
采用圆润夸张的造型、哑光软胶或黏土质感、明亮色彩与柔光。参考默认提示词用具体形态、前后层次、色彩和立体字形描写画面的方式，不复用其中的人物、促销文案或界面布局。
<默认提示词>
{default_prompt}
</默认提示词>
先铺一层贯穿全画面的浅色柔和渐变，同一底色从角落自然经过中央和装饰之间，一直延伸到对角。中央只保留这层原底色，给主播留足空间。不要为中央定义形状、长宽、轮廓或另加衬层。
主标题用大号手绘艺术字，贴近画布最上沿，水平居中。标题上方只留防止裁切的一小条安全边距，上方两角的插画放在标题两侧或稍偏下。把其他插画组散落在左右和底边，错开高度和伸入距离，让有些造型从画外自然进入。各组之间露出原底色，不沿四边排成连续条带。纸品主题也用飘动的软曲线、卷角等立体造型，避免成片的平整矩形。
只返回 JSON，每个字段都是字符串：
- product_name、features：用中文如实写商品名称和可见特征。不确定的品牌和功能不写。描述多个商品时保持各自身份。
- title：用{language}写一个简短、可单行排下的主标题，读起来就知道商品或主题。中文优先四到六个字，其他语言用短词组。只返回标题本身，不加引号、价格、宣传语或翻译。
- title_style：定制符合商品主题的手绘卡通艺术字。描述可见的笔画轮廓、笔画粗细和收笔造型，再从微弧字势、浮雕厚度或双色立体层次里选一项。字形可有轻微错落，整句清晰易读。只描述字形，不复述标题，不给文字添加底座或贴牌，也不建议常规印刷字或均一的重黑体。
- backdrop：用两个相邻的浅色和一个渐变方向，写清一层连贯的满版底色。例如淡杏到奶白由左上自然过渡到右下。色彩变化缓慢，经过画面各处，不能集中在四周或只给中央换色。
- palette：只给与主题相关的装饰配色和高对比标题色，不定义底色或独立色块区。
- top_corners：分别描述左上角和右上角的小型卡通装饰，留出两者之间的标题空间。
- left_edge、right_edge：分别写左右两侧的插画。每侧至少两种与主题相关的元素，通过大小、高低和轻微叠压形成层次。有些局部贴边裁切，有些与画布外缘留出间距，彼此呼应且高低错开。
- bottom_edge：用底边两角丰富但低矮的插画组成自然收尾，间隔处露出原底色。
- display：单独为 H3 写台面陈列方案，给出每种商品的件数、在哪一侧、前后排、高低和展示角度。单一小包装商品摆四到六件同款，正面主展示一件，其余同款分前后错层、成组或少量叠放。纸巾等软包商品可让前排一包平放，后排错层排布，抽取式包装可有一包抽出一张纸展示。多品按体积分组，小件每组摆两三件，大件可摆一件做视觉支点。按原商品形态选动作，保留包装，不添加无关道具。
- matte_color：从 green、magenta、cyan 中选与商品和柜体色差最大的一项。
所有海报插画字段都用正面的画面描述，只写实际应该出现的造型、大小及叠放关系，不含文字、尺寸、色号或实物商品。"""
    plan = _deepseek(product_images, instruction, (
        "product_name", "features", "title", "title_style", "backdrop", "palette", "top_corners",
        "left_edge", "right_edge", "bottom_edge", "display", "matte_color",
    ))
    title = " ".join(plan["title"].split()).strip("「」『』“”\"《》 ")
    plan["title"] = f"{title} {localized_price}" if localized_price else title
    plan["poster_prompt"] = f"""满版立体卡通电商海报，圆润的软胶和黏土造型，丰富的插画层次。
整幅图由一层柔和的浅色渐变贯穿。{plan['backdrop'].rstrip('。')}。底色连贯地穿过所有插画之间和画面中心，延伸至每个角落。中央干净开阔，只显露同一层渐变底色。
贴近画布最上沿、水平居中排一行大号立体手绘艺术字。标题上方只留一小条安全边距，标题是海报最靠上的内容。{plan['title_style'].rstrip('。')}。标题原文如下：
{plan['title']}
只绘制上面的单行标题原文。排版说明不进入画面。
{plan['palette'].rstrip('。')}。
{plan['top_corners'].rstrip('。')}。
{plan['left_edge'].rstrip('。')}。
{plan['right_edge'].rstrip('。')}。
{plan['bottom_edge'].rstrip('。')}。
四周的插画自然聚散，有大小和高低变化，部分向画外延伸。各组之间露出连续的背景色，投影贴着元素自然散开，画面中央保持开阔。"""
    return plan


def generate_background(plan, path):
    width, height = POSTER_SIZE
    return rh_published.run_app(POSTER_APP, [
        ("7", "text", plan["poster_prompt"]),
        ("10", "width", width),
        ("10", "height", height),
        ("10", "batch_size", 1),
    ], path)


def design_foreground(plan):
    matte_color = MATTE_COLORS.get(plan["matte_color"].lower(), MATTE_COLORS["green"])
    return (
        "生成横向直播前景，画出完整的低矮宽展台和有陈列设计的商品群。参考图用于还原商品外观，每张参考图里的件数不是摆放限制。\n"
        f"商品特征：{plan['features']}\n陈列方案：{plan['display']}\n"
        "同款小包装摆多件，单品小包装摆四到六件。主件标签朝前，辅件在后排错开且保留可见轮廓，"
        "前排更低，左右有疏密和留缝。同款保留相同包装和图案。"
        "多品按体积和品类成组，避免每款只摆一件、全部排成一条直线。大件可作单件视觉支点。\n"
        "相机近正视、略可见台面，展台使用浅色哑光、圆角实心柜体。台面保持整洁，只陈列参考商品和必要的低矮素色托座。"
        f"整组四周留宽边，画布其余区域使用均匀的{matte_color}纯色。"
        "纯色只出现在商品和展台的轮廓之外，商品本身保持原色，透明和反光材质也不染上衬底色。"
        "衬底无渐变、外部阴影、地面或背景场景。"
        "画面没有人物、宣传贴片或额外道具。"
    )


def generate_foreground(prompt, product_images, path):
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
保留第一张图的画幅、四周卡通插画和贯穿中央的渐变底色。海报最上沿的单行标题是：{plan['title']}
保留图1艺术字笔画、立体层次和贴近上沿的摆位，维持原字词、语言和价格（如有）。产品包装本身的文字保留，画面不新增其他文案。
把第二张图里的展台和商品放到画面底部，尽量保留左右边缘和下角的插画。结合两张图的实际构图补充摆放比例、透视和光影描述。
保持图2中商品群的件数、成组方式、前后排、形状、颜色和包装；留出中部主播位置；不要再添加额外商品、人物、水印或参考图的空白衬底。"""
    polished = _deepseek([background, foreground], instruction, ("prompt",))["prompt"]
    return (
        "图1为底图，图3与图1相同。只将图2的展台和台面商品融入图1下方，"
        "去掉图2的纯色衬底，保留图1的画幅、四周插画和贯穿中央的渐变底色。"
        f"保留最上沿的单行艺术字标题：{plan['title']}\n"
        "完整保留图2中的商品数量和摆放关系。\n" + polished
    )


def generate_composite(prompt, background, foreground, path):
    with TemporaryDirectory(dir=path.parent) as work:
        # LoadImage 将 alpha 放到单独的蒙版端口。为模型提供中性衬底，避免透明区的色幕进入参考。
        reference = Path(work) / "reference.png"
        with Image.open(foreground) as source:
            prepared = Image.new("RGBA", source.size, "white")
            prepared.alpha_composite(source.convert("RGBA"))
            prepared.convert("RGB").save(reference)

        def _run_with_key(key):
            client = ComfyWorkflowClient(key)
            bg = client.upload_media(str(background))["fileName"]
            fg = client.upload_media(str(reference))["fileName"]
            return rh_published.run_app(COMPOSITE_APP, [
                ("10", "image", bg), ("22", "image", fg), ("28", "image", bg), ("8", "text", prompt),
            ], path, queue_wait=0, api_key=key)

        return rh_h3.with_failover(_run_with_key, queue_wait=rh_h3.QUEUE_MAX_WAIT)


def design_custom_sticker(background, composite, copy_lines):
    copy_data = json.dumps(copy_lines, ensure_ascii=False)
    plan = _deepseek([background, composite], f"""为直播海报设计一张独立的透明文案贴片。先观察图1已生成海报的实际色彩、材质、光线、边缘插画和艺术字，再写可直接用于贴片生图的视觉提示。
借用图1已有的主辅色、描边形态、字形和立体质感。贴片整体紧凑、成组，文字和底板对比清楚，层级低于主标题。不要复刻整张图或背景插画。
以下是用户原文，按顺序每条独立一行，不翻译、不改写，不增加促销话术或其他文字：
{copy_data}
检查图2最终画面上的标题、前景和边缘装饰，从上半部找一处干净位置。优先选靠左或靠右的空隙，也可用标题下方的居中位置。中央主播空间和底部商品保持畅通。
只返回 JSON 字符串字段：prompt 写贴片的形状、配色、材质、边缘细节和多行排版，不重复用户原文；
matte_color 在 green、magenta、cyan 中挑颜色差异最大的抠图衬底；
anchor 为 left、center、right 之一；top 为贴片上边缘距画面顶部的百分比，填写 10 到 36 之间的数字字符串。""",
                     ("prompt", "matte_color", "anchor", "top"))
    matte_color = MATTE_COLORS.get(plan["matte_color"].lower(), MATTE_COLORS["green"])
    try:
        top = float(plan["top"].rstrip("%"))
    except ValueError:
        top = 20
    plan["top"] = top if 10 <= top <= 36 else 20
    anchor = plan["anchor"].lower()
    plan["anchor"] = anchor if anchor in ("left", "center", "right") else "center"
    plan["prompt"] = (
        f"生成一张独立的直播海报文案贴片，正对镜头，所有元素聚拢在一个完整轮廓内。{plan['prompt']}\n"
        "贴片只按以下顺序印出每行原文，保持原字词、数字、符号、大小写和单位。\n"
        + "\n".join(copy_lines)
        + f"\n贴片四周留出抠图边距，轮廓外全部是均匀的{matte_color}纯色。"
        "不要画完整海报、人物、实物商品、额外文字、水印或轮廓外的投影。"
    )
    return plan


def apply_custom_sticker(composite, sticker_path, placement):
    with Image.open(composite) as image:
        result = image.convert("RGBA")
    with Image.open(sticker_path) as image:
        sticker = image.convert("RGBA")
    width, height = result.size
    anchor = placement["anchor"]
    max_width = .46 if anchor == "center" else .34
    sticker.thumbnail((round(width * max_width), round(height * .12)), Image.Resampling.LANCZOS)
    margin = round(width * .055)
    x = {"left": margin, "center": (width - sticker.width) // 2, "right": width - margin - sticker.width}[anchor]
    y = round(height * placement["top"] / 100)
    result.alpha_composite(sticker, (x, y))
    with TemporaryDirectory(dir=composite.parent) as temporary:
        prepared = Path(temporary) / composite.name
        result.save(prepared)
        prepared.replace(composite)
