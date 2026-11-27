"""通用直播间/电商文案合规预检。

规则来自常见平台红线与广告法通用条款，只做提示与建议，不构成法律意见。
分级：block（建议直接改掉）/ warn（建议斟酌）/ info（提醒补充依据）
"""

RULES = {
    "absolute": {
        "label": "绝对化用语",
        "level": "block",
        "zh": ["最好", "最佳", "最强", "最优", "最高级", "最便宜", "最低价", "第一", "唯一", "独家", "首个",
               "国家级", "世界级", "顶级", "极品", "绝无仅有", "史无前例", "万能", "100%", "百分百", "全网最低",
               "史上最低", "空前", "绝版", "销量第一", "冠军", "之王", "专享", "独家", "仅此一家", "全网独家"],
        "en": ["best", "number one", "#1", "no.1", "the only", "first ever", "world class", "top", "ultimate",
               "unbeatable", "100%", "perfect", "guaranteed best", "cheapest", "lowest price ever",
               "exclusive", "only here"],
        "ja": ["最高", "日本一", "世界一", "唯一", "絶対", "100%", "究極"],
        "ko": ["최고", "1위", "최상", "유일", "100%"],
        "ru": ["лучший", "первый", "единственный", "100%"],
        "de": ["beste", "nummer eins", "einzigartig", "100%"],
        "fr": ["meilleur", "numéro un", "unique", "100%"],
        "es": ["mejor", "número uno", "único", "100%"],
        "pt": ["melhor", "número um", "único", "100%"],
        "it": ["migliore", "numero uno", "unico", "100%"],
        "th": ["ดีที่สุด", "อันดับ 1", "ที่สุด", "100%"],
        "vi": ["tốt nhất", "số 1", "duy nhất", "100%"],
        "id": ["terbaik", "nomor 1", "satu-satunya", "100%"],
        "ms": ["terbaik", "nombor 1", "satu-satunya", "100%"],
        "ar": ["الأفضل", "الأول", "الوحيد", "100%"],
        "fil": ["pinakamahusay", "number one", "tanging", "100%"],
        "suggest": "改成可验证的表述，如「本场优选」「人气款」，去掉「最/第一/唯一」",
    },
    "guarantee": {
        "label": "承诺与保证",
        "level": "block",
        "zh": ["保证", "包治", "根治", "治愈", "永久", "终身", "无效退款", "百分百有效", "必定", "一定有效",
               "零风险", "无风险", "稳赚", "保本", "包过", "假一赔十"],
        "en": ["guaranteed", "cure", "permanent", "risk-free", "no risk", "lifetime", "always works", "money back forever"],
        "ja": ["必ず", "治る", "永久", "返金保証"],
        "ko": ["보장", "반드시", "영구", "치료"],
        "ru": ["гарантированно", "навсегда", "вылечит"],
        "de": ["garantiert", "für immer", "heilt"],
        "fr": ["garanti", "pour toujours", "guérit"],
        "es": ["garantizado", "para siempre", "cura"],
        "pt": ["garantido", "para sempre", "cura"],
        "it": ["garantito", "per sempre", "cura"],
        "th": ["รับประกัน", "ตลอดไป", "รักษา"],
        "vi": ["bảo hành", "vĩnh viễn", "chữa khỏi"],
        "id": ["dijamin", "selamanya", "menyembuhkan"],
        "ms": ["dijamin", "selamanya", "menyembuhkan"],
        "ar": ["مضمون", "للأبد", "يشفي"],
        "fil": ["garantisado", "habang-buhay", "gumagaling"],
        "suggest": "改成事实描述，如「支持 7 天无理由」「按平台规则售后」",
    },
    "health": {
        "label": "功效与医疗宣称",
        "level": "block",
        "zh": ["治疗", "消炎", "杀菌", "抗癌", "降血压", "降血糖", "减肥", "瘦身", "祛斑", "生发", "无副作用",
               "药效", "处方", "医用", "祛痘印", "修复受损"],
        "en": ["cure", "treat", "antibacterial", "anti-cancer", "lose weight", "whiten", "no side effects", "medical grade"],
        "ja": ["治療", "殺菌", "副作用なし", "痩せる"],
        "ko": ["치료", "살균", "부작용 없음", "다이어트"],
        "ru": ["лечит", "антибактериальный", "без побочных"],
        "de": ["heilt", "antibakteriell", "ohne nebenwirkungen"],
        "fr": ["guérit", "antibactérien", "sans effet secondaire"],
        "es": ["cura", "antibacteriano", "sin efectos secundarios"],
        "pt": ["cura", "antibacteriano", "sem efeitos colaterais"],
        "it": ["cura", "antibatterico", "senza effetti collaterali"],
        "th": ["รักษา", "ฆ่าเชื้อ", "ไม่มีผลข้างเคียง"],
        "vi": ["chữa bệnh", "diệt khuẩn", "không tác dụng phụ"],
        "id": ["menyembuhkan", "antibakteri", "tanpa efek samping"],
        "ms": ["menyembuhkan", "antibakteria", "tanpa kesan sampingan"],
        "ar": ["علاج", "مضاد للبكتيريا", "بدون آثار جانبية"],
        "fil": ["gumagaling", "antibacterial", "walang side effect"],
        "suggest": "化妆品/食品不要宣称疗效；改用「使用感」「肤感」「口味」等描述",
    },
    "price": {
        "label": "价格与促销表述",
        "level": "warn",
        "zh": ["原价", "划线价", "跳楼价", "血亏", "清仓", "亏本", "成本价", "秒杀全网", "限时秒杀", "仅此一天",
               "最后一天", "疯抢", "抢完不补", "全网比价", "限时", "特惠", "秒杀", "专场特价", "史低"],
        "en": ["original price", "clearance", "at cost", "last day only", "while stocks last", "price match",
               "limited time", "limited-time", "flash sale"],
        "ja": ["定価", "在庫処分", "原価", "本日限り"],
        "ko": ["정가", "재고 정리", "원가", "오늘만"],
        "ru": ["старая цена", "распродажа", "по себестоимости"],
        "de": ["originalpreis", "ausverkauf", "zum selbstkostenpreis"],
        "fr": ["prix d'origine", "liquidation", "prix coûtant"],
        "es": ["precio original", "liquidación", "a precio de coste"],
        "pt": ["preço original", "liquidação", "a preço de custo"],
        "it": ["prezzo originale", "liquidazione", "a prezzo di costo"],
        "th": ["ราคาเดิม", "ลดล้างสต็อก", "ราคาทุน"],
        "vi": ["giá gốc", "xả hàng", "giá vốn"],
        "id": ["harga asli", "obral", "harga modal"],
        "ms": ["harga asal", "jualan murah", "harga kos"],
        "ar": ["السعر الأصلي", "تصفية", "بسعر التكلفة"],
        "fil": ["original price", "clearance", "presyong puhunan"],
        "suggest": "划线价要有真实依据并保留记录；「限时/最后一天」要和实际活动一致",
    },
    "induce": {
        "label": "诱导与稀缺话术",
        "level": "warn",
        "zh": ["仅剩", "最后 3 件", "马上涨价", "错过再无", "不买就亏", "闭眼入", "必须买", "全网断货"],
        "en": ["only 3 left", "price goes up", "don't miss", "must buy", "sold out everywhere"],
        "ja": ["残りわずか", "値上げ", "買わないと損"],
        "ko": ["얼마 안 남음", "곧 인상", "안 사면 손해"],
        "ru": ["осталось мало", "скоро подорожает"],
        "de": ["nur noch wenige", "preis steigt"],
        "fr": ["plus que quelques", "le prix augmente"],
        "es": ["quedan pocas", "el precio sube"],
        "pt": ["restam poucas", "o preço vai subir"],
        "it": ["ne restano pochi", "il prezzo sale"],
        "th": ["เหลือน้อย", "ราคาจะขึ้น"],
        "vi": ["còn ít", "sắp tăng giá"],
        "id": ["tersisa sedikit", "harga akan naik"],
        "ms": ["tinggal sedikit", "harga akan naik"],
        "ar": ["بقي القليل", "سيرتفع السعر"],
        "fil": ["kaunti na lang", "tataas ang presyo"],
        "suggest": "库存与涨价要与实际一致，避免制造焦虑式话术",
    },
    "minor": {
        "label": "未成年人相关",
        "level": "warn",
        "zh": ["儿童专用", "婴儿可用", "孕妇可用", "宝宝必备", "学生党"],
        "en": ["baby safe", "for kids", "kids essential"],
        "ja": ["子ども用", "赤ちゃんに"],
        "ko": ["아기용", "어린이용"],
        "ru": ["для детей", "для малышей"],
        "de": ["für kinder", "babygeeignet"],
        "fr": ["pour enfants", "pour bébé"],
        "es": ["para niños", "para bebés"],
        "pt": ["para crianças", "para bebês"],
        "it": ["per bambini", "per neonati"],
        "th": ["สำหรับเด็ก", "สำหรับทารก"],
        "vi": ["cho trẻ em", "cho em bé"],
        "id": ["untuk anak", "untuk bayi"],
        "ms": ["untuk kanak-kanak", "untuk bayi"],
        "ar": ["للأطفال", "للرضع"],
        "fil": ["para sa bata", "para sa sanggol"],
        "suggest": "涉及儿童/婴幼产品需有相应资质与检测报告，文案不要替代资质",
    },
}

