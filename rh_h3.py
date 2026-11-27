"""RunningHub MiniMax-H3-Image 调用封装（自建 ComfyUI 工作流直传）。"""
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
from runninghub_client import ComfyWorkflowClient  # noqa: E402

API_KEY = os.environ.get("RH_API_KEY")
if API_KEY is None:
    try:
        API_KEY = Path(__file__).with_name(".runninghub-key").read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        API_KEY = ""

UNET = "minimax_h3_image_pruned_int8_convrot.safetensors"
CLIP = "qwen3vl_32b_minimax_h3_int8_convrot.safetensors"
VAE = "minimax_h3_image_vae_fp16.safetensors"


def build_workflow(prompt, width=1024, height=1024, seed=42, steps=6,
                   image_name=None, filename_prefix="h3img"):
    wf = {
        "29": {"class_type": "UNETLoader",
               "inputs": {"unet_name": UNET, "weight_dtype": "default"}},
        "30": {"class_type": "CLIPLoader",
               "inputs": {"clip_name": CLIP, "type": "minimax", "device": "default"}},
        "31": {"class_type": "VAELoader", "inputs": {"vae_name": VAE}},
        "32": {"class_type": "MiniMaxH3ImageConditioning",
               "inputs": {"clip": ["30", 0], "vae": ["31", 0],
                          "prompt": prompt, "width": width, "height": height}},
        "33": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["32", 0]}},
        "38": {"class_type": "KSampler",
               "inputs": {"model": ["29", 0], "positive": ["32", 0],
                          "negative": ["33", 0], "latent_image": ["32", 1],
                          "seed": seed, "steps": steps, "cfg": 1.0,
                          "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0}},
        "42": {"class_type": "VAEDecode",
               "inputs": {"samples": ["38", 0], "vae": ["31", 0]}},
        "9": {"class_type": "SaveImage",
              "inputs": {"images": ["42", 0], "filename_prefix": filename_prefix}},
    }
    if image_name:
        _names = image_name if isinstance(image_name, (list, tuple)) else [image_name]
        for _i, _n in enumerate(_names[:5], start=1):
            _nid = str(44 + _i)
            wf[_nid] = {"class_type": "LoadImage", "inputs": {"image": _n, "upload": "image"}}
            wf["32"]["inputs"][f"images.image_{_i}"] = [_nid, 0]
    return wf


RUN_COUNT = {"n": 0}
QUEUE_MAX_WAIT = int(os.environ.get("RH_QUEUE_WAIT", "1800"))   # 队列满时最多排队等这么久（秒）


def submit_with_queue_wait(c, wf, verbose=False, max_wait=None):
    """提交任务；遇到 TASK_QUEUE_MAXED 就一直排队等，直到排上或超过上限。"""
    max_wait = QUEUE_MAX_WAIT if max_wait is None else max_wait
    t0 = time.time()
    attempt = 0
    while True:
        try:
            return c.submit_workflow(wf), None
        except Exception as e:
            msg = str(e)
            if "TASK_QUEUE_MAXED" not in msg and "QUEUE" not in msg.upper():
                return None, e
            waited = time.time() - t0
            if waited > max_wait:
                return None, e
            time.sleep(min(30, 8 + attempt * 3))
            attempt += 1
            if verbose and attempt % 5 == 0:
                print(f"queue full, waiting {int(waited)}s ...", flush=True)

_SEM = __import__("threading").Semaphore(int(os.environ.get("RH_MAX_CONCURRENCY", "4")))


def run(prompt, out_path, image_path=None, width=1024, height=1024, seed=42,
        steps=6, timeout=900, verbose=True, retries=15, require_references=False):
    with _SEM:
        return _run_inner(prompt, out_path, image_path, width, height, seed, steps, timeout, verbose, retries,
                          require_references)


def _run_inner(prompt, out_path, image_path, width, height, seed, steps, timeout, verbose, retries,
               require_references):
    c = ComfyWorkflowClient(API_KEY)
    image_name = None
    if image_path:
        _paths = image_path if isinstance(image_path, (list, tuple)) else [image_path]
        _names = []
        for index, _p in enumerate(_paths[:5], start=1):
            try:
                name = c.upload_media(_p).get("fileName")
                if require_references and not name:
                    raise RuntimeError("RunningHub 未返回文件名")
                _names.append(name)
            except Exception as _e:
                if require_references:
                    raise RuntimeError(f"第 {index} 张 H3 商品参考图上传失败") from _e
                print("upload ref failed", str(_e)[:60], flush=True)
        image_name = _names if len(_names) > 1 else (_names[0] if _names else None)
        if verbose:
            print("uploaded ->", image_name)
    wf = build_workflow(prompt, width, height, seed, steps, image_name,
                        filename_prefix="h3live_" + time.strftime("%H%M%S"))
    t0 = time.time()
    data, last_err = None, None
    data, last_err = submit_with_queue_wait(c, wf, verbose=verbose)
    if data is None:
        raise last_err
    task_id = data.get("taskId") or data.get("task_id")
    if not task_id:
        raise RuntimeError(f"no taskId: {data}")
    if verbose:
        print("task:", task_id)
    res = c.poll_task(task_id, poll_interval=5, max_wait=timeout)
    if verbose:
        print("status:", res.get("status"), f"{time.time()-t0:.1f}s", res.get("error", ""))
    files = res.get("results") or res.get("file_urls") or []
    if res.get("status") != "SUCCESS" or not files:
        raise RuntimeError(f"failed: {json.dumps(res, ensure_ascii=False)[:500]}")
    url = files[0] if isinstance(files[0], str) else files[0].get("fileUrl")
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    import requests
    r = requests.get(url, timeout=180, stream=True)
    r.raise_for_status()
    tmp = out_path + ".part"
    with open(tmp, "wb") as f:
        for chunk in r.iter_content(1 << 16):
            f.write(chunk)
    os.replace(tmp, out_path)
    RUN_COUNT["n"] += 1
    if verbose:
        print("saved:", out_path, os.path.getsize(out_path))
    return out_path, task_id, time.time() - t0


if __name__ == "__main__":
    run("a photo of a red apple on a wooden table, soft daylight",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "out", "_probe_t2i.png"),
        width=1024, height=1024)
