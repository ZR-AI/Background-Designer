import os
"""Qwen2.1 生成「纯商品摆放图」：把商品**堆叠/组合**摆成一张干净的静物图。
提示词由 DS 看图现写（按商品形态决定怎么堆、怎么组），不套固定模板。"""
import sys, os, random, json, base64, io, requests
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import q21_wf, vision
from PIL import Image

FRAME_T = ("生成一张电商用的**商品堆叠摆放图**，画面里没有人物、没有房间背景、没有贴片文字。\n"
           "**背景必须是完全透明的透明通道（RGBA）**：不要台面、不要垫布、不要投影、不要任何背景，"
           "只留商品本身。\n"
           "要求：商品的颜色、形状、包装文字和图案严格保持参考图原样，不要改色、不要改字、不要凭空加东西；"
           "商品完整清晰、边缘干净。\n"
           "**所有商品的底部要落在同一条水平线上**（像摆在台面上一样），画面底部留出一点空隙，不要把商品底边裁掉。\n"
           "禁止：人物、手、任何额外文字或标签、水印、投影、台面、垫布、木砧板、麻布、豆子等与商品无关的道具。")

FRAME = ("生成一张电商用的**商品摆放图**（商品静物摆拍），画面里没有人物、没有房间背景、没有贴片文字。\n"
         "要求：商品的颜色、形状、包装文字和图案严格保持参考图原样，不要改色、不要改字、不要凭空加东西；"
         "商品完整清晰、边缘干净、有质感；画面简洁，留一些空白。\n"
         "禁止：人物、手、任何额外文字或标签、水印、夸张特效、纯白透明背景之外的花哨装饰。")

def _b64(path, size=760):
    im = Image.open(path).convert("RGB")
    im.thumbnail((size, size), Image.LANCZOS)
    buf = io.BytesIO(); im.save(buf, format="JPEG", quality=90)
    return base64.b64encode(buf.getvalue()).decode()

def ds_item_names(refs):
    """让 DS 给每张参考图起一个短名（用于多品时逐件点名，避免图案串色）。"""
    key = vision._key()
    if not key:
        return []
    parts = [{"type":"image_url","image_url":{"url":"data:image/jpeg;base64,"+_b64(p)}} for p in refs[:5]]
    ask = ('上面依次是几张商品图。请为每一张各起一个 4-8 字的中文短名（品类+明显特征，例如"白袋咖啡豆"、"三色清洁布"）。\n'
           '按顺序输出，数量与图片数量一致。只输出 JSON：{"names":["...","..."]}')
    body={"model":"deepseek-v4-flash","messages":[{"role":"user","content":parts+[{"type":"text","text":ask}]}],
          "max_tokens":1200,"temperature":0.2,"response_format":{"type":"json_object"}}
    try:
        r=requests.post("https://api.deepseek.com/chat/completions",
                        headers={"Authorization":"Bearer "+key}, json=body, timeout=60).json()
        _m = r["choices"][0]["message"]
        t = (_m.get("content") or "").strip()
        if not t:                      # 有些模型把结果写进 reasoning_content
            t = (_m.get("reasoning_content") or "")
        if not t:
            t = "{}"
        i,j=t.find("{"),t.rfind("}")
        d=json.loads(t[i:j+1]) if i>=0 else {}
        return [str(x).strip() for x in (d.get("names") or []) if str(x).strip()][:len(refs)]
    except Exception as e:
        print("ds_item_names failed", str(e)[:60], flush=True)
        return []


def ds_composition(refs, info=None, transparent=False):
    key = vision._key()
    if not key:
        return ""
    parts = [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + _b64(p)}} for p in refs[:5]]
    if transparent:
        ask = ("上面是要摆放的商品图。请写一段中文**商品之间怎么堆叠组合**的描述，给绘图模型用（50-90 字）。\n"
               "只写：用几件、谁在前谁在后、怎么叠/怎么靠/怎么错开、朝向与高低关系。\n"
               "**绝对不要写台面、垫布、桌面、背景、地面、机位、光线、道具**——背景会是全透明的。\n"
               "要贴合商品形态：软的适合叠、硬的适合堆、长的适合并排斜靠、瓶罐适合前后错落。\n"
               "不要写价格、促销、文字内容；不要写人物。\n"
               '只输出 JSON：{"composition":"..."}')
    else:
        ask = ("上面是要摆放的商品图。请为它写一段中文**摆放方式**描述，给绘图模型用（80-120 字）。\n"
               "要写清楚：① 用多少件商品、怎么**堆叠/组合**（例如叠成几摞、堆成小山、扇形摊开、前后交叠）；"
               "② 放在什么台面/垫布上（浅木、米白、棉麻之类）；③ 机位（平视/略俯）与光线；④ 一点点点缀（不要多）。\n"
               "要贴合商品本身的形态和气质：软的适合叠、硬的适合堆、长的适合并排斜靠、瓶罐适合前后错落。\n"
               "不要写价格、促销、文字内容；不要写人物。\n"
               '只输出 JSON：{"composition":"..."}')
    body = {"model": "deepseek-v4-flash",
            "messages": [{"role": "user", "content": parts + [{"type": "text", "text": json.dumps(info or {}, ensure_ascii=False) + "\n" + ask}]}],
            "max_tokens": 600, "temperature": 1.0, "response_format": {"type": "json_object"}}
    try:
        r = requests.post("https://api.deepseek.com/chat/completions",
                          headers={"Authorization": "Bearer " + key}, json=body, timeout=40).json()
        t = r["choices"][0]["message"].get("content") or "{}"
        i, j = t.find("{"), t.rfind("}")
        d = json.loads(t[i:j+1]) if i >= 0 else {}
        return (d.get("composition") or "").strip()
    except Exception as e:
        print("ds_composition failed", str(e)[:80], flush=True)
        return ""