LEVEL_ORDER = {"block": 0, "warn": 1, "info": 2}


def _terms(rule, lang):
    base = list(rule.get("zh", []))
    if lang.startswith("zh"):
        return base
    extra = rule.get(lang) or rule.get(lang.split("-")[0]) or rule.get("en", [])
    return list(extra) + base[:0]


def check_text(text, lang):
    """返回命中列表 [{rule,label,level,term,suggest}]"""
    t = (text or "")
    tl = t.lower()
    hits = []
    for key, rule in RULES.items():
        for term in _terms(rule, lang):
            if not term:
                continue
            if term.isascii():
                if term.lower() in tl:
                    hits.append({"rule": key, "label": rule["label"], "level": rule["level"],
                                 "term": term, "suggest": rule["suggest"]})
            elif term in t:
                hits.append({"rule": key, "label": rule["label"], "level": rule["level"],
                             "term": term, "suggest": rule["suggest"]})
    return hits


def check_all(texts, lang):
    findings = []
    for field, label in (("title", "横幅标题"), ("subtitle", "横幅副标题"),
                         ("price_label", "价格标签"), ("promo_title", "宣传卡标题"), ("promo_sub", "宣传卡副标题")):
        val = texts.get(field) or ""
        for h in check_text(val, lang):
            h.update({"field": field, "field_label": label, "text": val})
            findings.append(h)
    findings.sort(key=lambda x: (LEVEL_ORDER.get(x["level"], 9), x["field"]))
    summary = {"block": sum(1 for f in findings if f["level"] == "block"),
               "warn": sum(1 for f in findings if f["level"] == "warn")}
    return {"ok": not findings, "summary": summary, "findings": findings}


