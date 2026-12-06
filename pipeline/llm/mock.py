from .base import LLM

class MockLLM(LLM):
    """LLM'siz duman testi: kaynağı olduğu gibi döndürür (çeviri YAPMAZ)."""
    name = "mock"
    model = "mock"

    def __init__(self, **_):
        super().__init__()
        pass

    supports_images = True

    def complete(self, system, user, images=None):
        if images:
            return "YAZI YOK"
        marker = "ÇEVRİLECEK METİN"
        src = user.split(marker, 1)[-1]
        src = src.split("\n", 1)[-1].strip()
        return src + "\n\n<<<NOTES>>>\n- mock sağlayıcı: çeviri yapılmadı\n"
