"""H3 直播间背景工坊 —— 商品图 → 直播间布景（商品本身不出镜）。

启动: python3 app.py  (默认 0.0.0.0:3099)
"""
import glob
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
import threading
import time
import uuid

import requests
from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps

import analyze
import chroma
import fgplan
import prodgen
import stickers
import i18n
import compliance
import live_materials
import layered_materials
import openai_scene
import openai_scene_split
import openai_scene_stickers
import runninghub_scene
import sticker_studio
import rh_h3
import ocr
import vision

ROOT = os.path.dirname(os.path.abspath(__file__))
UP = os.path.join(ROOT, "uploads")
SCENE_REFS = os.path.join(UP, "scene_refs")
OUT = os.path.join(ROOT, "out", "jobs")
os.makedirs(UP, exist_ok=True)
os.makedirs(OUT, exist_ok=True)

app = FastAPI()
app.include_router(sticker_studio.router)
JOBS = {}
sticker_studio.register_scene_delete_hook(lambda job_id: JOBS.pop(job_id, None))
PRODUCTS = {}
ANALYSES = {}
LOCK = threading.Lock()

SIZES = {"portrait": (1440, 2560), "landscape": (2560, 1440)}  # ~3.7MP
MAX_PRODUCT_IMAGES = 5
OPENAI_SCENE_MODE = "openai_scene"
MATERIAL_ASSETS = {
    "poster": live_materials.ASSETS,
    layered_materials.MODE: layered_materials.ASSETS,
    OPENAI_SCENE_MODE: {**openai_scene.ASSETS, **openai_scene_split.ASSETS, **openai_scene_stickers.ASSETS},
}


def _openai_scene_ready():
    return bool(os.environ.get("OPENAI_API_KEY", "").strip())


def points():
    keys = rh_h3.candidate_keys()
    all_keys = rh_h3.all_keys()
    for key in keys:
        try:
            r = requests.post("https://www.runninghub.cn/uc/openapi/accountStatus",
                              headers={"Authorization": "Bearer " + key,
                                       "Content-Type": "application/json"},
                              json={"apikey": key}, timeout=15)
            r.raise_for_status()
            body = r.json()
            if body.get("code") != 0 or not isinstance(body.get("data"), dict):
                rh_h3.mark_key_unavailable(key, body.get("msg") or "accountStatus failed")
                continue
            d = body["data"]
            return {
                "remainPoint": d.get("remainPoint"),
                "remainMoney": d.get("remainMoney"),
                "currentTaskCounts": d.get("currentTaskCounts"),
                "keyCount": len(all_keys),
                "activeKeyIndex": (all_keys.index(key) + 1) if key in all_keys else 1,
            }
        except Exception as error:
            if rh_h3.is_key_unavailable_error(error):
                rh_h3.mark_key_unavailable(key, error)
            continue
    return {}


# ------------------------------------------------------------------ 商品
@app.post("/api/upload")
def upload(files: list[UploadFile] = File(default=[]), file: UploadFile = File(default=None),
           previous_id: str | None = Form(default=None), scene_mode: str | None = Form(default=None)):
    """上传商品图。追加时生成新的图片组，历史任务仍可读取原组。"""
    incoming = files or ([file] if file is not None else [])
    if not incoming:
        return JSONResponse({"error": "请选择商品图"}, status_code=400)
    previous = None
    previous_paths = []
    if previous_id:
        previous = _restore_product(previous_id)
        if not previous:
            return JSONResponse({"error": "原商品图已失效，请重新选择"}, status_code=404)
        previous_paths = previous.get("paths") or [previous["path"]]
    if len(previous_paths) + len(incoming) > MAX_PRODUCT_IMAGES:
        return JSONResponse({"error": f"每组最多上传 {MAX_PRODUCT_IMAGES} 张商品图"}, status_code=400)

    pid = uuid.uuid4().hex[:10]
    names = []
    with TemporaryDirectory(dir=UP) as staging:
        for index, old_path in enumerate(previous_paths):
            stem = f"{pid}_{index}" if index else pid
            name = stem + Path(old_path).suffix
            shutil.copyfile(old_path, os.path.join(staging, name))
            names.append(name)
        for index, incoming_file in enumerate(incoming, start=len(previous_paths)):
            stem = f"{pid}_{index}" if index else pid
            ext = ".png" if (incoming_file.filename or "").lower().endswith(".png") else ".jpg"
            name = stem + ext
            try:
                with Image.open(incoming_file.file) as source:
                    image = ImageOps.exif_transpose(source).convert("RGB")
                    image.thumbnail((1600, 1600), Image.LANCZOS)
            except (OSError, ValueError, Image.DecompressionBombError):
                return JSONResponse({"error": f"第 {index + 1} 张文件无法读取为图片"}, status_code=400)
            image.save(os.path.join(staging, name), quality=92)
            names.append(name)
        with Image.open(os.path.join(staging, names[0])) as first:
            width, height = first.size
        paths = [os.path.join(UP, name) for name in names]
        for name, path in zip(names, paths):
            os.replace(os.path.join(staging, name), path)

    path = paths[0]
    PRODUCTS[pid] = {"path": path, "paths": paths, "w": width, "h": height,
                     "created": time.time()}
    urls = [f"/uploads/{name}" for name in names]
    response = {"id": pid, "url": urls[0], "urls": urls, "w": width, "h": height,
                "count": len(urls), "check": None}
    if scene_mode == OPENAI_SCENE_MODE:
        return response
    try:
        _rgb = tuple(int(prodgen.dominant_color(path).lstrip("#")[i:i+2], 16) for i in (0, 2, 4))
        _hsv = prodgen._rgb2hsv(__import__("numpy").array([[_rgb]], dtype="uint8"))
        PRODUCTS[pid]["tint_rgb"] = _rgb
        # 只对"低饱和/浅色"商品调色（高饱和商品模型本来就能画对，调了反而脏）
        PRODUCTS[pid]["apply_tint"] = float(_hsv[1][0][0]) < 0.35
    except Exception:
        PRODUCTS[pid]["apply_tint"] = False
    try:
        from PIL import Image as _I2
        _ref_cjk, _ = ocr.has_text(_I2.open(path).convert("RGBA"))
        _has_cjk = any(ocr.CJK.search(t) for t in _)
        PRODUCTS[pid]["ref_cjk"] = bool(_has_cjk)
    except Exception:
        PRODUCTS[pid]["ref_cjk"] = False
    chk = previous.get("ref_check") if previous else None
    if chk is None:
        chk = vision.check_reference(path)
    PRODUCTS[pid]["ref_check"] = chk
    response["check"] = chk
    return response


def _scene_reference_path(ref_id):
    if not isinstance(ref_id, str) or not re.fullmatch(r"[0-9a-f]{32}", ref_id):
        return None
    path = os.path.join(SCENE_REFS, f"{ref_id}.jpg")
    return path if os.path.isfile(path) else None


@app.post("/api/scene-reference")
def upload_scene_reference(file: UploadFile = File(...)):
    try:
        with Image.open(file.file) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
            image.thumbnail((1280, 1280), Image.LANCZOS)
    except (OSError, ValueError, Image.DecompressionBombError):
        return JSONResponse({"error": "无法读取参考场景图，请选择有效的图片文件"}, status_code=400)

    ref_id = uuid.uuid4().hex
    os.makedirs(SCENE_REFS, exist_ok=True)
    image.save(os.path.join(SCENE_REFS, f"{ref_id}.jpg"), quality=90)
    return {"id": ref_id, "url": f"/uploads/scene_refs/{ref_id}.jpg"}


@app.get("/api/backgrounds")
def get_backgrounds():
    return layered_materials.list_backgrounds()


@app.post("/api/backgrounds", status_code=201)
def upload_background(file: UploadFile = File(...)):
    try:
        return layered_materials.save_background(file.file, file.filename)
    except ValueError as error:
        return JSONResponse({"error": str(error)}, status_code=400)


def _build_analysis(path, category=None, timeout=35, paths=None):
    """全部交给 DS 读图：品类 / 材质 / 气质标签 / 主色。带硬超时，避免接口卡住拖死任务。"""
    box = {}

    def _call():
        try:
            box["d"] = vision.describe(paths or path) or {}
        except Exception as e:
            box["err"] = str(e)

    th = threading.Thread(target=_call, daemon=True)
    th.start()
    th.join(timeout)
    d = box.get("d", {})
    if th.is_alive():
        print("vision timeout after", timeout, "s")
    cat = d.get("category") or category
    colors = analyze.colors_from_names(d.get("palette"))
    tags = d.get("mood_tags") or d.get("mood")
    styles, reason = analyze.recommend_styles(colors, tags, cat)
    cat_meta = analyze.CATEGORIES.get(cat or "", {})
    return {
        "colors": colors,
        "category": cat,
        "category_label": cat_meta.get("label", "未识别"),
        "name": d.get("name", ""),
        "material": d.get("material") or cat_meta.get("materials", ""),
        "mood": d.get("mood") or cat_meta.get("mood", ""),
        "mood_ai": ", ".join(d.get("mood_tags") or []),
        "styles": styles,
        "style_reason": reason,
        "vision": bool(d),
    }


def _analyze_job(aid, pid, category):
    job = ANALYSES[aid]
    path = PRODUCTS[pid]["path"]
    job["steps"] = [{"key": "vision", "label": "读图分析", "status": "running"}]
    stop = threading.Event()

    def tick():
        while not stop.wait(0.5):
            if job.get("progress", 0) < 92:
                job["progress"] = min(92, job.get("progress", 0) + 3)

    threading.Thread(target=tick, daemon=True).start()
    try:
        a = _build_analysis(path, category, paths=PRODUCTS[pid].get("paths"))
    except Exception as e:
        job["error"] = str(e)[:200]
        a = {"colors": [], "category": None, "category_label": "未识别", "name": "",
             "material": "", "mood": "", "mood_ai": "", "styles": analyze.recommend_styles([], None, None)[0],
             "style_reason": "", "vision": False}
    stop.set()
    job["steps"][0]["status"] = "done" if a["vision"] else "failed"
    PRODUCTS[pid]["analysis"] = a
    def _prep_plates():
        try:
            stickers.generate(pid, a.get("category", "home"), FG_DIR)
        except Exception as e:
            print("prep plates fail", str(e)[:80])
    try:
        import threading as _th; _th.Thread(target=_prep_plates, daemon=True).start()
    except Exception:
        pass
    job.update({"status": "done", "progress": 100, "result": a,
                "finished": time.time(), "seconds": round(time.time() - job["started"], 1)})


def _restore_product(pid):
    """服务重启后，历史任务的商品图还在 uploads 里，按需重新挂载。"""
    if not isinstance(pid, str) or not re.fullmatch(r"[0-9a-f]{10}", pid):
        return None
    if pid in PRODUCTS:
        return PRODUCTS[pid]
    paths = []
    for index in range(MAX_PRODUCT_IMAGES):
        stem = f"{pid}_{index}" if index else pid
        for ext in (".jpg", ".png", ".jpeg", ".webp"):
            path = os.path.join(UP, stem + ext)
            if os.path.isfile(path):
                paths.append(path)
                break
        else:
            if index == 0:
                return None
    try:
        with Image.open(paths[0]) as image:
            width, height = image.size
    except OSError:
        return None
    product = {"path": paths[0], "paths": paths, "w": width, "h": height, "created": time.time()}
    PRODUCTS[pid] = product
    return product


@app.post("/api/analyze")
async def start_analyze(payload: dict):
    pid = payload["id"]
    if pid not in PRODUCTS and not _restore_product(pid):
        return JSONResponse({"error": "product not found"}, status_code=404)
    aid = uuid.uuid4().hex[:10]
    ANALYSES[aid] = {"id": aid, "product": pid, "status": "running", "progress": 6,
                     "stage": "分析中", "started": time.time(), "steps": []}
    threading.Thread(target=_analyze_job, args=(aid, pid, payload.get("category")), daemon=True).start()
    return {"analysis_id": aid}


