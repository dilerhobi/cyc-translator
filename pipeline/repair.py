"""Çıplak kalan kısaltmaların satır düzeyinde onarımı: yalnızca etkilenen satırlar modele gider."""
import re
from pathlib import Path
from .checks import bare_abbrevs, definition_prefix, numbers, TURKISHIZED
from .glossary import TOKEN

ROOT = Path(__file__).resolve().parent.parent
LABEL = re.compile(r"^\[(\d+)\]\s?(.*)$")
BATCH = 12

def _big(c):
    return {k: v for k, v in c.items() if "." in k or float(k) > 10}

def _fix_stars(t):
    """Model bazen \\* yerine * yazar: tek yıldızları kaçırılmış hale getir (** kalın işaretine dokunma)."""
    return re.sub(r"(?<![\\*])\*(?!\*)", r"\\*", t)

def _ok(old, new, glossary, craft):
    """Satır yalnızca açıldıysa kabul: eski sayılar korunmuş, yeni büyük sayı yok, çıplak kısaltma azalmış."""
    co, cn = numbers(old), numbers(new)
    if co - cn:
        return False
    if any(k not in _big(co) for k in _big(cn)):
        return False
    if old.count("\\*") != new.count("\\*") or old.count("[") != new.count("["):
        return False
    return sum(bare_abbrevs(new, glossary, craft).values()) < sum(bare_abbrevs(old, glossary, craft).values())

def expand_bare_lines(body, glossary, craft, ask, log):
    """body içinde çıplak kısaltma geçen satırları modele verip açtırır.
    ask(user_text, lines_text) → ham yanıt (hata fırlatabilir). Döner: (yeni_body, düzeltilen_satır, kalan_satır)."""
    lines = body.split("\n")
    heading, targets = "", []
    for idx, ln in enumerate(lines):
        if ln.startswith("#"):
            heading = ln.lstrip("# ").strip()
        elif ln.strip() and not ln.lstrip().startswith(("|", "[[IMG")) and bare_abbrevs(ln, glossary, craft):
            targets.append((idx, heading, ln))
    if not targets:
        return body, 0, 0
    system = (ROOT / "prompts" / "repair_lines.md").read_text(encoding="utf-8")
    fixed = 0
    craft_tr = {"knit": "örgü (şiş)", "crochet": "tığ işi"}.get(craft, craft)
    for b in range(0, len(targets), BATCH):
        batch = targets[b:b + BATCH]
        terms = {}
        for _, _, ln in batch:
            for k, tr, _kind, _c in glossary.entries_for(ln, craft):
                terms[k] = tr
        user = (f"KALIP TÜRÜ: {craft_tr}\n\nSÖZLÜK (bu satırlarda geçen kısaltmalar):\n"
                + ("\n".join(f"- {k} = {tr}" for k, tr in terms.items()) or "(yok)")
                + "\n\nSATIRLAR:\n"
                + "\n".join(f"[{n}] " + (f"(bölüm: {h}) " if h else "") + ln for n, (_, h, ln) in enumerate(batch, 1)))
        try:
            raw = ask(system, user, "\n".join(ln for _, _, ln in batch))
        except RuntimeError:
            log("  satır düzeltmesi alınamadı, ilk çeviri korunuyor")
            continue
        got = {}
        for ln in raw.splitlines():
            m = LABEL.match(ln.strip())
            if m:
                got[int(m.group(1))] = re.sub(r"^\(bölüm: [^)]*\)\s*", "", m.group(2)).strip()
        for n, (idx, _h, old) in enumerate(batch, 1):
            new = _fix_stars(got[n]) if n in got else None
            if new and _ok(old, new, glossary, craft):
                lines[idx] = new
                fixed += 1
    remaining = sum(1 for ln in lines if ln.strip() and not ln.lstrip().startswith(("|", "#", "[[IMG")) and bare_abbrevs(ln, glossary, craft))
    return "\n".join(lines), fixed, remaining


def _phrase(entry):
    """Sözlük girdisinin metne gömülecek kısa Türkçesi: 'short' varsa o, yoksa ';' / ':' öncesi, parantez notları atılmış."""
    if entry.get("short"):
        return entry["short"]
    return re.sub(r"\s*\([^)]*\)", "", re.split(r"[;:]", entry["tr"])[0]).strip()

def _bare_entry(tok, glossary, craft):
    """Çıplak kalmış sayısız kısaltma için craft'a uygun sözlük girdisi (yoksa None). 'k3' gibi sayılı biçimler LLM'e kalır."""
    key = glossary.lookup(tok)
    if not key or len(tok) < 2 or tok.lower() != key.lower() or key.lower() in TURKISHIZED:
        return None
    return next((t for t in glossary.by_key[key] if t["kind"] == craft), None)

def expand_bare_tokens(body, glossary, craft):
    """LLM onarımından sonra hâlâ çıplak kalan kısaltmaları sözlükteki karşılığıyla değiştirir (deterministik).
    Yalnızca yalıtık kısaltmalar: yanında başka kısaltma varsa ('sl2 wyib') ya da sayılı biçimdeyse ('k3') dokunmaz,
    bunlar rapora UYARI olarak kalır. Kısaltmadan sonra gelen 'yap/yapın' atılır ('sk2p yap'). Döner: (yeni_body, değişen_sayı)."""
    count = 0
    def fix_segment(seg):
        nonlocal count
        def sub(m):
            nonlocal count
            entry = _bare_entry(m.group(1), glossary, craft)
            if not entry:
                return m.group(0)
            before, after = seg[:m.start()], seg[m.end():]
            for neigh in (re.search(r"([A-Za-z][A-Za-z0-9&]*)\s+$", before), re.match(r"\s+([A-Za-z][A-Za-z0-9&]*)", after)):
                if neigh and glossary.lookup(neigh.group(1)):
                    return m.group(0)
            count += 1
            return _phrase(entry)
        seg = re.sub(r"(?<![^\W_])([A-Za-z][A-Za-z0-9&]*)(?![^\W_])(?:\s+yap(?:ın)?\b)?", lambda m: sub(m), seg)
        return seg
    out = []
    for ln in body.split("\n"):
        if ln.strip() and not ln.lstrip().startswith(("|", "#", "[[IMG")) and bare_abbrevs(ln, glossary, craft):
            k = definition_prefix(ln)                      # 'ch = zincir': sol yan tanımın kendisi, dokunma
            ln = ln[:k] + "".join(p if p.startswith("(") else fix_segment(p) for p in re.split(r"(\([^)]*\))", ln[k:]))
        out.append(ln)
    return "\n".join(out), count

