"""Görsellerin (çizim/kroki/şema) içindeki yazıları görsel destekli LLM ile okuyup Türkçeleştirir.

Çıktı, görselin hemen altına eklenen küçük bir tablodur. Ölçülerdeki inç → cm dönüşümünü LLM değil
`preprocess.to_cm` yapar. Aynı yazı birden çok görselde geçiyorsa (ör. şema anahtarları) yalnızca ilkinde gösterilir.
"""
import re, hashlib
from pathlib import Path
from .preprocess import to_cm

ROOT = Path(__file__).resolve().parent.parent

def _system(cfg, glossary=None, craft="knit"):
    dec = (ROOT / "domain" / "glossary_decisions.md").read_text(encoding="utf-8")
    terms = ""
    if glossary:
        rows = [f"- {t['abbr']} = {t['tr'][:110]}" for t in glossary.terms if t["kind"] in (craft, "general")]
        terms = "\n\nKISALTMA SÖZLÜĞÜ ({}): görselde bu kısaltmalar geçerse TÜRKÇE sütununda bu karşılıkları kullan, kendi tahminini yazma:\n".format(craft) + "\n".join(rows)
    return (ROOT / "prompts" / "image_text.md").read_text(encoding="utf-8").replace("{{DECISIONS}}", dec) + terms

def _rows(raw):
    rows = []
    for ln in raw.splitlines():
        if "|||" not in ln:
            continue
        a, b = [x.strip().strip("`") for x in ln.split("|||", 1)]
        has_words = bool(re.search(r"[A-Za-zÇĞİÖŞÜçğıöşü]{2,}", re.sub(r"\b(?:in|cm)\b", "", a)))
        has_meas = bool(re.search(r"[”“\"″]|\d\s?in\b|cm", a))
        if not a or not (has_words or has_meas):
            continue   # yalın numara/sıra numarası
        cm, _ = to_cm(a)
        if cm != a:                       # ölçü etiketi: cm karşılığını deterministik ekle
            b = f"{b}: **{cm}**" if b and b.lower() != a.lower() else f"**{cm}**"
        rows.append((a, b))
    return rows

def read_image_texts(manifest, out_dir, llm, cfg, log=print, glossary=None, craft="knit"):
    """manifest['images'][i]['text_md'] alanlarını doldurur (tablo Markdown'ı ya da boş)."""
    mode = cfg.get("image_text", "diagrams")
    if mode == "off":
        return
    if not getattr(llm, "supports_images", False):
        log("  görsel yazıları atlandı: sağlayıcı görsel desteklemiyor")
        return
    cache = Path(out_dir) / ".cache"
    cache.mkdir(exist_ok=True)
    system = _system(cfg, glossary, craft)
    seen = set()
    todo = [im for im in manifest["images"] if not (mode == "diagrams" and im.get("kind") != "diagram")]
    for k, im in enumerate(todo, start=1):
        path = (Path(out_dir) / im["file"]).resolve()
        key = hashlib.sha1((llm.fingerprint + system).encode() + path.read_bytes()).hexdigest()
        cf = cache / f"img_{key}.txt"
        if cf.exists():
            raw = cf.read_text(encoding="utf-8")
        else:
            try:
                log(f"  görsel {k}/{len(todo)} okunuyor…")
                raw = llm.complete(system, "Görseldeki yazıları kurallara göre listele.", images=[str(path)])
            except Exception as e:  # noqa
                log(f"  {im['id']}: görsel yazısı okunamadı: {e}")
                continue
            cf.write_text(raw, encoding="utf-8")
        rows = []
        for a, b in _rows(raw):
            k = a.lower()
            if k in seen:
                continue
            seen.add(k)
            rows.append((a, b))
        if rows:
            esc = lambda t: t.replace("|", "\\|")
            im["text_md"] = ("**Görseldeki yazılar**\n\n| Görseldeki yazı | Türkçesi |\n|---|---|\n" +
                             "\n".join(f"| {esc(a)} | {esc(b)} |" for a, b in rows))
            log(f"  {im['id']}: {len(rows)} görsel yazısı")
