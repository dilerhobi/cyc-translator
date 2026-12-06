import os
from .base import LLM

class AnthropicAPI(LLM):
    name = "anthropic"

    def __init__(self, model="claude-sonnet-5-5", max_tokens=16000, api_key_env="ANTHROPIC_API_KEY", **_):
        super().__init__()
        import anthropic  # pip install anthropic
        self.model = model
        self.max_tokens = max_tokens
        self.client = anthropic.Anthropic(api_key=os.environ[api_key_env])

    supports_images = True

    def complete(self, system, user, images=None):
        content = user
        if images:
            import base64
            content = [{"type": "image", "source": {"type": "base64", "media_type": "image/png",
                        "data": base64.b64encode(open(i, "rb").read()).decode()}} for i in images]
            content.append({"type": "text", "text": user})
        msg = self.client.messages.create(model=self.model, max_tokens=self.max_tokens, system=system,
                                          messages=[{"role": "user", "content": content}])
        self._add_usage(msg.usage.input_tokens, msg.usage.output_tokens)
        return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
