import { h, dt, usd, STATUS_TR } from "./util.js";

const CSS = `:root{--c:#2b4a6f;--bg:#f6f4ef;--ok:#2e7d32;--warn:#b26a00;--err:#b3261e}
*{box-sizing:border-box}body{font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;font-size:19px;line-height:1.5;margin:0;background:var(--bg);color:#222}
header{background:var(--c);color:#fff;padding:12px 20px;display:flex;gap:22px;align-items:center;flex-wrap:wrap}
header a{color:#fff;text-decoration:none;font-weight:600}header a.on{border-bottom:3px solid #fff}header .sp{flex:1}
main{max-width:980px;margin:0 auto;padding:22px 18px}
.card{background:#fff;border-radius:10px;padding:20px;margin:0 0 18px;box-shadow:0 1px 3px #0002}
h1{font-size:28px;margin:0 0 14px}h2{font-size:21px;margin:0 0 10px}
.btn{display:inline-block;background:var(--c);color:#fff;border:0;border-radius:8px;padding:12px 22px;font-size:19px;cursor:pointer;text-decoration:none;margin:4px 6px 4px 0}
.btn.sec{background:#fff;color:var(--c);border:2px solid var(--c)}.btn.red{background:var(--err)}
input[type=password],input[type=file],input[type=url]{font-size:19px;padding:10px;width:100%;border:2px solid #bbb;border-radius:8px;background:#fff}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:9px 8px;border-bottom:1px solid #e3e0d8;font-size:17px;vertical-align:top}
.b{display:inline-block;border-radius:12px;padding:2px 12px;font-size:15px;color:#fff}.b.done{background:var(--ok)}.b.running,.b.queued{background:var(--warn)}.b.failed{background:var(--err)}.b.purged{background:#888}
.msg{background:#fff4d6;border:1px solid #e6c765;border-radius:8px;padding:10px 14px;margin-bottom:16px}
.issue{padding:6px 10px;border-left:5px solid #999;margin:6px 0;background:#faf8f3;font-size:17px}.issue.HATA{border-color:var(--err)}.issue.UYARI{border-color:var(--warn)}
pre{white-space:pre-wrap;background:#f1efe9;padding:12px;border-radius:8px;font-size:15px;max-height:260px;overflow:auto}
textarea{width:100%;height:68vh;font:16px/1.5 ui-monospace,Menlo,Consolas,monospace;padding:12px;border:2px solid #bbb;border-radius:8px}
table.hist td+td,table.hist th+th{white-space:nowrap;width:1%}table.hist td:first-child{width:auto;word-break:break-word}
.mut{color:#666;font-size:16px}`;

export function layout(body, page = "") {
  const nav = page === "login" ? "" :
    `<header><a href="/" class="${page === "home" ? "on" : ""}">Yeni çeviri</a><a href="/gecmis" class="${page === "history" ? "on" : ""}">Geçmiş</a><span class="sp"></span><a href="/logout">Çıkış</a></header>`;
  return `<!doctype html><html lang="tr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Kalıp Çeviri</title><style>${CSS}</style></head><body>${nav}<main>${body}</main></body></html>`;
}

export const loginPage = (error, next) => layout(`<div class="card" style="max-width:480px;margin:8vh auto"><h1>Kalıp Çeviri</h1>
${error ? `<div class="msg">${h(error)}</div>` : ""}
<form method="post" action="/login"><input type="hidden" name="next" value="${h(next)}">
<p>Parola</p><input type="password" name="password" autofocus autocomplete="current-password">
<p><button class="btn" type="submit">Giriş</button></p></form>
<p class="mut">Bir kez girince bu cihazda uzun süre açık kalır.</p></div>`, "login");

const badge = (s) => `<span class="b ${h(s)}">${h(STATUS_TR[s] || s)}</span>`;

