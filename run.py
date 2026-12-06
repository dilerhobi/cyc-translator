#!/usr/bin/env python3
"""Kullanım:
  python run.py kalip.pdf                       # out/kalip/ içine ceviri.md, rapor.md, ceviri.pdf
  python run.py kalip.pdf --provider mock       # LLM'siz duman testi
  python run.py kalip.pdf --provider openai_compat --model gemini-2.5-pro
  python run.py eval [--provider X] [--model M] # examples/ ile regresyon skoru
"""
import argparse, sys
from pathlib import Path
from pipeline.runner import run_pdf, load_config
from pipeline.env import load_env

def main():
    sys.stdout.reconfigure(line_buffering=True)   # çıktı dosyaya yönlendirilince de canlı akar
    ap = argparse.ArgumentParser(description="Örgü/tığ işi kalıp çeviri hattı")
    ap.add_argument("target", help="PDF dosyası ya da 'eval'")
    ap.add_argument("-o", "--out", help="çıktı klasörü (varsayılan: out/<ad>)")
    ap.add_argument("--config")
    ap.add_argument("--provider")
    ap.add_argument("--model")
    ap.add_argument("--no-pdf", action="store_true")
    ap.add_argument("--no-resolve", action="store_true", help="kalan bulguları ikinci modele çözdürme")
    ap.add_argument("--label", help="eval çıktı klasörü adı (out/<label>/)")
    ap.add_argument("--sequential", action="store_true", help="eval örneklerini sırayla çalıştır")
    ap.add_argument("--examples", help="eval için virgülle ayrılmış örnek adları")
    a = ap.parse_args()
    load_env()
    cfg = load_config(a.config)
    if a.target == "eval":
        from pipeline.evalrun import run_eval
        run_eval(cfg, a.provider, a.model, a.examples.split(",") if a.examples else None,
                 label=a.label, parallel=not a.sequential, resolve=not a.no_resolve)
        return
    pdf = Path(a.target)
    nm = pdf.parent.name if pdf.stem == "source" else pdf.stem
    out = Path(a.out) if a.out else Path("out") / nm
    res = run_pdf(pdf, out, cfg, a.provider, a.model, make_pdf=not a.no_pdf, resolve=not a.no_resolve)
    n_err = sum(1 for i in res["issues"] if i[0] == "HATA")
    print(f"denetim: {n_err} HATA — ayrıntı: {out/'rapor.md'}")

if __name__ == "__main__":
    main()
