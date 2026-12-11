"""Local, rotating logs for model requests and tool results."""

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path

_scope = ContextVar("model_request_scope", default={})
_loggers = {}
DETAIL_LIMIT = 128 * 1024


class PrivateRotatingHandler(RotatingFileHandler):
    def _open(self):
        stream = super()._open()
        os.fchmod(stream.fileno(), 0o600)
        return stream


@contextmanager
def model_scope(directory, room_id=None, purpose="connection_test", **context):
    token = _scope.set(
        dict(directory=Path(directory), room_id=room_id, purpose=purpose, **context)
    )
    try:
        yield
    finally:
        _scope.reset(token)


def _redact(value, secrets):
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, "[已脱敏]")
    elif isinstance(value, dict):
        return {
            _redact(key, secrets): _redact(item, secrets) for key, item in value.items()
        }
    elif isinstance(value, (list, tuple)):
        return [_redact(item, secrets) for item in value]
    return value


def capture_provider_error(stats, event, error):
    if isinstance(error, str):
        error = {"message": error}
    elif not isinstance(error, dict):
        error = {}
    stats["provider_error"] = {
        "event": event,
        **{key: error[key][:600] for key in ("type", "code", "message", "param")
           if isinstance(error.get(key), str)},
    }


def record(*, detail=None, profile=None, **fields):
    scope = _scope.get()
    logger = logging.getLogger("ai_gm.models")
    directory = scope.get("directory")
    if directory:
        path = directory / "logs" / "model-requests.jsonl"
        try:
            if path not in _loggers:
                path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                handler = PrivateRotatingHandler(
                    path,
                    maxBytes=2_000_000,
                    backupCount=3,
                    encoding="utf-8",
                    errors="backslashreplace",
                )
                path.chmod(0o600)
                scoped = logging.getLogger("ai_gm.models." + str(len(_loggers)))
                scoped.setLevel(logging.INFO)
                scoped.propagate = False
                scoped.addHandler(handler)
                _loggers[path] = scoped
            logger = _loggers[path]
        except OSError:
            # Diagnostics must not prevent a game from continuing.
            pass
        else:
            if detail is not None:
                _add_detail(fields, detail, profile or {})
    row = dict(at=datetime.now(timezone.utc).isoformat(), room_id=None, purpose=None)
    row.update((key, value) for key, value in scope.items() if key != "directory")
    row.update(fields)
    logger.info(json.dumps(row, ensure_ascii=False))


def _add_detail(fields, detail, profile):
    secrets = tuple(
        value for value in (profile.get("api_key"), (profile.get("base_url") or "").rstrip("/"))
        if value
    )
    try:
        detail = _redact(detail, secrets)
        payload = json.dumps(detail, ensure_ascii=False).encode(
            "utf-8", errors="backslashreplace"
        )
    except (TypeError, ValueError, RecursionError):
        fields["detail_unavailable"] = True
        return
    if len(payload) <= DETAIL_LIMIT:
        fields["detail"] = detail
    else:
        fields["detail_preview"] = payload[:DETAIL_LIMIT].decode("utf-8", errors="ignore")
        fields["detail_truncated"] = True
