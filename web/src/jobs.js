import { nowS, newId } from "./util.js";
import { dispatch, listRuns } from "./gh.js";

export const getJob = (env, id) => env.DB.prepare("SELECT * FROM jobs WHERE id=?").bind(id).first();
export async function update(env, id, f) {
  const keys = Object.keys(f);
  if (!keys.length) return;
  await env.DB.prepare(`UPDATE jobs SET ${keys.map((k) => k + "=?").join(",")} WHERE id=?`).bind(...keys.map((k) => f[k]), id).run();
}
export const findBySha = (env, sha) =>
  env.DB.prepare("SELECT * FROM jobs WHERE sha256=? AND status IN ('queued','running','done') ORDER BY created DESC LIMIT 1").bind(sha).first();
export const recent = async (env, n) => (await env.DB.prepare("SELECT * FROM jobs ORDER BY created DESC LIMIT ?").bind(n).all()).results;

export async function newJob(env, { sha, filename, size, kind, pages = null }) {
  const id = newId();
  await env.DB.prepare("INSERT INTO jobs(id,sha256,filename,size,pages,kind,status,created,pct) VALUES(?,?,?,?,?,?,?,?,0)")
    .bind(id, sha, filename, size, pages, kind, "queued", nowS()).run();
  return id;
}

export async function todayCount(env) {
  return (await env.DB.prepare("SELECT COUNT(*) AS n FROM jobs WHERE created>?").bind(nowS() - 86400).first()).n;
}

export async function deletePrefix(env, prefix) {
  let cursor;
  do {
    const l = await env.BUCKET.list({ prefix, cursor, limit: 1000 });
    if (l.objects.length) await env.BUCKET.delete(l.objects.map((o) => o.key));
    cursor = l.truncated ? l.cursor : undefined;
  } while (cursor);
}

/** İşi (yeniden) başlatır: eski sonuç/ilerleme dosyaları silinir, durum sıfırlanır, workflow tetiklenir. */
export async function start(env, id, mode = "translate") {
  await env.BUCKET.delete([`jobs/${id}/result.json`, `jobs/${id}/progress.json`]);
  await update(env, id, { status: "queued", error: null, pct: 0, stage: null, dispatched: nowS(), started: null, finished: null });
  try {
    await dispatch(env, id, mode);
  } catch (e) {
    await update(env, id, { status: "failed", finished: nowS(), error: `Çeviri başlatılamadı (${e.message}). Biraz sonra "Yeniden dene" deyin.` });
  }
}

/** Çalıştırıcının sonucu (result.json içeriği) → iş kaydı. */
export async function applyResult(env, id, res) {
  const j = await getJob(env, id);
  if (!j) return;
  if (res.status !== "done") {
    return update(env, id, { status: "failed", finished: nowS(), error: String(res.error || "bilinmeyen hata").slice(0, 500) });
  }
  const f = { status: "done", finished: nowS(), error: null, pct: 100, stage: "hazır" };
  for (const k of ["pages", "craft", "model", "provider", "n_err", "n_warn"]) if (res[k] != null) f[k] = res[k];
  const u = res.usage;
  if (u) {
    if (u.cost_known) f.cost = u.cost;
    if (u.prompt_tokens != null) { f.prompt_tokens = u.prompt_tokens; f.completion_tokens = u.completion_tokens; }
  }
  if (j.kind === "url" && res.title) f.filename = String(res.title).slice(0, 200);
  await update(env, id, f);
}

/** Takılı/ölü çalışmaları yakalar (callback kaybı, runner çökmesi, dispatch kaybı). cron-hub çağırır. */
export async function reconcile(env) {
  const act = (await env.DB.prepare("SELECT id,status,started,dispatched,created FROM jobs WHERE status IN ('queued','running')").all()).results;
  if (!act.length) return 0;
  const byJob = new Map();
  try {
    for (const r of await listRuns(env)) if (!byJob.has(r.job) || r.id > byJob.get(r.job).id) byJob.set(r.job, r);
  } catch {
    return 0;                                   // GitHub'a ulaşılamadı: bu turda dokunma
  }
  const t = nowS();
  for (const j of act) {
    const o = await env.BUCKET.get(`jobs/${j.id}/result.json`);
    if (o) { await applyResult(env, j.id, await o.json()); continue; }
    const r = byJob.get(j.id), since = j.dispatched || j.created;
    let err = null;
    if (r && r.status === "completed") err = `Çalıştırıcı beklenmedik şekilde durdu (${r.conclusion}). "Yeniden dene" ile devam edebilirsiniz.`;
    else if (!r && t - since > 300) err = 'Çalıştırıcı başlatılamadı. "Yeniden dene" deyin.';
    else if (t - (j.started || since) > 4200) err = "Çeviri zaman aşımına uğradı.";
    if (err) await update(env, j.id, { status: "failed", finished: t, error: err });
  }
  return act.length;
}

/** RETENTION_DAYS > 0 ise eski bitmiş işleri siler (dosyalar + durum 'purged'). */
export async function purge(env) {
  const days = Number(env.RETENTION_DAYS || 0);
  if (!(days > 0)) return 0;
  const old = (await env.DB.prepare("SELECT id FROM jobs WHERE status IN ('done','failed') AND created<?").bind(nowS() - days * 86400).all()).results;
  for (const j of old) {
    await deletePrefix(env, `jobs/${j.id}/`);
    await update(env, j.id, { status: "purged" });
  }
  return old.length;
}
