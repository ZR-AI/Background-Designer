import os
"""用 Qwen-Image 2.1 生成贴片（中文更准、无提示词泄漏），绿幕底 → 抠图。"""
import sys, os, random
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import q21_pub, chroma, matte, ocr, rh_h3

SHAPES = [
 "横向长条、圆角、浅木色底 + 深色细描边",
 "横向长条、胶囊形、米白底 + 金色描边",
 "横向长条、票据形（两端有缺口）、浅灰底 + 深色描边",
 "横幅旗形、两端有折角、暖橘底 + 米白描边",
 "横向长条、深色底 + 白色大字 + 一条亮色细线",
]
BURSTS = [
 "爆炸星形、橙红底、白色粗描边",
 "圆形徽章、深蓝底、金色描边 + 内圈细线",
 "圆角方形、墨绿底、米白描边",
 "胶囊形、香槟金底 + 深棕描边",
]

def _ensure_ref(ref):
    """没有商品参考图时，用一张纯白小图占位（避免 open(None) 报错）。"""
    import os
    from PIL import Image
    if ref and os.path.exists(ref):
        return ref, True
    tmp = "/tmp/_q21_blank_ref.png"
    if not os.path.exists(tmp):
        Image.new("RGB", (512, 512), (255, 255, 255)).save(tmp)
    return tmp, False

def _key(path):
    im = chroma.key_green(path, path[:-4]+"_k.png") if False else None
    return im

def _palette_txt(palette):
    if not palette:
        return ""
    return ("配色只用这几种颜色：" + "、".join(palette[:5]) + "。")

NO_PRODUCT = ("这是一张**纯图形贴片**：画面里不能出现任何商品、包装、实物、照片、人物，"
              "只能是色块 + 文字 + 描边 + 简单装饰线。")


def generate_cutout(prompt, out, use_qwen=True):
    """沿用旧流程的 Qwen / H3 贴片生图，导出独立透明 PNG。"""
    out = Path(out)
    with TemporaryDirectory(dir=out.parent) as temporary:
        raw = Path(temporary) / "raw.png"
        if use_qwen:
            try:
                reference = Path(temporary) / "reference.png"
                Image.new("RGB", (512, 512), "white").save(reference)
                q21_pub.edit(prompt, str(reference), str(raw), ratio="16:9")
            except Exception:
                use_qwen = False
        if not use_qwen:
            rh_h3.run(prompt, str(raw), width=1536, height=864, seed=random.randrange(10**9), verbose=False)
        with Image.open(raw) as source:
            sticker = source.convert("RGBA")
        if sticker.getchannel("A").getextrema()[0] == 255:
            sticker = matte.remove_plain_bg(raw, tol=45)
        alpha = sticker.getchannel("A")
        bounds = alpha.point(lambda value: 255 if value >= 32 else 0).getbbox()
        if bounds is None or alpha.getextrema()[0] == 255:
            raise RuntimeError("贴片未生成可用的透明轮廓")
        prepared = Path(temporary) / out.name
        sticker.crop(bounds).save(prepared)
        prepared.replace(out)


def banner(text1, text2, ref, out, idx=0, palette=None):
    style = SHAPES[idx % len(SHAPES)]
    p = (f"生成一张电商直播间用的促销横幅贴片：{style}。{NO_PRODUCT}{_palette_txt(palette)}\n"
         f"横幅上写两行字：上行「{text1}」，下行「{text2}」。文字必须清晰、正确、无错别字，字形完整。\n"
         "背景为纯绿色 #00b140，均匀无渐变、无投影。")
    raw = out.replace(".png", "_raw.png")
    _ref, _ = _ensure_ref(None)
    q21_pub.edit(p, _ref, raw, ratio="16:9")
    im, _ = chroma.key_green(raw, out)
    return out

def burst(word, ref, out, idx=0, palette=None):
    style = BURSTS[idx % len(BURSTS)]
    p = (f"生成一张电商直播间的促销角标贴片：{style}，外形居中。{NO_PRODUCT}{_palette_txt(palette)}\n"
         f"中间写四个字「{word}」。文字必须清晰、正确。背景为纯绿色 #00b140，均匀无渐变。")
    raw = out.replace(".png", "_raw.png")
    _ref, _ = _ensure_ref(None)
    q21_pub.edit(p, _ref, raw, ratio="1:1")
    im, _ = chroma.key_green(raw, out)
    return out

def slogan(text1, text2, ref, out, idx=0, palette=None):
    styles = ["浅蓝底 + 银色描边，一行大字 + 下方细线",
              "米白底 + 深墨绿大字 + 细边框",
              "炭黑底 + 白色大字 + 荧光黄细线",
              "莫兰迪粉底 + 奶白描边，两行居中"]
    st = styles[idx % len(styles)]
    p = (f"生成一张电商直播间的活动标语贴片：{st}。{NO_PRODUCT}{_palette_txt(palette)}"
         f"标语文字：上排「{text1}」，下排「{text2}」。文字必须清晰、正确、无错别字。"
         "背景为纯绿色 #00b140，均匀无渐变。")
    raw = out.replace(".png", "_raw.png")
    _ref, _ = _ensure_ref(None)
    q21_pub.edit(p, _ref, raw, ratio="16:9")
    im, _ = chroma.key_green(raw, out)
    return out
