"""Fail over a model request before the caller commits any result."""

from time import monotonic

from . import model_retry, models
from .diagnostics import record


class FailoverRetryError(models.RetryableModelError):
    """Both configured routes failed and at least one can be retried."""


class ModelFailover:
    def __init__(self, store):
        self.store = store
        self.prefer_backup_until = {}

    async def call(self, profile, messages, request, *, on_route=None):
        backup_id = profile.get("fallback_profile_id")
        backup = self.store.get("profiles", backup_id) if backup_id else None
        if not backup or (profile["model"], profile.get("protocol")) != (backup["model"], backup.get("protocol")):
            return await request(profile, messages)

        key = (profile["id"], profile["base_url"])
        primary, standby = ("primary", profile), ("backup", backup)
        routes = (standby, primary) if self.prefer_backup_until.get(key, 0) > monotonic() else (primary, standby)
        first_error = None
        for index, (route, endpoint) in enumerate(routes):
            if on_route and (index or route == "backup"):
                on_route(route)
            history = messages
            if endpoint.get("protocol") == "anthropic":
                # A gateway's signed thinking blocks may not be accepted by the other route.
                history = [
                    {k: v for k, v in message.items() if k != "_anthropic_content"}
                    if message.get("_anthropic_content") and message.get("_endpoint_profile_id", profile["id"]) != endpoint["id"]
                    else message
                    for message in messages
                ]
            try:
                result = await request(endpoint, history)
            except models.ModelError as error:
                if not index:
                    if not (isinstance(error, models.RetryableModelError) or error.failover):
                        raise
                    first_error = error
                    record(event="failover", from_profile=endpoint["id"], to_profile=routes[1][1]["id"],
                           detail={"error": str(error)}, profile=endpoint)
                    continue
                error_type = (FailoverRetryError if any(
                    isinstance(e, models.RetryableModelError) for e in (first_error, error)
                ) else models.ModelError)
                raise error_type(f"主备接口均未完成请求。{routes[0][1]['name']}：{first_error} {endpoint['name']}：{error}") from None

            if route == "primary":
                self.prefer_backup_until.pop(key, None)
            elif index:
                self.prefer_backup_until[key] = monotonic() + model_retry.INTERVAL_SECONDS
            return result | {"_endpoint_route": route, "_endpoint_profile_id": endpoint["id"]}