export const homePage = (mesaj, maxMb, recent) => layout(`${mesaj ? `<div class="msg">${h(mesaj)}</div>` : ""}
<div class="card"><h1>Kalıbı Türkçeye çevir</h1>
<form method="post" action="/upload" enctype="multipart/form-data">
<p>İngilizce kalıp PDF'ini seçin (en çok ${h(maxMb)} MB):</p>
<input type="file" name="file" accept="application/pdf,.pdf" required>
<p><button class="btn" type="submit">Çevir</button></p></form>
<hr><form method="post" action="/upload-url">
<p>ya da kalıbın bulunduğu web sayfasının adresini yapıştırın (İngilizce ya da başka dilde olabilir; menü, yorum gibi kalıp dışı kısımlar ayıklanır):</p>
<input type="url" name="url" placeholder="https://…" required>
<p><button class="btn" type="submit">Sayfayı çevir</button></p></form>
<p class="mut">Çeviri birkaç dakika sürer. Aynı dosyayı daha önce çevirdiyseniz hazır sonuç hemen gösterilir.</p></div>
${recent.length ? `<div class="card"><h2>Son çeviriler</h2><table>${recent.map((j) =>
  `<tr><td><a href="/job/${h(j.id)}">${h(j.filename)}</a></td><td>${dt(j.created)}</td><td>${badge(j.status)}</td></tr>`).join("")}</table>
<p><a href="/gecmis">Tümünü gör →</a></p></div>` : ""}`, "home");

export const historyPage = (jobs, silindi) => layout(`<div class="card"><h1>Geçmiş çeviriler</h1>
${silindi ? `<div class="msg">Çeviri silindi.</div>` : ""}
${!jobs.length ? "<p>Henüz çeviri yok.</p>" : `<table class="hist"><tr><th>Dosya</th><th>Tarih</th><th>Durum</th><th>Sayfa</th><th>Maliyet</th><th>Denetim</th></tr>
${jobs.map((j) => `<tr><td><a href="/job/${h(j.id)}">${h(j.filename)}</a>${j.edited ? ' <span class="mut">(düzenlendi)</span>' : ""}</td>
<td>${dt(j.created, true)}</td><td>${badge(j.status)}</td><td>${h(j.pages || "-")}</td><td>${usd(j.cost)}</td>
<td>${j.status === "done" ? `${j.n_err ? `<span style="color:var(--err)">${j.n_err} hata</span> ` : ""}${j.n_warn ? `${j.n_warn} uyarı` : !j.n_err ? "temiz" : ""}` : ""}</td></tr>`).join("")}</table>`}</div>`, "history");

const issuesHtml = (issues) => issues.filter((i) => i[0] !== "BİLGİ")
  .map(([lvl, title, detail]) => `<div class="issue ${h(lvl)}"><b>${h(lvl)}</b> · ${h(title)}${detail ? ": " + h(detail) : ""}</div>`).join("");

