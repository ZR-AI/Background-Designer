import os
"""新链路：SAM3 抠商品 → DS 判形态 → 生成带商品的背景 + 台面(整块抠)。"""
import sys, os, json, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import sam3, display, rh_h3
from PIL import Image, ImageFilter
import numpy as np

FG_DIR="fg"; OUT_DIR="shots/gen"

def cut_product(pid, src_path):
    """商品抠图：优先本地 BiRefNet（快、免费、稳定），失败再走在线 SAM3。"""
    out = os.path.join(FG_DIR, f"{pid}_p2_product.png")
    if os.path.exists(out):
        return out
    try:
        import subprocess
        env_py = os.environ.get("BREFNET_PY") or __import__("sys").executable
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "birefnet_matte.py")
        r = subprocess.run([env_py, script, src_path, out], capture_output=True, text=True, timeout=600)
        if os.path.exists(out) and r.returncode == 0:
            return out
        print("birefnet cut failed", (r.stderr or "")[-120:], flush=True)
    except Exception as e:
        print("birefnet cut exc", str(e)[:80], flush=True)
    # 兜底：在线 SAM3
    p = sam3.ds_segment_prompt(src_path, intent="keep_products")
    for k in range(2):
        try:
            sam3.run(src_path, p, out); return out
        except Exception as e:
            print("cut_product retry", str(e)[:60], flush=True)
    raise RuntimeError("product cut failed")

def gen_bg(pid, prod_cut, d, w=1080, h=1920):
    out=os.path.join(FG_DIR, f"{pid}_p2_bg.png")
    prompt=(f"生成一张直播间背景图。{d.get('bg','墙上展示商品')}，摆 3-5 件、间距自然。\n"
            "墙面干净，商品与层架/挂杆在画面上半区；画面下半区留空；地面只露底部 12%；"
            "相机正对墙面平视；顶部就是墙，不要天花、灯具、横梁；不要文字、人物；"
            "商品颜色形状以 <Picture 1> 为准。\n"
            "比例参照（重要）：画面之后会叠一位**身高 1.65 米的真人**站在中间，请按这个参照确定所有物体大小——"
            "挂杆离地约 1.45 米（差不多到人下巴的高度）、挂杆长约 80 厘米、挂钩间距约 15 厘米；"
            "**一块清洁布约 25×25 厘米**，挂在杆上只占两个挂钩的宽度，垂直下垂约到人物胸口。"
            "商品绝不能画大：比真人胸口还宽就是错的。")
    for k in range(3):
        try:
            rh_h3.run(prompt, out, image_path=prod_cut, width=w, height=h,
                      seed=int(time.time())%100000, verbose=False, retries=4)
            return out, prompt
        except Exception as e:
            print("gen_bg retry", str(e)[:50], flush=True)
    return None, prompt

def gen_fg(pid, prod_cut, d):
    """生成「台面+商品」并整块抠出（台面 ∪ 商品）。"""
    raw=os.path.join(FG_DIR, f"{pid}_p2_fgraw.png")
    prompt=(f"生成一张直播间前景展示台的抠图素材。台面 + 台面下方柜体（柜体要完整、不要被裁掉），无桌腿、无地面。"
            "相机与台面**齐平**：看不到台面顶面，只能看到一条薄薄的水平前沿（3-5cm）和柜体立面。"
            f"{d.get('table','台面上摆放商品')}；台面中间留出一块空地；"
            "背景为浅灰摄影棚背景；不要文字、人物；商品颜色形状以 <Picture 1> 为准。\n"
            "比例要求：商品按真实尺寸呈现，**单件商品宽度不超过台面宽度的 18%**（清洁布约 25cm，台面宽约 150cm）；"
            "商品集中摆在台面左右两侧，中间留空。")
    ok=False
    for k in range(3):
        try:
            rh_h3.run(prompt, raw, image_path=prod_cut, width=1536, height=1024,
                      seed=int(time.time())%100000, verbose=False, retries=4); ok=True; break
        except Exception as e:
            print("gen_fg retry", str(e)[:50], flush=True)
    if not ok: return None, prompt
    alphas=[]
    for txt in ("the display counter and the cabinet below it",
                "the products standing and lying on the counter"):
        try:
            o=os.path.join(FG_DIR, f"{pid}_p2_mask_{len(alphas)}.png")
            sam3.run(raw, txt, o, crop=False)
            alphas.append(np.asarray(Image.open(o).convert("RGBA"))[...,3])
        except Exception as e:
            print("sam fg part fail", str(e)[:60], flush=True)
    if not alphas: return None, prompt
    A=alphas[0]
    for a in alphas[1:]: A=np.maximum(A,a)
    rgb=np.asarray(Image.open(raw).convert("RGB"))
    img=Image.fromarray(np.dstack([rgb,A]).astype(np.uint8),"RGBA")
    bb=img.getbbox()
    if bb: img=img.crop(bb)
    out=os.path.join(FG_DIR, f"{pid}_p2_fg.png"); img.save(out)
    return out, prompt

def build(pid, src_path, analysis):
    prod = cut_product(pid, src_path)
    d = display.design(prod, analysis.get("name",""))
    bg, bg_prompt = gen_bg(pid, prod, d)
    fg, fg_prompt = gen_fg(pid, prod, d)
    return {"product": prod, "bg": bg, "fg": fg, "display": d,
            "bg_prompt": bg_prompt, "fg_prompt": fg_prompt}

