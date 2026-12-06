"""Web sayfası → kalıp metni. `extract.extract()` ile aynı çıktıyı üretir (source.txt, manifest.json, images/),
sonraki aşamalar (ön işleme, çeviri, denetim, PDF) değişmez.

Akış: indir (kodlama çöz, yerel/özel adreslere izin verme) → ana içerik (trafilatura) → satır satır numarala →
model yalnızca "kalıp dışı" satır numaralarını (menü, yorum, alt bilgi, reklam…) ve kaynak dilini söyler (metne dokunmaz) →
görselleri indir (küçükleri/tekrarları ele) → `[[IMG:id]]` işaretli düz metin.
Emin olunmayan satır TUTULUR: kalıp satırı kaybetmek, fazladan menü satırı çevirmekten kötüdür.
"""
import re, json, hashlib, ipaddress, socket, io
import urllib.request, urllib.parse, urllib.error
from pathlib import Path

MAX_HTML = 8 * 1024 * 1024
MAX_IMG = 12 * 1024 * 1024
UA = "Mozilla/5.0 (compatible; cyc-translator)"
IMG_LINE = re.compile(r"^!\[[^\]]*\]\(([^)\s]+)[^)]*\)$")

CLASSIFY_SYSTEM = """You clean web pages that contain a knitting or crochet pattern. You get the page's text, one numbered line per entry.
Decide which lines are NOT part of the pattern itself and return ONLY JSON: {"lang": "<ISO 639-1 code of the pattern's language>", "drop": [line numbers]}.

DROP: site chrome and navigation (menus, "back to top", "mobile/full version" links, login, profile/friends links), post metadata (date, author, likes,
share/bookmark buttons, view counters), comments and replies, ads, "related posts", subscription prompts, footers, cookie notices, site/diary titles repeated in a footer.
KEEP (never drop): the pattern title, the descriptive intro sentence(s) about the garment, sizes, materials, gauge, abbreviations/glossaries, every instruction row/round, tables, notes, finishing,
designer credit and copyright/permission notes, and anything you are unsure about.
If a line has numbers, stitch counts or looks like an instruction, keep it. When in doubt, keep. Output the JSON only."""


