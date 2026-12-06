"""Parçalara bölünmüş kaynağı LLM ile çevirir: istem kurulumu, disk önbelleği, tekrar deneme."""
import re, hashlib, time
from pathlib import Path
from .checks import number_report, bare_abbrevs
from .repair import expand_bare_lines, expand_bare_tokens

ROOT = Path(__file__).resolve().parent.parent
NOTES_MARK = "<<<NOTES>>>"

def build_system(cfg):
    tpl = (ROOT / "prompts" / "system.md").read_text(encoding="utf-8")
    rules = (ROOT / "domain" / "rules.md").read_text(encoding="utf-8")
    decisions = (ROOT / "domain" / "glossary_decisions.md").read_text(encoding="utf-8")
    fewshot = (ROOT / "domain" / "fewshot.md").read_text(encoding="utf-8") if cfg.get("fewshot", True) else "(yok)"
    return tpl.replace("{{RULES}}", rules).replace("{{DECISIONS}}", decisions).replace("{{FEWSHOT}}", fewshot)

def build_user(chunk, i, n, prev_tail, terms_rows, craft):
    tpl = (ROOT / "prompts" / "chunk.md").read_text(encoding="utf-8")
    terms = "\n".join(f"- {k} = {tr}" for k, tr, kind, cnt in terms_rows) or "(bu parçada sözlükte kayıtlı kısaltma yok)"
    craft_tr = {"knit": "örgü (şiş)", "crochet": "tığ işi"}.get(craft, craft)
    return (tpl.replace("{{CRAFT}}", craft_tr).replace("{{TERMS}}", terms)
               .replace("{{PREV}}", prev_tail.strip() or "(yok — kalıbın başı)")
               .replace("{{I}}", str(i)).replace("{{N}}", str(n)).replace("{{SOURCE}}", chunk))

def split_notes(raw):
    raw = raw.strip()
    raw = re.sub(r"^```(?:markdown|md)?\s*\n", "", raw)
    if NOTES_MARK in raw:
        body, notes = raw.split(NOTES_MARK, 1)
    else:
        body, notes = raw, ""
    body = re.sub(r"\n```\s*$", "", body.strip())
    note_items = [ln.strip()[2:].strip() for ln in notes.strip().splitlines() if ln.strip().startswith("- ")]
    note_items = [n for n in note_items if n.lower() not in ("yok", "none")]
    return body.strip(), note_items

def number_diff(src, body):
    """Parça düzeyinde onarım tetikleyicisi: yalnızca kesin farklar (büyük/ondalıklı sayılar, beden dizileri).
    Döner: (eksik, fazla) — kullanıcıya gösterilecek metin listeleri."""
    miss, extra, _sm, _se, ser = number_report(src, body)
    m = [f"{k}" for k in miss] + [f"dizi «{x}»" for x in ser]
    e = [k for k, v in extra.items() if float(k) >= 11]
    return m, e

def _ask(llm, system, user, ch, log, i, n, cache_dir, attempts=4):
    key = hashlib.sha1((llm.fingerprint + system + user).encode()).hexdigest()
    cf = Path(cache_dir) / f"{key}.txt"
    if cf.exists():
        log(f"  parça {i}/{n} önbellekten alındı")
        return cf.read_text(encoding="utf-8"), True
    raw = None
    for attempt in range(attempts):
        try:
            t0 = time.time()
            log(f"  parça {i}/{n} modele gönderildi" + (f" (deneme {attempt+1})" if attempt else "") + "…")
            raw = llm.complete(system, user)
            if len(raw.strip()) < 0.2 * len(ch):
                raise RuntimeError(f"çok kısa yanıt ({len(raw)} karakter)")
            log(f"  parça {i}/{n}: {time.time()-t0:.0f} sn, {len(raw)} karakter")
            break
        except Exception as e:  # noqa
            log(f"  parça {i}: deneme {attempt+1} başarısız: {e}")
            raw = None
            if attempt < attempts - 1:
                time.sleep(5 * 3 ** attempt)   # 5, 15, 45 sn: sağlayıcı geçici 5xx verirse biraz beklenir
    if raw is None:
        raise RuntimeError(f"parça {i} çevrilemedi")
    cf.write_text(raw, encoding="utf-8")
    return raw, False

