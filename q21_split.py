import os
"""Qwen2.1 拆分：把整图拆成「透明前景」+「补墙后的背景」。"""
import sys, os, json, hashlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import q21_pub as q21_wf
from PIL import Image

CACHE = "fg/.q21_split"
os.makedirs(CACHE, exist_ok=True)

DSPROMPT = ("这是一张直播间背景/场景图。请判断画面里哪一部分应该做成**前景层**（比如展示台、桌子、"
            "以及台面上的商品与道具），哪一部分应该留在**背景层**（墙、层架、挂杆、地面、窗户等）。\n"
            "只输出 JSON：{\"keep\":\"一句话描述前景层要保留的东西\",\"remove\":\"一句话描述背景层的内容\"}\n"
            "如果画面里没有展示台/桌子，就把最靠前、最像地面陈设的那一组物体作为前景层（例如地上的物件、"
            "柜子、地毯上的东西）；不要返回空值。")

def ds_prompts(img_path):
    """让 DS 看图，写这个场景的前景/背景描述。"""
    import base64, io, json, requests
    import vision
    key = vision._key()
    im = Image.open(img_path).convert("RGB")
    im.thumbnail((820, 820), Image.LANCZOS)
    buf = io.BytesIO(); im.save(buf, format="JPEG", quality=90)
    b64 = base64.b64encode(buf.getvalue()).decode()
    body = {"model":"deepseek-v4-flash","messages":[{"role":"user","content":[
        {"type":"image_url","image_url":{"url":"data:image/jpeg;base64,"+b64}},
        {"type":"text","text":DSPROMPT}]}],
        "max_tokens":600,"temperature":0.3,"response_format":{"type":"json_object"}}
    try:
        r = requests.post("https://api.deepseek.com/chat/completions",
                          headers={"Authorization":"Bearer "+key}, json=body, timeout=45).json()
        t = (r["choices"][0]["message"].get("content") or "{}").strip()
        i, j2 = t.find("{"), t.rfind("}")
        d = json.loads(t[i:j2+1]) if i >= 0 else {}
    except Exception as e:
        print("ds_prompts failed", str(e)[:70], flush=True); d = {}
    keep = (d.get("keep") or "").strip()
    rem = (d.get("remove") or "").strip()
    if not keep:
        keep = "画面里最靠前的展示台、台面上的商品与陈列道具"
    if not rem:
        rem = "墙面、墙上的层架挂杆及其上的东西、地面"
    return keep, rem

FG_P = ("只保留这张图里的白色展示台（柜体+台面，宽度占满画面）以及台面上的所有商品和陈列道具；"
        "把墙面、墙上的挂杆/层架及其上的东西、地面全部去掉；背景改为完全透明（RGBA）。")
BG_P = ("把画面里的展示台以及台面上的所有商品和陈列道具全部去掉，用墙面和地面把这块区域补全，"
        "让房间下半部分干净空白；保留墙面、墙上的挂杆/层架及其上的东西、光线与视角不变。")

CACHE_VER = "v3"      # 拆分逻辑升级时改这个值，旧缓存自动失效

def _key(path):
    st = os.stat(path)
    h = hashlib.md5(f"{CACHE_VER}{path}{st.st_mtime}{st.st_size}".encode()).hexdigest()[:16]
    return h

def _alpha_check(fg_path):
    """检查前景是否合理：覆盖率、重心位置。"""
    import numpy as np
    im = Image.open(fg_path).convert("RGBA")
    a = np.asarray(im)[..., 3]
    mask = a > 60
    cov = float(mask.mean())
    if cov < 1e-6:
        return False, cov, 0.0
    ys = np.where(mask.any(1))[0]
    cy = float(ys.mean() / max(1, a.shape[0]))
    ok = (0.08 <= cov <= 0.85) and (cy >= 0.32)
    return ok, cov, cy

