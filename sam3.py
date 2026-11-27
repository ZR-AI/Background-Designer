import os
"""SAM3（RunningHub 在线工作流）+ DS 自动写分割提示词。"""
import sys, json, time, requests
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import rh_h3, vision

WF_ID = "2123666285212028930"
BASE = "https://www.runninghub.cn/task/openapi"

def ds_segment_prompt(img_path, intent="keep_products"):
    """让 DS 看图，写一句 SAM3 用的英文分割提示词。"""
    key = vision._key()
    if not key:
        return "product"
    from PIL import Image
    import io as _io, base64
    im = Image.open(img_path).convert("RGBA")
    bg = Image.new("RGBA", im.size, (255,255,255,255)); bg.alpha_composite(im)
    bg = bg.convert("RGB"); bg.thumbnail((900,900), Image.LANCZOS)
    buf=_io.BytesIO(); bg.save(buf, format="JPEG", quality=90)
    b64=base64.b64encode(buf.getvalue()).decode()
    if intent == "keep_table":
        ask = ("这是什么图？请写一句**英文**短语，让分割模型把「整张展示台以及台面上的商品」作为一个整体抠出来"
               "（包括柜体与台面上的商品，但不要背景、地面和阴影）。"
               "例如 \"the display counter with the products on it\"。只输出 JSON：{\"prompt\":\"...\"}")
    elif intent == "keep_products":
        ask = ("这是什么图？请写一句**英文**短语，用来让分割模型（SAM3）只抠出图中的商品；"
               "只描述商品本身（如 \"the two coffee bags\" / \"the wipes packages on the table\"），"
               "不要包含桌子、墙面、背景。只输出 JSON：{\"prompt\":\"...\"}")
    else:
        ask = ("请写一句英文短语，用来让分割模型抠出图中的背景/环境（不要商品）。"
               "只输出 JSON：{\"prompt\":\"...\"}")
    body={"model":"deepseek-v4-flash","messages":[{"role":"user","content":[
        {"type":"image_url","image_url":{"url":"data:image/jpeg;base64,"+b64}},
        {"type":"text","text":ask}]}],"max_tokens":500,"temperature":0.2,
        "response_format":{"type":"json_object"}}
    def _clean(t):
        t = (t or "").strip()
        if t.startswith("```"):
            t = t.split("```")[1] if len(t.split("```")) > 1 else t
            t = t.lstrip("json").strip()
        i, j = t.find("{"), t.rfind("}")
        if i >= 0 and j > i:
            t = t[i:j+1]
        return t

    try:
        r=requests.post("https://api.deepseek.com/chat/completions",
                        headers={"Authorization":"Bearer "+key},json=body,timeout=40)
        raw=r.json()["choices"][0]["message"].get("content") or ""
        try:
            d=json.loads(_clean(raw))
            p=(d.get("prompt") or "").strip()
            if p: return p
        except Exception:
            pass
        # 兜底：纯文本追问
        body2=dict(body); body2.pop("response_format", None)
        body2["messages"]=[{"role":"user","content":[
            {"type":"image_url","image_url":{"url":"data:image/jpeg;base64,"+b64}},
            {"type":"text","text":"只用一句英文短语回答：让分割模型只抠出图中的商品，该怎么描述？（不要解释，不要JSON）"}]}]
        r2=requests.post("https://api.deepseek.com/chat/completions",
                         headers={"Authorization":"Bearer "+key},json=body2,timeout=40)
        txt=(r2.json()["choices"][0]["message"].get("content") or "").strip().strip('"')
        return txt[:120] or "product"
    except Exception as e:
        print("ds prompt failed", str(e)[:80]); return "product"

def run(img_path, text, out_png, timeout=420, crop=True):
    key = rh_h3.API_KEY
    c = rh_h3.ComfyWorkflowClient(key)
    name = c.upload_media(img_path).get("fileName")
    items=[{"nodeId":"8","fieldName":"image","fieldValue":name},
           {"nodeId":"26","fieldName":"text","fieldValue":text}]
    # 队列满时排队等待（退避 8s→60s，最长 15 分钟）
    wait, waited = 8, 0
    while True:
        r=requests.post(f"{BASE}/create", json={"apiKey":key,"workflowId":WF_ID,"nodeInfoList":items}, timeout=60).json()
        if r.get("code")==0:
            break
        msg=str(r.get("msg"))
        if "QUEUE_MAXED" in msg or r.get("code") in (421,):
            if waited>900:
                raise RuntimeError(f"sam3 queue timeout: {msg}")
            time.sleep(wait); waited+=wait; wait=min(60, int(wait*1.6))
            print(f"sam3 queue wait {waited}s", flush=True); continue
        raise RuntimeError(f"sam3 submit: {msg}")
    tid=r["data"]["taskId"]
    deadline=time.time()+timeout
    while time.time()<deadline:
        s=requests.post(f"{BASE}/status",json={"apiKey":key,"taskId":tid},timeout=30).json()
        st=str(s.get("data")).upper()
        if st in ("SUCCESS","FAILED"): break
        time.sleep(5)
    if st!="SUCCESS":
        raise RuntimeError(f"sam3 {st}")
    o=requests.post(f"{BASE}/outputs",json={"apiKey":key,"taskId":tid},timeout=30).json()
    urls=[x["fileUrl"] for x in (o.get("data") or []) if isinstance(x,dict)]
    # 取第一张 RGBA 结果
    for u in urls:
        data=requests.get(u,timeout=120).content
        tmp="/tmp/_sam_try.png"; open(tmp,"wb").write(data)
        from PIL import Image
        im=Image.open(tmp)
        if im.mode=="RGBA":
            a=im.getchannel("A")
            bb=a.getbbox() if crop else None
            if bb:
                pad=6
                bb=(max(0,bb[0]-pad), max(0,bb[1]-pad),
                    min(im.width,bb[2]+pad), min(im.height,bb[3]+pad))
                im=im.crop(bb)
            im.save(out_png); return out_png, text, len(urls)
    if urls:
        open(out_png,"wb").write(requests.get(urls[0],timeout=120).content)
    return out_png, text, len(urls)

if __name__=="__main__":
    src=sys.argv[1]; tag=sys.argv[2] if len(sys.argv)>2 else "test"
    p=ds_segment_prompt(src); print("DS prompt:", p, flush=True)
    out,t,n=run(src, p, f"shots/gen/samds_{tag}.png")
    print("saved", out, "files", n, flush=True)
