"""Alan sözlüğü (domain/terms.yaml): metindeki kısaltmaları bulur, ilgili girdileri seçer."""
import re
from pathlib import Path
from collections import Counter
import yaml

DOMAIN = Path(__file__).resolve().parent.parent / "domain"
TOKEN = re.compile(r"(?<![^\W_])[A-Za-z][A-Za-z0-9&]*(?![^\W_])")   # Türkçe harfin (ı, ç, İ…) yanındaki parça kelime sayılmaz

# sık İngilizce sözcükler: "bilinmeyen kısaltma" adaylarından elemek için
EN_COMMON = set("""a an and are as at be bef beg between bind by cast change color colour cont cut each end every first for from front back
if in into is it knit last left of on one only or over pick place purl remain remaining rep repeat right row rows rnd round same see set sew side
the then through to together turn two up we when while with work yarn you your i no st sts rs ws ch sc dc hdc tr yo k p m ss mc cc sl sp lp bo co dec inc pm sm rm
all new next now out per size sizes top use wyib wyif left right than that this these those will can may not but also each more most such part parts first second third
total sleeve panel neck hem edge edges wide solid stripe stripes marker markers needle needles ndl pattern note notes cm mm g us uk oz yd rem tbl tog sk2p ssk""".split())

TABLE_SKIP = {"in", "cm", "g", "mm", "oz", "yd", "m"}

def load_en_words():
    f = DOMAIN / "en_words.txt"
    return set(f.read_text(encoding="utf-8").split()) if f.exists() else set()

APPX_HEAD = {"abbreviation", "description", "term", "measurement"}

def load_terms():
    data = yaml.safe_load((DOMAIN / "terms.yaml").read_text(encoding="utf-8"))
    return data["terms"]

