import os
from .base import LLM

class FalLLM(LLM):
    """fal.ai üzerindeki LLM uç noktası (varsayılan: fal-ai/any-llm). pip install fal-client ; FAL_KEY.
    NOT: bu sağlayıcı henüz gerçek bir çağrıyla denenmedi; uç nokta argümanları fal belgelerine göre yazıldı."""
    name = "fal"

    def __init__(self, endpoint="fal-ai/any-llm", model="google/gemini-2.5-pro", api_key_env="FAL_KEY", **_):
        super().__init__()
        import fal_client  # noqa
        self.fal = fal_client
        self.endpoint = endpoint
        self.model = model
        if api_key_env != "FAL_KEY" and os.environ.get(api_key_env):
            os.environ["FAL_KEY"] = os.environ[api_key_env]

    def complete(self, system, user, images=None):
        if images:
            raise NotImplementedError("fal sağlayıcısında görsel okuma henüz yok (fal-ai/any-llm/vision gerekir)")
        res = self.fal.subscribe(self.endpoint, arguments={"model": self.model, "system_prompt": system,
                                                           "prompt": user})
        return res["output"]
