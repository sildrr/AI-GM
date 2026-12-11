"""Optional one-time migration, not an OpenCode runtime dependency."""

import json
import os
from pathlib import Path
import re
from fastapi import HTTPException
from .store import uid


def resolve(value):
    if not isinstance(value, str):
        return ""
    match = re.fullmatch(r"\{env:([^}]+)\}", value)
    if match:
        return os.environ.get(match.group(1), "")
    # Don't traverse arbitrary file references from third-party configuration.
    if value.startswith("{"):
        return ""
    return value


def import_opencode(store, config_path=None):
    path = Path(config_path or Path.home() / ".config/opencode/opencode.json")
    try:
        config = json.loads(path.read_text())
    except (OSError, ValueError):
        raise HTTPException(
            400, "未找到可读取的 OpenCode JSON 配置；请在网页手动添加。"
        ) from None
    auth_path = path.parent.parent.parent / ".local/share/opencode/auth.json"
    try:
        auth = json.loads(auth_path.read_text())
    except (OSError, ValueError):
        auth = {}
    imported = []
    for provider_id, p in (
        config.get("providers") or config.get("provider") or {}
    ).items():
        opts = p.get("settings") or p.get("options") or {}
        base = resolve(opts.get("baseURL", ""))
        if not base.startswith(("https://", "http://")):
            continue
        package = p.get("package") or p.get("npm") or ""
        if "openai-compatible" not in package:
            continue
        key = resolve(opts.get("apiKey", ""))
        if not key:
            key = next((os.environ[n] for n in p.get("env", []) if n in os.environ), "")
        if not key:
            key = auth.get(provider_id, {}).get("key", "")
        for mid, model in p.get("models", {}).items():
            # Stable mapping makes repeated import idempotent.
            identifier = "opencode-" + provider_id + "-" + mid
            current = store.get("profiles", identifier)
            profile = dict(
                id=identifier,
                name=p.get("name", provider_id) + " / " + model.get("name", mid),
                model=model.get("modelID", mid),
                base_url=base.rstrip("/"),
                tools=True,
                api_key=key or (current or {}).get("api_key", ""),
                protocol=(current or {}).get("protocol", "openai"),
                stream=(current or {}).get("stream", True),
                timeout_seconds=(current or {}).get("timeout_seconds", 300),
            )
            store.put("profiles", profile)
            imported.append(profile)
    if not imported:
        raise HTTPException(400, "配置中未找到有明确接口地址的 OpenAI 兼容自定义模型。")
    return imported
