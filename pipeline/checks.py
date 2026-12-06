"""Çeviri sonrası deterministik denetimler. LLM'e güvenmeden hataları yakalar."""
import re, yaml
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NUM = re.compile(r"\d+(?:[.,]\d+)?")
SYMBOLS = "⊗§¤♦∇"
# Türkçe cümle içinde kısaltma yerine Türkçesi yazılması beklenen anahtarlar (korunması zorunlu değil)
TURKISHIZED = {"rep", "beg", "cont", "foll", "inc", "dec", "approx", "bet", "alt", "rem", "rnd", "tog", "st", "sts",
               "prev", "pat", "patt", "lp", "sp", "rs", "ws", "mc", "cc", "co", "bo", "m", "pm", "sm", "rm", "bor",
               "dk", "in", "cm", "g", "mm", "oz", "yd", "ndl", "cl", "ds", "inc1"}
EN_LEFTOVER = ("the", "and", "with", "until", "from", "then", "remain", "remaining", "stitches", "repeat",
               "around", "times", "each", "bottom", "continue", "knit", "purl")

UNKNOWN_TITLE = "Sözlükte olmayan kısaltma/terim"

def _clean_for_numbers(t):
    t = re.sub(r"(\d)\s?½", r"\1.5", t)
    t = re.sub(r"(\d)\s?¼", r"\1.25", t)
    t = re.sub(r"(\d)\s?¾", r"\1.75", t)
    t = re.sub(r"\[\[IMG:[^\]]*\]\]", " ", t)
    t = re.sub(r"!\[\]\([^)]*\)(\{[^}]*\})?", " ", t)
    t = re.sub(r"https?://\S+|\S+@\S+|www\.\S+", " ", t)
    return t

def numbers(t):
    return Counter(n.replace(",", ".") for n in NUM.findall(_clean_for_numbers(t)))

EN_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twice": 2}
TR_WORDS = {"iki": 2, "üç": 3, "dört": 4, "beş": 5, "yedi": 7, "sekiz": 8, "dokuz": 9, "on": 10}
SERIES = re.compile(r"\d+(?:[.,]\d+)?\s*\(\s*\d+(?:[.,]\d+)?(?:\s*,\s*\d+(?:[.,]\d+)?)*\s*\)(?:\s*\d+(?:[.,]\d+)?)?")

def _is_small(k):
    return "." not in k and float(k) <= 10

def split_numbers(t, words):
    """(büyük/ondalıklı sayılar: kesin, küçük sayılar 2-10: sözcük biçimleri dahil). 1 değerlendirmeye girmez
    (İngilizce 'a/one' ↔ Türkçe 'bir' belirsiz)."""
    c = numbers(t)
    big = Counter({k: v for k, v in c.items() if not _is_small(k)})
    small = Counter({k: v for k, v in c.items() if _is_small(k) and k != "1"})
    if words is TR_WORDS:   # "her iki yanında" = "on each side": sayı değil, deyim
        t = re.sub(r"(?i)\bher iki\b", "her", t)
        t = re.sub(r"(?i)\biki (yan\w*)", r"\1", t)     # "iki yanında" = "on both sides"
    for w in re.findall(r"(?<![\w-])[A-Za-zÇĞİÖŞÜçğıöşü]+(?![\w-])", t):   # "cast-on" içindeki "on" sayı değildir
        n = words.get(w.lower())
        if n and n != 1:
            small[str(n)] += 1
    return big, small

def norm_series(t):
    t = t.replace("**", "").replace(",", ".")
    return re.sub(r"\s+", " ", t)

def series_missing(src, body):
    """Kaynaktaki beden dizileri ('142 (152) 154', '2 (2, 3, 3, 3)') çeviride birebir geçmeli."""
    b = norm_series(body)
    return sorted({norm_series(m.group()).strip() for m in SERIES.finditer(_clean_for_numbers(src))
                   if norm_series(m.group()).strip() not in b})

# Açılımında kaynakta yazmayan küçük sayı doğuran kısaltmalar: "ssk" → "2 ilmeği düz örer gibi kaydır…"
IMPLIED = {"ssk": 2, "ssp": 2, "sssk": 3, "sssp": 3, "skp": 1, "sk2p": 1, "s2kp2": 1, "kfb": 1, "pfb": 1,
           "k1b": 1, "m1": 1, "m1r": 1, "m1l": 1, "m1p": 1, "psso": 1, "p2sso": 2}

def implied_numbers(src):
    c = Counter()
    for w in re.findall(r"(?<![\w-])[A-Za-z][A-Za-z0-9]*(?![\w-])", src):
        n = IMPLIED.get(w.lower())
        if n and n != 1:
            c[str(n)] += 1
    return c

