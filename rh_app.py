import os
"""RunningHub AI 应用（v2 API）：按文字抠出指定物体。"""
import sys, time, requests, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import rh_h3

BASE="https://www.runninghub.cn/openapi/v2"
APP_ID="2019589433720311809"
NODE_PROMPT="135"
NODE_IMAGE="127"

def upload(path, api_key=None):
    key = api_key or rh_h3.current_key()
    with open(path,"rb") as f:
        r=requests.post(f"{BASE}/media/upload/binary",
                        headers={"Authorization":f"Bearer {key}"},
                        files={"file":(path.split("/")[-1], f)}, timeout=120).json()
    if r.get("code")!=0: raise RuntimeError(str(r)[:200])
    return r["data"]["fileName"]

def run(image_name, prompt, out_path, timeout=600, api_key=None):
    key = api_key or rh_h3.current_key()
    body={"nodeInfoList":[{"nodeId":NODE_PROMPT,"fieldName":"prompt","fieldValue":prompt},
                          {"nodeId":NODE_IMAGE,"fieldName":"image","fieldValue":image_name}],
          "instanceType":"default","usePersonalQueue":"false"}
    r=requests.post(f"{BASE}/run/ai-app/{APP_ID}", headers={"Authorization":f"Bearer {key}","Content-Type":"application/json"},
                    json=body, timeout=60).json()
    if not r.get("taskId"): raise RuntimeError(f"submit: {str(r)[:200]}")
    tid=r["taskId"]; print("task", tid, flush=True)
    deadline=time.time()+timeout
    while time.time()<deadline:
        q=requests.post(f"{BASE}/query", headers={"Authorization":f"Bearer {key}","Content-Type":"application/json"},
                        json={"taskId":tid}, timeout=30).json()
        st=(q.get("status") or "").upper()
        if st in ("SUCCESS","FAILED"):
            print("status", st, str(q.get("failedReason"))[:150], flush=True)
            break
        time.sleep(5)
    res=q.get("results") or []
    if not res: raise RuntimeError(f"no result: {str(q)[:200]}")
    url=res[0]["url"]
    open(out_path,"wb").write(requests.get(url,timeout=180).content)
    return out_path

if __name__=="__main__":
    img=sys.argv[1]; prompt=sys.argv[2]; out=sys.argv[3]
    name=upload(img); print("uploaded", name, flush=True)
    print(run(name, prompt, out))