def translate_chunks(chunks, llm, glossary, craft, cfg, cache_dir, log=print, fixer=None):
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    system = build_system(cfg)
    results = []
    ctx = cfg.get("context_chars", 700)
    for i, ch in enumerate(chunks, start=1):
        prev_tail = chunks[i - 2][-ctx:] if i > 1 else ""
        rows = glossary.entries_for(ch, craft)
        user = build_user(ch, i, len(chunks), prev_tail, rows, craft)
        raw, cached = _ask(llm, system, user, ch, log, i, len(chunks), cache_dir)
        body, notes = split_notes(raw)
        miss, extra = number_diff(ch, body)
        repairs = 0
        while (miss or extra) and repairs < cfg.get("repair_attempts", 1):
            repairs += 1
            fb = ("\n\nDÜZELTME İSTEĞİ: Önceki çevirinde sayılar kaynakla tutmuyordu. "
                  + (f"Çeviride EKSİK olan sayılar: {', '.join(miss)}. " if miss else "")
                  + (f"Çeviride KAYNAKTA OLMAYAN (uydurulmuş) sayılar: {', '.join(extra)}. " if extra else "")
                  + "Kaynağa dönüp bu parçayı baştan, hiçbir sayıyı değiştirmeden ve hiçbir cümle eklemeden yeniden çevir.\n\nÖNCEKİ (HATALI) ÇEVİRİN:\n" + body)
            log(f"  parça {i}: sayı farkı bulundu (eksik {miss}, fazla {extra}) → modelden düzeltme isteniyor")
            try:
                raw2, _ = _ask(llm, system, user + fb, ch, log, i, len(chunks), cache_dir, attempts=2)
            except RuntimeError:
                log(f"  parça {i}: düzeltme alınamadı, ilk çeviri korunuyor")
                break
            body2, notes2 = split_notes(raw2)
            m2, e2 = number_diff(ch, body2)
            if len(m2) + len(e2) <= len(miss) + len(extra):
                body, notes, miss, extra = body2, notes2, m2, e2
            notes = notes + [f"Pipeline: sayı farkı nedeniyle {repairs}. düzeltme denemesi yapıldı."]
        if bare_abbrevs(body, glossary, craft):
            ask = lambda sysm, usr, lines_text: _ask(fixer or llm, sysm, usr, lines_text, log, i, len(chunks), cache_dir, attempts=2)[0]
            body, fixed, left = expand_bare_lines(body, glossary, craft, ask, log)
            log(f"  parça {i}: çıplak kısaltma içeren satırlar yeniden yazıldı (düzelen {fixed}, kalan {left})")
            repairs += 1
        if bare_abbrevs(body, glossary, craft):      # LLM'in açamadığı yalıtık kısaltmalar: sözlükteki karşılıkla deterministik değişim
            body, swapped = expand_bare_tokens(body, glossary, craft)
            if swapped:
                log(f"  parça {i}: {swapped} çıplak kısaltma sözlük karşılığıyla değiştirildi (kalan {sum(bare_abbrevs(body, glossary, craft).values())})")
                notes = notes + [f"Pipeline: {swapped} çıplak kısaltma sözlük karşılığıyla açıldı."]
        results.append({"i": i, "source": ch, "body": body, "notes": notes, "cached": cached,
                        "terms": [k for k, *_ in rows], "repairs": repairs})
    return results

_HEAD = re.compile(r"^(#{1,6})[ \t]+(.*)$", re.M)

def fix_marker_headings(body, source=""):
    """Gerçek başlıklar kısa ve virgülsüzdür; uzun/virgüllü talimat satırlarının başındaki # çapraz gönderme işaretidir
    (kalıp işareti), başlık değil: kaçırılır. Kaynakta satır başında # varsa bunlar da kaçırılmış sayılır."""
    def fix(m):
        text = m.group(2)
        bare = re.sub(r"\([^)]*\)", "", text)             # parantez içindeki virgül (ör. "(Kalp A, B, C)") başlığı bozmaz
        looks_heading = len(text) <= 70 and "," not in bare and ";" not in bare
        return m.group(0) if looks_heading else "\\" + "\\".join(m.group(1)) + " " + text
    return _HEAD.sub(fix, body)

IMG_MARK = re.compile(r"\[\[IMG:[^\]]+\]\]")

def _lines(t):
    return [l for l in t.split("\n") if l.strip()]

