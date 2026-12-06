"""ceviri.md → (görseller, kısaltma tablosu, şema notu eklenir) → HTML → PDF."""
import re, subprocess, shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

MARKS = {
    "*": ("\\*", "tek yıldızdan sonraki talimatı belirtildiği şekilde tekrarla"),
    "**": ("\\* \\*", "iki yıldız arasındaki talimatı belirtilen sayıda ya da belirtilen yerlerde tekrarla"),
    "{}": ("{ }", "süslü parantez içindeki talimatı belirtilen sayıda tekrarla"),
    "[]": ("[ ]", "köşeli parantez içindeki talimatı belirtilen sayıda tekrarla"),
    "()": ("( )", "parantez içindeki talimatı belirtilen sayıda tekrarla ya da bir ilmek grubunu aynı ilmeğe/boşluğa işle"),
}
UNITS = {"in", "cm", "g", "mm", "oz", "yd"}

def _row(glossary, k, craft):
    cands = glossary.by_key[k]
    pick = [t for t in cands if t["kind"] == craft] or [t for t in cands if t["kind"] == "general"] or cands
    return pick[0]["tr"]

def abbreviation_table(glossary, source_pre, craft, appendix=""):
    """Kısaltma tablosu. Kalıpta CYC kısaltma eki varsa onun TAMAMI (sırası korunarak), ayrıca kalıpta geçip ekte olmayan
    kısaltmalar; ek yoksa yalnızca kalıpta geçenler. Döner: (markdown, ekte_sözlükte_olmayanlar)."""
    keys, marks, unknown = glossary.appendix_keys(appendix) if appendix else ([], [], [])
    rows = {k: tr for k, tr, kind, cnt in glossary.entries_for(source_pre, craft)}
    for k in keys:
        rows.setdefault(k, _row(glossary, k, craft))
    order = [k for k in keys if k not in UNITS] + sorted((k for k in rows if k not in keys), key=str.lower)
    order += [k for k in keys if k in UNITS]
    if not appendix:
        if "\\*" in source_pre or "*" in source_pre:
            marks.append("*")
        if "\\*\\*" in source_pre:
            marks.append("**")
        if "[" in source_pre.replace("[[IMG", ""):
            marks.append("[]")
    if re.search(r"\([^)]*,[^)]*\)", source_pre):
        marks.append("sizes")
    if not order and not marks:
        return "", unknown
    lines = ["## Kısaltmalar", "", "| Kısaltma | Türkçesi |", "|---|---|"]
    for k in order:
        lines.append(f"| {k} | {rows.get(k) or _row(glossary, k, craft)} |")
    for m in dict.fromkeys(marks):
        if m == "sizes":
            lines.append("| ( ) beden dizisi | beden sayıları: ilk değer ilk beden, parantez içindekiler sonraki bedenler |")
        else:
            lines.append(f"| {MARKS[m][0]} | {MARKS[m][1]} |")
    return "\n".join(lines) + "\n", unknown

IMG_RE = re.compile(r"^\[\[IMG:([^\]]+)\]\]$")
PAGE_W = 172      # mm, yazılabilir genişlik
ROW_H_MAX = 70    # mm, yan yana görsel satırı yüksekliği üst sınırı

def _groupable(im):
    """Satıra katılabilir: fotoğraflar ve küçük çizimler. Büyük (okunması gereken) şema/kroki tek başına kalır."""
    return im["kind"] == "photo" or max(im["w_mm"], im["h_mm"]) <= 150

def _light(block):
    """Görseller arasındaki kısa başlık/etiket blokları (ör. '# Mariager', 'Tasarım:')."""
    t = block.strip()
    if IMG_RE.match(t) or t.startswith("|"):
        return False
    if t.startswith("#"):
        return len(t.split()) <= 6
    return len(t) <= 40 and "\n" not in t

def _render_group(ids, imgs):
    aspects = [imgs[i]["w_mm"] / max(1, imgs[i]["h_mm"]) for i in ids]
    h = min(ROW_H_MAX, PAGE_W / sum(aspects))
    tags = "".join(f'<img src="{imgs[i]["file"]}" style="height:{h:.0f}mm">' for i in ids)
    return f'<div class="imgrow">{tags}</div>'

# "Sol: … Sağ: …", "Şekil 2: …" gibi tek satırlık resim alt yazısı
CAP_RE = re.compile(r"^(?:(?:Sol|Sağ|Üst|Alt|Orta|Ön|Arka)\s*[:–-]|(?:Şekil|Resim|Fotoğraf|Görsel)\s*\d*\s*[:.])")

