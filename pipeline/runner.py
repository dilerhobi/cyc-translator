"""Uçtan uca akış: PDF → çıkar → ön işle → parçala → çevir → denetle → PDF."""
import time, json, re
from pathlib import Path
import yaml

from .extract import extract
from .preprocess import preprocess
from .chunk import chunk_text
from .glossary import Glossary
from .translate import translate_chunks, postprocess
from .checks import run_checks
from .report import render_report, render_technical
from .resolve import resolve_issues, actionable
from .build import assemble_markdown, to_pdf
from .llm import get_llm
from .image_text import read_image_texts
from . import scan_extract
from .web_extract import extract_web
from .pivot import to_english
from .preprocess import ru_units

ROOT = Path(__file__).resolve().parent.parent

def load_config(path=None):
    return yaml.safe_load(Path(path or ROOT / "config.yaml").read_text(encoding="utf-8"))

def web_cfg(cfg, lang, url):
    """Web kaynağında çeviri notuna kaynak adresi (ve dil dönüşümü) eklenir."""
    if not url:
        return cfg
    note = cfg.get("translation_note", "").strip() + f" Kaynak: {url}."
    if lang != "en":
        note += f" Kaynak sayfa {lang.upper()} dilindedir; önce İngilizceye, sonra Türkçeye çevrilmiştir."
    return {**cfg, "translation_note": note}

def run_pdf(pdf, out_dir, cfg, provider=None, model=None, make_pdf=True, log=print, resolve=True, url=None):
    """`url` verilirse kaynak PDF değil web sayfasıdır (pdf parametresi yok sayılır)."""
    t0 = time.time()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    llm = get_llm(cfg, provider, model)
    lang, pivot_warns = "en", []
    if url:
        log(f"[1/5] web sayfası okunuyor: {url}")
        text, manifest = extract_web(url, out_dir, cfg, llm, log=log)
        w = manifest["web"]
        lang = w["lang"]
        if lang != "en":        # İngilizce dışı sayfa: önce standart İngilizce kalıba çevrilir, sonrası normal hat
            (out_dir / "source_orig.txt").write_text(text, encoding="utf-8")
            log(f"  kaynak dil {lang.upper()}: önce İngilizceye çevriliyor")
            text, pivot_warns = to_english(ru_units(text) if lang == "ru" else text, lang, llm, out_dir / ".cache", log=log)
            (out_dir / "source.txt").write_text(text, encoding="utf-8")
        name = re.sub(r"\W+", "_", w["title"].split("|")[0].strip(), flags=re.U).strip("_")[:60] or "web"
    else:
        pdf = Path(pdf)
        name = pdf.stem
        log(f"[1/5] PDF okunuyor: {pdf.name}")
        text, manifest = extract(pdf, out_dir, cfg, scan_llms=lambda: scan_extract.make_llms(cfg, provider), log=log)
    log("[2/5] ön işleme (inç→cm, * kaçışı)")
    pre, pre_info = preprocess(text)
    (out_dir / "source_pre.txt").write_text(pre, encoding="utf-8")
    appendix = pre_info.pop("appendix", "")
    (out_dir / "appendix.txt").write_text(appendix, encoding="utf-8")
    g = Glossary()
    craft = g.detect_craft(pre, cfg.get("craft", "auto"))
    chunks = chunk_text(pre, cfg.get("chunk_chars", 4500))
    log(f"[3/5] çeviri: {llm.name}/{llm.model}, tür={craft}, {len(chunks)} parça")
    tm = cfg.get("translate_model") or {}
    tllm = get_llm(cfg, provider, tm["model"], extra=tm.get("extra")) if tm.get("model") and llm.name != "mock" else llm
    if tllm is not llm:
        log(f"  parça çevirisi için model: {tllm.model}")
    rcfg = cfg.get("resolve", {})
    rllm = None
    if rcfg.get("enabled") and llm.name != "mock":       # iş 2: kontrol/düzeltme modeli (satır düzeltmesi + otomatik inceleme)
        rllm = get_llm(cfg, rcfg.get("provider"), rcfg.get("model"), extra=rcfg.get("extra"))
        rllm.max_cost = rcfg.get("max_cost")
    results = translate_chunks(chunks, tllm, g, craft, cfg, out_dir / ".cache", log=log, fixer=rllm)
    body = postprocess(results)
    (out_dir / "ceviri_ham.md").write_text(body, encoding="utf-8")
    log("[4/5] denetimler")
    issues = run_checks(pre, body, results, g, craft, appendix)
    info, audit = [i for i in issues if i[0] == "BİLGİ"], []
    if resolve and rllm and actionable(issues):
        recheck = lambda b: run_checks(pre, b, [{"i": 1, "source": pre, "body": b, "notes": [n for r in results for n in r["notes"]], "cached": True}], g, craft, appendix)
        try:
            body, issues, info, audit = resolve_issues(pre, body, issues, recheck, rllm, rcfg.get("rounds", 2), log=log)
            (out_dir / "ceviri_ham.md").write_text(body, encoding="utf-8")
        except Exception as e:  # noqa — ikinci inceleme başarısız olursa bulgular olduğu gibi kullanıcıya gösterilir
            log(f"  otomatik inceleme başarısız: {e}")
    rusage = dict(rllm.usage) if rllm else None
    issues = [i for i in issues if i[0] in ("HATA", "UYARI")]
    scan = manifest.get("scan")
    if scan:
        issues = [tuple(i) for i in scan["issues"]] + issues
    if url:
        web_issues = []
        if w.get("warn"):
            web_issues.append(("UYARI", "Web sayfası temizleme", w["warn"]))
        if lang != "en":
            web_issues.append(("UYARI", f"Kaynak {lang.upper()} dilinde bir web sayfası", "önce standart İngilizce kalıba çevrildi (ara metin: source.txt, özgün: source_orig.txt), sonra Türkçeye; sayılar iki aşamada da denetlendi. Terimleri gözle kontrol edin"))
        web_issues += [("UYARI", "İngilizceye çeviri", w_) for w_ in pivot_warns]
        if manifest["dropped_boilerplate"]:
            web_issues.append(("UYARI", f"Sayfadan kalıp dışı diye atılan {len(manifest['dropped_boilerplate'])} satır",
                               " | ".join(d[5:] for d in manifest["dropped_boilerplate"][:25]) + " — kalıptan bir şey atıldıysa kaynak sayfaya bakın"))
        issues = web_issues + issues
    log("  görsellerin içindeki yazılar okunuyor")
    read_image_texts(manifest, out_dir, llm, cfg, log=log, glossary=g, craft=craft)
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    md = assemble_markdown(body, manifest, g, pre, craft, web_cfg(cfg, lang, url), appendix)
    (out_dir / "ceviri.md").write_text(md, encoding="utf-8")
    if make_pdf:
        log("[5/5] PDF üretiliyor")
        issues += [("UYARI", "PDF düzeni", d) for _, d in to_pdf(out_dir / "ceviri.md", out_dir / "ceviri.pdf", name)]
    (out_dir / "checks.json").write_text(json.dumps(issues, ensure_ascii=False), encoding="utf-8")
    usage = dict(llm.usage)
    for extra_u in (tllm.usage if tllm is not llm else None, rusage, scan["usage"] if scan else None):
        if extra_u and extra_u["calls"]:
            usage = {k: (usage[k] + extra_u[k]) if k != "cost_known" else (usage[k] or extra_u[k]) for k in usage}
    rep = render_report(name, llm, craft, manifest, pre_info, issues, results, time.time() - t0, usage)
    (out_dir / "rapor.md").write_text(rep, encoding="utf-8")
    (out_dir / "rapor_teknik.md").write_text(render_technical(info, audit, pre_info, rusage), encoding="utf-8")
    log(f"tamam → {out_dir}")
    (out_dir / "meta.json").write_text(json.dumps({"craft": craft, "provider": llm.name, "model": llm.model, "lang": lang, "url": url}), encoding="utf-8")
    return {"issues": issues, "craft": craft, "body": body, "out": out_dir, "results": results,
            "usage": usage, "model": llm.model, "provider": llm.name, "pages": manifest["pages"],
            "title": (manifest.get("web") or {}).get("title", "").split("|")[0].strip() or None}


