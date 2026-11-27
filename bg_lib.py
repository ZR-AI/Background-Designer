"""通用背景库：与商品无关的场景骨架 + 历史轮换（保证跨单多样性）。"""
import json, os, random

COMMON = ("生成一张直播间背景照片（竖屏 9:16），画面里没有人、没有桌子、没有商品。"
          "相机离地 1.5 米、正对墙面平视；画面下半部分大面积留空（之后会叠一张台面），"
          "地面只在最底部露一点；正面大面积柔光，墙面亮度均匀；手机直出、轻微噪点、明亮。"
          "禁止：人物、桌子、商品、文字、字母、数字、logo、水印、灯具入画。")

BG_LIB = {
 "wood_shelf":  "浅木饰面墙，墙面上装两层空木层架，层架上只放一盆绿萝和一个素色陶罐；温暖、有家居品牌感。",
 "dot_board":   "浅灰微水泥墙，墙上装一块木质洞洞板（挂着几个空挂钩和一个小布袋），墙角一盏细杆落地灯、一盆高绿植；极简干净。",
 "soft_arch":   "米色布艺软包墙，墙中间一个拱形壁龛（内嵌柔和灯带），旁边一盆绿植和一个素色矮柜；温柔，像美妆直播间。",
 "brand_wall":  "整面品牌色哑光墙（低饱和），墙上一条竖向灯带造型，两侧各一个素色方形立牌（空白）；干净、像品牌自播间。",
 "gallery":     "白色墙，墙上挂 2-3 幅素色画框（无文字、错落），墙脚一条洗地灯带；像艺术空间。",
 "window":      "靠窗的墙角，白色纱帘透光，窗边一盆绿植和一个藤编矮柜；自然日光、清新。",
 "dark_metal":  "深灰哑光墙面 + 竖向细金属条，顶部一条线性灯带；低调高级。",
 "curtain":     "米白色褶皱布幕从上垂到地（模拟背景布），布面有自然褶皱与柔和光；像简易直播间。",
}

HIST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fg", ".bg_lib_hist.json")

def pick(n=3, avoid=5):
    keys = list(BG_LIB)
    hist = []
    try:
        hist = json.load(open(HIST))
    except Exception:
        pass
    pool = [k for k in keys if k not in hist[-avoid:]] or keys
    random.shuffle(pool)
    picks = pool[:n]
    try:
        json.dump((hist + picks)[-40:], open(HIST, "w"))
    except Exception:
        pass
    return picks

def prompt_for(key):
    return COMMON + BG_LIB[key]
