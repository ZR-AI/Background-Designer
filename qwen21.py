import os
"""Qwen-Image 2.1 单图编辑（RunningHub 已发布工作流 2124468627213742081）。"""
import sys, time, requests
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import rh_h3

WF = "2124468627213742081"
NODE_IMG, NODE_PROMPT = "16", "6"
BASE = "https://www.runninghub.cn/task/openapi"

def edit(prompt, image_path, out_path, wait=900):
    key = rh_h3.API_KEY
    c = rh_h3.ComfyWorkflowClient(key)
    name = c.upload_media(image_path).get("fileName")
    items = [{"nodeId": NODE_IMG, "fieldName": "image", "fieldValue": name},
             {"nodeId": NODE_PROMPT, "fieldName": "prompt", "fieldValue": prompt}]
    waited = 0
    while True:
        r = requests.post(f"{BASE}/create", json={"apiKey": key, "workflowId": WF, "nodeInfoList": items},
                          timeout=60).json()
        if r.get("code") == 0:
            break
        msg = str(r.get("msg"))
        if "QUEUE_MAXED" in msg or r.get("code") in (421,):
            if waited > wait:
                raise RuntimeError(f"queue timeout: {msg}")
            time.sleep(min(60, 8 + waited // 10)); waited += 10
            print(f"qwen21 queue wait {waited}s", flush=True); continue
        raise RuntimeError(f"submit: {msg}")
    tid = r["data"]["taskId"]
    deadline = time.time() + wait
    st = None
    while time.time() < deadline:
        s = requests.post(f"{BASE}/status", json={"apiKey": key, "taskId": tid}, timeout=30).json()
        st = str(s.get("data")).upper()
        if st in ("SUCCESS", "FAILED"):
            break
        time.sleep(5)
    if st != "SUCCESS":
        raise RuntimeError(f"qwen21 {st}")
    o = requests.post(f"{BASE}/outputs", json={"apiKey": key, "taskId": tid}, timeout=30).json()
    urls = [x["fileUrl"] for x in (o.get("data") or []) if isinstance(x, dict)]
    if not urls:
        raise RuntimeError("no output")
    open(out_path, "wb").write(requests.get(urls[0], timeout=180).content)
    return out_path
