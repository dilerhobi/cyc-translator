"""Metin katmanı olmayan (taranmış / ekran görüntüsü) sayfalar: fotoğrafları görüntü işlemeyle kırp, yazıyı görsel destekli LLM ile oku.

Hibrit: koordinatı LLM'e bırakmayız. Fotoğraf bölgelerini renk/doku ölçüsüyle biz buluruz (her çalıştırmada aynı sonuç),
LLM yalnızca sayfadaki yazıyı okur ve numaralı kırpıntıların metinde nereye düştüğünü işaretler. Çıktı, normal `extract()`
çıktısıyla aynı biçimdedir (`[[IMG:id]]` işaretli düz metin + manifest görselleri); sonraki aşamalar değişmez.

Hiçbir şey belirli bir PDF'e özel değildir. Okunan metin görselden gelir: hata ihtimali vardır, bu yüzden sayfalar ikinci
bir modelle görselle karşılaştırılır ve bulgular rapora UYARI olarak düşer (düzeltme yapılmaz).
"""
import io, re, hashlib
from collections import deque
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont

def _font(size):
    for f in ("/System/Library/Fonts/Helvetica.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(f, size)
        except Exception:  # noqa
            continue
    return ImageFont.load_default()

# ---- ayarlar (config.yaml → scan ile ezilir)
DEFAULTS = {"enabled": True, "model": "meta-llama/llama-4-maverick", "verify_model": "anthropic/claude-haiku-5.5",
            "scale": 3, "max_cost": 0.30, "verify": True}
MIN_TEXT_CHARS = 20          # sayfadaki gerçek metin bu kadardan azsa metin katmanı yok sayılır
MIN_COVER = 0.5              # sayfayı bu oranda kaplayan bir görsel varsa "tam sayfa görsel"
SAT_T = 0.22                 # bu doygunluğun üstü "renkli"
MIN_AREA = 0.012             # kırpıntı sayfanın en az bu oranı (ikon/leke eleme)

READ_SYSTEM = """Sen bir tığ işi / örgü kalıbı sayfasını İngilizce olarak aynen metne döken titiz bir okuyucusun.
Sana tam sayfa bir görsel ve (varsa) o sayfadan kırpılmış numaralı fotoğraflar verilir (img1, img2, … sırayla).\nTam sayfa görselde fotoğraflar KIRMIZI ÇERÇEVE ve imgK etiketiyle işaretlidir (çerçeve ve etiket kaynakta yoktur, yazma).
KURALLAR:
- Yalnızca ön plandaki yazıyı yaz. Arka sayfadan sızan soluk/ters yazıyı (show-through), uygulama ikonlarını ve araç çubuklarını YAZMA.
- Sayfada olmayan hiçbir şey ekleme; özetleme, çevirme, düzeltme, yorum yok. Her sayıyı, kısaltmayı, parantezi, köşeli parantezi ve yıldızı aynen koru.
- Başlıkları '#', '##' ile, madde işaretlerini '- ' ile yaz. Tablo varsa '|' ile Markdown tablo yaz.
- Bir fotoğraf sayfada metnin neresindeyse tam o yere (kırmızı çerçevenin yukarıdan aşağıya okuma sırasında hangi satırın/maddenin altında ya da üstünde durduğuna bak; çerçeveden önce görünen tüm satırları önce yaz) ![imgK](x) yazılı tek bir satır koy (K = fotoğraf numarası). Her fotoğrafı en çok bir kez yaz. Fotoğrafın alt yazısı varsa hemen altına yaz.
- Okuyamadığın kelime/sayı yerine [okunamadı] yaz; tahmin etme.
- Sayfada hiç okunur yazı yoksa yalnızca YAZI YOK yaz.
Yalnızca sayfa içeriğini döndür."""

VERIFY_SYSTEM = """Sana bir sayfa görseli ve o sayfadan okunmuş bir metin verilir. Metnin görselle UYUŞMAYAN yerlerini bul.
Yalnızca şunları bildir: yanlış okunmuş sayı/kısaltma/kelime, görselde olmayan (uydurulmuş) satır, görselde olup metinde eksik olan satır.
Biçim farklarını (başlık işareti, madde işareti, satır kırılması), arka sayfadan sızan soluk yazıyı, kırmızı çerçeve/imgK etiketlerini ve ![imgK](x) satırlarını YOK SAY.
Her bulgu için tek satır: FARK | okunan: "…" | görselde: "…"
Fark yoksa yalnızca: TAMAM"""


def merged_cfg(cfg):
    return {**DEFAULTS, **((cfg or {}).get("scan") or {})}


def make_llms(cfg, provider=None):
    """(okuyucu, doğrulayıcı) LLM'leri. Doğrulama kapalıysa ikincisi None."""
    from .llm import get_llm
    sc = merged_cfg(cfg)
    reader = get_llm(cfg, sc.get("provider") or provider, sc["model"], extra={"temperature": 0})
    reader.max_cost = sc["max_cost"]
    verifier = None
    if sc["verify"]:
        verifier = get_llm(cfg, sc.get("provider") or provider, sc["verify_model"], extra={"temperature": 0})
        verifier.max_cost = sc["max_cost"]
    return reader, verifier


# ---------------------------------------------------------------- tespit
def page_picture(doc, page):
    """Sayfanın tam sayfa görseli ve rect'i: (xref, rect). Yoksa None."""
    best = None
    for im in page.get_images(full=True):
        for r in page.get_image_rects(im[0]):
            cover = (r.width * r.height) / (page.rect.width * page.rect.height)
            if cover >= MIN_COVER and (best is None or cover > best[0]):
                best = (cover, im[0], r)
    return (best[1], best[2]) if best else None


def is_scanned_page(doc, page):
    """Metin katmanı (neredeyse) yok ve sayfayı büyük bir görsel kaplıyor."""
    if len(page.get_text().strip()) >= MIN_TEXT_CHARS:
        return False
    return page_picture(doc, page) is not None


def page_bitmap(doc, page):
    """(PIL görsel, pt/px ölçeği). Gömülü görsel varsa özgün çözünürlükte, okunamazsa sayfa 200 dpi çizilir."""
    pic = page_picture(doc, page)
    if pic:
        try:
            im = Image.open(io.BytesIO(doc.extract_image(pic[0])["image"])).convert("RGB")
            return im, pic[1].width / im.width
        except Exception:  # noqa — alfa/renk uzayı sorunu: sayfayı çizerek devam
            pass
    pix = page.get_pixmap(dpi=200)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples), 72 / 200


