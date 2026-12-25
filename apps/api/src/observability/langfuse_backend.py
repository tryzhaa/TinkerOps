"""Langfuse backend over its public ingestion endpoint.

Uses plain HTTP rather than the SDK so the engine does not depend on an SDK
whose tracing API has changed between major versions. UNVERIFIED against a live
Langfuse project: exercised only through the fake transport in the unit tests.
Tracing must never break the engine, so every network error is swallowed.
"""

import logging
import os
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx

logger = logging.getLogger(__name__)


class LangfuseBackend:
    def __init__(self, client: httpx.Client | None = None) -> None:
        host = os.environ.get("LANGFUSE_HOST", "https://cloud.langfuse.com").rstrip("/")
        self._url = f"{host}/api/public/ingestion"
        self._auth = (os.environ["LANGFUSE_PUBLIC_KEY"], os.environ["LANGFUSE_SECRET_KEY"])
        self._client = client or httpx.Client(timeout=5.0)

    def _send(self, kind: str, body: Mapping[str, Any]) -> None:
        batch = [
            {
                "id": uuid4().hex,
                "type": kind,
                "timestamp": datetime.now(UTC).isoformat(),
                "body": dict(body),
            }
        ]
        try:
            self._client.post(self._url, json={"batch": batch}, auth=self._auth)
        except httpx.HTTPError:
            logger.warning("langfuse ingestion failed; trace data dropped", exc_info=False)

    def create_trace(self, trace_id: str, name: str, metadata: Mapping[str, Any]) -> None:
        self._send("trace-create", {"id": trace_id, "name": name, "metadata": dict(metadata)})

    def create_span(
        self,
        trace_id: str,
        name: str,
        metadata: Mapping[str, Any],
        parent_id: str | None,
    ) -> str:
        span_id = uuid4().hex
        self._send(
            "span-create",
            {
                "id": span_id,
                "traceId": trace_id,
                "name": name,
                "metadata": dict(metadata),
                "parentObservationId": parent_id,
                "startTime": datetime.now(UTC).isoformat(),
            },
        )
        return span_id

    def end_span(self, span_id: str, metadata: Mapping[str, Any]) -> None:
        self._send(
            "span-update",
            {"id": span_id, "metadata": dict(metadata), "endTime": datetime.now(UTC).isoformat()},
        )

    def add_event(self, trace_id: str, name: str, metadata: Mapping[str, Any]) -> None:
        self._send(
            "event-create",
            {"id": uuid4().hex, "traceId": trace_id, "name": name, "metadata": dict(metadata)},
        )