def _check_host(host):
    """Yerel/özel ağ adreslerine istek atma (sunucu ev ağında çalışıyor)."""
    if not host:
        raise ValueError("adres geçersiz")
    for fam, _t, _p, _c, sa in socket.getaddrinfo(host, None):
        ip = ipaddress.ip_address(sa[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            raise ValueError("bu adrese erişime izin verilmiyor (yerel/özel ağ)")


class _Guard(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _check_url(url):
    u = urllib.parse.urlparse(url)
    if u.scheme not in ("http", "https"):
        raise ValueError("yalnızca http/https adresleri desteklenir")
    _check_host(u.hostname)


def _get(url, limit, timeout=25):
    _check_url(url)
    op = urllib.request.build_opener(_Guard)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*", "Accept-Language": "en,ru;q=0.8,*;q=0.5"})
    with op.open(req, timeout=timeout) as r:
        data = r.read(limit + 1)
        if len(data) > limit:
            raise ValueError("içerik çok büyük")
        return data, r.headers, r.geturl()


def decode_html(raw, headers=None):
    """Kodlama: HTTP başlığı → <meta charset> → otomatik tespit → utf-8."""
    cands = []
    if headers is not None:
        cands.append(headers.get_content_charset())
    m = re.search(rb"charset\s*=\s*[\"']?([\w-]+)", raw[:4000], re.I)
    if m:
        cands.append(m.group(1).decode("ascii", "ignore"))
    for c in cands:
        if c:
            try:
                return raw.decode(c)
            except (LookupError, UnicodeDecodeError):
                pass
    try:
        from charset_normalizer import from_bytes
        best = from_bytes(raw).best()
        if best:
            return str(best)
    except ImportError:
        pass
    return raw.decode("utf-8", "replace")


def fetch_page(url):
    raw, headers, final = _get(url, MAX_HTML)
    return decode_html(raw, headers), final


def next_page(html, base):
    m = re.search(r"<link[^>]+rel=[\"']next[\"'][^>]*href=[\"']([^\"']+)", html, re.I) or \
        re.search(r"<link[^>]+href=[\"']([^\"']+)[\"'][^>]*rel=[\"']next[\"']", html, re.I)
    return urllib.parse.urljoin(base, m.group(1)) if m else None


def page_lines(html, base):
    """HTML → (başlık, satırlar). Satır = metin satırı ya da ('![](url)') görsel satırı. Tablo satırları '|' ile kalır."""
    import trafilatura
    txt = trafilatura.extract(html, url=base, include_tables=True, include_images=True, include_formatting=False,
                              favor_recall=True, output_format="txt") or ""
    meta = trafilatura.extract_metadata(html)
    title = (meta.title if meta and meta.title else "").strip()
    lines = []
    for ln in txt.splitlines():
        ln = ln.strip()
        if not ln or ln == "-":
            continue
        ln = re.sub(r"^[•·▪◦]\s*", "- ", ln)
        m = IMG_LINE.match(ln)
        if m:
            ln = f"![]({urllib.parse.urljoin(base, m.group(1))})"
        lines.append(ln)
    return title, lines


def _cyrillic_lang(text):
    letters = re.findall(r"[^\W\d_]", text)
    if letters and sum(1 for c in letters if "Ѐ" <= c <= "ӿ") > 0.3 * len(letters):
        return "ru"
    return None


def classify(lines, llm, log=print):
    """Model yalnızca kaynak dilini ve kalıp dışı satır numaralarını söyler. Döner: (lang, drop_ids kümesi, uyarı)."""
    idx = [i for i, l in enumerate(lines) if not IMG_LINE.match(l)]
    if len(idx) > 500:       # çok uzun sayfa: kenarlar (menü/yorum genelde orada), ortası olduğu gibi kalır
        idx = idx[:220] + idx[-220:]
    listing = "\n".join(f"{i}: {lines[i][:110]}" for i in idx)
    try:
        raw = llm.complete(CLASSIFY_SYSTEM, listing)
        data = json.loads(re.search(r"\{.*\}", raw, re.S).group(0))
        drop = {int(x) for x in data.get("drop", []) if str(x).lstrip("-").isdigit()} & set(idx)
        lang = str(data.get("lang") or "").lower()[:2] or None
    except Exception as e:  # noqa — sınıflandırma başarısızsa hiçbir satır atılmaz
        log(f"  sayfa temizleme modeli yanıt vermedi ({e}); satırlar olduğu gibi tutuluyor")
        return None, set(), "Sayfa temizleme (menü/yorum ayıklama) çalışmadı: sayfadaki tüm metin çevrildi, gereksiz satırlar olabilir"
    # koruma: sayı yoğun satırlar (talimat/tablo) asla atılmaz; çok fazla atma güvenilmez
    drop = {i for i in drop if len(re.findall(r"\d+", lines[i])) < 4}
    tail = int(0.75 * len(lines))       # atılabilir bölge: sayfa başı (kısa menü/bağlantı satırları) ve son çeyrek (yorum, alt bilgi)
    head = int(0.12 * len(lines))       # kalıbın ortasındaki kısa satırlar (alt başlıklar: "Gauge", "Finishing") menü gibi görünebilir: yalnız baş ve son bölgede atılır
    drop = {i for i in drop if i >= tail or (i < head and len(lines[i]) <= 60)}
    kept = sum(len(lines[i]) for i in range(len(lines)) if i not in drop)
    total = sum(len(l) for l in lines) or 1
    if (total - kept) / total > 0.5:
        return lang, set(), "Sayfa temizleme metnin yarısından fazlasını atmak istedi; güvenilmedi, tüm metin çevrildi"
    return lang, drop, None


def _paragraphs(lines):
    """Satırları paragraflara ayır: art arda liste/tablo satırları aynı blokta kalır, düz satırlar ayrı paragraf olur."""
    listy = lambda l: l.startswith(("- ", "|")) or bool(re.match(r"^\d+[.)]\s", l))
    out, cur = [], []
    for l in lines:
        if cur and not (listy(l) and listy(cur[-1])):
            out.append("\n".join(cur)); cur = []
        cur.append(l)
    if cur:
        out.append("\n".join(cur))
    return out


def download_images(urls, img_dir, dpi=150, min_px=120, max_n=60, log=print):
    """URL listesi → {url: manifest girdisi}. Küçük (ikon/izleyici) ve tekrar eden görseller atılır."""
    from PIL import Image
    from .extract import image_kind
    img_dir.mkdir(parents=True, exist_ok=True)
    res, seen = {}, {}
    n = 0
    for u in urls:
        if u in res or n >= max_n:
            continue
        try:
            raw, _h, _f = _get(u, MAX_IMG, timeout=25)
            im = Image.open(io.BytesIO(raw)); im.load()
        except Exception as e:  # noqa
            log(f"  görsel alınamadı: {u[:80]} ({e})")
            continue
        if im.width < min_px or im.height < min_px:
            continue
        sha = hashlib.sha1(raw).hexdigest()
        if sha in seen:
            res[u] = seen[sha]
            continue
        n += 1
        iid = f"img_p1_{n}"
        if im.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", im.size, "white")
            im = im.convert("RGBA"); bg.paste(im, mask=im.split()[3]); im = bg
        else:
            im = im.convert("RGB")
        im.save(img_dir / f"{iid}.png")
        ent = {"id": iid, "page": 1, "file": f"images/{iid}.png", "kind": image_kind(im),
               "w_mm": round(im.width * 25.4 / dpi, 1), "h_mm": round(im.height * 25.4 / dpi, 1)}
        res[u] = seen[sha] = ent
    return res


def extract_web(url, out_dir, cfg, llm, html=None, log=print, max_pages=5):
    """Sayfayı indirip `out_dir`'e source.txt + manifest.json + images/ yazar. Döner: (metin, manifest). `html` verilirse indirme atlanır."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    log(f"  sayfa indiriliyor: {url}")
    if html is None:
        html, final = fetch_page(url)
    else:
        final = url
    title, lines = page_lines(html, final)
    pages, seen_urls = 1, {final}
    while pages < max_pages:                     # <link rel="next"> varsa sonraki sayfaları ekle
        nxt = next_page(html, final)
        if not nxt or nxt in seen_urls:
            break
        seen_urls.add(nxt)
        try:
            html, final = fetch_page(nxt)
        except Exception as e:  # noqa
            log(f"  sonraki sayfa alınamadı: {e}")
            break
        _t, more = page_lines(html, final)
        lines += more
        pages += 1
    if not [l for l in lines if not IMG_LINE.match(l)]:
        raise RuntimeError("sayfada okunabilir kalıp metni bulunamadı (JavaScript ile yüklenen bir sayfa olabilir)")
    log(f"  {len(lines)} satır alındı, kalıp dışı satırlar ayıklanıyor")
    lang, drop, warn = classify(lines, llm, log)
    if not lang:
        lang = _cyrillic_lang(" ".join(lines)) or "en"
    dropped = [f"{lines[i][:70]}" for i in sorted(drop)]
    kept = [l for i, l in enumerate(lines) if i not in drop]
    img_urls = [IMG_LINE.match(l).group(1) for l in kept if IMG_LINE.match(l)]
    log(f"  {len(img_urls)} görsel indiriliyor")
    imgs = download_images(img_urls, out_dir / "images", log=log)
    final_lines, used = [], set()
    for l in kept:
        m = IMG_LINE.match(l)
        if not m:
            final_lines.append(l)
        elif m.group(1) in imgs and imgs[m.group(1)]["id"] not in used:
            used.add(imgs[m.group(1)]["id"])
            final_lines.append(f"[[IMG:{imgs[m.group(1)]['id']}]]")
    manifest_images = [e for e in {e["id"]: e for e in imgs.values()}.values() if e["id"] in used]
    for e in set(map(lambda e: e["id"], imgs.values())) - used:      # kullanılmayan (tekrar) görsel dosyaları silinir
        (out_dir / "images" / f"{e}.png").unlink(missing_ok=True)
    text = "\n\n".join(_paragraphs(final_lines)).strip() + "\n"
    (out_dir / "source.txt").write_text(text, encoding="utf-8")
    manifest = {"pdf": url, "pages": pages, "images": manifest_images, "dropped_repeated_lines": [],
                "dropped_boilerplate": [f"web: {d}" for d in dropped],
                "web": {"url": url, "title": title, "lang": lang, "pages": pages, "dropped": len(dropped), "warn": warn}}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return text, manifest
