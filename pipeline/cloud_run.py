"""Bulut çalıştırıcı (GitHub Actions içinde): R2'den iş girdisini alır, hattı koşturur, çıktıyı R2'ye yazar.

  python -m pipeline.cloud_run JOB_ID [translate|rebuild]

R2 düzeni (bucket R2_BUCKET, varsayılan cyc-translator):
  private/bundle.zip(+.sha256)   domain/ ve prompts/ (repoda yok; başlangıçta açılır)
  jobs/<id>/job.json             {"kind": "pdf"|"url", "url": …, "filename": …, "title": …}
  jobs/<id>/in.pdf               kind=pdf ise girdi
  jobs/<id>/edit/ceviri_ham.md   (rebuild) elle düzeltilmiş çeviri gövdesi
  jobs/<id>/out/…                çıktılar (ceviri.pdf, rapor.md, images/, .cache/*.json …)
  jobs/<id>/progress.json        {"stage", "label", "pct", "t"}
  jobs/<id>/result.json          bitiş özeti ({"status": "done"|"failed", …})
  jobs/<id>/log.txt              ayrıntılı log (özel)

GİZLİLİK: repo public olduğu için Actions log'una (stdout) yalnız aşama adı ve yüzde yazılır; kalıp metni, URL,
dosya adı, hata ayrıntısı yazılmaz. Hepsi R2'deki log.txt'ye gider.
"""
import os, sys, re, json, time, hmac, hashlib, zipfile, io, mimetypes, traceback, tempfile, shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUCKET = os.environ.get("R2_BUCKET", "cyc-translator")
STAGES = {1: "kaynak okunuyor", 2: "ön işleme", 3: "çeviri", 4: "denetimler", 5: "PDF üretiliyor"}
MAX_UPLOAD = 25 * 1024 * 1024


def make_s3():
    import boto3
    from botocore.config import Config
    try:
        conf = Config(request_checksum_calculation="when_required", response_checksum_validation="when_required",
                      retries={"max_attempts": 5, "mode": "standard"})
    except TypeError:          # eski botocore
        conf = Config(retries={"max_attempts": 5, "mode": "standard"})
    return boto3.client("s3", endpoint_url=f"https://{os.environ['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com",
                        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"], aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
                        region_name="auto", config=conf)


class UserError(Exception):
    """Mesajı kalıp içeriği taşımayan, kullanıcıya olduğu gibi gösterilebilen hata."""


class Store:
    """R2 üzerinde küçük sarmalayıcı (testte sahtesi verilebilir)."""
    def __init__(self, s3, bucket=BUCKET):
        self.s3, self.bucket = s3, bucket

    def get(self, key):
        return self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def exists(self, key):
        try:
            self.s3.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:      # noqa — yok ya da erişilemiyor: yok say
            return False

    def put(self, key, data, ctype=None):
        kw = {"ContentType": ctype} if ctype else {}
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=data, **kw)

    def list(self, prefix):
        out, token = [], None
        while True:
            kw = {"Bucket": self.bucket, "Prefix": prefix}
            if token:
                kw["ContinuationToken"] = token
            r = self.s3.list_objects_v2(**kw)
            out += [o["Key"] for o in r.get("Contents", [])]
            if not r.get("IsTruncated"):
                return out
            token = r["NextContinuationToken"]


def fetch_private(store, root=ROOT):
    """private/bundle.zip → root/domain, root/prompts (sha256 doğrulanır; yalnız bu iki klasör açılır)."""
    data = store.get("private/bundle.zip")
    want = store.get("private/bundle.zip.sha256").decode().strip()
    if hashlib.sha256(data).hexdigest() != want:
        raise RuntimeError("özel paket sha256 uyuşmuyor")
    root = Path(root).resolve()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for m in z.infolist():
            dest = (root / m.filename).resolve()
            if root not in dest.parents or m.filename.split("/")[0] not in ("domain", "prompts"):
                raise RuntimeError("özel paket beklenmeyen yol içeriyor")
        z.extractall(root)


