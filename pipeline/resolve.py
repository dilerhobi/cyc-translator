"""Çeviri sonrası otomatik denetimlerden kalan UYARI/HATA bulgularını ikinci bir model (Gemini) ile çözer.

Akış: bulgular + kaynak + çeviri + bağlam → model her bulgu için karar verir:
  yanlis_alarm (kanıt alıntılarıyla)  → bulgu kapatılır; alıntılar metinde birebir yoksa karar GEÇERSİZ
  duzeltildi (eski → yeni parçalar)   → eski parça metinde TEK yerde bulunmalı; uygulanır, denetimler yeniden çalışır,
                                         yeni bir HATA doğarsa düzeltmeler GERİ ALINIR
  cozulemedi                          → bulgu kullanıcıya gösterilir (modelin notuyla)
Kullanıcıya yalnızca çözülemeyenler kalır. Hiç bulgu yoksa model çağrılmaz."""
from .checks import UNKNOWN_TITLE
import json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def actionable(issues):
    """Gemini'nin ele alacağı bulgular. Sözlükte olmayan terim bulguları kullanıcıya kalır (sözlüğe eklenmesi gerekir)."""
    return [i for i in issues if i[0] in ("HATA", "UYARI") and not i[1].startswith(UNKNOWN_TITLE)]

def key(i):
    return f"{i[0]}|{i[1]}|{i[2]}"

def _norm(t):
    return re.sub(r"\s+", " ", re.sub(r"[\\*_`]", "", t)).strip().lower()

def _present(snippet, text):
    s = _norm(snippet)
    return len(s) >= 6 and s in _norm(text)

def hata_tokens(issues):
    """HATA bulgularının ayrıntı parçaları: (başlık, parça). Düzeltme sonrası YENİ parça doğduysa düzeltme kötüleştirmiştir."""
    out = set()
    for lvl, title, detail in issues:
        if lvl == "HATA":
            out |= {(title, t.strip()) for t in re.split(r"[;,]", detail) if t.strip()}
    return out

def parse_verdicts(raw):
    raw = raw.strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)
    a, b = raw.find("{"), raw.rfind("}")
    if a < 0 or b < a:
        return {}
    try:
        data = json.loads(raw[a:b + 1])
    except json.JSONDecodeError:
        return {}
    return {int(d["id"]): d for d in data.get("bulgular", []) if isinstance(d, dict) and str(d.get("id", "")).isdigit()}

def _build_user(source, body, items, previous):
    listing = json.dumps([{"id": n, "seviye": i[0], "baslik": i[1], "detay": i[2]} for n, i in items], ensure_ascii=False, indent=1)
    prev = ""
    if previous:
        prev = "\n\nÖNCEKİ TUR (bilgi): " + json.dumps(previous, ensure_ascii=False)
    return (f"BULGULAR:\n{listing}{prev}\n\nKAYNAK:\n\"\"\"\n{source.strip()}\n\"\"\"\n\nÇEVİRİ:\n\"\"\"\n{body.strip()}\n\"\"\"\n\n"
            "Her bulgu için karar ver; yalnızca JSON döndür.")

def apply_patches(body, patches):
    """Her 'eski' metinde tam bir kez geçmeli. Döner: (yeni_body, uygulanamayanlar)"""
    bad = []
    for p in patches:
        old, new = p.get("eski", ""), p.get("yeni", "")
        if not old or old == new or body.count(old) != 1:
            bad.append(old[:60])
            continue
        body = body.replace(old, new, 1)
    return re.sub(r"\n{3,}", "\n\n", body), bad

def resolve_issues(source, body, issues, recheck, llm, rounds=2, log=print):
    """recheck(body) → issues. Döner: (body, kalan_uyarılar, info(BİLGİ), audit)"""
    system = (ROOT / "prompts" / "resolve.md").read_text(encoding="utf-8")
    dismissed, audit, previous = set(), [], []
    info = [i for i in issues if i[0] == "BİLGİ"]
    notes = {}                                   # key → model notu (çözülemeyenler için)
    for rnd in range(1, rounds + 1):
        pending = [i for i in actionable(issues) if key(i) not in dismissed]
        if not pending:
            break
        items = list(enumerate(pending, start=1))
        log(f"  otomatik inceleme (tur {rnd}): {len(items)} bulgu")
        raw = llm.complete(system, _build_user(source, body, items, previous))
        verdicts = parse_verdicts(raw)
        patches, patch_owner = [], {}
        for n, iss in items:
            v = verdicts.get(n)
            rec = {"tur": rnd, "bulgu": f"[{iss[0]}] {iss[1]}: {iss[2]}", "karar": "yanıt yok", "gerekce": "", "durum": "çözülemedi"}
            audit.append(rec)
            if not v:
                continue
            rec["karar"], rec["gerekce"] = str(v.get("karar", "")), str(v.get("gerekce", ""))
            if rec["karar"] == "yanlis_alarm":
                if _present(v.get("kaynak_alinti", ""), source) and _present(v.get("ceviri_alinti", ""), body):
                    dismissed.add(key(iss)); rec["durum"] = "yanlış alarm olarak kapatıldı"
                    rec["kanit"] = {"kaynak": v.get("kaynak_alinti", ""), "ceviri": v.get("ceviri_alinti", "")}
                else:
                    rec["durum"] = "yanlış alarm iddiası reddedildi (alıntı metinde birebir bulunamadı)"
            elif rec["karar"] == "duzeltildi":
                ps = [p for p in v.get("duzeltmeler", []) if isinstance(p, dict)]
                if ps:
                    patches += ps; patch_owner[id(ps[0])] = rec; rec["durum"] = "düzeltme bekliyor"
                    rec["duzeltmeler"] = ps
            notes[key(iss)] = rec["gerekce"]
        if patches:
            new_body, bad = apply_patches(body, patches)
            if new_body != body:
                new_issues = recheck(new_body)
                created = hata_tokens(new_issues) - hata_tokens(issues)
                if created:
                    for r in audit:
                        if r["durum"] == "düzeltme bekliyor":
                            r["durum"] = "düzeltme GERİ ALINDI (yeni HATA doğurdu: %s)" % sorted(created)[0][1]
                else:
                    body, issues = new_body, new_issues
                    for r in audit:
                        if r["durum"] == "düzeltme bekliyor":
                            r["durum"] = "düzeltme uygulandı"
            else:
                for r in audit:
                    if r["durum"] == "düzeltme bekliyor":
                        r["durum"] = "düzeltme uygulanamadı (eski metin bulunamadı/yinelendi: %s)" % "; ".join(bad)
            if bad:
                audit.append({"tur": rnd, "bulgu": "-", "karar": "-", "gerekce": "uygulanamayan parçalar: " + "; ".join(bad), "durum": "bilgi"})
        previous = [{"bulgu": r["bulgu"], "karar": r["karar"], "durum": r["durum"]} for r in audit if r["tur"] == rnd]
    remaining = []
    for i in issues:
        if i[0] not in ("HATA", "UYARI") or key(i) in dismissed:
            continue
        note = notes.get(key(i))
        remaining.append((i[0], i[1], i[2] + (f" — otomatik inceleme: {note}" if note else "")))
    info += [i for i in issues if i[0] == "BİLGİ" and i not in info]
    return body, remaining, info, audit
