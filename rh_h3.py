"""RunningHub MiniMax-H3-Image 调用封装（自建 ComfyUI 工作流直传 + 多 Key 自动故障切换）。"""
import json
import os
from pathlib import Path
import re
import sys
import threading
import time

import requests

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
from runninghub_client import ComfyWorkflowClient  # noqa: E402


def _parse_keys(*raw_values):
    keys = []
    for raw in raw_values:
        if not raw:
            continue
        for token in re.split(r"[\s,;]+", raw.strip()):
            token = token.strip().strip("'\"")
            if token and token not in keys:
                keys.append(token)
    return keys


def _load_api_keys():
    keys = _parse_keys(os.environ.get("RH_API_KEY"), os.environ.get("RH_API_KEYS"))
    if not keys:
        try:
            fallback = Path(__file__).with_name(".runninghub-key").read_text(encoding="utf-8")
            keys = _parse_keys(fallback)
        except FileNotFoundError:
            keys = []
    return keys


_KEY_LOCK = threading.RLock()
API_KEYS = _load_api_keys()
_ACTIVE_INDEX = 0
_KEY_COOLDOWN = {}  # key -> monotonic expiry timestamp
API_KEY = API_KEYS[0] if API_KEYS else ""

_QUEUE_KEYWORDS = (
    "TASK_QUEUE_MAXED", "QUEUE_MAXED", "QUEUE FULL", "CONCURRENT",
    "TOO MANY REQUESTS", "RATE LIMIT", "RATE_LIMIT", "429",
    "队列满", "队列已满", "并发", "限流", "频次",
)
_HARD_KEY_KEYWORDS = (
    "APIKEY", "API_KEY", "INVALID KEY", "INVALID_KEY", "UNAUTHORIZED", "FORBIDDEN",
    "401", "403", "INSUFFICIENT", "NO_BALANCE", "BALANCE", "QUOTA", "ARREARS",
    "EXPIRED", "DISABLED", "BANNED",
    "密钥", "鉴权", "余额不足", "点数不足", "积分不足", "欠费", "配额", "账号异常",
)


def mask_key(key):
    if not key:
        return "<empty>"
    if len(key) <= 8:
        return "****"
    return f"{key[:4]}...{key[-4:]}"


def all_keys():
    with _KEY_LOCK:
        return list(API_KEYS)


def redact_keys(text):
    result = str(text)
    for key in all_keys():
        if key:
            result = result.replace(key, "[已隐藏]")
    return result


def _is_queue_or_rate_error(error):
    if isinstance(error, requests.HTTPError) and error.response is not None and error.response.status_code == 429:
        return True
    upper = str(error).upper()
    return any(token in upper for token in _QUEUE_KEYWORDS)


def is_key_unavailable_error(error):
    if isinstance(error, requests.HTTPError) and error.response is not None:
        if error.response.status_code in (401, 403, 429):
            return True
    if _is_queue_or_rate_error(error):
        return True
    upper = str(error).upper()
    return any(token in upper for token in _HARD_KEY_KEYWORDS)


def candidate_keys():
    """Return configured keys prioritizing non-cooled-down keys from the active index."""
    now = time.monotonic()
    with _KEY_LOCK:
        if not API_KEYS:
            return []
        ordered = [API_KEYS[(i + _ACTIVE_INDEX) % len(API_KEYS)] for i in range(len(API_KEYS))]
        ready = [k for k in ordered if _KEY_COOLDOWN.get(k, 0) <= now]
        cooling = sorted(
            (k for k in ordered if _KEY_COOLDOWN.get(k, 0) > now),
            key=lambda k: _KEY_COOLDOWN.get(k, 0),
        )
        return ready + cooling


def current_key():
    """Return the active healthy RunningHub API key and sync module-level API_KEY."""
    global API_KEY, _ACTIVE_INDEX
    keys = candidate_keys()
    if not keys:
        return ""
    chosen = keys[0]
    with _KEY_LOCK:
        if chosen in API_KEYS:
            _ACTIVE_INDEX = API_KEYS.index(chosen)
        API_KEY = chosen
    return chosen


