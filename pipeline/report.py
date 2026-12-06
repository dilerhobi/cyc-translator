import datetime

def render_report(name, llm, craft, manifest, pre_info, issues, results, elapsed, usage=None):
    """Kullanıcıya gösterilen rapor: özet + çözülemeyen bulgular + modelin notları. BİLGİ ve dönüşümler teknik rapordadır."""
    L = [f"# Çeviri raporu — {name}", "",
         f"- Tarih: {datetime.datetime.now():%Y-%m-%d %H:%M}",
         f"- Sağlayıcı / model: {llm.name} / {llm.model}",
         f"- Kalıp türü (otomatik): {craft}",
         f"- Sayfa: {manifest['pages']}, görsel: {len(manifest['images'])}, parça: {len(results)} "
         f"(önbellekten: {sum(1 for r in results if r['cached'])})",
         f"- Süre: {elapsed:.0f} sn"]
    u = usage or getattr(llm, "usage", None)
    if u and u["calls"]:
        cost = f", maliyet: ${u['cost']:.4f}" if u["cost_known"] else ""
        L.append(f"- Kullanım: {u['calls']} çağrı, {u['prompt_tokens']} girdi / {u['completion_tokens']} çıktı token{cost}")
    L.append("")
    shown = [i for i in issues if i[0] in ("HATA", "UYARI")]
    if not shown:
        L.append("## Özet: otomatik kontrollerde sorun bulunmadı")
    else:
        L.append(f"## Özet: {sum(1 for i in shown if i[0]=='HATA')} HATA, {sum(1 for i in shown if i[0]=='UYARI')} uyarı (otomatik olarak çözülemeyenler)")
        L.append("")
        for lvl, title, detail in shown:
            L.append(f"- **[{lvl}] {title}**" + (f": {detail}" if detail else ""))
    L += ["", "## Modelin kendi notları (NOTLAR)", ""]
    any_note = False
    for r in results:
        for n in r["notes"]:
            L.append(f"- (parça {r['i']}) {n}")
            any_note = True
    if not any_note:
        L.append("- yok")
    return "\n".join(L) + "\n"

def render_technical(info, audit, pre_info, resolve_usage=None):
    L = ["# Teknik ayrıntılar", ""]
    L += ["## Otomatik inceleme (ikinci model)", ""]
    if resolve_usage and resolve_usage["calls"]:
        c = f", ${resolve_usage['cost']:.4f}" if resolve_usage["cost_known"] else ""
        L.append(f"- {resolve_usage['calls']} çağrı, {resolve_usage['prompt_tokens']} girdi / {resolve_usage['completion_tokens']} çıktı token{c}")
    if not audit:
        L.append("- inceleme gerekmedi")
    for r in audit:
        L.append(f"- (tur {r['tur']}) {r['bulgu']} → **{r['durum']}**" + (f" — {r['gerekce']}" if r.get("gerekce") else ""))
        if r.get("kanit"):
            L.append(f"    - kaynak: «{r['kanit']['kaynak'][:160]}» / çeviri: «{r['kanit']['ceviri'][:160]}»")
        for d in r.get("duzeltmeler", []):
            L.append(f"    - düzeltme: «{d.get('eski','')[:120]}» → «{d.get('yeni','')[:120]}»")
    L += ["", "## Bilgi notları (genelde önemsiz)", ""]
    L += [f"- {t}: {d}" for _l, t, d in info] or ["- yok"]
    L += ["", "## Çeviri öncesi otomatik birim dönüşümleri (inç → cm)", ""]
    L += [f"- `{a}` → `{b}`" for a, b in pre_info["conversions"]] or ["- yok"]
    if pre_info.get("appendix_removed_chars"):
        L += ["", f"Standart kısaltma eki kesildi ({pre_info['appendix_removed_chars']} karakter)."]
    return "\n".join(L) + "\n"
