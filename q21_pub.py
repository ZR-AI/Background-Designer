import os
"""调用平台已发布的 Qwen2.1 工作流（图生图，支持透明输出）。"""
import sys, time, requests
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import rh_h3

WF = "2124468627213742081"
BASE = "https://www.runninghub.cn/task/openapi"
AR = {"9:16":"9:16 (Portrait Widescreen)","16:9":"16:9 (Widescreen)",
      "1:1":"1:1 (Square)","2:3":"2:3 (Portrait Photo)","3:2":"3:2 (Photo)","4:3":"4:3 (Standard)"}

def edit(prompt, image_path, out_path, ratio="9:16", wait=900):
    key = rh_h3.API_KEY
    c = rh_h3.ComfyWorkflowClient(key)
    name = c.upload_media(image_path).get("fileName")
    items=[{"nodeId":"16","fieldName":"image","fieldValue":name},
           {"nodeId":"6","fieldName":"prompt","fieldValue":prompt},
           {"nodeId":"15","fieldName":"aspect_ratio","fieldValue":AR.get(ratio, AR["9:16"])}]
    waited=0
    while True:
        r=requests.post(f"{BASE}/create", json={"apiKey":key,"workflowId":WF,"nodeInfoList":items}, timeout=60).json()
        if r.get("code")==0: break
        msg=str(r.get("msg"))
        if "QUEUE_MAXED" in msg or r.get("code") in (421,):
            if waited>wait: raise RuntimeError(f"queue timeout {msg}")
            time.sleep(min(60,8+waited//10)); waited+=10; print(f"q21 queue {waited}s", flush=True); continue
        raise RuntimeError(f"submit {msg}")
    tid=r["data"]["taskId"]; st=None; deadline=time.time()+wait
    while time.time()<deadline:
        s=requests.post(f"{BASE}/status",json={"apiKey":key,"taskId":tid},timeout=30).json()
        st=str(s.get("data")).upper()
        if st in ("SUCCESS","FAILED"): break
        time.sleep(5)
    if st!="SUCCESS": raise RuntimeError(f"q21 {st}")
    o=requests.post(f"{BASE}/outputs",json={"apiKey":key,"taskId":tid},timeout=30).json()
    urls=[x["fileUrl"] for x in (o.get("data") or []) if isinstance(x,dict)]
    if not urls: raise RuntimeError("no output")
    open(out_path,"wb").write(requests.get(urls[0],timeout=180).content)
    return out_path
