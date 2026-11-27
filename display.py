import os
"""让 DS 判断商品形态与陈列方式（挂/立/叠/卷/平放 + 台面道具）。"""
import sys, json, base64, io, requests
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vision
from PIL import Image

PROPS = {
 "hang":   "桌面立式小挂架（把商品挂上去）",
 "stand":  "在台面上直立并排，后面垫一层矮台阶做高低层次",
 "stack":  "叠放成两摞，前后错开",
 "roll":   "竖立并排 + 前面横放一件压出层次",
 "lie":    "用亚克力小台阶托起来，斜 45 度展示",
}

def design(img_path, name=""):
    key=vision._key()
    im=Image.open(img_path).convert("RGBA")
    bg=Image.new("RGBA", im.size,(255,255,255,255)); bg.alpha_composite(im); bg=bg.convert("RGB")
    bg.thumbnail((820,820), Image.LANCZOS)
    buf=io.BytesIO(); bg.save(buf,format="JPEG",quality=90)
    b64=base64.b64encode(buf.getvalue()).decode()
    ask=("这是商品参考图。请判断它在直播间里的陈列方式，只输出 JSON：\n"
         '{"mode":"hang|stand|stack|roll|lie", "bg":"一句中文，说明这个商品在背景里怎么摆（例如挂在墙面挂杆上/摆在背景层架上）", '
         '"table":"一句中文，说明这个商品在台面上怎么摆（数量与方式）"}\n'
         "mode 从五种里选一个最贴合的：hang=可挂（布类/毛巾/工具）、stand=直立（瓶罐/盒）、"
         "stack=叠放（袋装/纸巾）、roll=卷状（卷纸/抹布卷）、lie=平放（鞋/包）。")
    body={"model":"deepseek-v4-flash","messages":[{"role":"user","content":[
        {"type":"image_url","image_url":{"url":"data:image/jpeg;base64,"+b64}},
        {"type":"text","text":ask}]}],"max_tokens":600,"temperature":0.4,
        "response_format":{"type":"json_object"}}
    r=requests.post("https://api.deepseek.com/chat/completions",
                    headers={"Authorization":"Bearer "+key},json=body,timeout=45).json()
    t=r["choices"][0]["message"]["content"]
    try: d=json.loads(t)
    except Exception:
        i,j=t.find("{"),t.rfind("}"); d=json.loads(t[i:j+1])
    d["prop"]=PROPS.get(d.get("mode","stand"), PROPS["stand"])
    return d

if __name__=="__main__":
    for p in sys.argv[1:]:
        print(p, json.dumps(design(p), ensure_ascii=False), flush=True)