export function jobPage(j, { notice, issues, report, technical, logTail }) {
  let state;
  if (j.status === "queued" || j.status === "running") {
    state = `<h2 id="st">${h({ queued: "sırada", running: "çevriliyor" }[j.status])}…</h2>
<div style="background:#e6e2d8;border-radius:8px;height:22px;overflow:hidden"><div id="bar" style="background:var(--c);height:100%;width:2%;transition:width .6s"></div></div>
<p><b id="stage">Başlıyor</b> · <span id="pct">0</span>% · geçen süre <span id="el">0:00</span></p>
<p class="mut">Sayfayı kapatabilirsiniz; çeviri arka planda sürer, Geçmiş'ten dönebilirsiniz.</p><pre id="log">…</pre>
<script>
const f=s=>Math.floor(s/60)+':'+String(s%60).padStart(2,'0');let t0=Date.now(),base=0;
setInterval(()=>{document.getElementById('el').textContent=f(base+Math.floor((Date.now()-t0)/1000))},1000);
async function poll(){try{const r=await fetch('/job/${h(j.id)}/status');if(r.status==401){location='/login';return}
const d=await r.json();document.getElementById('st').textContent=d.status_tr+'…';
const lg=document.getElementById('log');lg.textContent=d.log||'…';lg.scrollTop=lg.scrollHeight;
document.getElementById('bar').style.width=d.progress+'%';document.getElementById('pct').textContent=d.progress;
document.getElementById('stage').textContent=d.stage;base=d.elapsed;t0=Date.now();
if(d.status==='done'||d.status==='failed'){location.reload();return}}catch(e){}setTimeout(poll,3000)}poll();
</script>`;
  } else if (j.status === "done") {
    const shown = issuesHtml(issues);
    state = `<p><a class="btn" href="/job/${h(j.id)}/dosya/pdf" target="_blank">PDF'i aç</a>
<a class="btn sec" href="/job/${h(j.id)}/dosya/pdf?indir=1">PDF'i indir</a>
<a class="btn sec" href="/job/${h(j.id)}/duzenle">Metni düzenle</a>
${j.kind === "pdf" ? `<a class="btn sec" href="/job/${h(j.id)}/dosya/kaynak?indir=1">Orijinal PDF</a>` : ""}</p>
${j.edited ? '<p class="mut">Bu çeviri elle düzenlendi.</p>' : ""}
<form method="post" action="/job/${h(j.id)}/yeniden" onsubmit="return confirm('Aynı kalıp baştan çevrilsin mi? (Yeni çeviri ücreti oluşur.)')"><button class="btn sec" style="font-size:16px;padding:8px 14px">Baştan çevir</button></form>
<h2>Kontrol sonucu</h2>
${shown || "<p>Otomatik kontrollerde sorun bulunmadı. (Yine de çeviriyi gözden geçirmenizi öneririm.)</p>"}
<details><summary>Ayrıntılı rapor</summary><pre>${h(report)}</pre></details>
${technical ? `<details><summary class="mut">Teknik ayrıntılar</summary><pre>${h(technical)}</pre></details>` : ""}`;
  } else if (j.status === "failed") {
    state = `<div class="msg">Çeviri başarısız oldu: ${h(j.error)}</div>
<form method="post" action="/job/${h(j.id)}/retry"><button class="btn">Yeniden dene</button></form>
${logTail ? `<details><summary class="mut">Günlük</summary><pre>${h(logTail)}</pre></details>` : ""}`;
  } else state = "<p>Bu iş silindi.</p>";
  return layout(`<div class="card"><h1>${h(j.filename)}</h1>
${notice ? `<div class="msg">${h(notice)}</div>` : ""}
<p class="mut">Yüklendi: ${dt(j.created)}${j.pages ? ` · ${h(j.pages)} sayfa` : ""}${j.model ? ` · ${h(String(j.model).replace("~", ""))}` : ""}${j.cost != null ? ` · maliyet ${usd(j.cost)}` : ""}</p>
<div id="state">${state}</div></div>
${j.status === "done" || j.status === "failed" ? `<details style="margin:18px 0"><summary class="mut">Bu çeviriyi sil…</summary>
<form method="post" action="/job/${h(j.id)}/sil" style="margin-top:10px" onsubmit="return confirm('Bu çeviri kalıcı olarak silinsin mi? (PDF, metin ve rapor geri getirilemez.)')">
<p class="mut">Orijinal PDF, çeviri, düzenlemeler ve rapor kalıcı olarak silinir. Aynı PDF'i sonra yeniden yükleyebilirsiniz.</p>
<button class="btn red" type="submit">Evet, kalıcı olarak sil</button></form></details>` : ""}
<p><a href="/gecmis">← Geçmiş</a></p>`, "job");
}

export const editPage = (j, { body, issues, notes }) => layout(`<div class="card"><h1>Metni düzenle — ${h(j.filename)}</h1>
${issuesHtml(issues) ? `<h2>Dikkat edilecekler</h2>${issuesHtml(issues)}` : ""}
${notes.length ? `<details><summary>Modelin notları (${notes.length})</summary>${notes.map((n) => `<div class="issue">${h(n)}</div>`).join("")}</details>` : ""}
<p class="mut">Görseller <code>[[IMG:…]]</code> işaretleriyle durur; silmeyin. Kısaltma tablosu ve görsel yazıları kaydedince otomatik eklenir.</p>
<form method="post"><textarea name="body" spellcheck="false">${h(body)}</textarea>
<p><button class="btn" type="submit">Kaydet ve PDF'i yenile</button><a class="btn sec" href="/job/${h(j.id)}">Vazgeç</a></p></form></div>`, "job");