def reinsert_images(body, source, markers):
    """Kaybolan ya da sırası bozulan görsel işaretlerini, kaynaktaki göreli konumlarına koyar:
    işaretten önce kaynakta kaç metin satırı varsa, çeviride aynı orandaki paragraf sınırına eklenir."""
    src_lines = [l for l in _lines(source) if not IMG_MARK.fullmatch(l.strip())]
    n_src = max(1, len(src_lines))
    before = {}
    seen = 0
    for l in _lines(source):
        if IMG_MARK.fullmatch(l.strip()):
            before[l.strip()] = seen
        else:
            seen += 1
    paras = [p for p in re.split(r"\n\s*\n", body) if p.strip()]
    sizes = [len(_lines(p)) for p in paras]
    total = max(1, sum(sizes))
    marks = sorted(markers, key=lambda m: before.get(m, 0))
    slots = {}                                   # paragraf sınırı → işaretler
    prev_m, prev_i = None, 0
    for m in marks:
        if prev_m is not None and before[m] - before[prev_m] <= 3:
            # kaynakta bir önceki işaretin hemen yanında (arada en çok 3 kısa satır: ad, "Designed by"…): onunla birlikte kalsın
            best = min(len(paras), prev_i + (1 if before[m] > before[prev_m] else 0))
            slots.setdefault(best, []).append(m)
            prev_m, prev_i = m, best
            continue
        target = round(before.get(m, 0) / n_src * total)
        cum, best, bd = 0, 0, None
        for i in range(len(paras) + 1):          # i. paragraftan önceki sınır
            d = abs(cum - target)
            if i and paras[i - 1].lstrip().startswith("#"):
                d += 10 ** 6                      # başlığın hemen altına görsel konmaz (başlık içeriğinden ayrılmasın)
            if bd is None or d < bd:
                best, bd = i, d
            if i < len(paras):
                cum += sizes[i]
        slots.setdefault(best, []).append(m)
        prev_m, prev_i = m, best
    out = []
    for i in range(len(paras) + 1):
        out += slots.get(i, [])
        if i < len(paras):
            out.append(paras[i])
    return "\n\n".join(out)

FLAG_NOTE = re.compile(r"(?i)^(?:sözlükte yok|bilinmeyen terim|anlaşılamadı):\s*([A-Za-z]{3,6})\b")

def mark_unresolved_terms(body, notes):
    """Modelin 'sözlükte yok' dediği kısa küçük harfli bir terim metinde çevrilmeden (parantez dışında) kalmışsa
    kurala göre sarı işaretle ({{?terim}}); çünkü ne açılmış ne de işaretlenmiş demektir."""
    for n in notes:
        m = FLAG_NOTE.match(n.strip())
        if not m or not m.group(1).islower():
            continue
        t = re.escape(m.group(1))
        body = re.sub(rf"(?<![\w{{?(])({t})(?![\w}})])", r"{{?\1}}", body)
    return body

def postprocess(results):
    """Çıktı düzeltmeleri: tek yıldızı kaçır, görsel işaretlerini kendi satırına al; kaybolan ya da sırası bozulan
    görsel işaretlerini kaynaktaki konumlarına geri koy."""
    out = []
    for r in results:
        body = r["body"]
        body = re.sub(r"(?<![\\*])\*(?!\*)", r"\\*", body)               # tek * → \*
        body = re.sub(r"[ \t]*(\[\[IMG:[^\]]+\]\])[ \t]*", r"\n\n\1\n\n", body)
        body = re.sub(r"\n{3,}", "\n\n", body).strip()
        body = fix_marker_headings(body)
        body = re.sub(r"(?m)^[ \t]*(?:#{1,6}[ \t]*)?\[\[H:(#{1,6})\]\][ \t]*(?:#{1,6}[ \t]*)?", lambda m: "\n" + m.group(1) + " ", body)   # taranmış sayfa başlık düzeyleri
        body = re.sub(r"(?m)^(\s*\d+\.\s+)(\d+)\.(?=\s)", r"\1\2\\.", body)   # "1. 1. turu": madde numarasından sonraki "1." iç içe liste olmasın
        src_imgs = IMG_MARK.findall(r["source"])
        present = IMG_MARK.findall(body)
        if src_imgs and (present != [m for m in src_imgs if m in present] or len(present) != len(src_imgs)):
            body = re.sub(r"\n*\[\[IMG:[^\]]+\]\]\n*", "\n\n", body)
            body = reinsert_images(re.sub(r"\n{3,}", "\n\n", body).strip(), r["source"], src_imgs)
            r["notes"].append("Pipeline: görsel işaretleri kaynaktaki konumlarına geri yerleştirildi: " + ", ".join(src_imgs))
        body = mark_unresolved_terms(body, r["notes"])
        r["body"] = body
        out.append(body)
    return "\n\n".join(out).strip() + "\n"
