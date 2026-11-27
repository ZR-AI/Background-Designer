"""Qwen-Image-Edit（ComfyUI 工作流）调用：按官方指引的短祈使句做“只改背景/只改视角”。"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import rh_h3  # noqa: E402

UNET = "qwen_image_edit_2509_int8_convrot.safetensors"
CLIP = "qwen_2.5_vl_7b_fp8_scaled.safetensors"
VAE = "qwen_image_vae.safetensors"

# 官方指引风格：短祈使句 + image 1 指代输入图
P_CUTOUT = ("Remove the background from image 1 and place the product on a solid chroma green "
            "background (#00b140). Keep the product in image 1 exactly the same.")
P_ANGLE = ("Get a three-quarter view from the right side of the product in image 1, "
           "on a solid chroma green background (#00b140). Keep the product exactly the same.")


def _workflow(prompt, image_name, size=1024, seed=2024, steps=20, cfg=2.5):
    w, h = (size if isinstance(size, (tuple, list)) else (size, size))
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": UNET, "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": CLIP, "type": "qwen_image", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": VAE}},
        "4": {"class_type": "LoadImage", "inputs": {"image": image_name, "upload": "image"}},
        "5": {"class_type": "TextEncodeQwenImageEdit",
              "inputs": {"clip": ["2", 0], "vae": ["3", 0], "image": ["4", 0],
                         "prompt": prompt, "width": w, "height": h}},
        "6": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["5", 0]}},
        "10": {"class_type": "EmptySD3LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "7": {"class_type": "KSampler",
              "inputs": {"model": ["1", 0], "positive": ["5", 0], "negative": ["6", 0],
                         "latent_image": ["10", 0], "seed": seed, "steps": steps, "cfg": cfg,
                         "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": ["3", 0]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "qedit"}},
    }


def edit(prompt, image_path, out_path, size=1024, seed=2024, timeout=600):
    """跑一次 Qwen 图像编辑，结果存到 out_path。"""
    c = rh_h3.ComfyWorkflowClient(rh_h3.API_KEY)
    name = c.upload_media(image_path).get("fileName")
    wf = _workflow(prompt, name, size=size, seed=seed)
    d, err = rh_h3.submit_with_queue_wait(c, wf, verbose=True)
    if d is None:
        raise RuntimeError(f"submit failed: {str(err)[:150]}")
    tid = d.get("taskId") or d.get("task_id")
    res = c.poll_task(tid, poll_interval=5, max_wait=timeout)
    files = res.get("results") or []
    if res.get("status") != "SUCCESS" or not files:
        raise RuntimeError(f"qwen edit failed: {str(res)[:200]}")
    url = files[0] if isinstance(files[0], str) else files[0].get("fileUrl")
    import requests
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    open(out_path, "wb").write(requests.get(url, timeout=180).content)
    return out_path


def cutout(image_path, out_path, seed=2024):
    return edit(P_CUTOUT, image_path, out_path, seed=seed)


def angle(image_path, out_path, seed=3030):
    return edit(P_ANGLE, image_path, out_path, seed=seed)