class Glossary:
    def __init__(self):
        self.terms = load_terms()
        self.by_key = {}   # anahtar → [term,...]
        for t in self.terms:
            for k in [t["abbr"]] + t.get("aliases", []):
                self.by_key.setdefault(k, []).append(t)
        self.en_words = load_en_words()
        self.keys_ci = {}
        for k in self.by_key:
            self.keys_ci.setdefault(k.lower(), []).append(k)

    def variants(self, tok):
        v = [tok, re.sub(r"(?<=[A-Za-z])\d+$", "", tok), re.sub(r"\d+", "", tok)]
        seen = []
        for x in v:
            if x and x not in seen:
                seen.append(x)
        return seen

    def lookup(self, tok):
        """token → anahtar (kayıtlı kısaltma) ya da None."""
        for v in self.variants(tok):
            if v in self.by_key:
                return v
        for v in self.variants(tok):
            if len(v) >= 3 and v.lower() in self.keys_ci and len(self.keys_ci[v.lower()]) == 1:
                return self.keys_ci[v.lower()][0]
        if len(tok) >= 3 and tok.lower().endswith("s") and tok[:-1] in self.by_key:   # çoğul: sts → st, rnds → rnd
            return tok[:-1]
        return None

    def decompose(self, tok):
        """'sl2wyib' → ['sl', 'wyib'] gibi birleşik kısaltmaları kayıtlı parçalara ayırır (yoksa [])."""
        base = re.sub(r"\d+", "", tok)
        if len(base) < 3 or base.lower() in EN_COMMON:
            return []
        def rec(s):
            if not s:
                return []
            for i in range(len(s), 0, -1):
                head = s[:i]
                key = head if head in self.by_key else (self.keys_ci.get(head.lower(), [None])[0] if len(head) >= 2 else None)
                if key:
                    rest = rec(s[i:])
                    if rest is not None:
                        return [key] + rest
            return None
        parts = rec(base)
        if parts and len(parts) >= 2 and any(len(x) >= 2 for x in parts):
            return parts
        return []

    def tokens(self, text):
        text = re.sub(r"\[\[(?:IMG:[^\]]*|H:#{1,6})\]\]", " ", text)
        text = re.sub(r"(?i)\b[A-Za-z]+[’'](?:ve|ll|re|d|s|t|m)\b", " ", text)   # İngilizce kısaltma ekleri (you’ve, you’ll) kısaltma adayı değil
        return TOKEN.findall(text)

    def found(self, text):
        """Metinde geçen kayıtlı anahtarlar: Counter."""
        c = Counter()
        for tok in self.tokens(text):
            k = self.lookup(tok)
            if k:
                c[k] += 1
            else:
                for part in self.decompose(tok):
                    c[part] += 1
        return c

    def detect_craft(self, text, override="auto"):
        if override in ("knit", "crochet"):
            return override
        c = self.found(text)
        votes = Counter()
        for k, n in c.items():
            kinds = {t["kind"] for t in self.by_key[k]} - {"general"}
            if len(kinds) == 1:
                votes[next(iter(kinds))] += n
        low = text.lower()
        votes["crochet"] += 3 * len(re.findall(r"\bhook\b|\bcrochet\b", low))
        votes["knit"] += 3 * len(re.findall(r"\bneedles?\b|\bknit\b|\bpurl\b", low))
        votes["crochet"] += 0
        return "crochet" if votes["crochet"] > votes["knit"] else "knit"

    def entries_for(self, text, craft):
        """Metindeki kısaltmalar için sözlük girdileri (kind: craft + general; yoksa diğerleri)."""
        found = self.found(text)
        rows = []
        for k in sorted(found, key=lambda x: x.lower()):
            cands = self.by_key[k]
            pick = [t for t in cands if t["kind"] in (craft, "general")]
            if not pick:
                continue
            t = pick[0]
            if k in TABLE_SKIP and t["kind"] == "general":
                continue
            rows.append((k, t["tr"], t["kind"], found[k]))
        return rows

    def unknown_candidates(self, text):
        """Virgülle ayrılmış talimat satırlarında geçen, sözlükte olmayan kısa belirteçler."""
        c = Counter()
        for ln in text.splitlines():
            if ln.count(",") < 2 or len(ln) > 400:
                continue
            for tok in self.tokens(ln):
                if len(tok) > 8 or tok.lower() in EN_COMMON or tok.isdigit():
                    continue
                if not re.fullmatch(r"[a-z]{1,5}\d?[a-z]{0,4}\d?", tok):
                    continue
                if self.lookup(tok) or self.lookup(tok.lower()) or self.decompose(tok):
                    continue
                low = tok.lower()
                if low in self.en_words or low in ("rd", "nd", "th", "has", "was", "is"):
                    continue
                if low.endswith("s") and (low[:-1] in self.en_words or self.lookup(tok[:-1]) or self.lookup(low[:-1])):
                    continue          # çoğul: ends, lies, rnds
                c[tok] += 1
        return c

    def appendix_keys(self, appendix):
        """Kalıp sonundaki CYC kısaltma ekinden (İngilizce) kayıtlı anahtarları sırayla çıkarır.
        Döner: (anahtarlar, işaretler['*', '**', '{}', '[]', '()'], bilinmeyenler)."""
        keys, marks, unknown = [], [], []
        for para in re.split(r"\n\s*\n", appendix):
            words = para.strip().split()
            if not words or (len(words) == 1 and words[0].lower() in APPX_HEAD):
                continue
            if words[0] == "*":
                marks.append("**" if len(words) > 1 and words[1] == "*" else "*")
                continue
            if words[0] in ("{", "[", "(") and len(words) > 1 and words[1] in ("}", "]", ")"):
                marks.append(words[0] + words[1])
                continue
            i = 0
            while i < len(words):
                k = n = None
                if words[i] in ("”", '"', "″"):
                    k, n = "in", 1
                else:
                    for m in (3, 2, 1):
                        cand = " ".join(words[i:i + m])
                        k = cand if cand in self.by_key else (self.lookup(cand) if m == 1 else None)
                        if k:
                            n = m
                            break
                if not k:
                    w = words[0]
                    if i == 0 and w.lower() not in self.en_words and w.lower() not in EN_COMMON \
                            and re.fullmatch(r"[A-Za-z][A-Za-z0-9&]{0,8}", w):
                        unknown.append(w)
                    break
                if k not in keys:
                    keys.append(k)
                i += n
                if i + 1 < len(words) and words[i] == "or":
                    i += 1
                    continue
                break
        return keys, marks, unknown
