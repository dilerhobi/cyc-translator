// reconcile/purge denemesi (elle): yerel D1/R2 üzerinde, sahte GitHub API ile. `node test/cron.mjs`
import http from "node:http";
import assert from "node:assert/strict";
import { getPlatformProxy } from "wrangler";
import { reconcile, purge } from "../src/jobs.js";

const runs = [];
const gh = http.createServer((req, res) => res.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify({ workflow_runs: runs }))).listen(8799);
const { env, dispose } = await getPlatformProxy({ persist: true });
env.GH_API = "http://127.0.0.1:8799";
const now = Date.now() / 1000;
const ins = (id, status, extra = {}) => env.DB.prepare("INSERT INTO jobs(id,sha256,filename,size,kind,status,created,dispatched,pct) VALUES(?,?,?,?,?,?,?,?,0)")
  .bind(id, id, "x", 1, "pdf", status, extra.created ?? now - 1000, extra.dispatched ?? now - 600).run();
const st = async (id) => (await env.DB.prepare("SELECT status,error FROM jobs WHERE id=?").bind(id).first());
try {
  await env.DB.prepare("DELETE FROM jobs WHERE id LIKE 'cron%'").run();
  for (const [id, s, d] of [["cronA00000001", "queued", now - 600], ["cronB00000001", "running", now - 600], ["cronC00000001", "running", now - 600],
    ["cronD00000001", "queued", now - 10], ["cronE00000001", "running", now - 600]]) await ins(id, s, { dispatched: d });
  runs.push({ id: 5, display_title: "cronB00000001 translate", status: "completed", conclusion: "failure" },
            { id: 6, display_title: "cronE00000001 translate", status: "in_progress", conclusion: null });
  await env.BUCKET.put("jobs/cronC00000001/result.json", JSON.stringify({ status: "done", pages: 3, n_err: 0, n_warn: 2 }));
  assert.equal(await reconcile(env), 5);
  assert.equal((await st("cronA00000001")).status, "failed");
  assert.match((await st("cronB00000001")).error, /durdu \(failure\)/);
  assert.equal((await st("cronC00000001")).status, "done");
  assert.equal((await st("cronD00000001")).status, "queued");
  assert.equal((await st("cronE00000001")).status, "running");

  await env.DB.prepare("INSERT INTO jobs(id,sha256,filename,size,kind,status,created,pct) VALUES('cronP00000001','p','x',1,'pdf','done',?,100)").bind(now - 3 * 86400).run();
  await env.BUCKET.put("jobs/cronP00000001/out/a.txt", "a");
  assert.equal(await purge(env), 0);                       // RETENTION_DAYS=0: kapalı
  env.RETENTION_DAYS = "1";
  assert.equal(await purge(env), 1);
  assert.equal((await st("cronP00000001")).status, "purged");
  assert.equal(await env.BUCKET.head("jobs/cronP00000001/out/a.txt"), null);
  console.log("cron: hepsi tamam");
} catch (e) { console.error("cron HATA:", e.message); process.exitCode = 1; }
await env.DB.prepare("DELETE FROM jobs WHERE id LIKE 'cron%'").run();
await env.BUCKET.delete(["jobs/cronC00000001/result.json"]);
await dispose(); gh.close();