_DEFINITION = re.compile(r"^\s*(?:[-*•]\s+)?[A-Za-z][A-Za-z0-9&\- ]{0,13}?\s+(?:=|—|–)\s")

def definition_prefix(ln):
    """'ch = zincir' gibi tanım satırlarının sol yanı (kısaltmanın kendisi) açılmamış sayılmaz. Döner: önek uzunluğu (yoksa 0)."""
    m = _DEFINITION.match(ln)
    return m.end() if m else 0

def bare_abbrevs(body, glossary, craft):
    """Talimat satırlarında parantez dışında kalmış (açılmamış) kısaltmalar → Counter."""
    bare = Counter()
    for ln in body.splitlines():
        if ln.lstrip().startswith(("|", "#", "[[IMG")):
            continue
        ln = ln[definition_prefix(ln):]
        ln = re.sub(r"\([^)]*\)", " ", ln)
        for tok in glossary.tokens(ln):
            key = glossary.lookup(tok)
            if not key or key.lower() in TURKISHIZED or craft not in {t["kind"] for t in glossary.by_key[key]}:
                continue
            bare[tok] += 1
    return bare

def number_report(src, body):
    """Ortak sayı karşılaştırması (hem çeviri sırasındaki düzeltme turu hem de son denetim kullanır).
    Döner: (kesin_eksik, kesin_fazla, küçük_eksik, küçük_fazla, beden_dizisi_eksik)"""
    sb, ss = split_numbers(src, EN_WORDS)
    tb, ts = split_numbers(body, TR_WORDS)
    return dict(sb - tb), dict(tb - sb), dict(ss - ts), dict(ts - ss - implied_numbers(src)), series_missing(src, body)

def forbidden():
    return yaml.safe_load((ROOT / "domain" / "forbidden.yaml").read_text(encoding="utf-8"))["forbidden"]

CYR = re.compile(r"[А-Яа-яЁё]+")

