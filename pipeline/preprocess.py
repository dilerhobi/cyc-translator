"""Çeviriden ÖNCE uygulanan deterministik düzeltmeler (LLM'e bırakılmaz):

* inç → cm (en yakın tam sayı, yarım yukarı), yarda → m
* "124 cm / 48½ in." gibi çift birimli yazımda yalnızca cm bırakılır
* `*` karakteri `\\*` yapılır (Markdown'da italik sanılmasın)
* "APPENDIX … ABBREVIATIONS" gibi standart ek tabloları kesilir
"""
import re, math

FR = {"½": ".5", "¼": ".25", "¾": ".75"}
NUM = r"(?:\d+(?:[.,]\d+)?\s?[½¼¾]?|[½¼¾])"
INCH_UNIT = r"(?:[”“\"″]|\s?inch(?:es)?\b|\s?in\b\.?(?!\s+[a-z]))"

def _val(s):
    s = s.strip()
    frac = 0.0
    for k, v in FR.items():
        if k in s:
            s = s.replace(k, "")
            frac = float(v)
    s = s.replace(",", ".").replace(" ", "")
    return (float(s) if s else 0.0) + frac

def inch_to_cm(x):
    return int(math.floor(x * 2.54 + 0.5))

def to_cm(text, log=None):
    log = log if log is not None else []

    # 1) "124 cm / 48½ in." → "124 cm"
    dual = re.compile(r"(?<=cm)\s*/\s*[\d½¼¾.,()x× ]+?\s*" + INCH_UNIT)
    text = dual.sub("", text)

    # 2) "4” [10 cm]" → "10 cm"
    br = re.compile(r"\d+(?:[.,]\d+)?\s*[”\"″]\s*[\[(]\s*(\d+(?:[.,]\d+)?)\s*cm\s*[\])]")
    text = br.sub(lambda m: m.group(1) + " cm", text)

    # 3) yarda [metre] → metre
    yd = re.compile(r"\d+\s*(?:yards?|yd)\s*[\[(]\s*(\d+)\s*(?:meters?|metres?|m)\s*[\])]", re.I)
    text = yd.sub(lambda m: m.group(1) + " m", text)

    # 4) "40 (44, 48)”" ya da "10”" → cm
    series = re.compile(r"(?P<a>" + NUM + r")(?P<rest>\s*\((?:" + NUM + r")(?:\s*,\s*(?:" + NUM + r"))*\))?\s*" + INCH_UNIT)
    def repl(m):
        orig = m.group(0)
        a = inch_to_cm(_val(m.group("a")))
        rest = m.group("rest")
        if rest:
            nums = re.findall(NUM, rest)
            conv = ", ".join(str(inch_to_cm(_val(n))) for n in nums)
            new = f"{a} ({conv}) cm"
        else:
            new = f"{a} cm"
        log.append((orig, new))
        return new
    text = series.sub(repl, text)
    return text, log

def ru_units(text):
    """Rusça sayfalarda ölçü çift yazılır: "(28, 32) дюймов / (71, 81.5) см" ve '6-8" (15-20.5 см)': inç tarafı atılır, cm kalır.
    Yalnız inç verilmiş değerler ("5 дюймов") mevcut inç→cm kuralıyla çevrilir."""
    num = r"[\d.,½¼¾\-–()\[\]{}\s]+"
    text = re.sub(r"(?<![\w])" + num + r"(?:дюйм\w*|[”“\"″])\s*/\s*(?=" + num + r"(?:см|cm)\b)", " ", text)     # "… дюймов / … см"
    text = re.sub(r"\d+(?:[.,]\d+)?(?:\s?[-–]\s?\d+(?:[.,]\d+)?)?\s*[”“\"″]\s*\(\s*([\d.,\-–\s]+?)\s*(?:см|cm)\s*\)", lambda m: m.group(1) + " cm", text)  # 6-8" (15-20.5 см)
    text = re.sub(r"(\d)\s*дюйм\w*", r'\1"', text)
    text = re.sub(r"(?<=[\d)\]])\s*см\b", " cm", text)
    return text

def escape_stars(text):
    return re.sub(r"(?<!\\)\*", r"\\*", text)

def strip_appendix(text):
    m = re.search(r"(?im)^\s*appendix\b.*abbreviation.*$", text)
    if m:
        return text[:m.start()].rstrip() + "\n", text[m.start():]
    return text, ""

def escape_hash_markers(text):
    """Kalıplardaki çapraz gönderme işaretleri (satır başında '#', '##', '###') Markdown başlığı sanılmasın:
    satır başındaki # dizisi `\\#` biçiminde kaçırılır (LLM'e de böyle gider)."""
    return re.sub(r"(?m)^(#{1,6})(?=\s|$)", lambda m: "\\#" * len(m.group(1)), text)

def preprocess(text):
    text, appendix = strip_appendix(text)
    text, log = to_cm(text)
    text = escape_stars(text)
    text = escape_hash_markers(text)
    return text, {"conversions": log, "appendix_removed_chars": len(appendix), "appendix": appendix}
