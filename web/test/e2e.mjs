// Yerel uçtan uca deneme (elle): `wrangler dev --local --port 8788` açıkken `node test/e2e.mjs`.
// Sahte GitHub API 8799'da; .dev.vars: CYC_PASSWORD=pw CYC_SECRET=s CALLBACK_SECRET=cb GH_DISPATCH_TOKEN=x GH_API=http://127.0.0.1:8799
import http from "node:http";
import crypto from "node:crypto";
import { execFileSync } from "node:child_process";
import { writeFileSync } from "node:fs";
import assert from "node:assert/strict";

const BASE = "http://127.0.0.1:8788";
const dispatches = [];
const runs = [];
const gh = http.createServer((req, res) => {
  let b = ""; req.on("data", (d) => (b += d)); req.on("end", () => {
    if (req.method === "POST") { dispatches.push(JSON.parse(b)); res.writeHead(204).end(); }
    else { res.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify({ workflow_runs: runs })); }
  });
}).listen(8799);

let cookie = "";
const call = async (path, o = {}) => {
  const r = await fetch(BASE + path, { redirect: "manual", ...o, headers: { cookie, ...(o.headers || {}) } });
  const sc = r.headers.get("set-cookie"); if (sc) cookie = sc.split(";")[0];
  return r;
};
const form = (o) => { const f = new FormData(); for (const [k, v] of Object.entries(o)) f.append(k, v); return f; };
const sign = (obj) => { const raw = JSON.stringify(obj); return { raw, sig: crypto.createHmac("sha256", "cb").update(raw).digest("hex") }; };
const cb = async (obj, sig) => { const s = sign(obj); return fetch(BASE + "/api/callback", { method: "POST", body: s.raw, headers: { "X-Signature": sig ?? s.sig } }); };
const r2put = (key, file) => execFileSync("npx", ["wrangler", "r2", "object", "put", "cyc-translator/" + key, "--file", file, "--local"], { stdio: "pipe" });