def split(src, force=False):
    """返回 (fg_path, bg_path)；fg 为 RGBA 透明，bg 为补墙后的整图。"""
    h = _key(src)
    fg = os.path.join(CACHE, f"{h}_fg.png")
    bg = os.path.join(CACHE, f"{h}_bg.png")
    if not force and os.path.exists(fg) and os.path.exists(bg):
        return fg, bg
    keep, rem = ds_prompts(src)
    fg_p = (f"只保留画面**下方**的展示台（柜体+台面）以及摆在台面上的商品（{keep}）；"
            "画面高度大约 50% 以上的区域**全部变成透明**，上面不要保留任何东西；"
            f"{rem} 一律去掉；背景改为完全透明（RGBA）。"
            "保持台面与台面商品在原图中的位置和比例不变，不要移动或缩放它们。"
            "台面下方必须是一整块封闭到地面的实心柜体：如果原图台面下方的区域是空的（能看到地面、"
            "桌腿或后面），请把它补成连续的柜体面板，**不要留任何透明空隙或通透的洞**。")
    bg_p = (f"把{keep}全部去掉，用墙面和地面把这块区域补全，让画面干净完整；"
            f"保留{rem}、光线与视角不变，**不要移动或缩放其他物体的位置**。")
    print("split keep:", keep[:60], "| remove:", rem[:60], flush=True)
    q21_wf.edit(fg_p, src, fg, ratio="9:16")
    ok, cov, cy = _alpha_check(fg)
    print(f"split check cov={cov:.2f} cy={cy:.2f} ok={ok}", flush=True)
    if not ok:      # 保底：只保留画面下半部的台面与商品
        print("split fallback", flush=True)
        fg_p2 = ("只保留画面下半部分的展示台（柜体+台面）以及台面上摆放的所有商品；"
                 "画面里其余的一切（墙面、墙上的挂杆层架及其上的东西、上半部分的任何物体）全部去掉；"
                 "背景改为完全透明（RGBA）。")
        bg_p2 = ("把画面下半部分的展示台以及台面上的所有商品全部去掉，用墙面和地面补全这块区域；"
                 "保留墙面、墙上挂杆层架及其上的商品、光线与视角不变。")
        q21_wf.edit(fg_p2, src, fg, ratio="9:16")
        ok2, cov2, cy2 = _alpha_check(fg)
        print(f"split fallback check cov={cov2:.2f} cy={cy2:.2f} ok={ok2}", flush=True)
        q21_wf.edit(bg_p2, src, bg, ratio="9:16")
    else:
        q21_wf.edit(bg_p, src, bg, ratio="9:16")
    return fg, bg


# ============ DS 自适应拆分（生成 → 检查 → 修正 → 重试） ============
import base64 as _b64, io as _io, requests as _rq

def _img_b64(path, size=760, checker=False):
    im = Image.open(path).convert("RGBA")
    if checker:
        base = Image.new("RGB", im.size, (255, 255, 255))
        from PIL import ImageDraw as _D
        d = _D.Draw(base); sq = 24; w, h = im.size
        for y in range(0, h, sq):
            for x in range(0, w, sq):
                if (x // sq + y // sq) % 2:
                    d.rectangle([x, y, x + sq, y + sq], fill=(205, 205, 205))
        base = base.convert("RGBA"); base.alpha_composite(im); im = base.convert("RGB")
    else:
        im = im.convert("RGB")
    im.thumbnail((size, size), Image.LANCZOS)
    buf = _io.BytesIO(); im.save(buf, format="JPEG", quality=88)
    return _b64.b64encode(buf.getvalue()).decode()

def _ds(payload_parts, ask, max_tokens=900, temp=0.4):
    import vision
    key = vision._key()
    if not key:
        return {}
    body = {"model": "deepseek-v4-flash",
            "messages": [{"role": "user", "content": payload_parts + [{"type": "text", "text": ask}]}],
            "max_tokens": max_tokens, "temperature": temp, "response_format": {"type": "json_object"}}
    try:
        r = _rq.post("https://api.deepseek.com/chat/completions",
                     headers={"Authorization": "Bearer " + key}, json=body, timeout=60).json()
        m = r["choices"][0]["message"]
        t = (m.get("content") or "").strip() or (m.get("reasoning_content") or "")
        i, j = t.find("{"), t.rfind("}")
        return json.loads(t[i:j + 1]) if i >= 0 else {}
    except Exception as e:
        print("ds call failed", str(e)[:70], flush=True)
        return {}

def ds_plan(src):
    """DS 看图，写这次拆分的具体方案（含空间位置描述）。"""
    d = _ds([{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + _img_b64(src)}}],
            "这是一张直播间整图。请设计「把它拆成前景层和背景层」的方案，给图像编辑模型执行。\n"
            "规则：前景层 = 画面最靠前的那张**展示台/桌子/柜子**（连同台面上摆的商品）；"
            "背景层 = 墙、墙上的挂杆/层架及其上的商品、绿植、地面等其他一切。\n"
            "要写得具体：用「画面下方约 XX% 到画面底部」「画面中间的矩形区域」这种位置描述，"
            "并明确指出**左右两侧边缘**要如何处理（通常要变透明）。\n"
            '只输出 JSON：{"keep":"前景要保留什么（含位置）","remove":"背景层包含什么（含位置）",'
            '"fg_prompt":"给编辑模型的一句话指令：只保留……其余全部变透明",'
            '"bg_prompt":"给编辑模型的一句话指令：去掉……用墙和地面补全，其余不变"}')
    return d