STEP_RE = re.compile(r"\s*(?:\d+[.)]|[-*•])\s")

def _render_single(i, imgs, step=False):
    """step=True: görsel bir adım/madde metninin hemen altında (adım fotoğrafı): yüzdürülmez, akışta kendi yerinde ortalı kalır."""
    im = imgs[i]
    if im.get("kind") == "photo" and not step:
        w = 48 if im["h_mm"] > im["w_mm"] else 62       # fotoğraf: sağa yasla, metin yanından aksın
        return f'<div class="fr" style="width:{w}mm"><img src="{im["file"]}" style="width:100%"></div>'
    w = max(25, min(150, round(im["w_mm"] * 0.85)))
    html = f'<div class="imgblock"><img src="{im["file"]}" style="width:{w}mm"></div>'
    return html + ("\n\n::: {.imgtext}\n" + im["text_md"] + "\n:::" if im.get("text_md") else "")

def layout_images(body, manifest):
    """Görsel yerleşimi (kural tabanlı, kalıba özel değil):
    * yan yana gelen görseller (arada en çok 2 kısa başlık/etiket varsa) tek satıra dizilir;
      iki çizim/şema, arada başlık varsa gruplanmaz (şemalar kendi başlığında kalır)
    * tek fotoğraf sağa yaslanır, metin yanından akar (yer kaybı olmaz); madde/adım metninin hemen altındaki
      (adım) fotoğrafı yüzdürülmez, anlatımla birlikte kendi yerinde ortalı kalır; alt yazısı (Sol:/Sağ:/Şekil N:) görselin altında ortalı italik
    * tek çizim/şema/kroki ortalanmış blok olarak kalır"""
    imgs = {i["id"]: i for i in manifest["images"]}
    blocks = [b for b in re.split(r"\n\s*\n", body.strip()) if b.strip()]
    out, i = [], 0
    while i < len(blocks):
        m = IMG_RE.match(blocks[i].strip())
        if not m or m.group(1) not in imgs:
            if not m:
                out.append(blocks[i])
            i += 1
            continue
        group, lights, j = [m.group(1)], [], i + 1
        while True:
            k, tmp = j, []
            while k < len(blocks) and len(tmp) < 2 and _light(blocks[k]):
                tmp.append(blocks[k]); k += 1
            nm = IMG_RE.match(blocks[k].strip()) if k < len(blocks) else None
            if nm and nm.group(1) in imgs and _groupable(imgs[nm.group(1)]) and all(_groupable(imgs[g]) for g in group):
                kinds = [imgs[g]["kind"] for g in group] + [imgs[nm.group(1)]["kind"]]
                if tmp and all(kd == "diagram" for kd in kinds):
                    break
                group.append(nm.group(1)); lights += tmp; j = k + 1
            else:
                break
        out.extend(lights)
        cap = blocks[j].strip() if j < len(blocks) and "\n" not in blocks[j].strip() and CAP_RE.match(blocks[j].strip()) else None
        step = (i > 0 and bool(STEP_RE.match(blocks[i - 1]))) or bool(cap)     # alt yazılı görsel şekil gibi: yüzdürülmez
        out.append(_render_group(group, imgs) if len(group) > 1 else _render_single(group[0], imgs, step))
        if cap:                                                                  # alt yazı görselin altında, ortalı ve italik
            out.append("::: {.cap}\n" + cap + "\n:::")
            j += 1
        i = j
    # yanında akacak metni olmayan (sondaki) yüzen fotoğrafı, ardında yeterli metin kalacak yere kadar yukarı taşı
    def is_html(b):
        return b.startswith("<div")
    def is_head(b):
        return b.lstrip().startswith("#")
    for idx in range(len(out) - 1, -1, -1):
        if not out[idx].startswith('<div class="fr"'):
            continue
        after = 0
        for b in out[idx + 1:]:
            if is_html(b):
                break
            after += len(b)
        if after >= 600:
            continue
        j = idx
        while j > 0 and after < 600 and not is_html(out[j - 1]) and not is_head(out[j - 1]):
            j -= 1                                 # bölümün (başlığın) dışına taşınmaz: görsel kendi bölümünde kalır
            after += len(out[j])
        if after < 350:                            # bölümde yanında akacak yeterli metin yok: ortalı blok olarak bırak
            m = re.match(r'<div class="fr" style="width:(\d+)mm"><img src="([^"]+)"', out[idx])
            if m:
                out[idx] = f'<div class="imgblock"><img src="{m.group(2)}" style="width:{m.group(1)}mm"></div>'
                continue
        out.insert(j, out.pop(idx))
    return "\n\n".join(out)

