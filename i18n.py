"""17 种语言的文案 + 币种 + 字体。"""
F_SC = "/home/algoteam/.fonts/NotoSansSC-Bold.otf"
F_KR = "/home/algoteam/.fonts/NotoSansKR-Bold.ttf"
F_TH = "/home/algoteam/.fonts/NotoSansThai-Bold.ttf"
F_AR = "/home/algoteam/.fonts/NotoSansArabic-Bold.ttf"
F_LAT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

# code: (名称, 字体, 币种, 标题, 副标题, 价格标签, 宣传卡标题, 宣传卡副标题)
LANGS = {
 "fil": ("Filipino / Taglish", F_LAT, "₱", "LIVE NGAYON", "Detalye sa listing", "Presyo", "Return", "Ayon sa patakaran ng platform"),
 "en": ("English", F_LAT, "$", "LIVE NOW", "Details in listing", "Price", "Returns", "Per platform policy"),
 "zh": ("中文", F_SC, "¥", "本场直播", "详情见商品页", "到手价", "售后说明", "按平台规则处理"),
 "zh-TW": ("繁體中文", F_SC, "NT$", "本場直播", "詳情見商品頁", "到手價", "售後說明", "依平台規則處理"),
 "ja": ("日本語", F_SC, "¥", "ライブ配信中", "詳細は商品ページ", "価格", "返品について", "各プラットフォームの規定による"),
 "ko": ("한국어", F_KR, "₩", "라이브 방송 중", "상세는 상품 페이지", "가격", "반품 안내", "플랫폼 규정에 따름"),
 "ru": ("Русский", F_SC, "₽", "ПРЯМОЙ ЭФИР", "Подробности в карточке", "Цена", "Возврат", "По правилам площадки"),
 "de": ("Deutsch", F_LAT, "€", "LIVE JETZT", "Details im Angebot", "Preis", "Rückgabe", "Nach Plattformregeln"),
 "it": ("Italiano", F_LAT, "€", "LIVE ORA", "Dettagli nell'annuncio", "Prezzo", "Resi", "Secondo le regole della piattaforma"),
 "ar": ("العربية", F_AR, "د.إ", "بث مباشر الآن", "التفاصيل في الصفحة", "السعر", "الإرجاع", "حسب سياسة المنصة"),
 "th": ("ไทย", F_TH, "฿", "ไลฟ์สดตอนนี้", "รายละเอียดในหน้าสินค้า", "ราคา", "การคืนสินค้า", "ตามนโยบายแพลตฟอร์ม"),
 "vi": ("Tiếng Việt", F_LAT, "đ", "ĐANG LIVE", "Chi tiết ở trang sản phẩm", "Giá", "Đổi trả", "Theo chính sách sàn"),
 "id": ("Bahasa Indonesia", F_LAT, "Rp", "LIVE SEKARANG", "Detail di halaman produk", "Harga", "Pengembalian", "Sesuai kebijakan platform"),
 "ms": ("Bahasa Melayu", F_LAT, "RM", "LIVE SEKARANG", "Butiran di halaman produk", "Harga", "Pemulangan", "Mengikut dasar platform"),
 "fr": ("Français", F_LAT, "€", "EN DIRECT", "Détails sur la fiche", "Prix", "Retours", "Selon la politique de la plateforme"),
 "pt": ("Português", F_LAT, "€", "AO VIVO", "Detalhes na página", "Preço", "Devoluções", "Conforme política da plataforma"),
 "es": ("Español", F_LAT, "€", "EN VIVO", "Detalles en la ficha", "Precio", "Devoluciones", "Según política de la plataforma"),
}


PRICE_NA = {
 "fil": "Presyo sa listing", "en": "Price in listing", "zh": "价格见商品页", "zh-TW": "價格見商品頁",
 "ja": "価格は商品ページ", "ko": "가격은 상품 페이지", "ru": "Цена в карточке", "de": "Preis im Angebot",
 "it": "Prezzo nell'annuncio", "ar": "السعر في الصفحة", "th": "ราคาในหน้าสินค้า", "vi": "Giá ở trang sản phẩm",
 "id": "Harga di halaman", "ms": "Harga di halaman", "fr": "Prix sur la fiche", "pt": "Preço na página",
 "es": "Precio en la ficha",
}


def info(code):
    return LANGS.get(code) or LANGS["zh"]


# 文案生成失败时的兜底宣传卡标题（合规、与商品相关）
DETAILS = {
    "fil": "Detalye ng produkto", "en": "Product details", "zh": "商品详情",
    "zh-TW": "商品詳情", "ja": "商品の詳細", "ko": "상품 상세",
    "ru": "О товаре", "de": "Produktdetails", "it": "Dettagli prodotto",
    "ar": "تفاصيل المنتج", "th": "รายละเอียดสินค้า", "vi": "Chi tiết sản phẩm",
    "id": "Detail produk", "ms": "Butiran produk", "fr": "Détails du produit",
    "pt": "Detalhes do produto", "es": "Detalles del producto",
}


def _with_currency(price, cur):
    p = (price or "").strip()
    if not p:
        return ""
    if any(ch in p for ch in "¥$€₱£₩฿₹"):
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