def ds_verify(src, fg, bg):
    """DS 检查拆分结果是否合理。"""
    parts = [
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + _img_b64(src, 620)}},
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + _img_b64(fg, 620, checker=True)}},
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + _img_b64(bg, 620)}},
    ]
    return _ds(parts,
               "图1=原图，图2=前景层（灰白格=透明），图3=背景层。\n"
               "请判断：①前景是否**只**包含前方那张展示台（柜体+台面）及其上的商品，"
               "有没有误带墙、挂杆、绿植、地面、左右边缘的东西？"
               "②背景是否已经把展示台**彻底去掉并用墙和地面补全**（不能还留着桌子）？\n"
               '只输出 JSON：{"ok":true/false,"problems":["..."],"fix":"下次生成要给模型的补充要求（中文一句话）"}',
               temp=0.1)

def _metrics(src, fg, bg):
    """客观指标：背景是否真的变了、前景覆盖率是否合理。"""
    import numpy as np
    W, H = 520, 900
    o = np.asarray(Image.open(src).convert("RGB").resize((W, H))).astype(np.float32)
    try:
        b = np.asarray(Image.open(bg).convert("RGB").resize((W, H))).astype(np.float32)
        low = slice(int(H * 0.45), H)
        bg_diff = float(np.abs(o[low] - b[low]).mean())
    except Exception:
        bg_diff = 0.0
    try:
        a = np.asarray(Image.open(fg).convert("RGBA").resize((W, H)))[..., 3]
        cov = float((a > 60).mean())
    except Exception:
        cov = 0.0
    ok_cov = 0.10 <= cov <= 0.70
    ok_bg = bg_diff >= 3.5
    top_leak = edge_leak = 0.0
    try:
        a = np.asarray(Image.open(fg).convert("RGBA").resize((W, H)))[..., 3]
        m = a > 60
        top_leak = float(m[:int(H * 0.42)].mean())          # 上部不该有东西
        band = m[int(H * 0.28):int(H * 0.44)]   # 台面上方那条带：不该有墙/绿植
        ex = max(1, int(W * 0.06))
        edge_leak = float(max(band[:, :ex].mean(), band[:, -ex:].mean()))
    except Exception:
        pass
    ok_top = top_leak <= 0.01
    ok_edge = edge_leak <= 0.10
    return {"bg_diff": round(bg_diff, 2), "cov": round(cov, 3), "ok_bg": ok_bg, "ok_cov": ok_cov,
            "top_leak": round(top_leak, 4), "edge_leak": round(edge_leak, 3),
            "ok_top": ok_top, "ok_edge": ok_edge,
            "pass": bool(ok_bg and ok_cov and ok_top and ok_edge)}

def _score(m, v):
    if m["pass"]:
        return 100 + min(20.0, m["bg_diff"])
    st = 0
    st += 20 if m["ok_bg"] else 0
    st += 15 if m["ok_cov"] else 0
    st += 25 if m.get("ok_top") else 0
    st += 10 if m.get("ok_edge") else 0
    st += 15 if v.get("ok") is True else 0
    return st