def assemble_markdown(body, manifest, glossary, source_pre, craft, cfg, appendix=""):
    body = re.sub(r"\](?=\()", r"]\\", body)      # "[L, 1X](3X, 4X)" Markdown bağlantısı sanılmasın (beden grupları)
    md = layout_images(re.sub(r"\{\{\?([^}]+)\}\}", r'<span class="belirsiz">\1</span>', body), manifest)
    note = cfg.get("translation_note", "").strip()
    if note and "{{?" in body and cfg.get("unread_note"):
        note += " " + cfg["unread_note"].strip()
    if note:   # ilk başlığın hemen altına (sayfa sonunda tek başına kalmasın)
        blocks = md.split("\n\n")
        for n, b in enumerate(blocks):
            if b.startswith("# "):
                blocks.insert(n + 1, f"> **Çeviri notu.** {note}")
                break
        else:
            blocks.insert(0, f"> **Çeviri notu.** {note}")
        md = "\n\n".join(blocks)
    parts = [md.rstrip() + "\n"]
    if re.search(r"\bchart", source_pre, re.I):
        parts.append((ROOT / "domain" / "chart_symbols.md").read_text(encoding="utf-8"))
    if cfg.get("append_abbreviations", True):
        tbl, _ = abbreviation_table(glossary, source_pre, craft, appendix)
        if tbl:
            parts.append("::: {.abbr}\n" + tbl + ":::\n")      # kendi sayfasında, bölünmeden
    return "\n\n".join(p for p in parts if p.strip()) + "\n"

RELAX_CSS = """
/* otomatik düzen onarımı: bölünemeyen bloklar sayfa boşluğu yaratıyorsa bölünmeye izin ver */
table,.imgtext,.imgrow,.imgblock,.fr,.abbr table{page-break-inside:auto !important}
h1,h2,h3,h4{page-break-after:avoid !important}
"""

def layout_problems(pdf_path, min_chars=150):
    """PDF düzen denetimi (metin değil sayfa): içeriği neredeyse boş sayfalar. Son sayfa kısa olabilir, atlanır.
    Döner: [(sayfa_no, açıklama)]"""
    import pymupdf
    out = []
    with pymupdf.open(str(pdf_path)) as d:
        for i, pg in enumerate(d):
            txt = re.sub(r"\s+", " ", pg.get_text()).strip()
            txt = re.sub(r"\s\d{1,3}$", "", txt)          # sayfa numarası
            if len(txt) < min_chars and not pg.get_image_info() and i < len(d) - 1:
                out.append((i + 1, f"sayfa {i + 1} neredeyse boş ({len(txt)} karakter: “{txt[:40]}”)"))
    return out

IMG_TAG = re.compile(r"<img [^>]*>")
BOTTOM_PT, MIN_SCALE = 51, 0.6      # alt kenar boşluğu (18 mm); küçültme alt sınırı

def _content(pg):
    """Sayfadaki içerik kutuları [(y0, y1, tür, karakter)], üstten alta; sayfa numarası alanı hariç."""
    H = pg.rect.height
    items = [(b[1], b[3], "t", len(b[4].strip())) for b in pg.get_text("blocks") if b[6] == 0 and b[3] < H - BOTTOM_PT + 4]
    items += [(i["bbox"][1], i["bbox"][3], "i", 0) for i in pg.get_image_info()]
    return sorted(items)

def fit_candidate(pdf_path, skip=()):
    """Sayfa sonunda büyük boşluk bırakıp sonraki sayfanın başına geçen tek görseli bulur.
    Döner: (belge_içi_görsel_sırası, ölçek) ya da None. Ölçek, görselin o boşluğa sığması için gereken orandır."""
    import pymupdf
    with pymupdf.open(str(pdf_path)) as d:
        seen = 0
        for j in range(len(d)):
            infos = d[j].get_image_info()
            if j > 0 and infos:
                prev, cur = _content(d[j - 1]), _content(d[j])
                im = next((c for c in cur if c[2] == "i"), None)
                above = [c for c in cur if c[1] <= im[0] + 1 and c[2] == "t"] if im else []
                if prev and im and seen not in skip and sum(c[3] for c in above) <= 120:
                    top = min([c[0] for c in above] + [im[0]])
                    gap = d[j - 1].rect.height - BOTTOM_PT - max(c[1] for c in prev)
                    ih = im[1] - im[0]
                    scale = (gap - (im[0] - top)) / ih * 0.97
                    if MIN_SCALE <= scale < 1:
                        return seen, scale
            seen += len(infos)
    return None

