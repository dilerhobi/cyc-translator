def get_llm(cfg, provider=None, model=None, extra=None):
    provider = provider or cfg["provider"]
    pc = dict(cfg.get("providers", {}).get(provider, {}))
    if model:
        pc["model"] = model
    if extra:
        pc["extra"] = {**(pc.get("extra") or {}), **extra}
    if provider == "claude_cli":
        from .claude_cli import ClaudeCLI as C
    elif provider == "anthropic":
        from .anthropic_api import AnthropicAPI as C
    elif provider in ("openai_compat", "fal_openrouter"):
        from .openai_compat import OpenAICompat as C
    elif provider == "fal":
        from .fal import FalLLM as C
    elif provider == "mock":
        from .mock import MockLLM as C
    else:
        raise ValueError(f"bilinmeyen sağlayıcı: {provider}")
    max_cost = pc.pop("max_cost", None)
    llm = C(**pc)
    llm.name = provider                     # raporda ve önbellek anahtarında yapılandırma adı görünsün
    llm.max_cost = max_cost
    return llm
