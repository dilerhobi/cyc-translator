"""Regresyon/model değerlendirmesi: examples/<ad>/source.pdf'i çevirir, reference.md ile karşılaştırır.

Metrikler (kabaca; mükemmel eşleşme beklenmez — ref. elle düzeltilmiş çeviridir):
  sayı geri çağırma/kesinlik : referanstaki sayıların çeviride bulunma oranı ve tersi
  kelime geri çağırma        : referanstaki (≥5 harfli) Türkçe sözcüklerin çeviride bulunma oranı
  kısaltma korunumu          : talimat kısaltması belirteçleri (referansta geçenlerin çeviride de geçme oranı)
  denetim                    : pipeline'ın kendi HATA/UYARI sayıları
"""
import re
from collections import Counter
from pathlib import Path
from .runner import run_pdf, ROOT
from .checks import numbers
from .glossary import Glossary

def _words(t):
    t = re.sub(r"!\[\]\([^)]*\)(\{[^}]*\})?", " ", t)
    t = re.sub(r"<[^>]+>", " ", t)                              # html işaretleri (newpage vb.)
    t = re.sub(r"(?im)^.*(satın aldığınız için|teşekkür).*$", " ", t)   # pipeline'ın bilerek attığı tanıtım/teşekkür bloğu
    t = re.sub(r"https?://\S+|\S+@\S+|#\w+|www\.\S+", " ", t)
    return Counter(w.lower() for w in re.findall(r"[A-Za-zÇĞİÖŞÜçğıöşü]{5,}", t))

def _abbr_tokens(t, g):
    return Counter(x.lower() for x in g.tokens(t) if g.lookup(x) and len(x) <= 7 and g.lookup(x).lower() not in {"in", "cm", "g", "mm", "m"})

def score(ref, gen, g):
    rn, gn = numbers(ref), numbers(gen)
    inter = sum((rn & gn).values())
    num_recall = inter / max(1, sum(rn.values()))
    num_prec = inter / max(1, sum(gn.values()))
    rw, gw = _words(ref), _words(gen)
    word_recall = sum(1 for w in rw if w in gw) / max(1, len(rw))
    ra, ga = _abbr_tokens(ref, g), _abbr_tokens(gen, g)
    abbr = sum(1 for t in ra if t in ga) / max(1, len(ra))
    return {"sayı geri çağırma": num_recall, "sayı kesinlik": num_prec,
            "kelime geri çağırma": word_recall, "kısaltma korunumu": abbr}

def run_eval(cfg, provider=None, model=None, names=None, log=print, label=None, parallel=True, resolve=True):
    ex_dir = ROOT / "examples"
    names = names or sorted(p.name for p in ex_dir.iterdir() if (p / "source.pdf").exists())
    g = Glossary()
    root = ROOT / "out" / (label or "eval")
    def one(n):
        out = root / n
        res = run_pdf(ex_dir / n / "source.pdf", out, cfg, provider, model, make_pdf=True, resolve=resolve,
                      log=lambda m, n=n: log(f"[{n}] {m}"))
        ref = (ex_dir / n / "reference.md").read_text(encoding="utf-8")
        gen = (out / "ceviri.md").read_text(encoding="utf-8")
        s = score(ref, gen, g)
        s["HATA"] = sum(1 for i in res["issues"] if i[0] == "HATA")
        s["UYARI"] = sum(1 for i in res["issues"] if i[0] == "UYARI")
        return (n, s)
    if parallel and len(names) > 1:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=len(names)) as ex:
            rows = list(ex.map(one, names))
    else:
        rows = [one(n) for n in names]
    cols = ["sayı geri çağırma", "sayı kesinlik", "kelime geri çağırma", "kısaltma korunumu", "HATA", "UYARI"]
    lines = ["| örnek | " + " | ".join(cols) + " |", "|---|" + "---|" * len(cols)]
    for n, s in rows:
        cells = [f"{s[c]:.0%}" if isinstance(s[c], float) else str(s[c]) for c in cols]
        lines.append(f"| {n} | " + " | ".join(cells) + " |")
    table = "\n".join(lines)
    (root / "summary.md").write_text(table + "\n", encoding="utf-8")
    print("\n" + table)
    return rows
