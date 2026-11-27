import os
"""检测直播间整图里有没有“占满画面宽度的展示台/柜台”。"""
import sys, json, base64, io, requests
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vision
from PIL import Image


def _b64(path, size=760):
    im = Image.open(path).convert("RGB")
    im.thumbnail((size, size), Image.LANCZOS)
    buf = io.BytesIO(); im.save(buf, format="JPEG", quality=88)
    return base64.b64encode(buf.getvalue()).decode()


def has_table(path, retries=1):
    """返回 (bool, desc)。AI 判定，失败时用启发式兜底。"""
    key = vision._key()
    if key:
        ask = ("这是直播间场景图。请判断：画面下半部是否有一张**正面朝向镜头、带柜体（或到地的实心结构）的展示台/柜台**，"
               "宽度至少占画面一半？\n"
               "注意：只有「桌子（有腿、下方通透）」或「完全没有台面」才算「没有」；"
               "台面宽度略窄、靠墙、带遮挡都可以算「有」。\n"
               '只输出 JSON：{"has_table":true/false,"desc":"一句话说明画面里的台面情况"}')
        body = {"model": "deepseek-v4-flash",
                "messages": [{"role": "user", "content": [
                    {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + _b64(path)}},
                    {"type": "text", "text": ask}]}],
                "max_tokens": 700, "temperature": 0.0, "response_format": {"type": "json_object"}}
        for _ in range(max(1, retries + 1)):
            try:
                r = requests.post("https://api.deepseek.com/chat/completions",
                                  headers={"Authorization": "Bearer " + key}, json=body, timeout=45).json()
                m = r["choices"][0]["message"]
                t = (m.get("content") or "").strip() or (m.get("reasoning_content") or "")
                i, j = t.find("{"), t.rfind("}")
                d = json.loads(t[i:j + 1]) if i >= 0 else {}
                if "has_table" in d:
                    return bool(d["has_table"]), (d.get("desc") or "")[:60]
            except Exception as e:
                print("has_table ds failed", str(e)[:60], flush=True)
    return _heuristic(path), "heuristic"


def _heuristic(path):
    """兜底：下半部是否存在一条横跨 >=55% 宽度的强水平边。"""
    try:
        import numpy as np
        g = np.asarray(Image.open(path).convert("L").resize((480, 854))).astype(np.float32)
        H, W = g.shape
        band = g[int(H * 0.45):int(H * 0.9)]
        dy = np.abs(np.diff(band, axis=0))
        row_strength = (dy > 28).mean(axis=1)
        return bool(row_strength.max() > 0.55)
    except Exception:
        return True
