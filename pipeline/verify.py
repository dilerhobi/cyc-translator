"""İkinci okuma: kaynak ve çeviriyi karşılaştırıp ANLAM sapmalarını (yön, işlem türü, sıra, eksik/fazla adım…) bulur.
Çeviriyi yapan modelden FARKLI bir model kullanılması önerilir (kör noktalar bağıntılı olmasın)."""
import json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def clean_translation(md):
    """Doğrulayıcıya gidecek çeviri: görsel işaretleri ve html atılır."""
    md = re.sub(r"\[\[IMG:[^\]]*\]\]", "", md)
    md = re.sub(r"!\[\]\([^)]*\)(\{[^}]*\})?", "", md)
    md = re.sub(r"<[^>]+>", "", md)
    return re.sub(r"\n{3,}", "\n\n", md).strip()

def parse_findings(raw):
    raw = raw.strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)
    a, b = raw.find("["), raw.rfind("]")
    if a < 0 or b < a:
        return []
    try:
        data = json.loads(raw[a:b + 1])
    except json.JSONDecodeError:
        return []
    out = []
    for d in data if isinstance(data, list) else []:
        if isinstance(d, dict) and d.get("tr"):
            out.append({"tr": str(d.get("tr", "")), "kaynak": str(d.get("kaynak", "")), "sorun": str(d.get("sorun", "")),
                        "ciddiyet": str(d.get("ciddiyet", "orta")).lower()})
    return out

def _key(f):
    return re.sub(r"[\W_]+", "", f["tr"].lower())[:60]

def verify(source, translation, llm, passes=2):
    """Birden çok geçişin birleşimi: model her geçişte farklı bulguları kaçırabiliyor (ve ara sıra boş yanıt dönüyor).
    Boş/çözümlenemeyen yanıt tekrar denenir. Döner: (bulgular, ham yanıtlar)."""
    system = (ROOT / "prompts" / "verify.md").read_text(encoding="utf-8")
    user = f"KAYNAK:\n\"\"\"\n{source.strip()}\n\"\"\"\n\nÇEVİRİ:\n\"\"\"\n{clean_translation(translation)}\n\"\"\"\n\nFarkları JSON dizisi olarak ver."
    found, raws = {}, []
    for _ in range(passes):
        raw = ""
        for attempt in range(2):
            raw = llm.complete(system, user)
            if raw.strip() and "[" in raw:
                break
        raws.append(raw)
        for f in parse_findings(raw):
            found.setdefault(_key(f), f)
    return list(found.values()), "\n=====\n".join(raws)