try {
  assert.equal((await call("/")).status, 303);                                   // girişsiz
  assert.equal((await call("/login", { method: "POST", body: form({ password: "yanlis", next: "/" }) })).status, 401);
  assert.equal((await call("/login", { method: "POST", body: form({ password: "pw", next: "/" }) })).status, 303);
  assert.equal((await call("/")).status, 200);

  const pdf = new Blob([Buffer.from("%PDF-1.4\n%test içeriği")], { type: "application/pdf" });
  let r = await call("/upload", { method: "POST", body: form({ file: new File([pdf], "Kalıp 1.pdf") }) });
  assert.equal(r.status, 303);
  const id = r.headers.get("location").split("/").pop();
  assert.match(id, /^[0-9a-f]{32}$/);
  assert.deepEqual(dispatches.at(-1).inputs, { job_id: id, mode: "translate" });
  assert.equal((await call("/upload", { method: "POST", body: form({ file: new File([pdf], "Kalıp 1.pdf") }) })).headers.get("location"), `/job/${id}?tekrar=1`);   // tekrar

  assert.equal((await call("/upload", { method: "POST", body: form({ file: new File(["düz metin"], "x.pdf") }) })).status, 303);   // PDF değil → mesaj
  assert.equal((await call("/upload-url", { method: "POST", body: form({ url: "ftp://x" }) })).headers.get("location").startsWith("/?mesaj="), true);

  assert.equal((await cb({ job: id, t: Math.floor(Date.now() / 1000), pct: 40, label: "çeviri" }, "00")).status, 401);           // kötü imza
  assert.equal((await cb({ job: id, t: 1, pct: 40, label: "çeviri" })).status, 400);                                              // eski zaman
  assert.equal((await cb({ job: id, t: Math.floor(Date.now() / 1000), pct: 40, label: "çeviri" })).status, 204);
  let s = await (await call(`/job/${id}/status`)).json();
  assert.equal(s.status, "running"); assert.equal(s.progress, 40); assert.equal(s.stage, "çeviri");

  writeFileSync("/tmp/e2e.pdf", "%PDF-1.4 fake"); writeFileSync("/tmp/e2e.json", JSON.stringify([["UYARI", "Başlık", "ayrıntı"]]));
  writeFileSync("/tmp/e2e.md", "# Rapor\n- (parça 1) not\n"); writeFileSync("/tmp/e2e-ham.md", "Sıra 1: 5 düz\n");
  r2put(`jobs/${id}/out/ceviri.pdf`, "/tmp/e2e.pdf"); r2put(`jobs/${id}/out/checks.json`, "/tmp/e2e.json");
  r2put(`jobs/${id}/out/rapor.md`, "/tmp/e2e.md"); r2put(`jobs/${id}/out/ceviri_ham.md`, "/tmp/e2e-ham.md");
  const t = Math.floor(Date.now() / 1000);
  assert.equal((await cb({ job: id, t, done: true, result: { status: "done", pages: 7, craft: "knit", model: "m", provider: "p", n_err: 0, n_warn: 1, usage: { cost: 0.05, cost_known: true, prompt_tokens: 10, completion_tokens: 5 } } })).status, 204);
  s = await (await call(`/job/${id}/status`)).json(); assert.equal(s.status, "done"); assert.equal(s.progress, 100);
  const page = await (await call(`/job/${id}`)).text();
  assert.ok(page.includes("PDF'i aç") && page.includes("ayrıntı") && page.includes("$0.050"));
  r = await call(`/job/${id}/dosya/pdf?indir=1`);
  assert.equal(r.status, 200); assert.match(r.headers.get("content-disposition"), /attachment; filename="Kal_p 1_TR.pdf"; filename\*=UTF-8''Kal%C4%B1p%201_TR\.pdf/);
  assert.equal(await r.text(), "%PDF-1.4 fake");
  assert.equal((await call(`/job/${id}/dosya/kaynak`)).status, 200);
  assert.equal((await call("/job/ffffffffffff/status")).status, 404);

  assert.ok((await (await call(`/job/${id}/duzenle`)).text()).includes("Sıra 1: 5 düz"));
  r = await call(`/job/${id}/duzenle`, { method: "POST", body: form({ body: "Sıra 1: 6 düz" }) });
  assert.equal(r.headers.get("location"), `/job/${id}?duzenlendi=1`);
  assert.deepEqual(dispatches.at(-1).inputs, { job_id: id, mode: "rebuild" });
  s = await (await call(`/job/${id}/status`)).json(); assert.equal(s.status, "queued");

  r = await call(`/job/${id}/retry`, { method: "POST" }); assert.equal(r.status, 303);                       // queued: retry etkisiz
  await cb({ job: id, t: Math.floor(Date.now() / 1000), failed: true, error: "boom" });
  s = await (await call(`/job/${id}/status`)).json(); assert.equal(s.status, "failed"); assert.equal(s.error, "boom");
  const n = dispatches.length; await call(`/job/${id}/retry`, { method: "POST" });
  assert.equal(dispatches.length, n + 1);
  await cb({ job: id, t: Math.floor(Date.now() / 1000), done: true, result: { status: "done", n_err: 0, n_warn: 0 } });

  r = await call(`/job/${id}/yeniden`, { method: "POST" }); const nid = r.headers.get("location").split("/").pop();
  assert.notEqual(nid, id); assert.deepEqual(dispatches.at(-1).inputs, { job_id: nid, mode: "translate" });
  await cb({ job: nid, t: Math.floor(Date.now() / 1000), done: true, result: { status: "done" } });
  assert.equal((await call(`/job/${id}/sil`, { method: "POST" })).headers.get("location"), "/gecmis?silindi=1");
  assert.equal((await call(`/job/${id}`)).status, 404);
  assert.equal((await call(`/job/${nid}/dosya/kaynak`)).status, 200);                                       // kopya girdi durur
  assert.equal((await call("/gecmis")).status, 200);
  console.log("e2e: hepsi tamam");
} catch (e) { console.error("e2e HATA:", e.message); process.exitCode = 1; }
gh.close();
