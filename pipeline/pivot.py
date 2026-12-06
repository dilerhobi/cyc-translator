"""İngilizce dışı kaynağı (ör. Rusça web sayfası) önce standart İngilizce kalıp metnine çevirir; ardından normal hat (sözlük, kurallar, denetimler) çalışır.
Böylece çeviride kaynak dil kısaltması/sözcüğü kalamaz ve İngilizce PDF'lerle aynı kalite kontrolünden geçilir."""
import re, hashlib
from pathlib import Path
from .chunk import chunk_text
from .translate import number_diff

ROOT = Path(__file__).resolve().parent.parent
LANG_NAMES = {"ru": "Russian", "uk": "Ukrainian", "de": "German", "fr": "French", "es": "Spanish", "it": "Italian", "nl": "Dutch",
              "pl": "Polish", "pt": "Portuguese", "sv": "Swedish", "da": "Danish", "no": "Norwegian", "fi": "Finnish", "cs": "Czech"}
ABBR_HEAD = re.compile(r"(?im)^(?:сокращени\w*|условные обозначени\w*|abbreviations?|abkürzungen|abréviations|abreviaturas|afkortingen|skróty|zkratky)\b.*$")

def own_abbreviations(text, limit=3500):
    """Sayfanın kendi kısaltma listesi: tanım bir yerde, kullanım her parçada olduğu için her isteme eklenir."""
    m = ABBR_HEAD.search(text)
    return text[m.start():m.start() + limit] if m else ""

def system_prompt(lang):
    terms = ROOT / "domain" / f"terms_{lang}.md"
    return (ROOT / "prompts" / "to_english.md").read_text(encoding="utf-8").replace("{{LANG}}", LANG_NAMES.get(lang, lang)) \
        .replace("{{TERMS}}", terms.read_text(encoding="utf-8") if terms.exists() else "(no glossary: use your knowledge of standard knitting/crochet terminology)")

def _clean(raw):
    raw = re.sub(r"^```(?:markdown|md|text)?\s*\n", "", raw.strip())
    return re.sub(r"\n```\s*$", "", raw).strip()

def to_english(text, lang, llm, cache_dir, log=print, attempts=3):
    """Metni parça parça İngilizceye çevirir. Her parçada sayılar kaynakla karşılaştırılır; fark varsa bir kez düzeltme istenir.
    Döner: (ingilizce_metin, uyarılar)."""
    cache_dir = Path(cache_dir); cache_dir.mkdir(parents=True, exist_ok=True)
    system = system_prompt(lang)
    abbr = own_abbreviations(text)
    chunks = chunk_text(text, 3500)
    out, warns = [], []
    for i, ch in enumerate(chunks, start=1):
        user = (f"PAGE'S OWN ABBREVIATIONS (for understanding only; do not output):\n{abbr or '(none)'}\n\n"
                f"TEXT TO CONVERT (part {i}/{len(chunks)}):\n{ch}")
        cf = cache_dir / ("pivot_" + hashlib.sha1((llm.fingerprint + system + user).encode()).hexdigest() + ".txt")
        if cf.exists():
            en = cf.read_text(encoding="utf-8")
        else:
            en = None
            for a in range(attempts):
                try:
                    log(f"  İngilizceye çeviri: parça {i}/{len(chunks)}" + (f" (deneme {a + 1})" if a else "") + "…")
                    cand = _clean(llm.complete(system, user))
                    if len(cand) < 0.3 * len(ch):
                        raise RuntimeError("çok kısa yanıt")
                    miss, extra = number_diff(ch, cand)
                    if (miss or extra) and a < attempts - 1:       # sayı farkı: farkı bildirip yeniden iste
                        user_fb = user + (f"\n\nYOUR PREVIOUS ATTEMPT HAD NUMBER DIFFERENCES. Missing from your output: {', '.join(miss) or '-'}. "
                                          f"Numbers not in the source: {', '.join(extra) or '-'}. Redo the whole part, keeping every number exactly.")
                        cand2 = _clean(llm.complete(system, user_fb))
                        m2, e2 = number_diff(ch, cand2)
                        if len(m2) + len(e2) < len(miss) + len(extra):
                            cand, miss, extra = cand2, m2, e2
                    en = cand
                    break
                except Exception as e:  # noqa
                    log(f"  parça {i}: deneme {a + 1} başarısız: {e}")
            if en is None:
                raise RuntimeError(f"parça {i} İngilizceye çevrilemedi")
            cf.write_text(en, encoding="utf-8")
        miss, extra = number_diff(ch, en)
        if miss or extra:
            warns.append(f"parça {i}: kaynakla İngilizce arasında sayı farkı (eksik {miss}, fazla {extra})")
        out.append(en)
    return "\n\n".join(out).strip() + "\n", warns