def _clean_fg(path, keep_bottom=0.62):
    """按连通域清理：只保留“够到台面高度”的那一坨（台面+台上商品），
    高处独立的东西（层架、花瓶、挂杆）全部去掉。"""
    import numpy as np
    from scipy import ndimage
    im = Image.open(path).convert("RGBA")
    a = np.asarray(im).copy()
    m = a[..., 3] > 60
    if not m.any():
        return path
    H = m.shape[0]
    lab, n = ndimage.label(m)
    if n <= 1:
        return path
    keep = np.zeros(n + 1, dtype=bool)
    for i in range(1, n + 1):
        ys = np.where(lab == i)[0]
        if ys.size == 0:
            continue
        if ys.max() >= H * keep_bottom:      # 够到台面区域才算前景
            keep[i] = True
    if not keep.any():
        return path
    m2 = keep[lab]
    a[..., 3] = np.where(m2, a[..., 3], 0)
    print(f"clean_fg components kept {int(keep.sum())}/{n} "
          f"cov={float((m2).mean()):.3f}", flush=True)
    Image.fromarray(a, "RGBA").save(path)
    return path


def split_smart(src, force=False, max_try=3):
    """DS 自适应拆分：DS 写方案 → 生成 → 客观校验 + DS 验收 → 取最好的一版。"""
    h = _key(src)
    fg = os.path.join(CACHE, f"{h}_fg.png")
    bg = os.path.join(CACHE, f"{h}_bg.png")
    if not force and os.path.exists(fg) and os.path.exists(bg):
        return fg, bg
    plan = ds_plan(src)
    fg_p = plan.get("fg_prompt") or ""
    bg_p = plan.get("bg_prompt") or ""
    if not fg_p:
        keep, rem = ds_prompts(src)
        fg_p = f"只保留画面下方的{keep}；{rem}全部去掉；背景改为完全透明（RGBA）。"
        bg_p = f"把{keep}全部去掉，用墙面和地面补全；保留{rem}、光线与视角不变。"
    hint = ""
    best = None          # (score, fg_tmp, bg_tmp, info)
    tmpdir = os.path.join(CACHE, "_tmp"); os.makedirs(tmpdir, exist_ok=True)
    for attempt in range(max_try):
        tf = os.path.join(tmpdir, f"{h}_a{attempt}_fg.png")
        tb = os.path.join(tmpdir, f"{h}_a{attempt}_bg.png")
        _fgp = fg_p + (f"\n补充要求：{hint}" if hint else "")
        _bgp = bg_p + (f"\n补充要求：{hint}" if hint else "")
        try:
            q21_wf.edit(_fgp, src, tf, ratio="9:16")
            q21_wf.edit(_bgp, src, tb, ratio="9:16")
        except Exception as e:
            print(f"smart split #{attempt+1} gen failed {str(e)[:60]}", flush=True)
            if best is None:
                hint = hint or "前景只保留展示台与台面商品；背景必须彻底移除展示台并用墙和地面补全"
            continue
        m = _metrics(src, tf, tb)
        v = ds_verify(src, tf, tb)
        if v.get("ok") is None:
            v2 = ds_verify(src, tf, tb)     # 解析失败再问一次
            v = v2 if v2.get("ok") is not None else v
        sc = _score(m, v)
        print(f"smart split #{attempt+1} ok={v.get('ok')} bg_diff={m['bg_diff']} cov={m['cov']} "
              f"pass={m['pass']} score={sc:.0f}", flush=True)
        if m["cov"] <= 0.75 and (best is None or sc > best[0]):
            best = (sc, tf, tb, m, v)
        if v.get("ok") is True and m["pass"]:
            break
        hint = (v.get("fix") or "").strip()
        if v.get("problems"):
            hint = (hint + "；" + "；".join(v["problems"])).strip("；")
        if not hint:
            hint = "前景只保留前面的展示台与台面商品，左右边缘和背景全部透明；背景必须把台面彻底去掉"
    if best is None:
        raise RuntimeError("split failed: 所有尝试都失败")
    sc, tf, tb, m, v = best
    _clean_fg(tf)
    print("saving cleaned fg ->", fg, flush=True)
    Image.open(tf).save(fg)
    Image.open(tb).save(bg)
    for f in os.listdir(tmpdir):
        if f.startswith(h):
            try: os.remove(os.path.join(tmpdir, f))
            except Exception: pass
    print(f"smart split best score={sc:.0f} bg_diff={m['bg_diff']} cov={m['cov']} ok={v.get('ok')}", flush=True)
    return fg, bg