@app.get("/api/analyze/{aid}")
async def get_analysis(aid):
    j = ANALYSES.get(aid)
    if not j:
        return JSONResponse({"error": "not found"}, status_code=404)
    return j


FOREGROUNDS = {
    "none": {"label": "不要前景", "file": None},
    "fg_wood": {"label": "木质台面", "file": "fg/cut_fg_wood.png"},
    "fg_white": {"label": "白色台面", "file": "fg/cut_fg_white.png"},
    "fg_metal": {"label": "金属台面", "file": "fg/cut_fg_metal.png"},
}


def _checkerboard(w, h, cell=48):
    from PIL import Image as _I
    im = _I.new("RGB", (w, h), (24, 24, 27))
    px = im.load()
    for y in range(0, h, cell):
        for x in range(0, w, cell):
            if ((x // cell) + (y // cell)) % 2 == 0:
                for yy in range(y, min(h, y + cell)):
                    for xx in range(x, min(w, x + cell)):
                        px[xx, yy] = (40, 40, 45)
    return im


def _paste_layer(img, path, target_h):
    from PIL import Image as _I
    im = _I.open(path).convert("RGBA")
    w = max(1, int(im.width * target_h / im.height))
    im = im.resize((w, target_h), _I.LANCZOS)
    img.paste(im, ((img.width - w) // 2, img.height - target_h), im)
    return img


def _paste_goods(img, path):
    from PIL import Image as _I
    im = _I.open(path).convert("RGBA")
    w = int(img.width * 0.42)
    h = max(1, int(im.height * w / im.width))
    im = im.resize((w, h), _I.LANCZOS)
    img.paste(im, ((img.width - w) // 2, img.height - int(img.height * 0.30) - h), im)
    return img


FG_DIR = os.path.join(ROOT, "fg")
FG_VER = "v33"   # 承托层改为正对镜头后 +1，强制重新生成
os.makedirs(FG_DIR, exist_ok=True)


def _make_fg(pid, analysis, aspect="portrait", arrange_mode="single"):
    """按商品规划并生成两层前景：承托层 + 商品陈列层（绿幕 → 透明 PNG）。"""
    brief = vision.design_foreground(analysis)
    if brief:
        base_id, goods_id, bp, gp = fgplan.plan_from_brief(analysis, brief)
    else:
        base_id, goods_id, bp, gp = fgplan.plan(analysis, seed_key=pid)
    out = {}
    errs = []

    def gen(kind, prompt, seed, ref=None):
        raw = os.path.join(FG_DIR, f"{pid}_{kind}_{FG_VER}_raw.png")
        fin = os.path.join(FG_DIR, f"{pid}_{kind}_{FG_VER}.png")
        try:
            for attempt in range(2):
                w, h = (1536, 1152) if aspect == "portrait" else (2560, 576)
                rh_h3.run(prompt, raw, image_path=ref, width=w, height=h,
                          seed=seed + attempt * 17, verbose=False, retries=4)
                im, _ = chroma.key_green(raw, fin)
                if kind == "base":
                    im = chroma.trim_stray_top(im)
                    im.save(fin)
                if kind == "bg":
                    bad = chroma.has_face(im)          # 背景只要没脸就行（looks_like_person 对背景误报高）
                else:
                    bad = kind == "base" and (chroma.has_face(im) or chroma.looks_like_person(im))
                if kind == "base" and not bad:
                    try:
                        import numpy as _np
                        _a = _np.asarray(im)[..., 3] > 40
                        _h, _w = _a.shape
                        _tops = []
                        for _x in range(int(_w * 0.2), int(_w * 0.8)):
                            _col = _np.where(_a[:, _x])[0]
                            _tops.append(_col[0] if len(_col) else _h)
                        _t = _np.array(_tops, dtype=float)
                        _k = float(_np.polyfit(_np.arange(len(_t)), _t, 1)[0] * 100)
                        _sd = float(_t.std())
                        if abs(_k) > 1.5 or _sd > 4:
                            print("base skew-reject", round(_k, 1), round(_sd, 1), flush=True)
                            bad = True
                    except Exception:
                        pass
                if kind == "bg" and not bad:
                    try:
                        _blocks = ocr.real_text_blocks(im.convert("RGBA"))
                        # 只对「像真文字」的块判废，避免把墙面竖条纹当成文字误杀
                        if len(_blocks) >= 2:
                            print("bg text-reject", attempt, _blocks[:4], flush=True)
                            bad = True
                    except Exception:
                        pass
                if not bad:
                    out[kind] = fin
                    return
            out[kind] = fin
        except Exception as e:
            errs.append(f"{kind}: {e}")

    gen("base", bp, 3101)
    # 商品层：效果不稳定，默认关闭
    arranged = os.path.join(FG_DIR, f"{pid}_goods_{FG_VER}.png")
    if not SHOW_PRODUCT:
        out.pop("goods", None)
        out.pop("cands", None)
    ref = PRODUCTS[pid].get("refclean")
    try:
        if not SHOW_PRODUCT:
            raise StopIteration
        cands = []
        src_path = PRODUCTS[pid]["path"]
        out_png = os.path.join(FG_DIR, f"{pid}_q_front.png")
        ok = False
        try:
            import subprocess
            env_py = os.environ.get("BREFNET_PY") or __import__("sys").executable
            script = os.path.join(ROOT, "birefnet_matte.py")
            r = subprocess.run([env_py, script, src_path, out_png],
                               capture_output=True, text=True, timeout=600)
            ok = os.path.exists(out_png) and r.returncode == 0
            if not ok:
                errs.append(f"birefnet: {(r.stderr or '')[-120:]}")
        except Exception as e:
            errs.append(f"birefnet: {str(e)[:80]}")
        if ok:
            import numpy as _np
            _im = Image.open(out_png).convert("RGBA")
            if float((_np.asarray(_im)[..., 3] > 200).mean()) < 0.05:
                ok = False
                errs.append("birefnet: empty")
        if not ok:                        # 兜底：纯色背景用本地算法
            try:
                import matte
                _im = matte.remove_plain_bg(src_path, out_png)
                if float(_im.info.get("residue", 1)) <= 0.35:
                    ok = True
            except Exception as e:
                errs.append(f"matte fallback: {str(e)[:60]}")
        if ok:
            cands.append({"path": out_png, "key": "front", "count": 1, "need_copy": True,
                          "score": 5.0, "detected": 1, "fidelity": 100, "color_dev": 0.0})
            print("product layer: birefnet/matte ok", flush=True)
        else:
            errs.append("goods: no candidate")

        if cands:
            # 一次生成所有陈列方案，全部作为可下载素材
            from PIL import Image as _I0
            variants = []
            for mode in ("single", "grid2x3", "grid3x2", "grid2x4", "grid4x2"):
                dst = os.path.join(FG_DIR, f"{pid}_goods_{mode}_{FG_VER}.png")
                try:
                    if mode == "single":
                        _I0.open(cands[0]["path"]).convert("RGBA").save(dst)
                    else:
                        prodgen.arrange(cands[0]["path"], n=0, out_path=dst, layout=mode)
                    variants.append((mode, dst))
                except Exception as e:
                    errs.append(f"arrange {mode}: {str(e)[:60]}")
            if variants:
                arranged = dict(variants).get(arrange_mode) or variants[0][1]
                out["goods"] = arranged
                out["goods_variants"] = [v[1] for v in variants]
            out["goods"] = arranged
            out["cands"] = [c["path"] for c in cands]
        else:
            errs.append("goods: no candidate")
    except StopIteration:
        pass
    except Exception as e:
        errs.append(f"goods: {e}")

    meta = {"pid": pid, "base_id": base_id, "goods_id": goods_id,
            "base_w": fgplan.BASE_WIDTH.get(base_id, 0.9),
            "base": f"/fg/{pid}_base_{FG_VER}.png" if "base" in out else None,
            "goods": f"/fg/{os.path.basename(out['goods'])}" if "goods" in out else None,
            "goods_variants": [f"/fg/{os.path.basename(x)}" for x in out.get("goods_variants", [])],
            "cands": [f"/fg/{os.path.basename(c)}" for c in out.get("cands", [])],
            "refclean": f"/fg/{os.path.basename(ref)}" if ref else None,
            "errors": errs}
    PRODUCTS[pid]["fg"] = meta
    return meta


@app.get("/api/fg/{pid}/{kind}/download")
async def download_fg(pid: str, kind: str):
    path = os.path.join(FG_DIR, f"{pid}_{kind}_{FG_VER}.png")
    if kind not in ("base", "goods") or not os.path.exists(path):
        return JSONResponse({"error": "not found"}, status_code=404)
    from fastapi.responses import FileResponse
    return FileResponse(path, media_type="image/png", filename=f"{pid}_{kind}_alpha.png",
                        headers={"Cache-Control": "no-store"})


@app.get("/api/foregrounds/{fid}/download")
async def download_foreground(fid: str):
    m = FOREGROUNDS.get(fid)
    if not m or not m.get("file"):
        return JSONResponse({"error": "not found"}, status_code=404)
    path = os.path.join(ROOT, m["file"])
    if not os.path.exists(path):
        return JSONResponse({"error": "not found"}, status_code=404)
    from fastapi.responses import FileResponse
    return FileResponse(path, media_type="image/png", filename=f"{fid}_alpha.png",
                        headers={"Cache-Control": "no-store",
                                 "X-Content-Type-Options": "nosniff"})


@app.get("/api/foregrounds")
async def list_foregrounds():
    out = []
    for fid, m in FOREGROUNDS.items():
        if m["file"] is None:
            out.append({"id": fid, "label": m["label"], "url": None})
        elif os.path.exists(os.path.join(ROOT, m["file"])):
            out.append({"id": fid, "label": m["label"], "url": "/" + m["file"],
                        "download": f"/api/foregrounds/{fid}/download"})
    return out


@app.get("/api/points")
async def get_points():
    return points()


@app.get("/api/active-scene-job")
async def active_scene_job():
    with LOCK:
        running = [
            j for j in JOBS.values()
            if j.get("scene_mode") == OPENAI_SCENE_MODE and j.get("status") in ("queued", "running")
        ]
    if not running:
        return {"id": None}
    running.sort(key=lambda j: j.get("created") or 0, reverse=True)
    return {"id": running[0]["id"]}


@app.get("/api/meta")
async def meta():
    return {
        "categories": [{"id": k, "label": v["label"]} for k, v in analyze.CATEGORIES.items()],
        "styles": [{"id": k, "label": v[0]} for k, v in analyze.STYLE_PRESETS.items()],
        "model": "MiniMax H3-Image (int8) · 6 steps",
        "openai_scene_ready": _openai_scene_ready(),
        "runninghub_image_ready": runninghub_scene.ready(),
        "deepseek_plan_ready": runninghub_scene.has_planner(),
    }


# 新链路（SAM3 + DS 形态判定）：默认开启
USE_P2 = os.environ.get("H3_PIPELINE2", "1") == "1"
Q21_SPLIT = os.environ.get("H3_Q21_SPLIT", "1") == "1"
H3_ROOM = os.environ.get("H3_ROOM", "1") == "1"      # 一次生成整间直播间（含台面+商品）
try:
    import q21_split
except Exception:
    q21_split = None
try:
    import productshot
except Exception:
    productshot = None
try:
    import stackfit
except Exception:
    stackfit = None
try:
    import tablecheck
except Exception:
    tablecheck = None
USE_Q21_STICKER = os.environ.get("H3_Q21_STICKER", "1") == "1"
try:
    import stickers_q21
except Exception:
    stickers_q21 = None      # 新链路（SAM3 抠图/台面带商品）
USE_P2_BG = os.environ.get("H3_P2_BG", "0") == "1"        # 背景是否用新链路（默认关，走旧背景）
try:
    import bg_design
except Exception:
    bg_design = None
try:
    import pipeline2
    import display
except Exception as _e:      # noqa
    print("pipeline2 import failed:", str(_e)[:100], flush=True)
    pipeline2 = None
    display = None


# 商品层开关：效果不稳定，默认隐藏（设为 "1" 可重新打开）
SHOW_PRODUCT = os.environ.get("H3_SHOW_PRODUCT", "0") == "1"


# ------------------------------------------------------------------ 生成
ARCH_HIST = os.path.join(FG_DIR, ".bg_arch_history.json")


def _pick_arches(n):
    """挑 n 个墙面原型：本单互不相同，且尽量避开最近几单用过的。"""
    import json as _json, random as _r
    n_arch = len(analyze.BOOTH_ARCHETYPES)
    hist = []
    try:
        hist = _json.load(open(ARCH_HIST))
    except Exception:
        hist = []
    recent = hist[-8:]
    pool = [i for i in range(n_arch) if i not in recent]
    if len(pool) < n:                      # 可用原型不够就放宽
        pool = [i for i in range(n_arch) if i not in hist[-3:]] or list(range(n_arch))
    _r.shuffle(pool)
    picks = pool[:n]
    try:
        _json.dump((hist + picks)[-40:], open(ARCH_HIST, "w"))
    except Exception:
        pass
    return picks


def _background_error(error):
    if isinstance(error, requests.exceptions.InvalidHeader):
        return "RunningHub 请求头格式无效，请检查 API 密钥配置"
    message = rh_h3.redact_keys(error)
    return message[:200] or "布景生成失败"


def _save_job(job):
    path = os.path.join(OUT, job["id"], "job.json")
    try:
        with open(path + ".tmp", "w", encoding="utf-8") as handle:
            json.dump(job, handle, ensure_ascii=False, indent=1)
        os.replace(path + ".tmp", path)
    except OSError as error:
        print("job save failed:", job["id"], error, flush=True)


def _result_status(job):
    """兼容旧版把全部出图失败标记为完成的任务记录。"""
    results = job.get("results") or []
    if job.get("status") == "done" and results and all(result.get("error") for result in results):
        return dict(job, status="error", error=results[0]["error"], images=0)
    return job


def _run_openai_scene(job_id, pid):
    job = JOBS[job_id]
    product = PRODUCTS[pid]
    sources = product.get("paths") or [product["path"]]
    folder = Path(OUT) / job_id
    started = time.time()
    width, height = SIZES["portrait"]
    display_layout = job.get("display_layout", openai_scene.DEFAULT_DISPLAY_LAYOUT)
    use_runninghub = job.get("image_provider") == "runninghub"
    planner = runninghub_scene.plan_image if use_runninghub else None
    renderer = runninghub_scene.render if use_runninghub else None
    job.update(status="running", started=started, progress=5, stage_key="bg",
               stage=f"{'DeepSeek' if use_runninghub else 'GPT'} 正在分析商品和设计布景")
    steps = {
        "bg": ("bg", "生成直播背景", 20),
        "fg": ("fg", "生成透明商品前景", 45),
        "comp": ("comp", "对齐图层与合成预览", 62),
        "split_bg": ("split", "拆分无字背景底图", 72),
        "split_titles": ("split", "抠出透明主标题与副标题", 82),
        "sticker_plan": ("stick", "分析背景与设计左右贴片", 90),
        "sticker_render": ("stick", "生成贴片并合成整图", 95),
    }

    class Cancelled(Exception):
        pass

    def check_cancelled():
        if job.get("cancel"):
            raise Cancelled

    def progress(step):
        check_cancelled()
        stage_key, stage, percent = steps[step]
        job.update(stage_key=stage_key, stage=stage, progress=percent)

    try:
        check_cancelled()
        plan = openai_scene.analyze(sources, display_layout=display_layout, planner=planner)
        check_cancelled()
        job.update(product_name=plan["name"], scene_plan=plan)
        with TemporaryDirectory(prefix=".openai-scene-", dir=OUT) as temp:
            staging = Path(temp) / "assets"
            staging_diag = (staging / "diagnostics") if use_runninghub else None
            try:
                paths = openai_scene.generate_layers(
                    sources, plan, staging, (width, height), progress=progress,
                    renderer=renderer, diagnostic_dir=staging_diag,
                )
            except Exception:
                if staging_diag and staging_diag.is_dir():
                    shutil.copytree(staging_diag, folder / "diagnostics", dirs_exist_ok=True)
                raise
            with LOCK:
                check_cancelled()
                staging.replace(folder)
                job.update(images=1, results=[{
                    "index": 0, "url": f"/out/jobs/{job_id}/{paths['preview'].name}",
                    "style": OPENAI_SCENE_MODE,
                    "style_label": openai_scene.DISPLAY_LAYOUTS[display_layout][0],
                    "width": width, "height": height, "seconds": round(time.time() - started, 1),
                }])

            notes = []
            want_split = job.get("split_bg", True)
            if want_split:
                _save_job(dict(job, status="done", stage="完成", progress=100,
                               finished=time.time(), seconds=round(time.time() - started, 1),
                               note="背景与标题拆分未完成，基础素材可下载"))
                try:
                    background = folder / paths["background"].name
                    openai_scene_split.split_background(
                        background, plan, folder,
                        renderer=renderer,
                        diagnostic_dir=(folder / "diagnostics") if use_runninghub else None,
                        progress=progress,
                    )
                except Cancelled:
                    raise
                except openai_scene.OpenAISceneError as error:
                    notes.append(f"背景标题拆分失败（基础素材可下载）：{error}")
                except Exception as error:
                    print("OpenAI scene split failed:", job_id, type(error).__name__, flush=True)
                    notes.append("背景标题拆分失败，基础素材可下载")

            sticker_output = None
            if job.get("stick"):
                # Record the downloadable base assets even if the service restarts mid-sticker.
                _save_job(dict(job, status="done", stage="完成", progress=100,
                               finished=time.time(), seconds=round(time.time() - started, 1),
                               note="；".join([*notes, "左右贴片未完成，基础素材可下载"])))
                try:
                    progress("sticker_plan")
                    background = folder / paths["background"].name
                    sticker_plan = openai_scene_stickers.design(background, planner=planner)
                    progress("sticker_render")
                    job["sticker_plan"] = sticker_plan
                    output = Path(temp) / "stickers"
                    openai_scene_stickers.generate(
                        background, folder / paths["preview"].name, sticker_plan, output,
                        renderer=renderer,
                        diagnostic_dir=(folder / "diagnostics") if use_runninghub else None,
                        palette=plan.get("palette") or (),
                    )
                    sticker_output = output
                except Cancelled:
                    raise
                except openai_scene.OpenAISceneError as error:
                    notes.append(f"左右贴片生成失败：{error}")
                except Exception as error:
                    print("OpenAI scene stickers failed:", job_id, type(error).__name__, flush=True)
                    notes.append("左右贴片生成失败")

            with LOCK:
                check_cancelled()
                if sticker_output:
                    try:
                        sticker_output.replace(folder / "stickers")
                    except OSError:
                        notes.append("左右贴片保存失败")
                    else:
                        decorated = openai_scene_stickers.ASSETS["decorated"][0]
                        job["results"][0]["url"] = f"/out/jobs/{job_id}/{decorated}"
                        job["results"][0]["seconds"] = round(time.time() - started, 1)
                if notes:
                    job["note"] = "；".join(notes)
                job.update(status="done", stage="完成", progress=100)
    except Cancelled:
        job.update(status="cancelled", stage="已取消")
    except openai_scene.OpenAISceneError as error:
        job.update(status="error", error=f"{job['stage']}失败：{error}")
    except Exception as error:
        print("OpenAI scene job failed:", job_id, type(error).__name__, flush=True)
        job.update(status="error", error=f"{job['stage']}失败，请检查服务端日志")
    finally:
        if job.get("cancel") and job["status"] != "done":
            job.update(status="cancelled", stage="已取消")
        finished = time.time()
        job.update(finished=finished, seconds=round(finished - started, 1))
        _save_job(job)


def _run_live_materials(job_id, pid):
    job = JOBS[job_id]
    product = PRODUCTS[pid]
    images = product.get("paths") or [product["path"]]
    folder = Path(OUT) / job_id
    background = folder / live_materials.ASSETS["backgrounds"][0]
    foreground = folder / live_materials.ASSETS["foregrounds"][0]
    composite = folder / live_materials.ASSETS["composites"][0]
    started = time.time()
    job.update(status="running", started=started, progress=5, stage="分析商品与生成海报文案", stage_key="bg")
    try:
        if job.get("cancel"):
            return
        plan = live_materials.design_poster(images, lang=job["lang"], price=job["price"])
        if job.get("cancel"):
            return
        job.update(product_name=plan["product_name"], title=plan["title"],
                   poster_prompt=plan["poster_prompt"], stage="生成海报背景", progress=15)
        live_materials.generate_background(plan, background)
        _save_job(job)
        if job.get("cancel"):
            return

        foreground_prompt = live_materials.design_foreground(plan)
        job.update(stage="生成商品前景", stage_key="fg", progress=45, foreground_prompt=foreground_prompt)
        live_materials.generate_foreground(foreground_prompt, images, foreground)
        _save_job(job)
        if job.get("cancel"):
            return

        job.update(stage="润色合成提示词", stage_key="comp", progress=75)
        prompt = live_materials.design_composite(plan, background, foreground)
        if job.get("cancel"):
            return
        job.update(stage="融合海报背景与前景", progress=85)
        width, height = live_materials.generate_composite(prompt, background, foreground, composite)
        if job.get("cancel"):
            return

        copy_lines = [line for line in job.get("extra_copy", "").splitlines() if line.strip()]
        if copy_lines:
            sticker = folder / live_materials.ASSETS["stickers"][0]
            job.update(stage="分析实际背景并设计贴片", stage_key="stick", progress=90)
            try:
                if stickers_q21 is None:
                    raise RuntimeError("贴片生成器不可用")
                sticker_plan = live_materials.design_custom_sticker(background, composite, copy_lines)
                if job.get("cancel"):
                    return
                job.update(stage="生成透明文案贴片", progress=94, sticker_plan=sticker_plan)
                _save_job(job)
                stickers_q21.generate_cutout(sticker_plan["prompt"], sticker, use_qwen=USE_Q21_STICKER)
                if job.get("cancel"):
                    return
                live_materials.apply_custom_sticker(composite, sticker, sticker_plan)
            except Exception as error:
                job["note"] = f"自定义贴片未能加入整图：{_background_error(error)}"
        job.update(status="done", stage="完成", progress=100, images=1, results=[{
            "index": 0, "url": f"/out/jobs/{job_id}/{composite.name}",
            "style": "poster", "style_label": "完整整图", "prompt": prompt,
            "width": width, "height": height, "seconds": round(time.time() - started, 1),
        }])
    except Exception as error:
        job.update(status="error", error=f"{job['stage']}失败：{_background_error(error)}")
    finally:
        if job.get("cancel") and job["status"] != "done":
            job.update(status="cancelled", stage="已取消")
        finished = time.time()
        job.update(finished=finished, seconds=round(finished - started, 1))
        _save_job(job)


def _generate_layered_stickers(job, product, images, folder):
    try:
        analysis = product.get("analysis") or _build_analysis(product["path"], paths=images)
        if job.get("cancel"):
            return
        response = _start_stickers(job["product"], {
            "lang": job["lang"], "price": job["price"], "n": 3, "analysis": analysis,
        }, out_dir=str(folder / "stickers"))
        if not isinstance(response, dict):
            raise RuntimeError("贴片文案未通过合规检查")
        task = STICKER_TASKS[response["task_id"]]
        while task["status"] == "running":
            if job.get("cancel"):
                return
            time.sleep(1)

        variants = task["variants"]
        if task["status"] == "error" or len(variants) < task["total"]:
            job["note"] = "部分贴片未生成，已保留可用素材" if variants else "贴片未生成"
    except Exception as error:
        job["note"] = f"贴片生成失败：{_background_error(error)}"


def _run_layered_materials(job_id, pid):
    job = JOBS[job_id]
    product = PRODUCTS[pid]
    images = product.get("paths") or [product["path"]]
    folder = Path(OUT) / job_id
    background = folder / "background.png"
    foreground = folder / "foreground.png"
    banner = folder / "banner.png"
    reference = folder / "reference_composite.png"
    final = folder / "composite.png"
    started = time.time()
    job.update(status="running", started=started, progress=5, stage="读取本地背景", stage_key="bg")
    try:
        if job.get("cancel"):
            return
        source = layered_materials.background_path(job["background_id"])
        if source is None:
            raise RuntimeError("背景图已失效，请重新上传")
        with Image.open(source) as image:
            size = image.size
        temporary = background.with_suffix(".part")
        shutil.copyfile(source, temporary)
        temporary.replace(background)
        _save_job(job)

        if job.get("cancel"):
            return
        job.update(stage="分析背景风格并润色前景提示词", stage_key="fg", progress=20)
        fg_plan = layered_materials.design_foreground(background, images)
        if job.get("cancel"):
            return
        job.update(product_name=fg_plan["product_name"], foreground_prompt=fg_plan["prompt"],
                   stage="用 MiniMax H3 生成商品前景", progress=35)
        with TemporaryDirectory(dir=folder) as temporary:
            cutout = Path(temporary) / "cutout.png"
            live_materials.generate_foreground(fg_plan["prompt"], images, cutout)
            if job.get("cancel"):
                return
            placed = Path(temporary) / foreground.name
            layered_materials.place_foreground(cutout, size).save(placed)
            placed.replace(foreground)
        _save_job(job)

        job.update(stage="生成顶部商品横幅", stage_key="stick", progress=55)
        banner_plan = layered_materials.design_banner(background, images, job["lang"], job["price"])
        if job.get("cancel"):
            return
        with TemporaryDirectory(dir=folder) as temporary:
            rendered = Path(temporary) / banner.name
            layered_materials.render_banner(banner_plan, job["lang"], size, rendered)
            rendered.replace(banner)
        job["title"] = banner_plan["title"]
        _save_job(job)
        if job.get("stick"):
            job.update(stage="生成贴片", progress=65)
            _generate_layered_stickers(job, product, images, folder)
        if job.get("cancel"):
            return

        job.update(stage="润色背景与前景的融合提示词", stage_key="comp", progress=76)
        prompt = layered_materials.design_composite(background, foreground)
        if job.get("cancel"):
            return
        job.update(stage="用全能参考工作流融合背景与前景", progress=85)
        live_materials.generate_composite(prompt, background, foreground, reference)
        _save_job(job)
        if job.get("cancel"):
            return
        job.update(stage="将前景和横幅合成到整图", progress=95)
        width, height = layered_materials.assemble(background, foreground, reference, banner, final)
        job.update(status="done", stage="完成", progress=100, images=1, results=[{
            "index": 0, "url": f"/out/jobs/{job_id}/{final.name}",
            "style": layered_materials.MODE, "style_label": "完整整图", "prompt": prompt,
            "width": width, "height": height, "seconds": round(time.time() - started, 1),
        }])
    except Exception as error:
        job.update(status="error", error=f"{job['stage']}失败：{_background_error(error)}")
    finally:
        if job.get("cancel") and job["status"] != "done":
            job.update(status="cancelled", stage="已取消")
        finished = time.time()
        job.update(finished=finished, seconds=round(finished - started, 1))
        _save_job(job)


def _run(job_id, pid, styles, host_side, count, aspect="portrait", scene_mode="booth", arrange_mode="single"):
    if scene_mode == OPENAI_SCENE_MODE:
        _run_openai_scene(job_id, pid)
        return
    if scene_mode == layered_materials.MODE:
        _run_layered_materials(job_id, pid)
        return
    if scene_mode == "poster":
        _run_live_materials(job_id, pid)
        return
    job = JOBS[job_id]
    p = PRODUCTS[pid]
    a = p.get("analysis") or _build_analysis(p["path"], paths=p.get("paths"))
    job.update({"status": "running", "progress": 1, "started": time.time(),
                "product_name": a.get("name") or a.get("category_label") or "",
                "category": a.get("category"),
                "analysis": {k: a.get(k) for k in ("name", "category", "category_label", "material",
                                                   "colors", "styles", "mood", "mood_ai")}})
    before = points()
    job["points_before"] = before

    reference_design = ""
    if job.get("scene_reference_id"):
        job.update(stage="参考场景读图", scene_reference_status="reading")
        path = _scene_reference_path(job["scene_reference_id"])
        if path and bg_design:
            try:
                reference_scene = bg_design.describe_reference(path)
                if reference_scene:
                    reference_design, _ = bg_design.design(a, reference_scene=reference_scene)
            except Exception as e:
                print("reference scene read failed", str(e)[:100], flush=True)
        job["scene_reference_status"] = "used" if reference_design else "fallback"
        if reference_design:
            job["scene_reference_description"] = reference_design

    results = [None] * count
    errors = []

    p2 = {}
    if USE_P2 and pipeline2 and display and scene_mode == "booth":
        try:
            job["stage"] = "抠商品(SAM)"
            src_path = PRODUCTS[pid]["path"]
            prod = pipeline2.cut_product(pid, src_path)
            d = display.design(prod, a.get("name", ""))
            p2 = {"prod": prod, "display": d}
            print("p2 display:", d.get("mode"), d.get("bg")[:40], flush=True)
        except Exception as e:
            job["note"] = f"new pipeline fallback: {str(e)[:80]}"
            p2 = {}

    arches = _pick_arches(count) if scene_mode == "booth" else []
    _scenes = analyze.scenes_for(a) or []
    _scene_i = _pick_arches(1)[0] if _scenes else None   # 复用历史游标，避免连续重复
    scene_order = []
    for _i in range(count):
        scene_order.append((_scene_i + _i) % len(_scenes) if _scenes else None)

    def one(i):
        if job.get("cancel"):
            results[i] = {"index": i, "error": "cancelled"}
            return
        style = styles[i % len(styles)]
        brief = None
        if scene_mode == "booth":
            brief = vision.design_set(a, variant=i)
        if H3_ROOM and p2:
            d = p2.get("display") or {}
            _mode = d.get("mode", "stand")
            TABLE_DISPLAY = {
              "hang":  "台面上放 3 个桌面立式小挂架，把商品挂在上面；左右两端各叠放一摞同款商品",
              "stand": "台面上前后摆两排：后排放在一块浅色矮台阶上、直立并排 4-5 件；前排放 3 件、左右错开；"
                       "台面最左右两端各再立一件，形成高低错落的层次",
              "stack": "台面上前后两排：后排叠两摞高的、前排叠两摞矮的，形成层次；左右两端各再放一小摞",
              "roll":  "台面上前后两排：后排竖立并排 4-5 件；前排横放 2-3 件在前沿做层次",
              "lie":   "台面上前后两排：后排用两块小台阶把商品斜托起来；前排平放 2 件靠近前沿",
            }
            _disp = TABLE_DISPLAY.get(_mode, TABLE_DISPLAY["stand"])
            # 多品：台面按商品件数分区，每段按该商品自己的形态陈列
            _refs_all = (p.get("paths") or [])[:5]
            if len(_refs_all) > 1:
                _short = {"hang": "挂在桌面小挂架上", "stand": "直立并排 2-3 件",
                          "stack": "叠成一小摞", "roll": "竖立并排", "lie": "平放或斜靠"}
                _zones = []
                for _i, _pp in enumerate(_refs_all, start=1):
                    _m = _mode
                    try:
                        _m = (display.design(_pp) or {}).get("mode") or _mode
                    except Exception:
                        pass
                    _zones.append(f"第 {_i} 段放参考图 {_i} 的商品（{_short.get(_m, _short['stand'])}）")
                _disp = ("台面从左到右等分成 " + str(len(_refs_all)) + " 段，每段只陈列一种商品：" +
                         "；".join(_zones) + "；每段之间留一点空隙，台面正中间留出一小块空地")
            _scene = reference_design
            if not _scene and bg_design:
                try:
                    _scene, _kw = bg_design.design(a)
                    print("bg scene:", _kw, "|", _scene[:70], flush=True)
                except Exception as e:
                    print("bg_design failed", str(e)[:60], flush=True)
            if not _scene:
                _scene = "一面浅色墙，墙上有两排白色挂杆/层架，正面柔光，干净明亮"
            _counter_finish = "" if reference_design else "浅木色"
            _lighting = ("遵循上述布景描述的光向、明暗和色温，保持画面清晰。" if reference_design
                         else "正面大面积柔光，墙面亮度均匀，无光斑、无暗角。")
            _texture = "手机直出，轻微噪点。" if reference_design else "手机直出，轻微噪点，明亮。"
            prompt = (f"生成一张真实的抖音带货直播间照片（竖屏 9:16），画面里没有人。\n"
                      f"空间与陈设：{_scene}\n"
                      "陈列：墙面两侧（画面左右各三分之一范围内）用挂杆或层架陈列 <Picture 1> 里的商品若干件，"
                      "**画面中间三分之一宽度的墙面保持空白**，不要挂任何东西，留给主播站位。\n"
                      f"前方一张**占满画面宽度的{_counter_finish}落地展台**：上面是台面，下面是**一整块封闭到地的实心柜体**，"
                      "从台面一直封闭到地面，柜体正面是连续的整块面板（可以有浅浅的分缝），"
                      "**下方绝对不能有任何空隙、不能看到地面、不能看到柜体里面、不能有桌腿或横档**；"
                      "台面前沿有一道柔和阴影。\n"
                      f"台面陈列（必须有商品）：{_disp}；台面中间留出一小块空地。\n"
                      "视角：手机架在支架上，离地 1.5 米，正对场景平视，画面最底部只露一点地面。\n"
                      f"灯光：{_lighting}\n"
                      f"质感：{_texture}\n"
                      "禁止：人物、桌腿、桌子下方的空隙、文字、字母、数字、logo、水印；"
                      "**画面里不要出现任何灯具**（落地灯/台灯/射灯/灯带/串灯/发光灯箱都不要），"
                      "只表现被照亮的效果，不要把灯本身画进来。"
                      "商品颜色形状以 <Picture 1> 为准。")
            _refs = (p.get("paths") or [p2["prod"]])[:5]
            if len(_refs) > 1:
                prompt = prompt.replace(
                    "商品颜色形状以 <Picture 1> 为准。",
                    f"参考图 1 到 {len(_refs)} 是**同一场直播要一起展示的 {len(_refs)} 件不同商品**："
                    "它们要同时出现在画面里（墙上陈列、台面陈列各分配到位），"
                    "每件商品的颜色、形状、包装图案都严格按各自对应的参考图，不要混淆、不要合并成一件。")
                label = "整图(多品)"
            else:
                label = "整图"
            ref_img = _refs
        elif p2 and USE_P2_BG:
            d = p2["display"]
            prompt = (f"生成一张直播间背景图。{d.get('bg','墙上展示商品')}，摆 3-5 件、间距自然。\n"
                      "墙面干净，商品与层架/挂杆在画面上半区；画面下半区留空；地面只露底部 12%；"
                      "相机正对墙面平视；顶部就是墙，不要天花、灯具、横梁；不要文字、人物；"
                      "商品颜色形状以 <Picture 1> 为准。")
            label = "SAM链路"
            ref_img = p2["prod"]
        else:
            prompt, label = analyze.build_prompt(a, a["category"], style, host_side, aspect,
                                                 scene_mode, brief,
                                                 arch_index=(arches[i] if arches else None),
                                                 treat_index=((arches[i] + i * 3) % 6 if arches else None),
                                                 scene_index=scene_order[i] if i < len(scene_order) else None)
            ref_img = None
        if reference_design and not (H3_ROOM and p2):
            prompt += (f"\n参考布景：{reference_design}\n"
                       "墙面结构、配色、材质和光照优先采用参考布景，保留上文的机位、留空区域和商品要求。")
        path = os.path.join(OUT, job_id, f"{i+1:02d}_{style}.png")
        t0 = time.time()
        try:
            _ok = False
            _need_table = bool(H3_ROOM and p2)
            attempts = 4 if _need_table else 2
            failure = "布景生成失败"
            for _try in range(attempts):
                try:
                    rh_h3.run(prompt, path, image_path=ref_img, width=SIZES[aspect][0], height=SIZES[aspect][1],
                              seed=int(time.time() * 1000) % 10 ** 8 + i * 7919 + _try * 9973, verbose=False)
                    if not os.path.isfile(path) or os.path.getsize(path) == 0:
                        raise RuntimeError("RunningHub 未返回可用的布景图片")
                except Exception as _e:
                    failure = _background_error(_e)
                    print(f"bg retry {i} try{_try}: {failure}", flush=True)
                    if isinstance(_e, requests.exceptions.InvalidHeader):
                        break
                    if _try + 1 < attempts:
                        time.sleep(8)
                    continue
                if _need_table and tablecheck:
                    _has, _desc = tablecheck.has_table(path)
                    print(f"table check #{i} try{_try}: {_has} {_desc}", flush=True)
                    if not _has:
                        failure = "生成的布景未通过台面校验"
                        continue           # 没有展示台 → 换种子重抽
                _ok = True
                break
            if not _ok:
                raise RuntimeError(failure)
            results[i] = {"index": i, "url": f"/out/jobs/{job_id}/{os.path.basename(path)}",
                          "style": style, "style_label": label,
                          "seconds": round(time.time() - t0, 1), "prompt": prompt}
        except Exception as e:
            message = _background_error(e)
            errors.append(f"{style}: {message}")
            results[i] = {"index": i, "error": message, "style": style, "style_label": label}
        job["progress"] = int(100 * sum(1 for r in results if r) / count)

    # 分批提交，控制并发
    batch = 3
    for s in range(0, count, batch):
        ths = [threading.Thread(target=one, args=(i,)) for i in range(s, min(s + batch, count))]
        [t.start() for t in ths]
        [t.join() for t in ths]
        job["results"] = [r for r in results if r]
    backgrounds = [result for result in job.get("results", []) if result.get("url")]
    if job.get("cancel") or not backgrounds:
        finished = time.time()
        job.update(progress=100, finished=finished, images=len(backgrounds), errors=errors,
                   seconds=round(finished - job["started"], 1))
        if job.get("cancel"):
            job.update(status="cancelled", stage="已取消")
        else:
            reason = errors[0] if errors else "没有生成可用的布景图"
            job.update(status="error", stage="生成失败", error=reason)
            print("job error:", reason, flush=True)
        _save_job(job)
        return

    # 生成后自动拆分**全部**背景（前景/背景），素材区随时能看到分层
    if Q21_SPLIT and q21_split:
        def _split_one(rs):
            f = os.path.join(OUT, job_id, os.path.basename(rs["url"].split("?")[0]))
            try:
                (getattr(q21_split, "split_smart", q21_split.split))(f, force=True)
                print("auto split done", os.path.basename(f), flush=True)
                return True
            except Exception as e:
                print("auto split failed", os.path.basename(f), str(e)[:70], flush=True)
                return False
        try:
            job["stage"] = "拆分层(Qwen2.1)"
            done_n = 0
            for s0 in range(0, len(backgrounds), 2):
                chunk = backgrounds[s0:s0 + 2]
                ths = [threading.Thread(target=_split_one, args=(rs,)) for rs in chunk]
                [t.start() for t in ths]
                [t.join() for t in ths]
                done_n = s0 + len(chunk)
                job["progress"] = 96
            job["split_ready"] = True
            print("auto split all done", done_n, flush=True)
        except Exception as e:
            job["note"] = (job.get("note") or "") + f" auto-split failed: {str(e)[:60]}"
            print("auto split failed", str(e)[:80], flush=True)

    # 商品摆放图（堆叠）3 张：DS 现写堆法，Qwen2.1 生成
    if productshot:
        try:
            job["stage"] = "商品摆放图"
            _refs_ps = (p.get("paths") or [p.get("path")])[:5]
            _info_ps = {"name": a.get("name"), "category": a.get("category"), "material": a.get("material")}
            import random as _rnd
            _offset = _rnd.randrange(0, 4)   # 每单轮换起始堆法，跨单不重复
            def _mk_ps(i):
                try:
                    out_ps = os.path.join(OUT, job_id, f"product_cut_{i+1}.png")
                    productshot.make_transparent(_refs_ps, out_ps, info=_info_ps, variant=i, offset=_offset,
                                                 seed=int(time.time() * 1000) % 10 ** 8 + i * 977)
                    print("pshot(transparent) ok", i + 1, flush=True)
                except Exception as e:
                    print("pshot failed", i + 1, str(e)[:70], flush=True)
            ths = [threading.Thread(target=_mk_ps, args=(i,)) for i in range(3)]
            [t.start() for t in ths]; [t.join() for t in ths]

            # 贴台预览：只给适合贴台面的堆法做（扇形会挡人，跳过）
            if stackfit:
                try:
                    _src_bg = os.path.join(OUT, job_id, os.path.basename(backgrounds[0]["url"].split("?")[0]))
                    _fgp, _bgp = (getattr(q21_split, "split_smart", q21_split.split))(_src_bg) if q21_split else (None, None)
                    if _fgp:
                        for _i in range(3):
                            if not productshot.variant_info(_i, _offset)["table_fit"]:
                                continue
                            _stk = os.path.join(OUT, job_id, f"product_cut_{_i+1}.png")
                            if not os.path.exists(_stk):
                                continue
                            _fg2 = os.path.join(OUT, job_id, f"_fg_on_{_i+1}.png")
                            stackfit.paste(_fgp, _stk, _fg2, width_ratio=0.30)
                            _outv = os.path.join(OUT, job_id, f"table_preview_{_i+1}.jpg")
                            _bg = Image.open(_bgp).convert("RGBA").resize(Image.open(_fg2).size, Image.LANCZOS)
                            _bg.alpha_composite(Image.open(_fg2).convert("RGBA"))
                            _bg.convert("RGB").save(_outv, quality=92)
                            os.remove(_fg2)
                            print("table preview", _i + 1, flush=True)
                except Exception as e:
                    print("table preview failed", str(e)[:70], flush=True)
        except Exception as e:
            print("pshot block failed", str(e)[:80], flush=True)

    # 前景（按商品规划，按商品缓存）
    fg_meta = PRODUCTS[pid].get("fg")
    if H3_ROOM:
        fg_meta = {"base": None, "goods": None, "base_w": 0.0, "goods_variants": []}
    elif p2 and not fg_meta:
        try:
            job["stage"] = "生成前景(台面+商品)"
            fg_path, _fp = pipeline2.gen_fg_2ref(pid, p2["prod"], p2["display"])
            if fg_path:
                fg_meta = {"base": "/" + fg_path, "goods": None, "base_w": 1.0,
                           "goods_variants": []}
        except Exception as e:
            job["note"] = f"fg pipeline2 failed: {str(e)[:80]}"
    if not fg_meta:
        try:
            job["stage"] = "生成前景"
            fg_meta = _make_fg(pid, a, aspect, arrange_mode)
        except Exception as e:
            job["note"] = f"前景生成失败: {e}"
            fg_meta = {"base": None, "goods": None, "base_w": 0.9}

    after = points()
    finished = time.time()
    def _prep_plates():
        try:
            stickers.generate(pid, a.get("category", "home"), FG_DIR)
        except Exception as e:
            print("prep plates fail", str(e)[:80])
    try:
        import threading as _th; _th.Thread(target=_prep_plates, daemon=True).start()
    except Exception:
        pass
    job.update({"status": "done", "progress": 100, "finished": finished,
                "results": [r for r in results if r],
                "points_after": after,
                "cost": (before.get("remainPoint") or 0) - (after.get("remainPoint") or 0),
                "images": len(backgrounds),
                "seconds": round(finished - job["started"], 1),
                "errors": errors, "fg": fg_meta})
    _save_job(job)


@app.post("/api/generate")
async def generate(payload: dict):
    pid = payload.get("id")
    product = _restore_product(pid)
    if not product:
        return JSONResponse({"error": "商品图已失效，请重新上传"}, status_code=404)
    styles = payload.get("styles") or ["premium"]
    host_side = payload.get("host_side", "center")
    aspect = payload.get("aspect", "portrait")
    framing = payload.get("framing", "close")
    scene_mode = payload.get("scene_mode", "booth")
    fg = payload.get("fg", "both")
    poster = scene_mode == "poster"
    layered = scene_mode == layered_materials.MODE
    use_openai = scene_mode == OPENAI_SCENE_MODE
    materials = poster or layered or use_openai
    count = 1 if materials else int(payload.get("count", 3))
    lang = payload.get("lang") or "zh"
    price = str(payload["price"]) if payload.get("price") is not None else ""
    extra_copy = ""
    if use_openai:
        image_provider = payload.get("image_provider", "openai")
        if image_provider not in ("openai", "runninghub"):
            return JSONResponse({"error": "生图方式无效"}, status_code=400)
        display_layout = payload.get("display_layout", openai_scene.DEFAULT_DISPLAY_LAYOUT)
        if not isinstance(display_layout, str) or display_layout not in openai_scene.DISPLAY_LAYOUTS:
            return JSONResponse({"error": "陈列方式无效"}, status_code=400)
        if image_provider == "runninghub":
            if not runninghub_scene.ready() or not runninghub_scene.has_planner():
                return JSONResponse({"error": "请在服务端配置 RH_API_KEY 和 DEEPSEEK_API_KEY"}, status_code=503)
        elif not _openai_scene_ready():
            return JSONResponse({"error": "请先在服务端设置 OPENAI_API_KEY"}, status_code=503)
        if len(product.get("paths") or [product["path"]]) > 1:
            display_layout = openai_scene.MIXED_DISPLAY_LAYOUT
        elif display_layout == openai_scene.MIXED_DISPLAY_LAYOUT:
            return JSONResponse({"error": "多商品自由陈列需要至少两张商品图"}, status_code=400)
        aspect = "portrait"
    if poster or layered:
        price = price.strip()
        if not isinstance(lang, str) or lang not in i18n.LANGS:
            return JSONResponse({"error": "请选择支持的文案语言"}, status_code=400)
        if price and not re.fullmatch(r"[0-9]+(?:[.,][0-9]+)?", price):
            return JSONResponse({"error": "价格请输入数字，例如 546 或 29.90"}, status_code=400)
    if poster:
        aspect = "portrait"
        extra_copy = payload.get("extra_copy", "")
        if not isinstance(extra_copy, str):
            return JSONResponse({"error": "自定义海报文字应为文本"}, status_code=400)
    background_id = payload.get("background_id")
    if layered:
        background = layered_materials.background_path(background_id)
        if background is None:
            return JSONResponse({"error": "请先上传或选择一张已保存的背景图"}, status_code=400)
        with Image.open(background) as image:
            aspect = "landscape" if image.width > image.height else "portrait"
    want_stickers = payload.get("stick", True) if use_openai else not poster and bool(payload.get("stick", layered))
    if use_openai and not isinstance(want_stickers, bool):
        return JSONResponse({"error": "左右贴片开关必须是布尔值"}, status_code=400)
    arrange_mode = payload.get("arrange") or "single"
    scene_reference_id = None if materials else payload.get("scene_reference_id")
    if scene_reference_id is not None and not _scene_reference_path(scene_reference_id):
        return JSONResponse({"error": "参考场景图已失效，请重新上传或移除"}, status_code=400)
    job_id = time.strftime("%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:4]
    if want_stickers and not (layered or use_openai):
        try:
            import threading as _th
            _sp = {"lang": lang, "price": price,
                   "n": int(payload.get("stick_n") or 3)}
            _th.Thread(target=lambda: make_stickers(pid, _sp), daemon=True).start()
        except Exception as _e:
            print("pre-sticker fail", str(_e)[:80])
    os.makedirs(os.path.join(OUT, job_id), exist_ok=True)
    JOBS[job_id] = {"id": job_id, "status": "queued", "progress": 0,
                    "product": pid, "styles": styles, "host_side": host_side, "aspect": aspect,
                    "framing": framing, "fg_mode": fg, "scene_mode": scene_mode,
                    "count": count, "created": time.time(),
                    "price": price,
                    "lang": lang,
                    "stick": want_stickers,
                    "inputs": {"price": price,
                               "lang": lang,
                               "stick": want_stickers}}
    if scene_reference_id:
        JOBS[job_id]["scene_reference_id"] = scene_reference_id
    if poster:
        JOBS[job_id]["extra_copy"] = extra_copy
    if layered:
        JOBS[job_id]["background_id"] = background_id
    if use_openai:
        want_split = payload.get("split_bg", True)
        if not isinstance(want_split, bool):
            return JSONResponse({"error": "背景拆分开关必须是布尔值"}, status_code=400)
        JOBS[job_id]["display_layout"] = display_layout
        JOBS[job_id]["image_provider"] = image_provider
        JOBS[job_id]["split_bg"] = want_split
        JOBS[job_id]["inputs"]["split_bg"] = want_split
    threading.Thread(target=_run, args=(job_id, pid, styles, host_side, count, aspect, scene_mode, arrange_mode),
                     daemon=True).start()
    return {"job_id": job_id}


@app.post("/api/scene-split/{job_id}")
def scene_split(job_id: str):
    """对已完成的 AI 自动布景任务执行 Seedream 背景与主副标题拆分。"""
    if not re.fullmatch(r"[0-9A-Za-z_-]{4,64}", job_id):
        return JSONResponse({"error": "任务 ID 无效"}, status_code=400)
    folder = (Path(OUT) / job_id).resolve()
    if folder.parent != Path(OUT).resolve() or not (folder / "job.json").is_file():
        return JSONResponse({"error": "找不到该任务"}, status_code=404)
    job_data = json.loads((folder / "job.json").read_text(encoding="utf-8"))
    if job_data.get("scene_mode") != OPENAI_SCENE_MODE:
        return JSONResponse({"error": "仅支持 AI 自动布景任务"}, status_code=400)
    background = folder / openai_scene.ASSETS["backgrounds"][0]
    if not background.is_file():
        return JSONResponse({"error": "该任务缺少背景图"}, status_code=404)
    use_runninghub = job_data.get("image_provider") == "runninghub" or (
        not _openai_scene_ready() and runninghub_scene.ready()
    )
    if use_runninghub and not runninghub_scene.ready():
        return JSONResponse({"error": "请先配置 RH_API_KEY"}, status_code=503)
    if not use_runninghub and not _openai_scene_ready():
        return JSONResponse({"error": "请先配置 OPENAI_API_KEY"}, status_code=503)
    renderer = runninghub_scene.render if use_runninghub else None
    try:
        paths = openai_scene_split.split_background(
            background, job_data.get("scene_plan") or {}, folder,
            renderer=renderer,
            diagnostic_dir=(folder / "diagnostics") if use_runninghub else None,
        )
    except openai_scene.OpenAISceneError as error:
        return JSONResponse({"error": str(error)}, status_code=500)
    except Exception as error:
        print("Scene split failed:", job_id, type(error).__name__, flush=True)
        return JSONResponse({"error": "背景与标题拆分失败，请查看服务端日志"}, status_code=500)
    return {
        "ok": True,
        "assets": {k: f"/out/jobs/{job_id}/{v.name}" for k, v in paths.items()},
    }


@app.get("/api/job/{job_id}")
async def job(job_id):
    j = JOBS.get(job_id)
    if not j:
        f = os.path.join(OUT, job_id, "job.json")
        if os.path.exists(f):
            try:
                j = json.load(open(f))
            except Exception:
                j = None
    if not j:
        return JSONResponse({"error": "not found"}, status_code=404)
    return _result_status(j)


@app.get("/api/job/{job_id}/input")
def job_input(job_id):
    f = os.path.join(OUT, job_id, "job.json")
    if not os.path.exists(f):
        return JSONResponse({"error": "not found"}, status_code=404)
    j = json.load(open(f))
    pid = j.get("product")
    product = _restore_product(pid)
    product_paths = (product.get("paths") or [product["path"]]) if product else []
    images = [f"/uploads/{os.path.basename(path)}" for path in product_paths]
    scene_reference_id = j.get("scene_reference_id")
    scene_reference = None
    if _scene_reference_path(scene_reference_id):
        scene_reference = {"id": scene_reference_id, "url": f"/uploads/scene_refs/{scene_reference_id}.jpg"}
    return {"id": job_id, "pid": pid, "image": images[0] if images else None,
            "images": images, "scene_reference": scene_reference,
            "background": layered_materials.background_entry(j.get("background_id")),
            "category": j.get("category"),
            "analysis": j.get("analysis"),
            "name": j.get("product_name") or "",
            "price": j.get("price") or (j.get("inputs") or {}).get("price") or "",
            "lang": j.get("lang") or (j.get("inputs") or {}).get("lang") or "zh",
            "extra_copy": j.get("extra_copy", ""),
            "display_layout": j.get("display_layout"),
            "image_provider": j.get("image_provider"),
            "stick": j.get("stick") if j.get("stick") is not None else (j.get("inputs") or {}).get("stick"),
            "styles": j.get("styles") or [], "count": j.get("count"),
            "aspect": j.get("aspect"), "framing": j.get("framing"),
            "scene_mode": j.get("scene_mode"), "host_side": j.get("host_side")}


@app.get("/api/history")
async def history():
    items = []
    for name in sorted(os.listdir(OUT), reverse=True):
        f = os.path.join(OUT, name, "job.json")
        if not os.path.exists(f):
            continue
        try:
            j = _result_status(json.load(open(f)))
            res = j.get("results") or []
            urls = [result["url"] for result in res if result.get("url")]
            assets = MATERIAL_ASSETS.get(j.get("scene_mode"), {})
            first_asset = next((filename for filename, _ in assets.values()
                                if os.path.isfile(os.path.join(OUT, name, filename))), None)
            if not urls and j.get("status") != "error" and not first_asset:
                continue
            items.append({
                "id": j["id"],
                "thumb": urls[0] if urls else f"/out/jobs/{name}/{first_asset}" if first_asset else None,
                "status": j.get("status"),
                "images": len(urls),
                "name": j.get("product_name") or "",
                "count": j.get("count"),
                "aspect": j.get("aspect"),
                "framing": j.get("framing"),
                "scene_mode": j.get("scene_mode"),
                "image_provider": j.get("image_provider"),
                "created": j.get("finished") or j.get("created"),
                "styles": j.get("styles"),
                "cost": j.get("cost"),
                "pid": j.get("product"),
                "price": j.get("price") or (j.get("inputs") or {}).get("price"),
                "lang": j.get("lang") or (j.get("inputs") or {}).get("lang"),
                "host_side": j.get("host_side"),
                "has_goods": bool((j.get("fg") or {}).get("goods")),
                "stick": j.get("stick") if j.get("stick") is not None else (j.get("inputs") or {}).get("stick"),
            })
        except Exception:
            pass
        if len(items) >= 40:
            break
    return items


HOSTS = {
    "female_stand": {"label": "女 · 站姿", "pose": "stand"},
    "female_sit": {"label": "女 · 坐姿", "pose": "sit"},
    "female_stand_2": {"label": "女 · 西装", "pose": "stand"},
    "male_stand": {"label": "男 · 站姿", "pose": "stand"},
    "male_sit": {"label": "男 · 坐姿", "pose": "sit"},
    "male_stand_2": {"label": "男 · 休闲", "pose": "stand"},
}


@app.get("/api/hosts")
async def list_hosts():
    out = []
    for hid, m in HOSTS.items():
        f = os.path.join(ROOT, "hosts", f"cut_{hid}.png")
        if os.path.exists(f):
            out.append({"id": hid, "label": m["label"], "pose": m["pose"],
                        "url": f"/hosts/cut_{hid}.png"})
    return out


@app.get("/api/download")
def download(p: str, name: str = ""):
    """以附件形式返回文件，保证 PNG 透明通道原样下载。"""
    root = Path(ROOT).resolve()
    requested = p.lstrip("/")
    if requested.startswith("fg-split/"):
        requested = f"fg/.q21_split/{Path(requested).name}"
    try:
        real = (root / requested).resolve()
    except (OSError, RuntimeError, ValueError):
        return JSONResponse({"error": "not found"}, status_code=404)
    public_dirs = ("out/jobs", "fg", "uploads", "shots", "hosts")
    media_type = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                  ".webp": "image/webp"}.get(real.suffix.lower())
    if not media_type or not any(real.is_relative_to(root / folder) for folder in public_dirs) or not real.is_file():
        return JSONResponse({"error": "not found"}, status_code=404)
    return FileResponse(real, media_type=media_type, filename=name or real.name,
                        headers={"Cache-Control": "no-store"})


if Q21_SPLIT and q21_split:
    @app.get("/fg-split/{name}")
    async def _fg_split_file(name: str):
        from fastapi.responses import FileResponse
        p = os.path.join("fg/.q21_split", os.path.basename(name))
        if not os.path.exists(p):
            return JSONResponse({"error": "not found"}, status_code=404)
        return FileResponse(p)


@app.post("/api/splitjob")
async def api_splitjob(payload: dict):
    """手动拆分某张背景图（前景/背景）。"""
    job_id = payload.get("job_id"); idx = int(payload.get("idx", 0))
    d = os.path.join(OUT, job_id)
    files = sorted(glob.glob(os.path.join(d, "*.png")))
    if not files or idx >= len(files):
        return JSONResponse({"error": "no such background"}, status_code=404)
    if not (Q21_SPLIT and q21_split):
        return JSONResponse({"error": "split disabled"}, status_code=400)
    try:
        fg, bg = (getattr(q21_split, "split_smart", q21_split.split))(
            files[idx], force=bool(payload.get("force", True)))
    except Exception as e:
        return JSONResponse({"error": str(e)[:200]}, status_code=500)
    return {"fg": f"/fg-split/{os.path.basename(fg)}?v={int(os.path.getmtime(fg))}",
            "bg": f"/fg-split/{os.path.basename(bg)}?v={int(os.path.getmtime(bg))}"}


@app.get("/api/assets/{job_id}")
async def job_assets(job_id: str):
    """列出一次生成里的所有素材（背景 / 台面 / 商品 / 贴片 / 合成）。"""
    d = os.path.join(OUT, job_id)
    if not os.path.isdir(d):
        return JSONResponse({"error": "not found"}, status_code=404)
    j = JOBS.get(job_id) or {}
    jf = os.path.join(d, "job.json")
    if not j and os.path.exists(jf):
        try:
            j = json.load(open(jf))
        except Exception:
            j = {}
    pid = j.get("product", "")

    def url(p):
        rel = os.path.relpath(p, ROOT)
        return f"/{rel}?v={int(os.path.getmtime(p))}"

    mode = j.get("scene_mode")
    if mode in MATERIAL_ASSETS:
        groups = {"scene_mode": mode}
        for group, (filename, label) in MATERIAL_ASSETS[mode].items():
            path = os.path.join(d, filename)
            groups[group] = [{"url": url(path), "name": filename, "label": label}] if os.path.isfile(path) else []
        if mode == layered_materials.MODE:
            groups["stickers"] = [{"url": url(path), "name": os.path.basename(path)}
                                  for path in sorted(glob.glob(os.path.join(d, "stickers", "*.png")))
                                  if not path.endswith("_raw.png")]
        return groups

    groups = {"backgrounds": [], "counter": [], "goods": [], "refclean": [], "cands": [],
              "stickers": [], "composites": []}
    for f in sorted(glob.glob(os.path.join(d, "*.png"))):
        _bn = os.path.basename(f)
        if _bn.startswith("product_cut") or _bn.startswith("pshot"):
            continue
        groups["backgrounds"].append({"url": url(f), "name": _bn})
    groups["productshots"] = [
        {"url": url(f), "name": os.path.basename(f)}
        for f in sorted(glob.glob(os.path.join(d, "pshot_*.png")))]
    groups["tablepreviews"] = [
        {"url": url(f), "name": os.path.basename(f)}
        for f in sorted(glob.glob(os.path.join(d, "table_preview_*.jpg")))]
    groups["productcut"] = [
        {"url": url(f), "name": os.path.basename(f)}
        for f in sorted(glob.glob(os.path.join(d, "product_cut*.png")))]
    # 已拆分好的分层（若做过合成）
    if Q21_SPLIT and q21_split:
        try:
            import hashlib as _hl
            layers = []
            for f in sorted(glob.glob(os.path.join(d, "*.png"))):
                if os.path.basename(f).startswith(("product_cut", "pshot")):
                    continue
                h = (q21_split._key(f) if hasattr(q21_split, "_key")
                     else _hl.md5(f"{f}{os.stat(f).st_mtime}{os.stat(f).st_size}".encode()).hexdigest()[:16])
                cfg = os.path.join("fg/.q21_split", f"{h}_fg.png")
                cbg = os.path.join("fg/.q21_split", f"{h}_bg.png")
                if os.path.exists(cfg) and os.path.exists(cbg):
                    layers.append({"name": os.path.basename(f),
                                   "fg": f"/fg-split/{os.path.basename(cfg)}?v={int(os.path.getmtime(cfg))}",
                                   "bg": f"/fg-split/{os.path.basename(cbg)}?v={int(os.path.getmtime(cbg))}"})
            if layers:
                groups["layers"] = layers
        except Exception:
            pass
    for f in sorted(glob.glob(os.path.join(d, "comp_*.jpg"))):
        groups["composites"].append({"url": url(f), "name": os.path.basename(f)})
    if pid:
        _counter = []
        for pat in (f"{pid}_p2_fg.png", f"{pid}_base_*.png"):
            for f in sorted(glob.glob(os.path.join(FG_DIR, pat))):
                if f.endswith("_raw.png"):
                    continue
                _counter.append({"url": url(f), "name": os.path.basename(f)})
        groups["counter"] = _counter
        for f in sorted(glob.glob(os.path.join(FG_DIR, f"{pid}_refclean.png"))):
            groups.setdefault("refclean", []).append({"url": url(f), "name": os.path.basename(f)})
        for f in (sorted(glob.glob(os.path.join(FG_DIR, f"{pid}_cand*.png"))) if SHOW_PRODUCT else []):
            groups.setdefault("cands", []).append({"url": url(f), "name": os.path.basename(f)})
        _goods = []
        for f in (sorted(glob.glob(os.path.join(FG_DIR, f"{pid}_goods_*_{FG_VER}.png"))) if SHOW_PRODUCT else []):
            if f.endswith("_raw.png"):
                continue
            _goods.append({"url": url(f), "name": os.path.basename(f)})
        if _goods:
            groups["goods"] = _goods
        # 已经渲染好文字的成品优先；没有成品时才回退显示底板，并标注为「底板」
        pieces = set()
        for f in glob.glob(os.path.join(FG_DIR, f"{pid}_*_piece.png")):
            base = os.path.basename(f)
            for kind in ("price", "promo"):
                if f"_{kind}_" in base:
                    pieces.add(kind)
        pats = [f"{pid}_bn_*.png", f"{pid}_sg_*.png", f"{pid}_bs_*.png",
                f"{pid}_lg_*.png", f"{pid}_set*.png", f"{pid}_*_piece.png"]
        for pat in pats:
            for f in sorted(glob.glob(os.path.join(FG_DIR, pat))):
                if f.endswith("_raw.png"):
                    continue
                groups["stickers"].append({"url": url(f), "name": os.path.basename(f)})
        # 底板不列（都是无内容的中间产物）
    return groups


@app.post("/api/compliance")
async def check_compliance(payload: dict):
    lang = payload.get("lang", "zh")
    texts = payload.get("texts") or {}
    return compliance.check_all(texts, lang)


STICKER_TASKS = {}
STICKER_BY_PID = {}          # pid -> {key, tid, meta}  预生成/复用


@app.post("/api/cancel/{job_id}")
def cancel_job(job_id: str):
    with LOCK:
        j = JOBS.get(job_id)
        if j and (j.get("scene_mode") != OPENAI_SCENE_MODE or j["status"] in ("queued", "running")):
            j["cancel"] = True
    for t in STICKER_TASKS.values():
        if t.get("job") == job_id:
            t["cancel"] = True
    return {"ok": True, "job": job_id}


@app.get("/api/stickers/task/{tid}")
def sticker_task(tid: str):
    t = STICKER_TASKS.get(tid)
    if not t:
        return JSONResponse({"error": "not found"}, status_code=404)
    return t



def _hexpal(colors, n=3):
    """把分析里的颜色（可能是 '#rrggbb' 或 (r,g,b)）统一成 hex 列表。"""
    out = []
    for c in (colors or [])[:n]:
        try:
            if isinstance(c, str):
                c = c.strip()
                out.append(c if c.startswith("#") else "#" + c)
            elif isinstance(c, (list, tuple)) and len(c) >= 3:
                out.append("#%02x%02x%02x" % (int(c[0]), int(c[1]), int(c[2])))
        except Exception:
            pass
    return out

@app.post("/api/stickers/{pid}")
def make_stickers(pid: str, payload: dict = None):
    return _start_stickers(pid, payload)


def _start_stickers(pid, payload=None, out_dir=FG_DIR):
    p = payload or {}
    lang = p.get("lang", "zh")
    a = PRODUCTS.get(pid, {}).get("analysis") or (p.get("analysis") if isinstance(p.get("analysis"), dict) else {}) or {}
    price = (p.get("price") or "").strip()
    if price and price[0].isdigit():
        price = i18n.info(lang)[2] + price
    t = i18n.texts(lang, title=p.get("title") or None, subtitle=p.get("subtitle") or None,
                   price=price, promo_title=p.get("promo_title") or None)
    # 没填文案时，按商品自动生成
    generated = False
    if a and not (p.get("title") or "").strip():
        dc = vision.design_copy(a, lang, i18n.LANGS.get(lang, ("",))[0])
        if dc:
            for k in ("title", "subtitle", "promo_title", "point1", "point2", "point3",
                      "guarantee", "brand"):
                if dc.get(k):
                    t[k] = dc[k]
            generated = True
        else:
            t["promo_title"] = i18n.DETAILS.get(lang, t.get("promo_title"))
    # 自动改写：语言不一致 / 命中风险词时，先自动翻译+净化，仍不合规才拒绝
    g = compliance.gate(t, lang)
    adjusted = False
    if not g["ok"]:
        src = {"title": t.get("title", ""), "subtitle": t.get("subtitle", ""),
               "promo_title": t.get("promo_title", "")}
        lang_bad = any(pr.get("label") == "语言不一致" for pr in g["problems"])
        tr = vision.design_copy(a, lang, i18n.LANGS.get(lang, ("",))[0]) if (lang_bad and a) else None
        if not tr:
            tr = vision.translate_copy(src, lang, i18n.LANGS.get(lang, ("",))[0])
        if tr:
            for k in ("title", "subtitle", "promo_title", "point1", "point2", "point3",
                      "guarantee", "brand"):
                if tr.get(k):
                    t[k] = tr[k]
            adjusted = True
        g = compliance.gate(t, lang)
        if not g["ok"]:
            # 仍不合规的字段直接回落到该语言的合规默认文案
            for pr in g["problems"]:
                fld = pr["field"]
                if fld == "横幅标题":
                    t["title"] = i18n.info(lang)[3]
                elif fld == "横幅副标题":
                    t["subtitle"] = i18n.info(lang)[4]
                elif fld == "宣传卡标题":
                    t["promo_title"] = i18n.info(lang)[6]
            g = compliance.gate(t, lang)
            adjusted = True
        if not g["ok"]:
            return JSONResponse({"error": "compliance", "problems": g["problems"]}, status_code=400)

    n = int(p.get("n") or 2)
    has_price = bool((t.get("price") or "").strip())
    _k = "|".join([lang, price, str(n), str(t.get("title", "")), str(t.get("subtitle", "")),
                   str(t.get("promo_title", ""))])
    cache_key = pid, out_dir
    _prev = STICKER_BY_PID.get(cache_key)
    if _prev and _prev.get("key") == _k:
        _t = STICKER_TASKS.get(_prev["tid"])
        if _t and _t.get("status") in ("running", "done"):
            return {"task_id": _t["id"], "total": _t["total"], "adjusted": False,
                    "generated": False, "texts": _t["texts"], "reused": True}
    tid = uuid.uuid4().hex[:10]
    total = n + 1 + 1   # 横幅 + 1 标语 + 1 角标（宣传卡/价签/品牌角标已停用）
    task = {"id": tid, "status": "running", "done": 0, "total": total,
            "variants": [], "pieces": {}, "texts": t,
            "compliance": compliance.check_all(t, lang), "error": None}
    STICKER_TASKS[tid] = task
    STICKER_BY_PID[cache_key] = {"key": _k, "tid": tid}
    os.makedirs(out_dir, exist_ok=True)
    url_prefix = "/" + os.path.relpath(out_dir, ROOT)

    def work():
        deadline = time.time() + 420          # 贴片整单最多 7 分钟，超时就交已完成的
        try:
            briefs = vision.design_sticker_variants(a, n) if a else []
            task["stage"] = "横幅"

            def on_done(i, path):
                task["variants"].append({"i": i, "url": f"{url_prefix}/{os.path.basename(path)}"})
                task["done"] += 1

            _short = {}
            try:
                _short = vision.design_short_texts(a, i18n.LANGS.get(lang, ("",))[0]) or {}
                print("short texts:", json.dumps(_short, ensure_ascii=False)[:110], flush=True)
            except Exception as e:
                print("short texts fail", str(e)[:60], flush=True)

            task["stage"] = "标语"
            _pal = _hexpal(a.get("colors"))
            _done_sg = False
            if USE_Q21_STICKER and stickers_q21:
                try:
                    out_sg = os.path.join(out_dir, f"{pid}_sg_{lang}_0.png")
                    stickers_q21.slogan(_short.get("slogan_line1") or t.get("title") or "LIVE",
                                        _short.get("slogan_line2") or t.get("subtitle") or "",
                                        None, out_sg, idx=0, palette=_pal)
                    on_done(1, out_sg)
                    _done_sg = True
                    print("slogan q21 ok", flush=True)
                except Exception as e:
                    print("slogan q21 failed", str(e)[:70], flush=True)
            if not _done_sg:
                try:
                    stickers.generate_slogans(pid, a.get("category", "home"), lang, t, out_dir, n=1,
                                              deadline=deadline, on_done=on_done)
                except Exception as e:
                    print("slogans fail", str(e)[:80])
            task["stage"] = "角标"
            _done_bs = False
            if USE_Q21_STICKER and stickers_q21:
                try:
                    out_bs = os.path.join(out_dir, f"{pid}_bs_{lang}_0.png")
                    _word = (_short.get("badge") or t.get("badge") or t.get("promo_title")
                             or t.get("title") or "SALE")[:10]
                    stickers_q21.burst(_word, None, out_bs, idx=0, palette=_pal)
                    on_done(2, out_bs)
                    _done_bs = True
                    print("burst q21 ok", flush=True)
                except Exception as e:
                    print("burst q21 failed", str(e)[:70], flush=True)
            if not _done_bs:
                try:
                    stickers.generate_bursts(pid, a.get("category", "home"), lang, t, out_dir, n=1,
                                             deadline=deadline, on_done=on_done)
                except Exception as e:
                    print("bursts fail", str(e)[:80])
            task["stage"] = "横幅"
            if USE_Q21_STICKER and stickers_q21:
                try:
                    ref = (PRODUCTS.get(pid, {}).get("path")
                           or os.path.join("uploads", f"{pid}.jpg"))
                    # 三条不同文案：优先 DS 现写（角度不同、避开促销与绝对化用语），失败再组合现有字段
                    texts3 = []
                    try:
                        texts3 = vision.design_banner_texts(a, i18n.LANGS.get(lang, ("",))[0], n=3) or []
                        print("banner texts:", [x["line1"] for x in texts3], flush=True)
                    except Exception as e:
                        print("banner texts fail", str(e)[:60], flush=True)
                    if len(texts3) < 3:
                        pool = [(t.get("title"), t.get("subtitle")), (t.get("point1"), t.get("point2")),
                                (t.get("promo_title"), t.get("point3") or t.get("guarantee")),
                                (t.get("title"), t.get("promo_title"))]
                        seen = {x["line1"] for x in texts3}
                        for c1, c2 in pool:
                            if c1 and c1 not in seen:
                                texts3.append({"line1": c1, "line2": c2 or ""}); seen.add(c1)
                            if len(texts3) >= 3: break
                    while len(texts3) < 3:
                        texts3.append({"line1": t.get("title") or "Linia", "line2": t.get("subtitle") or ""})
                    made = 0
                    for i in range(min(n, 4)):
                        out_png = os.path.join(out_dir, f"{pid}_bn_{lang}_{i}.png")
                        _tx = texts3[i]
                        _pal = _hexpal(a.get("colors"))
                        stickers_q21.banner(_tx["line1"], _tx["line2"], None, out_png, idx=i, palette=_pal)
                        on_done(i, out_png)
                        made += 1
                    if made:
                        task["variants"] = sorted(task["variants"], key=lambda x: x["i"])
                        task["status"] = "done"
                        task["stage"] = "完成"
                        return
                except Exception as e:
                    print("q21 banner failed, fallback H3:", str(e)[:80], flush=True)
            res = stickers.generate_banners(pid, a.get("category", "home"), lang, t, out_dir, n=n,
                                            style_briefs=briefs or None, on_done=on_done, deadline=deadline)
            if not task["variants"]:
                plate_bn = os.path.join(FG_DIR, f"{pid}_st_banner.png")
                out_bn = os.path.join(out_dir, f"{pid}_banner_{lang}_piece.png")
                try:
                    if stickers.render_banner_piece(plate_bn, t, out_bn):
                        on_done(0, out_bn)
                        print("banner fallback piece", flush=True)
                except Exception as e:
                    print("banner fallback fail", str(e)[:80])
            task["variants"] = sorted(task["variants"], key=lambda x: x["i"])
            task["status"] = "done"
            task["stage"] = "完成"
        except Exception as e:
            task["status"] = "error"
            task["error"] = str(e)[:200]

    import threading as _th2
    _th2.Thread(target=work, daemon=True).start()
    return {"task_id": tid, "total": total, "adjusted": adjusted, "generated": generated, "texts": t}


@app.post("/api/compose")
def do_compose(payload: dict):
    import glob
    import compose as comp
    job_id = payload["job_id"]
    idx = int(payload.get("idx", 0))
    host_id = payload.get("host", "female_stand")
    scale = float(payload.get("scale", 1.0))
    guide = bool(payload.get("guide", True))

    j = JOBS.get(job_id)
    if not j:
        jf = os.path.join(OUT, job_id, "job.json")
        if os.path.exists(jf):
            j = json.load(open(jf))
            JOBS[job_id] = j
        else:
            return JSONResponse({"error": "job not found"}, status_code=404)

    framing = payload.get("framing") or j.get("framing", "close")
    fg_mode = payload.get("fg") or j.get("fg_mode") or "both"
    fg_meta = PRODUCTS.get(j.get("product", ""), {}).get("fg") or j.get("fg") or {}
    fg_base = None
    fg_goods = None
    if fg_mode in ("base", "both") and fg_meta.get("base"):
        fg_base = os.path.join(ROOT, fg_meta["base"].lstrip("/"))
    if SHOW_PRODUCT and fg_mode in ("goods", "both") and fg_meta.get("goods"):
        fg_goods = os.path.join(ROOT, fg_meta["goods"].lstrip("/"))
    files = sorted(glob.glob(os.path.join(OUT, job_id, f"{idx+1:02d}_*.png")))
    if not files:
        return JSONResponse({"error": "image not found"}, status_code=404)
    host_path = os.path.join(ROOT, "hosts", f"cut_{host_id}.png")
    if not os.path.exists(host_path):
        return JSONResponse({"error": "host not found"}, status_code=404)
    out_path = os.path.join(OUT, job_id, f"comp_{idx+1:02d}_{host_id}_{int(scale*100)}_{framing}_{fg_mode}_{'g' if guide else 'n'}.jpg")
    side = j.get("host_side", "center")
    aspect = j.get("aspect", "portrait")
    pose = HOSTS.get(host_id, {}).get("pose", "stand")
    if payload.get("fgonly"):
        from PIL import Image as _I
        W_, H_ = comp.Image.open(files[0]).size if hasattr(comp, "Image") else (0, 0)
        W_, H_ = (1440, 2560) if j.get("aspect", "portrait") == "portrait" else (2560, 1440)
        img = _checkerboard(W_, H_)
        box = {}
        if fg_base:
            img = _paste_layer(img, fg_base, int(H_ * (0.30 if j.get("pose") != "sit" else 0.34)))
        if fg_goods:
            img = _paste_goods(img, fg_goods)
        if guide:
            pass
        out_path = os.path.join(OUT, job_id, f"fgonly_{idx+1:02d}.jpg")
        img.save(out_path, quality=95)
        return {"url": f"/out/jobs/{job_id}/{os.path.basename(out_path)}?v={int(os.path.getmtime(out_path))}",
                "box": {}}
    layers = payload.get("layers") or []
    gpos = payload.get("goods") or {}
    pos_out = {}
    bg_for_comp, fg_split = files[0], None
    if Q21_SPLIT and q21_split:
        try:
            j["stage"] = "拆分层(Qwen2.1)"
            _f, _b = (getattr(q21_split, "split_smart", q21_split.split))(files[0])
            if os.path.exists(_f) and os.path.exists(_b):
                fg_split, bg_for_comp = _f, _b
        except Exception as e:
            job["note"] = f"split failed: {str(e)[:80]}"
    img, box = comp.compose(bg_for_comp, host_path, side=side, pose=pose, aspect=aspect,
                            scale=scale, out_path=None, guide=guide, framing=framing,
                            fg_base=(None if fg_split else fg_base), fg_goods=fg_goods,
                            fg_goods_h=0.52, fg_goods_lift=0.10,
                            fg_goods_dx=float(gpos.get("dx", 0)), fg_goods_dy=float(gpos.get("dy", 0)),
                            pos_out=pos_out)
    if fg_split:                       # 透明前景 1:1 覆盖（与背景同构图）
        try:
            from PIL import Image as _Im
            _fg = _Im.open(fg_split).convert("RGBA").resize(img.size, _Im.LANCZOS)
            img = img.convert("RGBA"); img.alpha_composite(_fg); img = img.convert("RGB")
        except Exception as e:
            print("fg overlay failed", str(e)[:80], flush=True)
    st = payload.get("stick") or {}
    if st.get("on"):
        pid = j.get("product", "")
        paths = {k: os.path.join(FG_DIR, f"{pid}_st_{k}.png") for k in ("banner", "price", "promo")}
        if not all(os.path.exists(p) for p in paths.values()):
            ana = PRODUCTS.get(pid, {}).get("analysis") or {}
            paths_all = stickers.generate(pid, ana.get("category", "home"), FG_DIR)
            paths = {k: paths_all.get(k) for k in paths}
        lang = st.get("lang", "zh")
        t = i18n.texts(lang, title=st.get("title") or None, subtitle=st.get("subtitle") or None,
                       price=st.get("price") or "", promo_title=st.get("promo_title") or None)
        if t["price"] and t["price"][0].isdigit():
            t["price"] = t["currency"] + t["price"]
        ana = PRODUCTS.get(j.get("product", ""), {}).get("analysis") or {}
        brief = vision.design_stickers(ana) if ana else None
        tag = "_" + str(abs(hash(json.dumps(brief, sort_keys=True))) % 9999) if brief else ""
        chosen = st.get("banner") or ""
        if chosen:
            loc = {"banner": os.path.join(ROOT, chosen.lstrip("/"))}
        else:
            loc = stickers.generate_localized(j.get("product", "p"), ana.get("category", "home"),
                                              lang, t, FG_DIR, style_brief=brief, tag=tag)
        if loc.get("banner"):
            plates = {k: paths.get(k) for k in ("price", "promo")}
            if not all(v and os.path.exists(v) for v in plates.values()):
                plates = stickers.generate(j.get("product", "p"), ana.get("category", "home"), FG_DIR)
            spos = (st.get("pos") or {})
            spos = {k: (float(v[0]), float(v[1])) for k, v in spos.items() if isinstance(v, (list, tuple))}
            img = stickers.render_hybrid(img, loc["banner"], plates, t, pos=spos)

        else:
            img = stickers.render(img, paths, t)
        out_path = out_path.replace(".jpg", f"_{abs(hash(json.dumps(st, sort_keys=True))) % 99999}.jpg")
    if layers:
        from PIL import Image as _I
        base = img.convert("RGBA")
        for L in layers:
            src = os.path.join(ROOT, str(L.get("src", "")).lstrip("/"))
            if not os.path.exists(src):
                continue
            im = _I.open(src).convert("RGBA")
            w = int(base.width * float(L.get("w", 0.5)))
            h = max(1, int(im.height * w / im.width))
            im = im.resize((w, h), _I.LANCZOS)
            base.alpha_composite(im, (int(base.width * float(L.get("x", 0))),
                                      int(base.height * float(L.get("y", 0)))))
        img = base.convert("RGB")
        out_path = out_path.replace(".jpg", f"_L{abs(hash(json.dumps(layers, sort_keys=True))) % 99999}.jpg")
    img.save(out_path, quality=95)
    v = int(os.path.getmtime(out_path))
    return {"url": f"/out/jobs/{job_id}/{os.path.basename(out_path)}?v={v}", "box": box,
            "side": side, "pose": pose, "layout": pos_out, "split": bool(fg_split)}


for _d in ("hosts", "fg", "shots", "out", "uploads"):
    os.makedirs(os.path.join(ROOT, _d), exist_ok=True)

app.mount("/hosts", StaticFiles(directory=os.path.join(ROOT, "hosts")), name="hosts")
app.mount("/fg", StaticFiles(directory=os.path.join(ROOT, "fg")), name="fg")
app.mount("/uploads", StaticFiles(directory=UP), name="uploads")
app.mount("/shots", StaticFiles(directory=os.path.join(ROOT, "shots")), name="shots")
app.mount("/out", StaticFiles(directory=os.path.join(ROOT, "out")), name="out")


@app.get("/")
async def index():
    html = open(os.path.join(ROOT, "static", "sticker_studio.html"), encoding="utf-8").read()
    return HTMLResponse(html, headers={"Cache-Control": "no-store, max-age=0"})


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 3099)))
