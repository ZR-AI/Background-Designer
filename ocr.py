"""轻量 OCR 检测：判断候选图里是否出现了不该有的文字。"""
import os
import subprocess
import tempfile

from PIL import Image

MIN_CONF = 55
MIN_LEN = 2


def text_boxes(im, lang="chi_sim+eng"):
    """返回检测到的文字块 [(text, conf)]。"""
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        path = f.name
    try:
        # 白底合成，避免透明通道影响识别
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, (0, 0), im)
        bg.save(path)
        out = subprocess.run(
            ["tesseract", path, "stdout", "-l", lang, "--psm", "11", "tsv"],
            capture_output=True, text=True, timeout=60)
        rows, buf = [], None
        for line in out.stdout.splitlines()[1:]:
            parts = line.split("\t")
            if len(parts) < 12:
                continue
            try:
                conf = float(parts[10])
            except ValueError:
                continue
            txt = parts[11].strip()
            if txt and conf >= MIN_CONF:
                rows.append((txt, conf))
        return rows
    except Exception:
        return []
    finally:
        try:
            os.unlink(path)
        except Exception:
            pass


import re as _re

CJK = _re.compile(r"[\u4e00-\u9fff]")


def has_bad_text(im, max_blocks=4, max_chars=18, allow_cjk=False):
    """判定是否有"不该有的文字"：
    - 出现中文（商品图通常是外文包装，中文多为模型乱写）
    - 或文字块过多 / 字符过多（说明书、界面）
    """
    rows = text_boxes(im)
    hits = [t for t, c in rows if len(t) >= MIN_LEN]
    cjk = [t for t, _c in rows if CJK.search(t)]      # 中文哪怕只有一个字也算
    if cjk and not allow_cjk:
        return (True, cjk[:6])
    if not hits:
        return (False, [])
    if cjk:
        return (True, cjk[:6])
    if len(hits) > max_blocks or sum(len(t) for t in hits) > max_chars:
        return (True, hits[:6])
    return (False, [])


def has_text(im):
    rows = text_boxes(im)
    hits = [t for t, c in rows if len(t) >= MIN_LEN]
    return (len(hits) > 0, hits[:6])


def text_of(im, lang="chi_sim+eng"):
    """把图里的文字拼成一个字符串（用于和参考图比对相似度）。"""
    rows = text_boxes(im, lang)
    return "".join(t for t, _c in rows)


def similarity(a, b):
    """两段文字的字符级相似度（0~1）。"""
    from collections import Counter
    a = "".join((a or "").split())
    b = "".join((b or "").split())
    if not a or not b:
        return 0.0
    ca, cb = Counter(a), Counter(b)
    inter = sum((ca & cb).values())
    return inter / max(len(a), len(b))


def real_text_blocks(im, min_conf=55):
    """只统计「像真文字」的块：中文单字也算，英文/数字至少 2 个字母数字。"""
    rows = text_boxes(im)
    good = []
    for t, c in rows:
        t2 = (t or "").strip()
        if not t2 or c < min_conf:
            continue
        if any("\u4e00" <= ch <= "\u9fff" for ch in t2):
            good.append(t2); continue
        alnum = sum(ch.isalnum() for ch in t2)
        if len(t2) >= 3 and alnum >= 3 and alnum / max(1, len(t2)) >= 0.6:
            good.append(t2)
    return good


def text_boxes_geo(im, lang="chi_sim+eng", min_conf=55):
    """返回带坐标的文字块 [(text, conf, x, y, w, h)]。"""
    import os, subprocess, tempfile
    from PIL import Image
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        path = f.name
    try:
        bg = Image.new("RGB", im.size, (255, 255, 255)); bg.paste(im, (0, 0), im)
        bg.save(path)
        out = subprocess.run(["tesseract", path, "stdout", "-l", lang, "--psm", "11", "tsv"],
                             capture_output=True, text=True, timeout=60)
        res = []
        for line in out.stdout.splitlines()[1:]:
            parts = line.split("\t")
            if len(parts) < 12:
                continue
            try:
                conf = float(parts[10])
                x, y, w, h = (int(parts[6]), int(parts[7]), int(parts[8]), int(parts[9]))
            except ValueError:
                continue
            txt = parts[11].strip()
            if txt and conf >= min_conf:
                res.append((txt, conf, x, y, w, h))
        return res
    finally:
        try: os.unlink(path)
        except Exception: pass
