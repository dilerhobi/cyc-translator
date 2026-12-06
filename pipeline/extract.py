"""PDF → düz metin (okuma sırası düzeltilmiş) + görsel kırpıntıları.

PyMuPDF ile sayfadaki metin/görsel bloklarının konumları okunur; iki sütunlu
sayfalarda önce sol sonra sağ sütun sıralanır. Her sayfada tekrar eden üst/alt
bilgi satırları (telif, sayfa no, tasarımcı adı) atılır. Görseller, sayfada
göründüğü hâliyle (dönüş/kırpma dahil) PNG olarak kırpılır ve metne
`[[IMG:img_p4_1]]` işaretiyle yerleştirilir.
"""
import re, json
from pathlib import Path
import pymupdf as fitz

END_PUNCT = ".:;!?"

BOILER = re.compile(r"(?i)(https?://|www\.|\b[\w.-]+@[\w.-]+\.\w+|\.(?:com|net|org|dk)\b|^\s*[#@]\w+|(?:^|\s)#\w{4,}|"
                    r"\+\d[\d ]{7,}\d|\b[A-Z]{1,2}-\d{4,5}\b|\bscan to\b|\bfollow us\b|\bcommunity\b|"
                    r"\bthank(?:s| you) for (?:purchasing|buying)\b|\bshare your\b)")
KEEP_LEGAL = re.compile(r"(?i)©|copyright|all rights|private use|personal use")

def _is_boiler_block(lines):
    text = " ".join(lines)
    if KEEP_LEGAL.search(text):
        return False
    return bool(BOILER.search(text)) and len(text) < 450

def _image_kind(pix):
    """'diagram' (çizim/şema/kroki: çoğu beyaz) ya da 'photo'."""
    from PIL import Image
    if isinstance(pix, Image.Image):
        im = pix.convert("RGB")
    else:
        im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples) if pix.n == 3 else \
            Image.frombytes("RGBA", (pix.width, pix.height), pix.samples).convert("RGB")
    return image_kind(im)

def image_kind(im):
    """Fotoğraf mı çizim mi? Beyaz zemin oranı tek başına yanıltır (beyaz fonlu ürün fotoğrafı %20-55 beyaz).
    Ayıran ölçü: beyaz olmayan piksellerin kaçı yumuşak tonlu (gradyanlı) bölgede. Fotoğraf yüzeyi sürekli tonludur
    (etiketli örneklerde 0.51-0.97); çizgi/şema/kroki düz renk ve ince çizgidir (0.09-0.38)."""
    import numpy as np
    from PIL import Image
    im = im.convert("RGB").copy(); im.thumbnail((300, 300), Image.LANCZOS)
    L = np.asarray(im).astype(float).mean(2) / 255
    non = L < 0.92
    if non.mean() < 0.02:
        return "diagram"                       # neredeyse boş/beyaz
    if 1 - non.mean() >= 0.85:
        return "diagram"                       # çok beyaz: ince çizim
    g = np.abs(np.diff(L, axis=1))[:-1, :] + np.abs(np.diff(L, axis=0))[:, :-1]
    n = non[:-1, :-1]
    soft = ((g > 0.004) & (g < 0.12) & n).sum() / max(n.sum(), 1)
    return "photo" if soft >= 0.45 else "diagram"

def _norm(line):
    return re.sub(r"\d+", "#", line.strip().lower())

def _block_lines(block):
    out = []
    for ln in block.get("lines", []):
        t = "".join(s["text"] for s in ln["spans"]).strip()
        if t:
            out.append(t)
    return out

def _join_wrapped(lines):
    """Satır sonu kırılmış paragrafı birleştir: sonraki satır küçük harfle başlıyorsa ve
    önceki satır noktalama ile bitmiyorsa aynı cümledir."""
    res = []
    for ln in lines:
        if res and ln[:1].islower() and res[-1][-1:] not in END_PUNCT:
            if res[-1].endswith("-") and not res[-1].endswith(" -"):
                res[-1] = res[-1][:-1] + ln
            else:
                res[-1] += " " + ln
        else:
            res.append(ln)
    return res

def _column(x0, x1, W):
    if x1 <= 0.56 * W:
        return 0
    if x0 >= 0.44 * W:
        return 1
    return None  # tam genişlik