import re as _re

CJK = _re.compile(r"[\u4e00-\u9fff]")
KANA = _re.compile(r"[\u3040-\u30ff]")
HANGUL = _re.compile(r"[\uac00-\ud7af]")
THAI = _re.compile(r"[\u0e00-\u0e7f]")
ARABIC = _re.compile(r"[\u0600-\u06ff]")
CYRILLIC = _re.compile(r"[\u0400-\u04ff]")


def script_issue(text, lang):
    """检查文案的书写系统是否和所选语言一致（防止中文文案配外语贴片）。"""
    if not text:
        return None
    has = {
        "cjk": bool(CJK.search(text)), "kana": bool(KANA.search(text)),
        "hangul": bool(HANGUL.search(text)), "thai": bool(THAI.search(text)),
        "arabic": bool(ARABIC.search(text)), "cyrillic": bool(CYRILLIC.search(text)),
    }
    allow = {
        "zh": {"cjk"}, "zh-TW": {"cjk"}, "ja": {"cjk", "kana"}, "ko": {"hangul"},
        "th": {"thai"}, "ar": {"arabic"}, "ru": {"cyrillic"},
    }.get(lang, set())          # 其余拉丁语系：不允许上述任何字符
    for k, v in has.items():
        if v and k not in allow:
            return f"出现{'日文假名' if k=='kana' else '中文字符' if k=='cjk' else '韩文' if k=='hangul' else '泰文' if k=='thai' else '阿拉伯文' if k=='arabic' else '西里尔字母'}，与所选语言不一致"
    return None


def gate(texts, lang):
    """硬性合规闸门：block 级命中或语言不一致时拒绝生成。"""
    rep = check_all(texts, lang)
    problems = [{"level": "block", "field": f["field_label"], "term": f["term"],
                 "label": f["label"], "suggest": f["suggest"]} for f in rep["findings"] if f["level"] == "block"]
    for field, lab in (("title", "横幅标题"), ("subtitle", "横幅副标题"), ("promo_title", "宣传卡标题"),
                       ("price_label", "价格标签")):
        msg = script_issue(texts.get(field, ""), lang)
        if msg:
            problems.append({"level": "block", "field": lab, "term": texts.get(field, ""),
                             "label": "语言不一致", "suggest": msg + "，请改用该语言文案或留空使用默认值"})
    return {"ok": not problems, "problems": problems, "report": rep}
