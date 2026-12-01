"""多语言文案 + 币种 + 字体（覆盖汉语、东亚、东南亚、英语、俄语及欧洲/中东语种）。"""
import sticker_fonts

F_SC = sticker_fonts.script_font("cjk")[0]
F_KR = sticker_fonts.script_font("korean")[0]
F_TH = sticker_fonts.script_font("thai")[0]
F_KM = sticker_fonts.script_font("khmer")[0]
F_MY = sticker_fonts.script_font("myanmar")[0]
F_LO = sticker_fonts.script_font("lao")[0]
F_AR = "/home/algoteam/.fonts/NotoSansArabic-Bold.ttf"
F_LAT = sticker_fonts.script_font("latin")[0]

# code: (名称, 字体, 币种, 标题, 副标题, 价格标签, 宣传卡标题, 宣传卡副标题)
LANGS = {
 "zh": ("中文", F_SC, "¥", "本场直播", "详情见商品页", "到手价", "售后说明", "按平台规则处理"),
 "zh-TW": ("繁體中文", F_SC, "NT$", "本場直播", "詳情見商品頁", "到手價", "售後說明", "依平台規則處理"),
 "en": ("English", F_LAT, "$", "LIVE NOW", "Details in listing", "Price", "Returns", "Per platform policy"),
 "sg": ("Singapore (EN/ZH)", F_LAT, "S$", "SG LIVE NOW", "Details in listing", "Price", "Returns", "Per platform policy"),
 "vi": ("Tiếng Việt", F_LAT, "₫", "ĐANG LIVE", "Chi tiết ở trang sản phẩm", "Giá", "Đổi trả", "Theo chính sách sàn"),
 "th": ("ไทย", F_TH, "฿", "ไลฟ์สดตอนนี้", "รายละเอียดในหน้าสินค้า", "ราคา", "การคืนสินค้า", "ตามนโยบายแพลตฟอร์ม"),
 "ms": ("Bahasa Melayu", F_LAT, "RM", "LIVE SEKARANG", "Butiran di halaman produk", "Harga", "Pemulangan", "Mengikut dasar platform"),
 "id": ("Bahasa Indonesia", F_LAT, "Rp", "LIVE SEKARANG", "Detail di halaman produk", "Harga", "Pengembalian", "Sesuai kebijakan platform"),
 "fil": ("Filipino / Taglish", F_LAT, "₱", "LIVE NGAYON", "Detalye sa listing", "Presyo", "Return", "Ayon sa patakaran ng platform"),
 "km": ("ភាសាខ្មែរ", F_KM, "៛", "កំពុងផ្សាយផ្ទាល់", "ព័ត៌មានលម្អិតក្នុងទំព័រផលិតផល", "តម្លៃ", "ការប្តូរទំនិញ", "តាមគោលការណ៍វេទិកា"),
 "my": ("မြန်မာ", F_MY, "Ks", "တိုက်ရိုက်ထုတ်လွှင့်နေသည်", "အသေးစိတ်ကို ကုန်ပစ္စည်းစာမျက်နှာတွင်ကြည့်ပါ", "ဈေးနှုန်း", "ပြန်လည်ပေးပို့မှု", "ပလက်ဖောင်းစည်းမျဉ်းအတိုင်း"),
 "lo": ("ລາວ", F_LO, "₭", "ກຳລັງໄລຟ໌ສົດ", "ລາຍລະອຽດໃນໜ້າສິນຄ້າ", "ລາຄາ", "ການຄືນສິນຄ້າ", "ຕາມນະໂຍບາຍແພລດຟອມ"),
 "ja": ("日本語", F_SC, "¥", "ライブ配信中", "詳細は商品ページ", "価格", "返品について", "各プラットフォームの規定による"),
 "ko": ("한국어", F_KR, "₩", "라이브 방송 중", "상세는 상품 페이지", "가격", "반품 안내", "플랫폼 규정에 따름"),
 "ru": ("Русский", F_LAT, "₽", "ПРЯМОЙ ЭФИР", "Подробности в карточке", "Цена", "Возврат", "По правилам площадки"),
 "de": ("Deutsch", F_LAT, "€", "LIVE JETZT", "Details im Angebot", "Preis", "Rückgabe", "Nach Plattformregeln"),
 "it": ("Italiano", F_LAT, "€", "LIVE ORA", "Dettagli nell'annuncio", "Prezzo", "Resi", "Secondo le regole della piattaforma"),
 "ar": ("العربية", F_AR, "د.إ", "بث مباشر الآن", "التفاصيل في الصفحة", "السعر", "الإرجاع", "حسب سياسة المنصة"),
 "fr": ("Français", F_LAT, "€", "EN DIRECT", "Détails sur la fiche", "Prix", "Retours", "Selon la politique de la plateforme"),
 "pt": ("Português", F_LAT, "€", "AO VIVO", "Detalhes na página", "Preço", "Devoluções", "Conforme política da plataforma"),
 "es": ("Español", F_LAT, "€", "EN VIVO", "Detalles en la ficha", "Precio", "Devoluciones", "Según política de la plataforma"),
}


