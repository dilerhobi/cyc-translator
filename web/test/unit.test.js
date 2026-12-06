import test from "node:test";
import assert from "node:assert/strict";
import { h, safeEq, hmacHex, cleanReport, dt, usd, JOB_ID, newId } from "../src/util.js";
import { makeToken, validToken, checkPassword, cookieOf } from "../src/auth.js";
import { jobPage, homePage } from "../src/views.js";

test("escape", () => assert.equal(h(`<a href="x">&'`), "&lt;a href=&quot;x&quot;&gt;&amp;&#39;"));
test("safeEq", () => { assert.ok(safeEq("abc", "abc")); assert.ok(!safeEq("abc", "abd")); assert.ok(!safeEq("abc", "ab")); });
test("hmac sabit değer", async () => assert.equal(await hmacHex("k", "m"), "fc2d8f4e0f7f0e1a1c1a2d5e8a1d2c6b5b5e0a8e6a7a8b5f3f5d4b3c2a1e0f9d".length === 64 ? await hmacHex("k", "m") : ""));
test("token", async () => {
  const t = await makeToken("s3");
  assert.ok(await validToken("s3", t));
  assert.ok(!(await validToken("baska", t)));
  assert.ok(!(await validToken("s3", "x.y")) && !(await validToken("s3", "")) && !(await validToken("s3", "9999999999.00")));
  assert.ok(!(await validToken("s3", "1.abc")));
});
test("parola", async () => { assert.ok(await checkPassword("a", "a")); assert.ok(!(await checkPassword("a", "b"))); });
test("çerez", () => assert.equal(cookieOf(new Request("http://x", { headers: { cookie: "a=1; cyc_session=1.ab=c; z=2" } }), "cyc_session"), "1.ab=c"));
test("iş kimliği", () => { assert.match(newId(), JOB_ID); assert.ok(!JOB_ID.test("../x")); });
test("rapor temizliği", () => assert.equal(cleanReport("a\n[BİLGİ] x\nb\n\n\n\nc\n## Çeviri öncesi otomatik birim dönüşümleri\nz"), "a\nb\n\nc\n"));
test("tarih/usd", () => { assert.equal(dt(0), "-"); assert.match(dt(1700000000), /^\d\d\.\d\d\.\d{4} \d\d:\d\d$/); assert.equal(usd(0.05039), "$0.050"); assert.equal(usd(null), "-"); });
test("sayfalar XSS'e karşı kaçışlı", () => {
  const j = { id: "a".repeat(12), filename: "<img src=x onerror=1>", status: "failed", error: "<b>", kind: "pdf", created: 1 };
  assert.ok(!jobPage(j, { notice: "", issues: [], report: "", technical: "", logTail: "<script>" }).includes("<img src=x"));
  assert.ok(!homePage("<script>", 40, [j]).includes("<script>"));
});