class Progress:
    """Hat log satırlarından aşama/yüzde çıkarır; stdout'a yalnız aşama etiketi + yüzde yazar."""
    def __init__(self, store, job_id, echo=print, now=time.time):
        self.store, self.job_id, self.echo, self.now = store, job_id, echo, now
        self.stage, self.pct, self.last_t, self.last_pct, self.lines = 0, 0, 0.0, -1, []

    def log(self, msg):
        msg = str(msg)
        self.lines.append(f"{time.strftime('%H:%M:%S')} {msg}")
        m = re.match(r"\[(\d)/5\]", msg)
        if m:
            self.stage = int(m.group(1))
            self.set({1: 5, 2: 12, 3: 15, 4: 76, 5: 92}[self.stage])
            return
        m = re.search(r"parça (\d+)/(\d+)", msg)
        if m:
            i, n = int(m.group(1)), max(int(m.group(2)), 1)
            if self.stage <= 1:
                self.set(5 + 7 * i / n)          # web sayfası: İngilizceye çeviri
            elif self.stage == 3:
                self.set(15 + 60 * i / n)
            return
        m = re.search(r"görsel (\d+)/(\d+) okunuyor", msg)
        if m:
            self.set(78 + 13 * int(m.group(1)) / max(int(m.group(2)), 1))

    def set(self, pct, final=False):
        pct = int(min(pct, 100 if final else 99))
        if pct < self.pct:
            return
        self.pct = pct
        t = self.now()
        if not final and pct < self.last_pct + 2:
            return
        self.last_t, self.last_pct = t, pct
        label = STAGES.get(self.stage, "başlıyor")
        self.echo(f"{label} %{pct}")
        body = {"job": self.job_id, "stage": self.stage, "label": label, "pct": pct, "t": int(t)}
        try:
            self.store.put(f"jobs/{self.job_id}/progress.json", json.dumps(body), "application/json")
        except Exception:      # noqa — ilerleme bildirimi işi düşürmesin
            pass
        notify(body)
        self.flush_log()

    def flush_log(self):
        try:
            self.store.put(f"jobs/{self.job_id}/log.txt", "\n".join(self.lines).encode("utf-8"), "text/plain; charset=utf-8")
        except Exception:      # noqa
            pass


def notify(body):
    """Worker'a imzalı ilerleme bildirimi (CYC_API_URL tanımlıysa). Hatalar yok sayılır."""
    url, secret = os.environ.get("CYC_API_URL"), os.environ.get("CALLBACK_SECRET")
    if not (url and secret):
        return
    import urllib.request
    raw = json.dumps(body).encode()
    sig = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    req = urllib.request.Request(url.rstrip("/") + "/api/callback", data=raw, method="POST",
                                 headers={"Content-Type": "application/json", "X-Signature": sig, "User-Agent": "cyc-translator-runner"})   # Cloudflare, Python-urllib UA'sını 403 ile keser
    try:
        urllib.request.urlopen(req, timeout=10).read()
    except Exception:          # noqa
        pass


def download_prefix(store, prefix, dest, only=None):
    dest = Path(dest)
    for key in store.list(prefix):
        rel = key[len(prefix):]
        if not rel or (only and not only(rel)):
            continue
        p = dest / rel
        if dest.resolve() not in p.resolve().parents:
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(store.get(key))


def upload_out(store, job_id, out):
    out, n = Path(out), 0
    for p in sorted(out.rglob("*")):
        if not p.is_file() or p.stat().st_size > MAX_UPLOAD:
            continue
        rel = p.relative_to(out).as_posix()
        if rel.startswith(".cache/") and not rel.endswith(".json"):
            continue           # taranmış sayfa bitmap'leri vb. taşınmaz
        store.put(f"jobs/{job_id}/out/{rel}", p.read_bytes(), mimetypes.guess_type(rel)[0] or "application/octet-stream")
        n += 1
    return n


def safe_stem(name, default="kalip"):
    s = re.sub(r"[^\w\-. ]+", "_", Path(name or "").stem, flags=re.U).strip(" ._")[:80]
    return s or default