def mark_key_unavailable(key, reason="", *, cooldown=None):
    """Put an unavailable key on cooldown and advance active key to the next candidate."""
    global API_KEY, _ACTIVE_INDEX
    if not key:
        return ""
    if cooldown is None:
        cooldown = 60 if _is_queue_or_rate_error(reason) else 600
    until = time.monotonic() + cooldown
    with _KEY_LOCK:
        _KEY_COOLDOWN[key] = max(_KEY_COOLDOWN.get(key, 0), until)
        if not API_KEYS:
            return ""
        now = time.monotonic()
        start = (API_KEYS.index(key) + 1) % len(API_KEYS) if key in API_KEYS else 0
        next_key = API_KEYS[start]
        for offset in range(len(API_KEYS)):
            idx = (start + offset) % len(API_KEYS)
            cand = API_KEYS[idx]
            if cand != key and _KEY_COOLDOWN.get(cand, 0) <= now:
                _ACTIVE_INDEX = idx
                next_key = cand
                break
        else:
            _ACTIVE_INDEX = start
        API_KEY = next_key
    if next_key != key:
        print(
            f"[RunningHub] key {mask_key(key)} unavailable ({redact_keys(reason)[:80]}), "
            f"switched to {mask_key(next_key)}",
            flush=True,
        )
    return next_key


def mark_key_healthy(key):
    """Clear cooldown for a key that succeeded and mark it active."""
    global API_KEY, _ACTIVE_INDEX
    if not key:
        return
    with _KEY_LOCK:
        _KEY_COOLDOWN.pop(key, None)
        if key in API_KEYS:
            _ACTIVE_INDEX = API_KEYS.index(key)
        API_KEY = key


def with_failover(fn, *, queue_wait=0, sleep_seconds=10):
    """Execute fn(api_key) with automatic failover across all configured RunningHub keys.

    When one key hits TASK_QUEUE_MAXED, rate limit, auth failure, or insufficient balance,
    immediately switches to the next available key. Only sleeps if all keys are currently
    queue-maxed/rate-limited and queue_wait has not elapsed.
    """
    if not all_keys():
        raise RuntimeError("请先在服务端配置 RH_API_KEY。")
    deadline = time.monotonic() + max(0, queue_wait)
    hard_failed = set()
    while True:
        keys = [k for k in candidate_keys() if k not in hard_failed]
        if not keys:
            keys = candidate_keys()
        last_error = None
        queue_error = None
        for key in keys:
            try:
                result = fn(key)
            except Exception as error:
                if is_key_unavailable_error(error):
                    mark_key_unavailable(key, error)
                    last_error = error
                    if _is_queue_or_rate_error(error):
                        queue_error = error
                    else:
                        hard_failed.add(key)
                    continue
                raise
            mark_key_healthy(key)
            return result
        if queue_error is not None and time.monotonic() < deadline:
            time.sleep(min(sleep_seconds, max(1.0, deadline - time.monotonic())))
            continue
        raise queue_error or last_error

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
    t0 = time.time()

    def _submit_for_key(key):
        client = ComfyWorkflowClient(key)
        image_name = None
        if image_path:
            _paths = image_path if isinstance(image_path, (list, tuple)) else [image_path]
            _names = []
            for index, _p in enumerate(_paths[:5], start=1):
                try:
                    name = client.upload_media(_p).get("fileName")
                    if require_references and not name:
                        raise RuntimeError("RunningHub 未返回文件名")
                    _names.append(name)
                except Exception as _e:
                    if is_key_unavailable_error(_e):
                        raise
                    if require_references:
                        raise RuntimeError(f"第 {index} 张 H3 商品参考图上传失败") from _e
                    print("upload ref failed", redact_keys(str(_e))[:60], flush=True)
            image_name = _names if len(_names) > 1 else (_names[0] if _names else None)
            if verbose:
                print("uploaded ->", image_name)
        wf = build_workflow(prompt, width, height, seed, steps, image_name,
                            filename_prefix="h3live_" + time.strftime("%H%M%S"))
        data = client.submit_workflow(wf)
        task_id = data.get("taskId") or data.get("task_id")
        if not task_id:
            raise RuntimeError(f"no taskId: {data}")
        return client, task_id

    c, task_id = with_failover(_submit_for_key, queue_wait=QUEUE_MAX_WAIT)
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
