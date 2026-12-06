import { enc, hmacHex, sha256Hex, safeEq, nowS } from "./util.js";

export const COOKIE = "cyc_session";
export const MAX_AGE = 10 * 365 * 24 * 3600;
const sig = (secret, exp) => hmacHex(secret, `v1|${exp}`);

export async function makeToken(secret) {
  const exp = Math.floor(nowS()) + MAX_AGE;
  return `${exp}.${await sig(secret, exp)}`;
}
export async function validToken(secret, token) {
  try {
    const i = token.indexOf(".");
    if (i < 0) return false;
    const exp = token.slice(0, i);
    return Number(exp) > nowS() && safeEq(token.slice(i + 1), await sig(secret, exp));
  } catch {
    return false;
  }
}
export async function checkPassword(given, real) {
  return safeEq(await sha256Hex(enc.encode(given)), await sha256Hex(enc.encode(real)));
}
export function cookieOf(req, name) {
  for (const part of (req.headers.get("cookie") || "").split(";")) {
    const [k, ...v] = part.trim().split("=");
    if (k === name) return v.join("=");
  }
  return "";
}

// Parola denemesi sınırı: IP başına 10 dakikada en çok 8 yanlış deneme.
const WINDOW = 600, LIMIT = 8;
export async function blocked(db, ip) {
  const r = await db.prepare("SELECT COUNT(*) AS n FROM login_fails WHERE ip=? AND t>?").bind(ip, nowS() - WINDOW).first();
  return r.n >= LIMIT;
}
export async function fail(db, ip) {
  await db.batch([
    db.prepare("DELETE FROM login_fails WHERE t<?").bind(nowS() - WINDOW),
    db.prepare("INSERT INTO login_fails(ip,t) VALUES(?,?)").bind(ip, nowS()),
  ]);
}
export const resetFails = (db, ip) => db.prepare("DELETE FROM login_fails WHERE ip=?").bind(ip).run();