def _scale_img(html, idx, scale):
    """Belgedeki idx. <img>'i (yalnızca .imgblock içindeyse) ölçekler. Değişmediyse None."""
    tags = list(IMG_TAG.finditer(html))
    if idx >= len(tags):
        return None
    m = tags[idx]
    if not html[:m.start()].rstrip().endswith('<div class="imgblock">'):
        return None
    tag = re.sub(r"(width|height):(\d+(?:\.\d+)?)mm", lambda x: f"{x.group(1)}:{float(x.group(2)) * scale:.1f}mm", m.group(), count=1)
    return html[:m.start()] + tag + html[m.end():] if tag != m.group() else None

def _pages(pdf):
    import pymupdf
    with pymupdf.open(str(pdf)) as d:
        return len(d)

def fit_images(h, pdf_path, log=None, max_rounds=4):
    """Boşluk dolduran küçültme döngüsü: bir sonraki sayfaya taşan görseli, önceki sayfadaki boşluğa sığacak kadar
    küçültüp yeniden üretir; sayfa sayısı azalmazsa geri alır."""
    pdf_path = Path(pdf_path)
    skip, done = set(), []
    for _ in range(max_rounds):
        c = fit_candidate(pdf_path, skip)
        if not c:
            break
        idx, scale = c
        html = h.read_text(encoding="utf-8")
        new = _scale_img(html, idx, scale)
        if not new:
            skip.add(idx); continue
        before = _pages(pdf_path)
        h.write_text(new, encoding="utf-8")
        trial = pdf_path.with_suffix(".deneme.pdf")
        subprocess.run(["weasyprint", str(h), str(trial)], check=True, capture_output=True)
        if _pages(trial) < before and not layout_problems(trial):
            trial.replace(pdf_path)
            done.append((idx, round(scale, 2)))
        else:
            trial.unlink()
            h.write_text(html, encoding="utf-8")
            skip.add(idx)
    return done

def to_pdf(md_path, pdf_path, title):
    """HTML → PDF. Boş/yetim sayfa çıkarsa bir kez gevşetilmiş stille yeniden dener, düzgün olanı tutar.
    Döner: kalan düzen sorunları listesi."""
    md_path, pdf_path = Path(md_path), Path(pdf_path)
    css = md_path.parent / "style.css"
    shutil.copy(ROOT / "assets" / "style.css", css)
    html = subprocess.run(["pandoc", str(md_path), "-f", "markdown+pipe_tables+fenced_divs+raw_html+hard_line_breaks",
                           "-t", "html5", "--wrap=none"], capture_output=True, text=True, check=True).stdout
    # araya görsel girince bölünen numaralı liste: <ol start="3"> numarasını WeasyPrint saymıyor → sayaçla ver
    html = re.sub(r'<ol start="(\d+)"([^>]*)>', lambda m: f'<ol{m.group(2)} style="counter-reset:list-item {int(m.group(1)) - 1}">', html)
    # "Şema 2" gibi kısa etiket paragrafı, hemen ardından gelen görselden ayrı sayfaya düşmesin
    html = re.sub(r'<p>([^<]{1,40})</p>(\s*<div class="(?:imgblock|imgrow|fr)")', r'<p class="keepnext">\1</p>\2', html)
    h = md_path.with_suffix(".html")
    h.write_text(f'<html><head><meta charset="utf-8"><title>{title}</title><link rel="stylesheet" href="style.css"></head><body>{html}</body></html>', encoding="utf-8")
    subprocess.run(["weasyprint", str(h), str(pdf_path)], check=True, capture_output=True)
    probs = layout_problems(pdf_path)
    if not probs:
        fit_images(h, pdf_path)
    if probs:
        first = pdf_path.with_suffix(".ilk.pdf")
        shutil.move(pdf_path, first)
        css.write_text(css.read_text(encoding="utf-8") + RELAX_CSS, encoding="utf-8")
        subprocess.run(["weasyprint", str(h), str(pdf_path)], check=True, capture_output=True)
        p2 = layout_problems(pdf_path)
        if len(p2) < len(probs):
            probs = p2
            first.unlink()
        else:
            shutil.move(first, pdf_path)
    return probs