def run_checks(source_pre, body, results, glossary, craft, appendix=""):
    issues = []   # (seviye, başlık, ayrıntı)

    # 1) sayılar: büyük/ondalıklı sayılar ve beden dizileri kesin (HATA); küçük sayılar (2-10) sözcük biçimleri
    #    dahil karşılaştırılır, fark UYARI; "1" değerlendirilmez
    miss, extra, smiss, sextra, ser = number_report(source_pre, body)
    fmt = lambda d: ", ".join(f"{k}×{v}" for k, v in sorted(d.items(), key=lambda x: float(x[0])))
    if ser:
        issues.append(("HATA", "Beden/sayı dizileri çeviride birebir yok", "; ".join(ser)))
    if miss:
        issues.append(("HATA", "Kaynakta olup çeviride eksik olan sayılar (11 ve üzeri / ondalıklı)", fmt(miss)))
    if extra:
        issues.append(("UYARI", "Çeviride kaynakta olmayan sayılar (11 ve üzeri / ondalıklı)", fmt(extra)))
    if smiss:
        issues.append(("UYARI", "Küçük sayılar (2-10) kaynakla tutmuyor: eksik", fmt(smiss) + " — sözcük/rakam farkı olabilir, bakın"))
    if sextra:
        issues.append(("BİLGİ", "Küçük sayılar (2-10) çeviride daha fazla", fmt(sextra) + " — kısaltma açılımlarından (ör. ssk → 2 ilmeği…) gelir; eksik olanlar UYARI olarak ayrıca denetlenir"))

    # 2) çapraz gönderme sembolleri
    for ch in SYMBOLS:
        a, b = source_pre.count(ch), body.count(ch)
        if a != b:
            issues.append(("HATA", f"'{ch}' sembolü sayısı farklı", f"kaynak {a}, çeviri {b}"))

    # 3) görsel işaretleri
    si = re.findall(r"\[\[IMG:([^\]]+)\]\]", source_pre)
    ti = re.findall(r"\[\[IMG:([^\]]+)\]\]", body)
    if Counter(si) != Counter(ti):
        issues.append(("HATA", "Görsel işaretleri uyuşmuyor", f"kaynak {si} / çeviri {ti}"))

    # 4) denge
    for o, c in ("()", "[]", "{}"):
        a, b = body.count(o), body.count(c)
        sa, sb = source_pre.count(o), source_pre.count(c)
        if (a != b) and (sa == sb):
            issues.append(("UYARI", f"'{o}{c}' dengesiz", f"çeviride {a} açma / {b} kapama (kaynakta dengeli)"))
    if len(re.findall(r"(?<!\\)\*\*", body)) % 2:
        issues.append(("UYARI", "Kalın (**) işaretleri çift değil", ""))
    if re.search(r"(?<![\\*])\*(?!\*)", body):
        issues.append(("UYARI", "Kaçırılmamış tek '*' var", "Markdown'da italik sanılabilir"))

    # 5) talimatlarda açılmamış (çıplak) kısaltma kalmış mı: kural gereği cümleye açılır, kısaltma yalnızca parantez içinde kalabilir
    bare = bare_abbrevs(body, glossary, craft)
    if bare:
        issues.append(("UYARI", "Talimatta açılmamış kısaltma kalmış (cümleye çevrilmeli)",
                       ", ".join(f"{t}×{c}" for t, c in bare.most_common(25))))

    # 6) yasak sözcükler
    for f in forbidden():
        hits = re.findall(f["pattern"], body, flags=re.I)
        if hits:
            issues.append(("UYARI", f"Yasak kalıp: {f['pattern']}", f"{len(hits)} yerde — {f['why']}"))

    # 7) çevrilmemiş İngilizce sözcükler
    words = Counter(w for w in re.findall(r"[A-Za-z]+", re.sub(r"\[\[IMG:[^\]]*\]\]", "", body)) if w.lower() in EN_LEFTOVER)
    if words:
        issues.append(("UYARI", "Çeviride kalmış olabilecek İngilizce sözcükler", ", ".join(f"{w}×{c}" for w, c in words.items())))

    # 8) parça uzunluk oranı
    odd = []
    for r in results:
        ratio = len(r["body"]) / max(1, len(re.sub(r"\[\[IMG:[^\]]*\]\]", "", r["source"])))
        if ratio < 0.7 or ratio > 2.2:
            odd.append(f"parça {r['i']}: {ratio:.2f}")
    if odd:
        issues.append(("UYARI", "Parça uzunluk oranı olağandışı (özetleme/eksik çeviri olabilir)", "; ".join(odd)))

    # 8b) başlık sayısı: taranmış sayfalarda kaynak başlıkları `[[H:##]]` ile işaretli; çeviride fazla/eksik başlık = çoğaltılmış ya da atlanmış bölüm
    src_heads = re.findall(r"(?m)^[ \t]*\[\[H:#{1,6}\]\][ \t]*(.+?)\s*$", source_pre)
    if src_heads:
        out_heads = [m.group(1) for m in re.finditer(r"(?m)^#{1,6}[ \t]+(.+?)\s*$", body)]
        if len(out_heads) != len(src_heads):
            issues.append(("UYARI", "Başlık sayısı kaynakla uyuşmuyor",
                           f"kaynakta {len(src_heads)}, çeviride {len(out_heads)} başlık. Kaynak başlıkları: {' | '.join(src_heads)}. "
                           f"Çeviri başlıkları: {' | '.join(out_heads)}. Fazla başlık ve altındaki metin çoğaltılmış olabilir, eksik başlık atlanmış bölüm olabilir"))

    # 9) sözlükte olmayan kısaltmalar: sözlüğe eklenmesi gerekir, otomatik çözülmez (UNKNOWN_TITLE)
    left = Counter(CYR.findall(re.sub(r"\{\{\?[^}]*\}\}", "", body)))
    if left:   # kaynak Kiril alfabeli bir sayfaysa (web) çeviride hiç Kiril kalmamalı
        issues.append(("UYARI", "Çeviride çevrilmemiş Kiril sözcük/kısaltma kalmış", ", ".join(f"{w}×{c}" for w, c in left.most_common(25))))
    unk = glossary.unknown_candidates(source_pre)
    cand = [f"{t}×{c}" for t, c in unk.most_common(25) if re.search(r"\d|^[a-z]{2,4}$", t)][:20]
    if cand:
        issues.append(("UYARI", UNKNOWN_TITLE, ", ".join(cand) + " — sözlüğe eklenmeli (domain/extra_terms.yaml)"))
    if appendix:
        _, _, ap_unknown = glossary.appendix_keys(appendix)
        if ap_unknown:
            issues.append(("UYARI", UNKNOWN_TITLE + " (kalıp sonundaki kısaltma listesinde)", ", ".join(ap_unknown)))
    noted = sorted({m.group(1).strip() for r in results for n in r["notes"]
                    for m in [re.match(r"(?i)(?:bilinmeyen terim|sözlükte yok):\s*([^\s=(]+)", n)]
                    if m and not glossary.lookup(m.group(1).strip())
                    and not (len(m.group(1)) >= 4 and m.group(1).isalpha() and m.group(1).lower() in glossary.en_words)})
    if noted:
        issues.append(("UYARI", UNKNOWN_TITLE + " (model bağlamdan çıkardı; doğruysa sözlüğe ekleyin)", ", ".join(noted)))
    unread = sorted(set(re.findall(r"\{\{\?([^}]+)\}\}", body)))
    if unread:
        issues.append(("UYARI", UNKNOWN_TITLE + " — anlaşılamadı (PDF'te sarı işaretli)", ", ".join(unread)))

    return issues
