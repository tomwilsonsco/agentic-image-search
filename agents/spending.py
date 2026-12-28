"""Log what every LLM call costs, and stop at a limit."""

import json
import logging
import os
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

from pydantic_ai.exceptions import ModelAPIError, ModelHTTPError
from pydantic_ai.models.wrapper import WrapperModel
from tenacity import (
    AsyncRetrying,
    before_sleep_log,
    retry_if_exception,
    stop_after_attempt,
    wait_random_exponential,
)

logger = logging.getLogger(__name__)

LOG = Path(__file__).parent.parent / "runs" / "llm_calls.jsonl"

# The project's limit is $50. Stop well before it unless told otherwise.
DEFAULT_LIMIT_USD = 5.0
# Counted for a call whose cost wasn't reported, so that it can't be missed.
UNKNOWN_COST_USD = 0.05

_lock = threading.Lock()


class SpendingLimitReached(RuntimeError):
    pass


def read_log(path=LOG):
    if not Path(path).exists():
        return []
    return [json.loads(line) for line in Path(path).read_text().splitlines()]


def total(calls):
    return sum(
        UNKNOWN_COST_USD if c["cost_usd"] is None else c["cost_usd"] for c in calls
    )


def _is_temporary(error):
    """Too many requests, a fault at the model's host, or a dropped connection."""
    if isinstance(error, ModelHTTPError):
        return error.status_code in (408, 429) or error.status_code >= 500
    return isinstance(error, ModelAPIError)


class LoggedModel(WrapperModel):
    """Writes each call to the log as it finishes, even if the run later fails.

    Temporary errors are retried, as one would otherwise lose the whole search.
    """

    wait = wait_random_exponential(multiplier=2, max=30)

    def __init__(self, wrapped, label="", path=LOG, limit_usd=None):
        super().__init__(wrapped)
        self.log_label, self.path = label, Path(path)
        if limit_usd is None:
            limit_usd = float(os.environ.get("LLM_LIMIT_USD", DEFAULT_LIMIT_USD))
        self.limit_usd = limit_usd

    async def request(self, messages, model_settings, model_request_parameters):
        if (spent := total(read_log(self.path))) >= self.limit_usd:
            raise SpendingLimitReached(
                f"${spent:.2f} of the ${self.limit_usd:.2f} limit has been spent. "
                "Set LLM_LIMIT_USD to raise it."
            )
        started = time.monotonic()
        retries = AsyncRetrying(
            retry=retry_if_exception(_is_temporary),
            stop=stop_after_attempt(4),
            wait=self.wait,
            before_sleep=before_sleep_log(logger, logging.WARNING),
            reraise=True,
        )
        response = await retries(
            super().request, messages, model_settings, model_request_parameters
        )
        call = {
            "time": datetime.now(UTC).isoformat(timespec="seconds"),
            "label": self.log_label,
            "pid": os.getpid(),
            "model": response.model_name or self.model_name,
            "input_tokens": response.usage.input_tokens,
            "output_tokens": response.usage.output_tokens,
            "seconds": round(time.monotonic() - started, 2),
            "cost_usd": (response.provider_details or {}).get("cost"),
        }
        with _lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a") as f:
                f.write(json.dumps(call) + "\n")
        return response
