"""LLM layer (Phases 5-6).

Provider abstraction, Groq + mock providers, system prompt, structured-output schemas,
read-only chat tools, rule-based fallback, response cache and per-IP rate limiting.
Pages never talk to a provider directly.
"""