ARCHETYPES = {
 "高塔堆叠": "把同款商品叠成一摞**高高的塔**：6-8 件上下叠放，每件稍微错开一点角度，像商店货架上的一摞",
 "前后阶梯": "把同款商品摆成**前后两排阶梯**：后排放 4 件并垫高一点，前排放 3 件靠前，形成前后层次",
 "金字塔":   "把同款商品堆成**金字塔**：底层 4 件并排，中层 3 件，顶层 1-2 件",
 "斜靠成排": "把同款商品**斜靠成一排**：6-8 件依次倾斜倚靠，像书架上一排书",
}
# 只用于台面/直播画面的堆法（扇形太宽会挡人，不参与）
ORDER = ["高塔堆叠", "前后阶梯", "金字塔", "斜靠成排"]
TABLE_FIT = {k: True for k in ORDER}
_ROT = [0]

def _rot():
    import random
    return random.randrange(0, len(ORDER))


def variant_info(idx, offset=0):
    name = ORDER[(idx + offset) % len(ORDER)]
    return {"name": name, "desc": ARCHETYPES[name], "table_fit": TABLE_FIT.get(name, True)}

def make_transparent(refs, out_path, info=None, seed=None, variant=None, offset=0):
    """直接生成透明背景的商品堆叠图（一步到位，不需要再去背景）。"""
    if not refs:
        raise RuntimeError("no reference")
    _vi = variant_info(variant if variant is not None else 0, offset)
    arch_name, arch_desc = _vi["name"], _vi["desc"]
    comp = ds_composition(refs, info, transparent=True)
    if not comp:
        comp = "把同款商品叠成好几件，靠在一起摆放"
    # 兜底清洗：DS 有时仍会写台面/垫布
    for _w in ("台面", "垫布", "桌面", "背景", "地面", "光线", "机位", "投影"):
        comp = comp.replace(_w, "")
    comp = f"【摆放样式：{arch_name}】{arch_desc}。商品朝向可以有细微变化，不要完全一样。原有的堆叠建议：{comp}"
    # 去掉“台面/垫布/机位”那部分，只留堆叠方式
    if len(refs) > 1:
        names = ds_item_names(refs)
        if len(names) == len(refs):
            listing = "；".join(f"参考图 {i+1} 是「{n}」" for i, n in enumerate(names))
        else:
            listing = "；".join(f"参考图 {i+1} 是第 {i+1} 件商品" for i in range(len(refs)))
        who = (f"{listing}。这 {len(refs)} 件是**同一场直播的不同商品**，要**一起**组合堆叠在一张图里。\n"
               "每件商品的颜色、形状、包装文字和图案**只能来自它自己的参考图**，"
               "严禁把某一件的图案/文字/颜色印到另一件上；不要只保留其中一件、不要合并、不要替换。")
    else:
        who = "参考图 1 是要摆放的商品。"
    prompt = f"{who}\n堆叠方式：{comp}\n" + FRAME_T
    q21_wf.run(prompt, out_path, image_path=refs[:5], width=1024, height=1536,
               seed=seed or random.randrange(10**9), steps=8, empty_latent=True)
    return out_path, comp


def make(refs, out_path, info=None, seed=None):
    if not refs:
        raise RuntimeError("no reference")
    comp = ds_composition(refs, info)
    if not comp:
        comp = "把商品叠成两三摞摆放在浅木桌面上，正面平视，柔和光线"
    prompt = f"摆放方式：{comp}\n" + FRAME
    q21_wf.run(prompt, out_path, image_path=refs[:5], width=1024, height=1536,
               seed=seed or random.randrange(10**9), steps=8, empty_latent=True)
    return out_path, comp
