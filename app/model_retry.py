"""Low-frequency retries for model calls that failed before accepting output."""

import asyncio
from datetime import datetime, timedelta, timezone

from .models import RetryableModelError

INTERVAL_SECONDS = 300


async def run(request, on_wait, on_retry):
    while True:
        try:
            return await request()
        except RetryableModelError as error:
            retry_at = datetime.now(timezone.utc) + timedelta(seconds=INTERVAL_SECONDS)
            on_wait(error, retry_at.isoformat())
        await asyncio.sleep(INTERVAL_SECONDS)
        on_retry()
