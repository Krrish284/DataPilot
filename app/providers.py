"""AI provider catalog and a small client.

Two wire formats cover the market: Anthropic's Messages API and the
OpenAI-compatible /chat/completions API. Anything not listed works through
the "Custom" entry as long as it speaks the OpenAI format.
Model names are never hard-coded: they are fetched live from the provider.
"""
import ipaddress
import json
import re
import socket
from urllib.parse import urlparse

import requests

from .config import allow_local_providers


def _p(id, name, base, kind="openai", key=True, note=""):
    return {"id": id, "name": name, "base_url": base, "kind": kind, "needs_key": key, "note": note}


CATALOG = [
    _p("openai", "OpenAI (GPT)", "https://api.openai.com/v1"),
    _p("anthropic", "Anthropic (Claude)", "https://api.anthropic.com/v1", "anthropic"),
    _p("gemini", "Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai"),
    _p("xai", "xAI (Grok)", "https://api.x.ai/v1"),
    _p("groq", "Groq", "https://api.groq.com/openai/v1"),
    _p("openrouter", "OpenRouter (many models, one key)", "https://openrouter.ai/api/v1"),
    _p("mistral", "Mistral AI", "https://api.mistral.ai/v1"),
    _p("deepseek", "DeepSeek", "https://api.deepseek.com/v1"),
    _p("cohere", "Cohere", "https://api.cohere.ai/compatibility/v1"),
    _p("perplexity", "Perplexity", "https://api.perplexity.ai", note="If no models load, type the model name."),
    _p("together", "Together AI", "https://api.together.xyz/v1"),
    _p("fireworks", "Fireworks AI", "https://api.fireworks.ai/inference/v1"),
    _p("cerebras", "Cerebras", "https://api.cerebras.ai/v1"),
    _p("sambanova", "SambaNova", "https://api.sambanova.ai/v1"),
    _p("deepinfra", "DeepInfra", "https://api.deepinfra.com/v1/openai"),
    _p("nvidia", "NVIDIA NIM", "https://integrate.api.nvidia.com/v1"),
    _p("huggingface", "Hugging Face", "https://router.huggingface.co/v1"),
    _p("moonshot", "Moonshot (Kimi)", "https://api.moonshot.ai/v1", note="China accounts use api.moonshot.cn."),
    _p("qwen", "Alibaba Qwen", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", note="Check the base URL for your region."),
    _p("zai", "Z.ai (GLM)", "https://api.z.ai/api/paas/v4"),
    _p("minimax", "MiniMax", "https://api.minimax.io/v1"),
    _p("azure", "Azure OpenAI", "https://YOUR-RESOURCE.openai.azure.com/openai/v1", note="Replace YOUR-RESOURCE. The model is your deployment name."),
    _p("bedrock", "AWS Bedrock", "https://bedrock-runtime.us-east-1.amazonaws.com/openai/v1", note="Needs a Bedrock API key. Set your region in the URL."),
    _p("ollama", "Ollama (local)", "http://localhost:11434/v1", key=False, note="Works when DataPilot runs on the same machine."),
    _p("lmstudio", "LM Studio (local)", "http://localhost:1234/v1", key=False, note="Works when DataPilot runs on the same machine."),
    _p("custom", "Custom (OpenAI-compatible)", "", key=False, note="Any service with a /chat/completions endpoint."),
]
BY_ID = {p["id"]: p for p in CATALOG}


class ProviderError(Exception):
    pass


def check_url(url: str) -> str:
    """Block URLs that would let a user probe the server's own network."""
    url = url.strip().rstrip("/")
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ProviderError("Base URL must start with http:// or https://")
    try:
        infos = socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == "https" else 80))
    except (socket.gaierror, ValueError):
        raise ProviderError(f"Can't resolve host '{u.hostname}'. Check the base URL.")
    local = False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            raise ProviderError("That address isn't allowed.")
        if not ip.is_global:
            local = True
    if local and not allow_local_providers():
        raise ProviderError("Local and private addresses are turned off on this server (ALLOW_LOCAL_PROVIDERS).")
    if u.scheme == "http" and not local:
        raise ProviderError("Use https:// so your API key isn't sent unencrypted.")
    return url


def _headers(conn):
    key = conn.get("api_key") or ""
    if conn["kind"] == "anthropic":
        return {"x-api-key": key, "anthropic-version": "2023-06-01"}
    h = {"Authorization": f"Bearer {key}"} if key else {}
    if conn.get("provider") == "azure":
        h["api-key"] = key
    return h


def _request(method, conn, path, **kw):
    url = check_url(conn["base_url"]) + path
    try:
        r = requests.request(method, url, headers=_headers(conn), allow_redirects=False,
                             timeout=kw.pop("timeout", 180), **kw)
    except requests.Timeout:
        raise ProviderError("The AI provider took too long to respond.")
    except requests.RequestException:
        raise ProviderError("Couldn't reach the AI provider. Check the base URL and your connection.")
    if r.status_code >= 300:
        try:
            body = r.json()
            body = body[0] if isinstance(body, list) else body
            err = body.get("error", body)
            msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
        except Exception:
            msg = r.text[:200]
        if conn.get("api_key"):
            msg = msg.replace(conn["api_key"], "[key]")
        raise ProviderError(f"Provider returned {r.status_code}: {msg[:300]}")
    try:
        return r.json()
    except ValueError:
        raise ProviderError("The provider's reply wasn't JSON. Check the base URL.")


def list_models(conn) -> list:
    params = {"limit": 1000} if conn["kind"] == "anthropic" else None
    data = _request("GET", conn, "/models", params=params, timeout=30)
    items = data if isinstance(data, list) else data.get("data") or data.get("models") or []
    ids = [m.get("id") or m.get("name") for m in items if isinstance(m, dict)]
    return sorted({i.removeprefix("models/") for i in ids if i})


def chat(conn, system: str, user: str) -> str:
    if not conn.get("model"):
        raise ProviderError("Pick a model for this provider first.")
    if conn["kind"] == "anthropic":
        data = _request("POST", conn, "/messages", json={
            "model": conn["model"], "max_tokens": 4096, "system": system,
            "messages": [{"role": "user", "content": user}]})
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    else:
        # No temperature / max_tokens: several current models reject them.
        data = _request("POST", conn, "/chat/completions", json={
            "model": conn["model"],
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise ProviderError("The provider's reply had an unexpected shape.")
        if isinstance(text, list):
            text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    if not text:
        raise ProviderError("The model returned an empty reply.")
    return text


def parse_json(text: str):
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ProviderError("The model didn't return the expected JSON.")
    try:
        return json.loads(text[start:end + 1])
    except ValueError:
        raise ProviderError("The model returned malformed JSON.")