def run_job(store, job_id, mode="translate", work=None, progress=None):
    from .runner import load_config, run_pdf, rebuild
    prog = progress or Progress(store, job_id)
    job = json.loads(store.get(f"jobs/{job_id}/job.json"))
    title = safe_stem(job.get("title") or job.get("filename"), job_id)
    work = Path(work or tempfile.mkdtemp(prefix="cyc-")) / title
    out = work / "out"
    out.mkdir(parents=True, exist_ok=True)
    cfg = load_config()
    if os.environ.get("CYC_PROVIDER"):
        cfg["provider"] = os.environ["CYC_PROVIDER"]
    t0 = time.time()
    if mode == "rebuild":
        download_prefix(store, f"jobs/{job_id}/out/", out)
        edit_key = f"jobs/{job_id}/edit/ceviri_ham.md"
        from .translate import fix_marker_headings
        body = fix_marker_headings(store.get(edit_key).decode("utf-8")) if store.exists(edit_key) else None
        prog.stage = 5
        prog.set(30)
        issues = rebuild(out, cfg, body=body)
        res = {}
    else:
        download_prefix(store, f"jobs/{job_id}/out/.cache/", out / ".cache")     # yeniden deneme: önbellekten devam
        url, pdf = None, None
        if job.get("kind") == "url":
            url = job["url"]
        else:
            pdf = work / f"{title}.pdf"
            pdf.write_bytes(store.get(f"jobs/{job_id}/in.pdf"))
            import pymupdf
            n, limit = len(pymupdf.open(pdf)), cfg.get("web", {}).get("max_pages", 40)
            if n > limit:
                raise UserError(f"PDF {n} sayfa; en çok {limit} sayfaya izin var.")
        r = run_pdf(pdf, out, cfg, log=prog.log, url=url)
        u = r["usage"]
        issues = r["issues"]
        res = {"craft": r["craft"], "model": r["model"], "provider": r["provider"],
               "pages": r["pages"], "title": r.get("title"),
               "usage": {k: u.get(k) for k in ("calls", "prompt_tokens", "completion_tokens", "cost", "cost_known")}}
    n = upload_out(store, job_id, out)
    res.update({"status": "done", "files": n, "seconds": round(time.time() - t0),
                "n_err": sum(1 for i in issues if i[0] == "HATA"), "n_warn": sum(1 for i in issues if i[0] == "UYARI")})
    store.put(f"jobs/{job_id}/result.json", json.dumps(res, ensure_ascii=False), "application/json")
    prog.stage = 5
    prog.set(100, final=True)
    notify({"job": job_id, "t": int(time.time()), "done": True, "result": res})
    return res


def main(argv):
    job_id = argv[1]
    mode = argv[2] if len(argv) > 2 else "translate"
    if not re.fullmatch(r"[A-Za-z0-9_\-]{8,64}", job_id) or mode not in ("translate", "rebuild"):
        print("HATA: geçersiz argüman")
        return 2
    store = Store(make_s3())
    prog = Progress(store, job_id)
    try:
        fetch_private(store)
        run_job(store, job_id, mode, progress=prog)
        code = 0
    except Exception as e:     # noqa — ayrıntı yalnız R2 log'una
        prog.lines.append(traceback.format_exc())
        msg = str(e) if isinstance(e, UserError) else f"Beklenmeyen hata ({type(e).__name__}); ayrıntı günlükte."
        print(f"HATA: {type(e).__name__}")
        try:
            out_dir = next(iter(Path(tempfile.gettempdir()).glob("cyc-*/*/out")), None)
            if out_dir:
                upload_out(store, job_id, out_dir)          # kısmi önbellek: yeniden deneme devam edebilsin
            store.put(f"jobs/{job_id}/result.json", json.dumps({"status": "failed", "error": msg}, ensure_ascii=False), "application/json")
        except Exception:  # noqa
            pass
        notify({"job": job_id, "t": int(time.time()), "failed": True, "error": msg})
        code = 1
    prog.flush_log()
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
