"""Kaynak metni, paragraf sınırlarında LLM isteği boyutunda parçalara böler."""
import re

def _is_heading(par):
    if "\n" in par or len(par) > 60:
        return False
    return bool(re.match(r"^(?:[A-Z][^.:;!?]*|\d+\..*)$", par)) and not par.startswith("[[IMG")

def chunk_text(text, target=4500):
    pars = [p for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    chunks, cur, size = [], [], 0
    for p in pars:
        if cur and (size + len(p) > target or (_is_heading(p) and size >= 0.5 * target)):
            chunks.append("\n\n".join(cur))
            cur, size = [], 0
        cur.append(p)
        size += len(p) + 2
    if cur:
        chunks.append("\n\n".join(cur))
    return chunks
