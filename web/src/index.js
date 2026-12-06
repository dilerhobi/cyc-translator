// Kalıp çeviri: Cloudflare Worker (arayüz + API). Ağır iş GitHub Actions'ta (pipeline/cloud_run.py), dosyalar R2'de, durum D1'de.
import { h, nowS, sha256Hex, hmacHex, safeEq, JOB_ID, STATUS_TR, cleanReport, enc } from "./util.js";
import { COOKIE, MAX_AGE, makeToken, validToken, checkPassword, cookieOf, blocked, fail, resetFails } from "./auth.js";
import { getJob, update, findBySha, recent, newJob, todayCount, deletePrefix, start, applyResult } from "./jobs.js";
import { loginPage, homePage, historyPage, jobPage, editPage } from "./views.js";

export { Cron } from "./cron.js";

const html = (body, status = 200) => new Response(body, { status, headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" } });
const json = (o, status = 200) => new Response(JSON.stringify(o), { status, headers: { "Content-Type": "application/json", "Cache-Control": "no-store" } });
const redirect = (loc, headers = {}) => new Response(null, { status: 303, headers: { Location: loc, ...headers } });
const back = (msg) => redirect("/?mesaj=" + encodeURIComponent(msg));
const safeNext = (n) => (n && n.startsWith("/") && !n.startsWith("//") ? n : "/");

const FILES = { pdf: ["out/ceviri.pdf", "application/pdf", "_TR.pdf"], md: ["out/ceviri.md", "text/markdown; charset=utf-8", "_TR.md"],
  rapor: ["out/rapor.md", "text/markdown; charset=utf-8", "_rapor.md"], kaynak: ["in.pdf", "application/pdf", ".pdf"] };

async function readText(env, key) {
  const o = await env.BUCKET.get(key);
  return o ? o.text() : "";
}
async function readJson(env, key, dflt) {
  const t = await readText(env, key);
  try { return t ? JSON.parse(t) : dflt; } catch { return dflt; }
}

function contentDisposition(name, inline) {
  const ascii = name.replace(/[^\x20-\x7e]/g, "_").replace(/["\\]/g, "_");
  return `${inline ? "inline" : "attachment"}; filename="${ascii}"; filename*=UTF-8''${encodeURIComponent(name)}`;
}

async function createJob(env, { sha, filename, size, kind, put }) {
  const id = await newJob(env, { sha, filename, size, kind });
  await put(id);
  await start(env, id, "translate");
  return id;
}

async function handle(req, env) {
  const url = new URL(req.url), path = url.pathname, method = req.method;
  if (!env.CYC_PASSWORD || !env.CYC_SECRET) return new Response("CYC_PASSWORD / CYC_SECRET tanımlı değil", { status: 500 });

  // ---- çalıştırıcıdan imzalı bildirim (çerez yok)
  if (method === "POST" && path === "/api/callback") return callback(req, env);

  const ip = req.headers.get("cf-connecting-ip") || "?";
  const authed = await validToken(env.CYC_SECRET, cookieOf(req, COOKIE));

  if (path === "/login" && method === "GET") return authed ? redirect("/") : html(loginPage(null, url.searchParams.get("next") || "/"));
  if (path === "/login" && method === "POST") {
    const f = await req.formData();
    const next = String(f.get("next") || "/");
    if (await blocked(env.DB, ip)) return html(loginPage("Çok fazla yanlış deneme. 10 dakika sonra tekrar deneyin.", next), 429);
    if (!(await checkPassword(String(f.get("password") || ""), env.CYC_PASSWORD))) {
      await fail(env.DB, ip);
      return html(loginPage("Parola yanlış.", next), 401);
    }
    await resetFails(env.DB, ip);
    return redirect(safeNext(next), { "Set-Cookie": `${COOKIE}=${await makeToken(env.CYC_SECRET)}; Max-Age=${MAX_AGE}; Path=/; HttpOnly; Secure; SameSite=Lax` });
  }
  if (path === "/logout") return redirect("/login", { "Set-Cookie": `${COOKIE}=; Max-Age=0; Path=/; HttpOnly; Secure; SameSite=Lax` });

  if (!authed) return path.endsWith("/status") ? json({ error: "login" }, 401) : redirect("/login?next=" + encodeURIComponent(path));

  const maxMb = Number(env.MAX_UPLOAD_MB || 40);
  if (path === "/" && method === "GET") return html(homePage(url.searchParams.get("mesaj") || "", maxMb, await recent(env, 5)));
  if (path === "/gecmis" && method === "GET") {
    const jobs = (await recent(env, 500)).filter((j) => j.status !== "purged");
    return html(historyPage(jobs, url.searchParams.get("silindi")));
  }

  if (path === "/upload" && method === "POST") {
    const file = (await req.formData()).get("file");
    if (!file || typeof file === "string") return back("Dosya seçilmedi.");
    const data = new Uint8Array(await file.arrayBuffer());
    if (data.length > maxMb * 1024 * 1024) return back("Dosya çok büyük.");
    if (String.fromCharCode(...data.slice(0, 4)) !== "%PDF") return back("Bu bir PDF dosyası değil.");
    const sha = await sha256Hex(data);
    const old = await findBySha(env, sha);
    if (old) return redirect(`/job/${old.id}?tekrar=1`);
    if ((await todayCount(env)) >= Number(env.DAILY_JOB_LIMIT || 30)) return back("Günlük çeviri sınırına ulaşıldı; yarın tekrar deneyin.");
    const filename = (file.name || "kalip.pdf").slice(0, 200);
    const id = await createJob(env, { sha, filename, size: data.length, kind: "pdf", put: async (i) => {
      await env.BUCKET.put(`jobs/${i}/in.pdf`, data);
      await env.BUCKET.put(`jobs/${i}/job.json`, JSON.stringify({ kind: "pdf", filename }));
    } });
    return redirect(`/job/${id}`);
  }

  if (path === "/upload-url" && method === "POST") {
    const u = String((await req.formData()).get("url") || "").trim();
    let parsed;
    try { parsed = new URL(u); } catch { return back("Adres kabul edilmedi: geçersiz adres."); }
    if (!/^https?:$/.test(parsed.protocol) || u.length > 2000 || /^(localhost|.*\.local)$/i.test(parsed.hostname)) return back("Adres kabul edilmedi: yalnız http(s) web adresleri.");
    const sha = await sha256Hex(enc.encode("url:" + u));
    const old = await findBySha(env, sha);
    if (old) return redirect(`/job/${old.id}?tekrar=1`);
    if ((await todayCount(env)) >= Number(env.DAILY_JOB_LIMIT || 30)) return back("Günlük çeviri sınırına ulaşıldı; yarın tekrar deneyin.");
    const id = await createJob(env, { sha, filename: u.slice(0, 200), size: 0, kind: "url", put: (i) =>
      env.BUCKET.put(`jobs/${i}/job.json`, JSON.stringify({ kind: "url", url: u })) });
    return redirect(`/job/${id}`);
  }

  const m = path.match(/^\/job\/([0-9a-f]+)(?:\/([a-z]+)(?:\/(.+))?)?$/);
  if (m) {
    const [, id, action, arg] = m;
    const j = JOB_ID.test(id) ? await getJob(env, id) : null;
    if (!j) return action === "status" ? json({ error: "yok" }, 404) : html("İş bulunamadı.", 404);
    return jobRoute(req, env, url, j, action, arg);
  }
  return html("Sayfa yok.", 404);
}

async function jobRoute(req, env, url, j, action, arg) {
  const id = j.id, post = req.method === "POST";
  if (!action && !post) {
    const out = `jobs/${id}/out/`;
    const done = j.status === "done";
    const notice = url.searchParams.get("tekrar") ? "Bu dosya daha önce çevrilmiş; hazır sonuç gösteriliyor, yeniden ücret ödenmedi."
      : url.searchParams.get("duzenlendi") ? "Düzenleme kaydedildi; PDF arka planda yeniden hazırlanıyor (1-2 dk)." : "";
    return html(jobPage(j, {
      notice, issues: done ? await readJson(env, out + "checks.json", []) : [],
      report: done ? cleanReport(await readText(env, out + "rapor.md")) : "", technical: done ? await readText(env, out + "rapor_teknik.md") : "",
      logTail: j.status === "failed" ? (await readText(env, `jobs/${id}/log.txt`)).split("\n").slice(-40).join("\n") : "" }));
  }
  if (action === "status") {
    const lines = (await readText(env, `jobs/${id}/log.txt`)).split("\n").filter(Boolean);
    return json({ status: j.status, status_tr: STATUS_TR[j.status] || j.status, log: lines.slice(-14).join("\n"), error: j.error,
      progress: j.status === "done" ? 100 : Math.min(j.pct || 0, 99),
      stage: j.status === "queued" ? "Çalıştırıcı başlatılıyor" : j.stage || "Başlıyor",
      elapsed: Math.floor(nowS() - (j.started || j.dispatched || j.created)) });
  }
  if (action === "retry" && post) {
    if (j.status === "failed") await start(env, id, "translate");
    return redirect(`/job/${id}`);
  }
  if (action === "sil" && post) {
    if (j.status === "queued" || j.status === "running") return redirect(`/job/${id}`);
    await deletePrefix(env, `jobs/${id}/`);
    await env.DB.prepare("DELETE FROM jobs WHERE id=?").bind(id).run();
    return redirect("/gecmis?silindi=1");
  }
  if (action === "yeniden" && post) {
    if (!["done", "failed"].includes(j.status)) return redirect("/");
    const nid = await newJob(env, { sha: j.sha256, filename: j.filename, size: j.size, kind: j.kind, pages: j.pages });
    const srcs = j.kind === "pdf" ? ["in.pdf", "job.json"] : ["job.json"];
    for (const s of srcs) {
      const o = await env.BUCKET.get(`jobs/${id}/${s}`);
      if (o) await env.BUCKET.put(`jobs/${nid}/${s}`, await o.arrayBuffer());
    }
    await start(env, nid, "translate");
    return redirect(`/job/${nid}`);
  }
  if (action === "dosya" && FILES[arg]) {
    if (!["done", "failed"].includes(j.status)) return html("Dosya yok.", 404);
    const [key, mime, ext] = FILES[arg];
    const o = await env.BUCKET.get(`jobs/${id}/${key}`);
    if (!o) return html("Dosya yok.", 404);
    const base = String(j.filename || "kalip").replace(/\.[^.]*$/, "").replace(/[^\p{L}\p{N}_.\- ]/gu, "_");
    return new Response(o.body, { headers: { "Content-Type": mime, "Content-Length": String(o.size), "Cache-Control": "private, no-store",
      "Content-Disposition": contentDisposition(base + ext, !url.searchParams.get("indir")) } });
  }
  if (action === "gorsel" && /^img_p\d+_\d+\.png$/.test(arg || "")) {
    const o = await env.BUCKET.get(`jobs/${id}/out/images/${arg}`);
    return o ? new Response(o.body, { headers: { "Content-Type": "image/png", "Cache-Control": "private, max-age=3600" } }) : html("yok", 404);
  }
  if (action === "duzenle") {
    if (j.status !== "done") return html("Bu iş düzenlenemez.", 404);
    const out = `jobs/${id}/out/`;
    if (!post) {
      const rapor = await readText(env, out + "rapor.md");
      return html(editPage(j, { body: await readText(env, out + "ceviri_ham.md"), issues: await readJson(env, out + "checks.json", []),
        notes: rapor.split("\n").filter((l) => l.startsWith("- (parça")) }));
    }
    const body = String((await req.formData()).get("body") || "");
    if (!body.trim()) return html("Metin boş olamaz.", 400);
    const orig = out + "ceviri_ham.orijinal.md";
    if (!(await env.BUCKET.head(orig))) await env.BUCKET.put(orig, await readText(env, out + "ceviri_ham.md"));   // ilk düzenlemede modelin çıktısını sakla
    await env.BUCKET.put(`jobs/${id}/edit/ceviri_ham.md`, body);
    await update(env, id, { edited: 1 });
    await start(env, id, "rebuild");
    return redirect(`/job/${id}?duzenlendi=1`);
  }
  return html("Sayfa yok.", 404);
}

/** Çalıştırıcı bildirimi: gövde ham metin üzerinden HMAC-SHA256 (X-Signature, hex) ile imzalıdır. */
async function callback(req, env) {
  if (!env.CALLBACK_SECRET) return new Response("kapalı", { status: 503 });
  const raw = await req.text();
  if (!safeEq(req.headers.get("x-signature") || "", await hmacHex(env.CALLBACK_SECRET, raw))) return new Response("imza", { status: 401 });
  let b;
  try { b = JSON.parse(raw); } catch { return new Response("json", { status: 400 }); }
  if (!JOB_ID.test(b.job || "") || Math.abs(nowS() - Number(b.t)) > 900) return new Response("geçersiz", { status: 400 });
  const j = await getJob(env, b.job);
  if (!j || !["queued", "running"].includes(j.status)) return new Response(null, { status: 204 });
  if (b.done && b.result) await applyResult(env, j.id, b.result);
  else if (b.failed) await update(env, j.id, { status: "failed", finished: nowS(), error: String(b.error || "bilinmeyen hata").slice(0, 500) });
  else await update(env, j.id, { status: "running", started: j.started || nowS(), pct: Math.max(j.pct || 0, Number(b.pct) || 0), stage: String(b.label || "").slice(0, 60) });
  return new Response(null, { status: 204 });
}

export default {
  async fetch(req, env) {
    try {
      return await handle(req, env);
    } catch (e) {
      console.error(e.stack || e);
      return html("Beklenmeyen hata.", 500);
    }
  },
};
