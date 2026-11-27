import os
"""自建 Qwen-Image 2.1 工作流（文生图 / 图生图）。"""
import sys, time, requests
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import rh_h3

UNET="qwen_image_2.1_turbo_int8_convrot.safetensors"
CLIP="qwen3vl_8b_int8_convrot.safetensors"
VAE="qwen_image_2.1_vae_bf16.safetensors"

def build(prompt, negative="", width=768, height=1344, seed=2024, steps=8, cfg=1.0, image_name=None,
          empty_latent=False):
    wf = {
      "1": {"class_type":"UNETLoader","inputs":{"unet_name":UNET,"weight_dtype":"default"}},
      "2": {"class_type":"CLIPLoader","inputs":{"clip_name":CLIP,"type":"qwen_image","device":"default"}},
      "3": {"class_type":"VAELoader","inputs":{"vae_name":VAE}},
      "5": {"class_type":"TextEncodeQwenImage21",
            "inputs":{"clip":["2",0],"vae":["3",0],"prompt":prompt,"negative_prompt":negative,
                      "resolution":1024}},
      "7": {"class_type":"KSampler",
            "inputs":{"model":["1",0],"positive":["5",0],"negative":["5",0],
                      "latent_image":["6",0],"seed":seed,"steps":steps,"cfg":cfg,
                      "sampler_name":"euler","scheduler":"simple","denoise":1.0}},
      "6": {"class_type":"EmptySD3LatentImage","inputs":{"width":width,"height":height,"batch_size":1}},
      "8": {"class_type":"VAEDecode","inputs":{"samples":["7",0],"vae":["3",0]}},
      "9": {"class_type":"SaveImage","inputs":{"images":["8",0],"filename_prefix":"q21"}},
    }
    if image_name:
        _names = image_name if isinstance(image_name,(list,tuple)) else [image_name]
        _names = _names[:5]
        for _i, _n in enumerate(_names, start=1):
            _nid = str(40 + _i)          # 41..45，避免和已有节点冲突
            wf[_nid] = {"class_type":"LoadImage","inputs":{"image":_n,"upload":"image"}}
            wf["5"]["inputs"][f"images.image_{_i}"] = [_nid, 0]
        if not empty_latent:
            wf["10"]={"class_type":"VAEEncode","inputs":{"pixels":[str(40 + len(_names)),0],"vae":["3",0]}}
            wf["7"]["inputs"]["latent_image"]=["10",0]     # 图生图：用原图做 latent
    return wf

def run(prompt, out, image_path=None, width=768, height=1344, seed=2024, verbose=True, steps=8,
        empty_latent=False):
    c=rh_h3.ComfyWorkflowClient(rh_h3.API_KEY)
    nm=None
    if image_path:
        _ps = image_path if isinstance(image_path,(list,tuple)) else [image_path]
        _nm = [c.upload_media(x).get("fileName") for x in _ps[:5]]
        nm = _nm if len(_nm) > 1 else (_nm[0] if _nm else None)
    wf=build(prompt, width=width, height=height, seed=seed, image_name=nm, steps=steps,
             empty_latent=empty_latent)
    d,err=rh_h3.submit_with_queue_wait(c,wf,verbose=verbose)
    if d is None: raise RuntimeError(f"submit: {str(err)[:160]}")
    res=c.poll_task(d.get("taskId"), poll_interval=5, max_wait=600)
    fl=res.get("results") or []
    if res.get("status")!="SUCCESS" or not fl:
        raise RuntimeError(f"run: {str(res)[:200]}")
    u=fl[0] if isinstance(fl[0],str) else fl[0].get("fileUrl")
    open(out,"wb").write(requests.get(u,timeout=180).content)
    return out