PRICE_NA = {
 "fil": "Presyo sa listing", "en": "Price in listing", "sg": "Price in listing", "zh": "价格见商品页", "zh-TW": "價格見商品頁",
 "ja": "価格は商品ページ", "ko": "가격은 상품 페이지", "ru": "Цена в карточке", "de": "Preis im Angebot",
 "it": "Prezzo nell'annuncio", "ar": "السعر في الصفحة", "th": "ราคาในหน้าสินค้า", "vi": "Giá ở trang sản phẩm",
 "id": "Harga di halaman", "ms": "Harga di halaman", "km": "តម្លៃក្នុងទំព័រផលិតផល", "my": "ဈေးနှုန်းကို စာမျက်နှာတွင်ကြည့်ပါ",
 "lo": "ລາຄາໃນໜ້າສິນຄ້າ", "fr": "Prix sur la fiche", "pt": "Preço na página", "es": "Precio en la ficha",
}


def info(code):
    return LANGS.get(code) or LANGS["zh"]


# 文案生成失败时的兜底宣传卡标题（合规、与商品相关）
DETAILS = {
    "fil": "Detalye ng produkto", "en": "Product details", "sg": "Product details", "zh": "商品详情",
    "zh-TW": "商品詳情", "ja": "商品の詳細", "ko": "상품 상세", "ru": "О товаре", "de": "Produktdetails",
    "it": "Dettagli prodotto", "ar": "تفاصيل المنتج", "th": "รายละเอียดสินค้า", "vi": "Chi tiết sản phẩm",
    "id": "Detail produk", "ms": "Butiran produk", "km": "ព័ត៌មានលម្អិតផលិតផល", "my": "ကုန်ပစ္စည်းအသေးစိတ်",
    "lo": "ລາຍລະອຽດສິນຄ້າ", "fr": "Détails du produit", "pt": "Detalhes do produto", "es": "Detalles del producto",
}


def _with_currency(price, cur):
    p = (price or "").strip()
    if not p:
        return ""
    if any(ch in p for ch in "¥$€₱£₩฿₹₫₽៛₭"):
        return p
    return (cur or "") + p


def texts(code, title=None, subtitle=None, price=None, promo_title=None):
    name, font, cur, t, s, pl, pt, ps = info(code)
    # 没填价格就不写价格相关的内容（不再塞「价格见详情」这类占位）
    price = (price or "").strip()
    return {
        "title": title or t,
        "subtitle": subtitle or s,
        "price": _with_currency(price, cur),
        "price_label": pl,
        "promo_title": promo_title or pt,
        "promo_sub": ps,
        "currency": cur,
        "font": font,
        "rtl": code == "ar",
    }
