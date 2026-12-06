import os, json, ssl, time, urllib.request, urllib.error
from .base import LLM

class OpenAICompat(LLM):
    """OpenAI uyumlu /chat/completions ucu: Gemini (generativelanguage .../openai), OpenRouter,
    Together, vLLM, Ollama vb. Yalnızca standart kütüphane kullanır."""
    name = "openai_compat"

    def __init__(self, base_url, model, api_key_env="OPENAI_API_KEY", max_tokens=16000, timeout=600, extra=None, auth_scheme="Bearer",
                 price_in=None, price_out=None, **_):
        super().__init__()
        self.base_url = base_url.rstrip("/")
        self.extra = extra or {}
        self.auth_scheme = auth_scheme
        self.price_in, self.price_out = price_in, price_out   # $/1M token; yanıtta maliyet yoksa tahmin için
        self.model = model
        self.key = os.environ.get(api_key_env, "")
        self.max_tokens = max_tokens
        self.timeout = timeout

    supports_images = True

    def complete(self, system, user, images=None):
        content = user
        if images:
            import base64
            content = [{"type": "image_url", "image_url": {"url": "data:image/png;base64," +
                        base64.b64encode(open(i, "rb").read()).decode()}} for i in images]
            content.append({"type": "text", "text": user})
        payload = {"model": self.model, "max_tokens": self.max_tokens, "temperature": 0.2,
                   "usage": {"include": True},           # OpenRouter: yanıtta gerçek maliyet
                   "messages": [{"role": "system", "content": system},
                                {"role": "user", "content": content}]}
        payload.update(self.extra)
        body = json.dumps(payload).encode()
        req = urllib.request.Request(self.base_url + "/chat/completions", data=body,
                                     headers={"Content-Type": "application/json",
                                              "Authorization": f"{self.auth_scheme} {self.key}"})
        try:
            import certifi
            ctx = ssl.create_default_context(cafile=certifi.where())
        except ImportError:
            ctx = ssl.create_default_context()
        for wait in (5, 15, 45, None):      # sağlayıcının geçici 429/5xx hatalarında artan beklemeyle yeniden dene
            try:
                with urllib.request.urlopen(req, timeout=self.timeout, context=ctx) as r:
                    data = json.loads(r.read())
                break
            except urllib.error.HTTPError as e:
                if wait is None or e.code not in (429, 500, 502, 503, 504):
                    raise RuntimeError(f"HTTP {e.code}: {e.read()[:400].decode('utf-8', 'replace')}")
                time.sleep(wait)
        u = data.get("usage") or {}
        cost = u.get("cost")
        if cost is None and self.price_in is not None:
            cost = (u.get("prompt_tokens") or 0) * self.price_in / 1e6 + (u.get("completion_tokens") or 0) * self.price_out / 1e6
        self._add_usage(u.get("prompt_tokens"), u.get("completion_tokens"), cost)
        if not data.get("choices"):
            raise RuntimeError(f"boş yanıt: {str(data)[:300]}")
        ch = data["choices"][0]
        text = ch["message"].get("content")
        if not text:   # model bazen boş (None) döner: nedeni kayda geçsin, üstteki yeniden deneme devreye girer
            m = ch["message"]
            rs = m.get("reasoning") or m.get("reasoning_content") or ""
            raise RuntimeError(f"boş yanıt (bitiş nedeni: {ch.get('finish_reason')}, çıktı: {u.get('completion_tokens')} token, "
                               f"akıl yürütme: {len(rs)} karakter, alanlar: {','.join(m.keys())})")
        return text
