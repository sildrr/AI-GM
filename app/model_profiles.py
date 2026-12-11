"""Read server-local model profiles at startup."""

import re
import tomllib
from urllib.parse import urlparse

from .companions import catalog


def valid_base_url(value):
    try:
        parsed = urlparse(value)
        return (
            parsed.scheme in ("https", "http")
            and bool(parsed.hostname)
            and not (
                parsed.username or parsed.password or parsed.query or parsed.fragment
            )
        )
    except ValueError:
        return False


def load_profiles(path, store, schema):
    if not path.is_file():
        return
    try:
        with path.open("rb") as source:
            config = tomllib.load(source)
        defaults = config.get("defaults", {})
        rows = config["models"]
        if not isinstance(defaults, dict) or not isinstance(rows, list):
            raise ValueError()
    except (ValueError, KeyError, OSError):
        raise RuntimeError(
            "无法读取模型配置。请检查 model-profiles.toml 的 TOML 格式。"
        ) from None

    profiles, seen = [], set()
    for index, row in enumerate(rows, 1):
        try:
            options = defaults | row
            key = options.pop("companion_id")
            candidate = schema.model_validate(options).model_dump()
            pid = candidate["id"]
            if (
                key not in catalog()["personas"]
                or not pid
                or not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", pid)
                or pid == "demo"
                or pid in seen
                or not valid_base_url(candidate["base_url"])
                or (candidate["api_key"] and candidate["model"] == "填写服务商的模型ID")
            ):
                raise ValueError()
            seen.add(pid)
            if candidate["api_key"] and candidate["api_key"].strip():
                candidate["api_key"] = candidate["api_key"].strip()
                profiles.append(candidate | {"companion_id": key})
        except (KeyError, TypeError, ValueError):
            raise RuntimeError(
                f"model-profiles.toml 第 {index} 条模型配置无效，请检查模型 ID、协议和接口地址。"
            ) from None

    by_id = {p["id"]: p for p in profiles}
    for profile in profiles:
        if backup_id := profile.get("fallback_profile_id"):
            backup = by_id.get(backup_id)
            fields = ("model", "protocol", "companion_id", "tools")
            if (not backup or backup.get("fallback_profile_id")
                    or any(backup[field] != profile[field] for field in fields)):
                raise RuntimeError(f"model-profiles.toml 配置 {profile['id']} 的备用模型或协议无效。")

    for profile in profiles:
        store.put("profiles", profile)