def rebuild(out_dir, cfg, body=None, make_pdf=True):
    """Düzenlenmiş çeviri gövdesinden (ceviri_ham.md) ceviri.md ve ceviri.pdf'i yeniden kurar; denetimi tekrar çalıştırır.
    Döner: issues listesi."""
    out_dir = Path(out_dir)
    if body is not None:
        (out_dir / "ceviri_ham.md").write_text(body.replace("\r\n", "\n").strip() + "\n", encoding="utf-8")
    body = (out_dir / "ceviri_ham.md").read_text(encoding="utf-8")
    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    pre = (out_dir / "source_pre.txt").read_text(encoding="utf-8")
    meta = json.loads((out_dir / "meta.json").read_text(encoding="utf-8"))
    g = Glossary()
    craft = meta["craft"]
    ap = out_dir / "appendix.txt"
    appendix = ap.read_text(encoding="utf-8") if ap.exists() else ""
    lang = meta.get("lang", "en")
    issues = run_checks(pre, body, [{"i": 1, "source": pre, "body": body, "notes": [], "cached": True}], g, craft, appendix)
    (out_dir / "ceviri.md").write_text(assemble_markdown(body, manifest, g, pre, craft, web_cfg(cfg, lang, meta.get("url")), appendix), encoding="utf-8")
    issues = [i for i in issues if i[0] in ("HATA", "UYARI")]
    if make_pdf:
        issues += [("UYARI", "PDF düzeni", d) for _, d in to_pdf(out_dir / "ceviri.md", out_dir / "ceviri.pdf", out_dir.parent.name)]
    (out_dir / "checks.json").write_text(json.dumps(issues, ensure_ascii=False), encoding="utf-8")
    return issues