def extract(pdf_path, out_dir, cfg, scan_llms=None, log=print):
    """`scan_llms`: metin katmanı olmayan (taranmış) sayfalar için `() -> (okuyucu, doğrulayıcı)` fabrikası; normal PDF'te çağrılmaz."""
    out_dir = Path(out_dir)
    img_dir = out_dir / "images"
    img_dir.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(pdf_path)
    dpi = cfg.get("render_dpi", 150)
    min_pt = cfg.get("min_image_pt", 40)

    from . import scan_extract
    scan_cfg = scan_extract.merged_cfg(cfg)
    pages = []
    for pno, page in enumerate(doc, start=1):
        W, H = page.rect.width, page.rect.height
        if scan_cfg["enabled"] and scan_extract.is_scanned_page(doc, page):
            pages.append({"no": pno, "W": W, "H": H, "items": [], "scan": True})
            continue
        d = page.get_text("dict")
        items = []  # dict(kind, bbox, lines|img)
        for b in d["blocks"]:
            x0, y0, x1, y1 = b["bbox"]
            if b["type"] == 0:
                lines = _block_lines(b)
                if lines:
                    items.append({"kind": "text", "bbox": (x0, y0, x1, y1), "lines": lines})
            elif b["type"] == 1:
                if (x1 - x0) < min_pt or (y1 - y0) < min_pt:
                    continue
                if (x1 - x0) * (y1 - y0) > 0.9 * W * H:
                    continue
                items.append({"kind": "img", "bbox": (x0, y0, x1, y1)})
        pages.append({"no": pno, "W": W, "H": H, "items": items})

    scanned = [p["no"] for p in pages if p.get("scan")]
    if scanned and scan_llms is None:
        raise RuntimeError("PDF'te metin katmanı olmayan (taranmış) sayfalar var; okuma için bir model gerekir")
    readers, scan_issues = None, []

    # tekrar eden üst/alt bilgi satırları
    counts = {}
    for p in pages:
        seen = set()
        for it in p["items"]:
            if it["kind"] == "text":
                for ln in it["lines"]:
                    seen.add(_norm(ln))
        for n in seen:
            counts[n] = counts.get(n, 0) + 1
    thresh = max(3, int(0.5 * len(pages) + 0.5)) if len(pages) >= 4 else 99
    repeated = {n for n, c in counts.items() if c >= thresh}

    manifest_images, paragraphs, dropped = [], [], []
    for p in pages:
        if p.get("scan"):
            readers = readers or scan_llms()
            im, scale = scan_extract.page_bitmap(doc, doc[p["no"] - 1])
            paras, imgs, iss = scan_extract.read_page(p["no"], im, scale, img_dir, out_dir / ".cache", readers, cfg, log=log)
            paragraphs += paras
            manifest_images += imgs
            scan_issues += iss
            continue
        W, H = p["W"], p["H"]
        items = p["items"]
        for it in items:
            if it["kind"] == "text":
                it["lines"] = [l for l in it["lines"] if _norm(l) not in repeated]
        items = [it for it in items if it["kind"] == "img" or it["lines"]]
        if cfg.get("drop_boilerplate", True):
            texts = [it for it in items if it["kind"] == "text"]
            boiler = [it for it in texts if _is_boiler_block(it["lines"])]
            mostly = texts and len(boiler) >= 0.5 * len(texts) and len(boiler) >= 3
            if mostly:   # iletişim/sosyal medya sayfası: yasal notlar dışında hepsi + görseller gider
                items = [it for it in items if it["kind"] == "text" and KEEP_LEGAL.search(" ".join(it["lines"]))]
                dropped.append(f"sayfa {p['no']}: iletişim/tanıtım sayfası ({len(boiler)} blok + görseller)")
            else:
                for it in boiler:
                    dropped.append(f"sayfa {p['no']}: {' '.join(it['lines'])[:70]}")
                items = [it for it in items if it not in boiler]
        narrow = [it for it in items if _column(it["bbox"][0], it["bbox"][2], W) is not None
                  and it["kind"] == "text"]
        two_col = (sum(1 for it in narrow if _column(it["bbox"][0], it["bbox"][2], W) == 0) >= 2 and
                   sum(1 for it in narrow if _column(it["bbox"][0], it["bbox"][2], W) == 1) >= 2)
        col_top = min((it["bbox"][1] for it in narrow), default=0)
        col_bot = max((it["bbox"][3] for it in narrow), default=H)

        # sütun zinciri: bir sütunda öğeler arası boşluk > GAP ise sonrası "sütunların altı" bandına geçer
        # (ör. solda başlık + tam genişlikte şema; sağ sütun çoktan bitmiştir)
        GAP = 45
        below = set()
        if two_col:
            for c in (0, 1):
                col_items = sorted((it for it in items if _column(it["bbox"][0], it["bbox"][2], W) == c),
                                   key=lambda it: it["bbox"][1])
                prev_y1, broken = None, False
                for it in col_items:
                    if prev_y1 is not None and it["bbox"][1] - prev_y1 > GAP:
                        broken = True
                    if broken:
                        below.add(id(it))
                    prev_y1 = max(prev_y1 or 0, it["bbox"][3])

        def key(it):
            x0, y0, x1, y1 = it["bbox"]
            if not two_col:
                return (0, y0, x0)
            c = _column(x0, x1, W)
            if id(it) in below:
                return (3, y0, x0)
            if c is None:
                return ((-1 if y0 < col_top + 5 else 3), y0, x0)
            return (c, y0, x0)

        imgn = 0
        for it in sorted(items, key=key):
            if it["kind"] == "text":
                text = "\n".join(_join_wrapped(it["lines"]))
                paragraphs.append(text)
            else:
                imgn += 1
                iid = f"img_p{p['no']}_{imgn}"
                x0, y0, x1, y1 = it["bbox"]
                pix = doc[p["no"] - 1].get_pixmap(clip=fitz.Rect(it["bbox"]), dpi=dpi)
                pix.save(str(img_dir / f"{iid}.png"))
                manifest_images.append({"id": iid, "page": p["no"], "file": f"images/{iid}.png",
                                        "kind": _image_kind(pix),
                                        "w_mm": round((x1 - x0) * 25.4 / 72, 1),
                                        "h_mm": round((y1 - y0) * 25.4 / 72, 1)})
                paragraphs.append(f"[[IMG:{iid}]]")

    text = "\n\n".join(paragraphs).strip() + "\n"
    (out_dir / "source.txt").write_text(text, encoding="utf-8")
    manifest = {"pdf": str(pdf_path), "pages": len(pages), "images": manifest_images,
                "dropped_repeated_lines": sorted(repeated), "dropped_boilerplate": dropped}
    if scanned:
        usage = {}
        for llm in readers or ():
            for k, v in (llm.usage.items() if llm else ()):
                usage[k] = (usage.get(k, 0) or 0) + v if k != "cost_known" else (usage.get(k) or v)
        manifest["scan"] = {"pages": scanned, "usage": usage, "issues": [
            ("UYARI", "Taranmış sayfalar: metin görselden okundu", f"sayfa {', '.join(map(str, scanned))} — okuma hatası olabilir, özellikle sayılarda; kaynak PDF ile karşılaştırın")] + scan_issues}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return text, manifest
