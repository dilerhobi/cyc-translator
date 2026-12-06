export const enc = new TextEncoder();
export const h = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export const nowS = () => Date.now() / 1000;
export const toHex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
export const newId = () => toHex(crypto.getRandomValues(new Uint8Array(16)));
export const JOB_ID = /^[0-9a-f]{12,32}$/;

export async function hmacHex(secret, msg) {
  const k = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return toHex(await crypto.subtle.sign("HMAC", k, enc.encode(msg)));
}
export const sha256Hex = async (data) => toHex(await crypto.subtle.digest("SHA-256", data));

/** Sabit zamanlı karşılaştırma. */
export function safeEq(a, b) {
  const x = enc.encode(a), y = enc.encode(b);
  if (x.length !== y.length) return false;
  let d = 0;
  for (let i = 0; i < x.length; i++) d |= x[i] ^ y[i];
  return d === 0;
}

const fmt = new Intl.DateTimeFormat("tr-TR", { timeZone: "Europe/Istanbul", day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
export function dt(t, short = false) {
  if (!t) return "-";
  const p = Object.fromEntries(fmt.formatToParts(new Date(t * 1000)).map((x) => [x.type, x.value]));
  return `${p.day}.${p.month}.${short ? p.year.slice(2) : p.year} ${p.hour}:${p.minute}`;
}
export const usd = (c) => (c == null ? "-" : "$" + Number(c).toFixed(3));
export const STATUS_TR = { queued: "sırada", running: "çevriliyor", done: "hazır", failed: "hata", purged: "silindi" };

/** Eski işlerin raporlarından BİLGİ satırlarını ve teknik dönüşüm listesini ayıklar. */
export function cleanReport(text) {
  text = text.split(/\n## Çeviri öncesi otomatik birim dönüşümleri/)[0];
  text = text.split("\n").filter((l) => !l.includes("[BİLGİ]")).join("\n");
  return text.replace(/\n{3,}/g, "\n\n").trim() + "\n";
}