# ---------------------------------------------------------------- fotoğraf bulma (LLM yok)
def find_photos(img):
    """Renkli/dokulu yoğun bölgeler = fotoğraf. Düşük doygunluklu yazı ve show-through sayılmaz.
    Döner: [(x0, y0, x1, y1)] okuma sırasında (üstten alta, soldan sağa)."""
    a = np.asarray(img).astype(float) / 255
    h, w = a.shape[:2]
    mx, mn = a.max(2), a.min(2)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6), 0)
    colored = (sat > SAT_T) & (mx > 0.15)
    cell = max(4, round(w / 75))
    gh, gw = h // cell, w // cell
    if gh < 3 or gw < 3:
        return []
    cf = colored[:gh * cell, :gw * cell].reshape(gh, cell, gw, cell).mean((1, 3))
    d = cf > 0.45
    for _ in range(2):                    # küçük boşlukları kapat
        d2 = d.copy()
        d2[1:] |= d[:-1]; d2[:-1] |= d[1:]; d2[:, 1:] |= d[:, :-1]; d2[:, :-1] |= d[:, 1:]
        d = d2
    seen = np.zeros_like(d); boxes = []
    for y in range(gh):
        for x in range(gw):
            if d[y, x] and not seen[y, x]:
                q = deque([(y, x)]); seen[y, x] = True; ys, xs = [], []
                while q:
                    cy, cx = q.popleft(); ys.append(cy); xs.append(cx)
                    for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
                        if 0 <= ny < gh and 0 <= nx < gw and d[ny, nx] and not seen[ny, nx]:
                            seen[ny, nx] = True; q.append((ny, nx))
                b = (min(xs) * cell, min(ys) * cell, (max(xs) + 1) * cell, (max(ys) + 1) * cell)
                if (b[2] - b[0]) * (b[3] - b[1]) >= MIN_AREA * w * h:
                    boxes.append(b)
    strong = colored & (sat > 0.30)       # her kutuyu güçlü renkli piksellerin sıkı sınırına daralt
    tight = []
    for x0, y0, x1, y1 in boxes:
        ys, xs = np.where(strong[y0:y1, x0:x1])
        if len(ys) < 50 * (cell / 8) ** 2:
            continue
        tx0, tx1 = np.percentile(xs, [0.5, 99.5]); ty0, ty1 = np.percentile(ys, [0.5, 99.5])
        tight.append([x0 + int(tx0), y0 + int(ty0), x0 + int(tx1), y0 + int(ty1)])
    gap = max(6, round(w * 0.02))         # birbirine değen/çok yakın kutular tek fotoğraf (önce/sonra çiftleri)
    merged = True
    while merged:
        merged = False
        for i in range(len(tight)):
            for j in range(i + 1, len(tight)):
                p, q = tight[i], tight[j]
                if p[0] < q[2] + gap and q[0] < p[2] + gap and p[1] < q[3] + gap and q[1] < p[3] + gap:
                    tight[i] = [min(p[0], q[0]), min(p[1], q[1]), max(p[2], q[2]), max(p[3], q[3])]
                    del tight[j]; merged = True; break
            if merged:
                break
    pad = round(w * 0.035)
    dark = (mx < 0.72) & (sat < 0.18)     # yazı pikselleri: koyu ve renksiz

    def grow(b):                          # her yönde en çok `pad` px dolgu; yazıya gelince dur
        x0, y0, x1, y1 = b
        for _ in range(pad):
            if y0 > 0 and dark[y0 - 1, x0:x1].mean() < 0.004: y0 -= 1
            else: break
        for _ in range(pad):
            if y1 < h and dark[y1, x0:x1].mean() < 0.004: y1 += 1
            else: break
        for _ in range(pad):
            if x0 > 0 and dark[y0:y1, x0 - 1].mean() < 0.004: x0 -= 1
            else: break
        for _ in range(pad):
            if x1 < w and dark[y0:y1, x1].mean() < 0.004: x1 += 1
            else: break
        return (x0, y0, x1, y1)
    row = max(1, h // 20)
    return sorted((grow(b) for b in tight), key=lambda b: (b[1] // row, b[0]))


# ---------------------------------------------------------------- LLM çağrıları (önbellekli)
def _cached(cache_dir, llm, system, user, images):
    key = hashlib.sha1((llm.fingerprint + system + user).encode() + b"".join(Path(i).read_bytes() for i in images)).hexdigest()
    cf = Path(cache_dir) / f"scan_{key}.txt"
    if cf.exists():
        return cf.read_text(encoding="utf-8")
    txt = llm.complete(system, user, images=images)
    Path(cache_dir).mkdir(exist_ok=True)
    cf.write_text(txt, encoding="utf-8")
    return txt


_IMG_MARK = re.compile(r"^\s*!\[img(\d+)\]\([^)]*\)\s*(?:\{[^}]*\})?\s*$", re.M)


def _flat_markdown(txt):
    """LLM'in Markdown'ını normal extract() düzyazısına yaklaştır: '#' ve '**' atılır, tablo satırları 'a — b' olur."""
    out = []
    for ln in txt.splitlines():
        s = ln.rstrip()
        if re.fullmatch(r"\s*\|?[\s:\-|]+\|?\s*", s) and "-" in s:      # tablo ayırıcı satırı
            continue
        if s.lstrip().startswith("|"):
            cells = [c.strip() for c in s.strip().strip("|").split("|")]
            s = " — ".join(c for c in cells if c)
        h = re.match(r"^\s*(#{1,6})\s*(.*\S)\s*$", s)
        s = s.replace("**", "")
        if h:     # başlık düzeyi kaybolmasın: çevirici işareti aynen taşır, postprocess `##` başlığına çevirir
            out.extend(["", f"[[H:{h.group(1)}]] {h.group(2).replace('**', '')}", ""])
            continue
        out.append(s)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def read_page(no, img, scale, img_dir, work_dir, readers, cfg, log=print):
    """Bir taranmış sayfayı işler. Döner (paragraflar: [str], manifest_görselleri: [dict], sorunlar: [(seviye, başlık, ayrıntı)])."""
    reader, verifier = readers
    sc = merged_cfg(cfg)
    work_dir.mkdir(parents=True, exist_ok=True)
    boxes = find_photos(img)
    crops = []
    for k, b in enumerate(boxes, 1):
        iid = f"img_p{no}_{k}"
        crop = img.crop(b)
        crop.save(img_dir / f"{iid}.png")
        from .extract import _image_kind
        crops.append({"k": k, "id": iid, "kind": _image_kind(crop),
                      "w_mm": round((b[2] - b[0]) * scale * 25.4 / 72, 1), "h_mm": round((b[3] - b[1]) * scale * 25.4 / 72, 1),
                      "path": img_dir / f"{iid}.png"})
    big = work_dir / f"page{no}_x{sc['scale']}.png"
    marked = img.resize((img.width * sc["scale"], img.height * sc["scale"]), Image.LANCZOS)
    dr = ImageDraw.Draw(marked)             # fotoğrafların sayfadaki yerini modele göster: kırmızı çerçeve + imgK etiketi
    for c, b in zip(crops, boxes):
        bx = [v * sc["scale"] for v in b]
        dr.rectangle(bx, outline=(255, 0, 0), width=6)
        dr.rectangle((bx[0], bx[1], bx[0] + 120, bx[1] + 44), fill=(255, 0, 0))
        dr.text((bx[0] + 8, bx[1] + 8), f"img{c['k']}", fill=(255, 255, 255), font=_font(30))
    marked.save(big)
    names = ", ".join(f"img{c['k']}" for c in crops) or "(yok)"
    user = f"SAYFA {no}. İlk görsel tam sayfa; sonrakiler sırayla şu fotoğraf kırpıntıları: {names}. Sayfayı baştan sona yaz."
    log(f"  taranmış sayfa {no}: {len(crops)} fotoğraf, okunuyor…")
    raw = _cached(work_dir, reader, READ_SYSTEM, user, [str(big)] + [str(c["path"]) for c in crops])
    issues = []
    if raw.strip().upper().startswith("YAZI YOK") and not crops:
        return [], [], issues
    # resim işaretleri: yalnızca var olan numaralar, her biri bir kez; kalanlar sayfa sonuna
    by_k = {c["k"]: c for c in crops}
    used, bogus = set(), []

    def mark(m):
        k = int(m.group(1))
        if k not in by_k:
            bogus.append(k); return ""
        if k in used:
            return ""
        used.add(k)
        return f"\x00IMG{k}\x00"
    body = _IMG_MARK.sub(mark, raw)
    if bogus:
        issues.append(("UYARI", f"Taranmış sayfa {no}: olmayan resim işareti atıldı", ", ".join(f"img{k}" for k in sorted(set(bogus)))))
    body = _flat_markdown(body.replace("YAZI YOK", ""))
    paras = []
    for blk in re.split(r"\n\s*\n", body):
        blk = blk.strip()
        if not blk:
            continue
        parts = re.split(r"\x00IMG(\d+)\x00", blk)       # metin, k, metin, k …
        for idx, part in enumerate(parts):
            if idx % 2:
                paras.append(f"[[IMG:{by_k[int(part)]['id']}]]")
            elif part.strip():
                paras.append(part.strip())
    for c in crops:                                       # işaretlenmeyen fotoğraf kaybolmasın
        if c["k"] not in used:
            paras.append(f"[[IMG:{c['id']}]]")
            issues.append(("UYARI", f"Taranmış sayfa {no}: fotoğraf metinde işaretlenmedi, sayfa sonuna eklendi", c["id"]))
    if verifier is not None and paras:
        text_only = "\n\n".join(p for p in paras if not p.startswith("[[IMG:"))
        ver = _cached(work_dir, verifier, VERIFY_SYSTEM, f"SAYFA {no}. Okunan metin:\n\n{text_only}", [str(big)])
        for ln in ver.splitlines():
            if ln.strip().upper().startswith("FARK"):
                issues.append(("UYARI", f"Taranmış sayfa {no}: görselle uyuşmayan okuma", re.sub(r"^FARK\s*\|\s*", "", ln.strip())))
    images = [{"id": c["id"], "page": no, "file": f"images/{c['id']}.png", "kind": c["kind"], "w_mm": c["w_mm"], "h_mm": c["h_mm"]} for c in crops]
    return paras, images, issues
