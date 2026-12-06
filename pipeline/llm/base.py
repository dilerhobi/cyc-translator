class LLM:
    """Tüm sağlayıcıların uyduğu arayüz: sistem istemi + kullanıcı istemi (+ isteğe bağlı görseller) → metin.
    `images`: mutlak PNG yolları listesi; görsel desteklemeyen sağlayıcı NotImplementedError fırlatır."""
    name = "base"
    model = ""
    supports_images = False

    @property
    def fingerprint(self):
        """Önbellek anahtarına girer: sağlayıcı + model + yanıtı etkileyen ek ayarlar (ör. reasoning)."""
        import json
        return f"{self.name}|{self.model}|{json.dumps(getattr(self, 'extra', None), sort_keys=True)}"

    def __init__(self):
        self.usage = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "cost": 0.0, "cost_known": False}

    def _add_usage(self, prompt=0, completion=0, cost=None):
        u = self.usage
        u["calls"] += 1
        u["prompt_tokens"] += prompt or 0
        u["completion_tokens"] += completion or 0
        if cost is not None:
            u["cost"] += float(cost)
            u["cost_known"] = True
        limit = getattr(self, "max_cost", None)
        if limit is not None and u["cost"] > limit:
            raise RuntimeError(f"harcama sınırı aşıldı: ${u['cost']:.3f} > ${limit} (config: max_cost)")

    def complete(self, system: str, user: str, images=None) -> str:
        raise NotImplementedError
