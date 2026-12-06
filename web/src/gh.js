// GitHub Actions: iş başlatma ve çalışma listesi. Girdi olarak yalnız iş kimliği ve kip gider (repo public).
const headers = (env) => ({
  Authorization: `Bearer ${env.GH_DISPATCH_TOKEN}`, Accept: "application/vnd.github+json",
  "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "cyc-translator-web",
});
const base = (env) => `${env.GH_API || "https://api.github.com"}/repos/${env.GH_REPO}/actions/workflows/${env.GH_WORKFLOW}`;

export async function dispatch(env, id, mode) {
  const r = await fetch(`${base(env)}/dispatches`, {
    method: "POST", headers: headers(env), body: JSON.stringify({ ref: env.GH_REF, inputs: { job_id: id, mode } }),
  });
  if (r.status !== 204) {
    let msg = "";
    try { const t = await r.text(); try { msg = JSON.parse(t).message || t; } catch { msg = t; } } catch { /* gövde yok */ }
    msg = msg.replace(/\s+/g, " ");
    const need = r.headers.get("x-accepted-github-permissions");
    throw new Error(`GitHub ${r.status}${msg ? ": " + msg.slice(0, 120) : ""}${need ? ` [gerekli izin: ${need}]` : ""}`);
  }
}

/** Son çalışmalar; run-name "<job_id> <mode>" olduğundan ilk sözcük iş kimliğidir. */
export async function listRuns(env) {
  const r = await fetch(`${base(env)}/runs?per_page=50&event=workflow_dispatch`, { headers: headers(env) });
  if (!r.ok) throw new Error(`GitHub ${r.status}`);
  const j = await r.json();
  return (j.workflow_runs || []).map((x) => ({ id: x.id, job: (x.display_title || "").split(" ")[0], status: x.status, conclusion: x.conclusion }));
}