if __name__=="__main__":
    pid=sys.argv[1]; src=sys.argv[2]
    r=build(pid, src, {"name":sys.argv[3] if len(sys.argv)>3 else ""})
    print(json.dumps({k:v for k,v in r.items() if k not in ("bg_prompt","fg_prompt")}, ensure_ascii=False, indent=1))


TPL_COUNTER = "shots/gen/tb4.png"

MODE_TABLE_EN = {
 "hang":  "Fold the products into flat squares and stack them into two neat piles, "
          "one pile at each end of the countertop.",
 "stand": "Stand several products upright in two groups, one at each end of the countertop, facing the camera.",
 "stack": "Stack the products into two neat piles, one at each end of the countertop.",
 "roll":  "Stand several rolls upright at both ends and lay one roll flat in front of them.",
 "lie":   "Lay the products at both ends of the countertop, slightly angled on small acrylic risers.",
}

QWEN = {"unet": "qwen_image_edit_2509_int8_convrot.safetensors",
        "clip": "qwen_2.5_vl_7b_fp8_scaled.safetensors",
        "vae": "qwen_image_vae.safetensors"}


def _qwen_two_ref(prompt, img1, img2, out, size=(1024, 576), seed=2024, timeout=600):
    """Qwen-Image-Edit 双图参考生成。"""
    import requests as _rq
    c = rh_h3.ComfyWorkflowClient(rh_h3.API_KEY)
    n1 = c.upload_media(img1).get("fileName")
    n2 = c.upload_media(img2).get("fileName")
    wf = {
     "1":{"class_type":"UNETLoader","inputs":{"unet_name":QWEN["unet"],"weight_dtype":"default"}},
     "2":{"class_type":"CLIPLoader","inputs":{"clip_name":QWEN["clip"],"type":"qwen_image","device":"default"}},
     "3":{"class_type":"VAELoader","inputs":{"vae_name":QWEN["vae"]}},
     "4":{"class_type":"LoadImage","inputs":{"image":n1,"upload":"image"}},
     "5":{"class_type":"LoadImage","inputs":{"image":n2,"upload":"image"}},
     "6":{"class_type":"TextEncodeQwenImageEditPlus","inputs":{"clip":["2",0],"vae":["3",0],
          "image1":["4",0],"image2":["5",0],"prompt":prompt,"width":size[0],"height":size[1]}},
     "7":{"class_type":"ConditioningZeroOut","inputs":{"conditioning":["6",0]}},
     "8":{"class_type":"EmptySD3LatentImage","inputs":{"width":size[0],"height":size[1],"batch_size":1}},
     "9":{"class_type":"KSampler","inputs":{"model":["1",0],"positive":["6",0],"negative":["7",0],
          "latent_image":["8",0],"seed":seed,"steps":20,"cfg":2.5,
          "sampler_name":"euler","scheduler":"simple","denoise":1.0}},
     "10":{"class_type":"VAEDecode","inputs":{"samples":["9",0],"vae":["3",0]}},
     "11":{"class_type":"SaveImage","inputs":{"images":["10",0],"filename_prefix":"fg2ref"}},
    }
    d, err = rh_h3.submit_with_queue_wait(c, wf, verbose=False)
    if d is None:
        raise RuntimeError(f"qwen submit: {str(err)[:120]}")
    res = c.poll_task(d.get("taskId"), poll_interval=5, max_wait=timeout)
    files = res.get("results") or []
    if res.get("status") != "SUCCESS" or not files:
        raise RuntimeError(f"qwen failed: {str(res)[:120]}")
    url = files[0] if isinstance(files[0], str) else files[0].get("fileUrl")
    open(out, "wb").write(_rq.get(url, timeout=180).content)
    return out


def gen_fg_2ref(pid, prod_cut, d, template=None):
    """前景：商品图 + 空台面模板 → 模型生成「台面+商品」→ SAM 整块抠出。"""
    tpl = template or TPL_COUNTER
    raw = os.path.join(FG_DIR, f"{pid}_p2_fgraw.png")
    mode = (d.get("mode") or "stand")
    n_side = 4 if mode in ("stack", "hang") else 3
    prompt = ("Put the products from image 1 onto the counter in image 2: place them at the left and right "
              f"ends of the countertop, neatly stacked and folded, about {n_side} items per side, "
              "keeping the middle of the countertop empty. "
              "Keep the camera angle, the counter design, the cabinet front and the lighting of image 2 "
              "exactly the same. The products must look real and small, about 25 cm wide each. "
              "Packaging exactly as image 1.")
    _qwen_two_ref(prompt, prod_cut, tpl, raw)
    alphas = []
    for txt in ("the display counter and the cabinet below it",
                "the products standing and lying on the counter"):
        try:
            o = os.path.join(FG_DIR, f"{pid}_p2_mask_{len(alphas)}.png")
            sam3.run(raw, txt, o, crop=False)
            alphas.append(np.asarray(Image.open(o).convert("RGBA"))[..., 3])
        except Exception as e:
            print("sam fg part fail", str(e)[:60], flush=True)
    if not alphas:
        raise RuntimeError("sam fg cut failed")
    A = alphas[0]
    for a in alphas[1:]:
        A = np.maximum(A, a)
    rgb = np.asarray(Image.open(raw).convert("RGB"))
    img = Image.fromarray(np.dstack([rgb, A]).astype(np.uint8), "RGBA")
    bb = img.getbbox()
    if bb:
        img = img.crop(bb)
    out = os.path.join(FG_DIR, f"{pid}_p2_fg.png")
    img.save(out)
    return out, prompt
