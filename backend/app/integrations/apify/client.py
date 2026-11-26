"""Thin Apify API client for actor runs and dataset retrieval."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_TERMINAL_STATUSES = frozenset(
    {"SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT", "TIMED_OUT"}
)


class ApifyError(Exception):
    """Raised when an Apify API call or Actor run fails."""


class ApifyClient:
    """
    Acquisition-only Apify client.

    Responsibilities: start actor runs, poll for completion, fetch dataset items.
    Does not perform job normalization or business logic.
    """

    def __init__(
        self,
        *,
        token: str,
        base_url: str = "https://api.apify.com/v2",
        timeout_seconds: float = 300.0,
        poll_interval_seconds: float = 2.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        if not token:
            raise ApifyError("Apify API token is required")
        self._token = token
        self._base_url = base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds
        self._poll_interval_seconds = poll_interval_seconds
        self._owns_client = http_client is None
        self._http = http_client or httpx.AsyncClient(
            base_url=self._base_url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=httpx.Timeout(60.0, connect=30.0),
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._http.aclose()

    async def __aenter__(self) -> ApifyClient:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    async def run_actor_and_get_items(
        self,
        actor_id: str,
        run_input: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """
        Start an Actor, wait until it finishes (or timeout), return dataset items.

        actor_id may be `username~actor-name` or the raw Actor ID.
        """
        run = await self.start_actor_run(actor_id, run_input or {})
        run_id = run.get("id")
        if not run_id:
            raise ApifyError("Apify run response missing run id")

        finished = await self.wait_for_run(str(run_id))
        status = str(finished.get("status", "")).upper()
        if status != "SUCCEEDED":
            raise ApifyError(
                f"Apify actor run {run_id} finished with status={status!r}"
            )

        dataset_id = finished.get("defaultDatasetId")
        if not dataset_id:
            raise ApifyError(f"Apify run {run_id} missing defaultDatasetId")

        return await self.get_dataset_items(str(dataset_id))

    async def start_actor_run(
        self,
        actor_id: str,
        run_input: dict[str, Any],
    ) -> dict[str, Any]:
        encoded_id = actor_id.replace("/", "~")
        path = f"/acts/{encoded_id}/runs"
        try:
            response = await self._http.post(path, json=run_input)
        except httpx.TimeoutException as exc:
            raise ApifyError(f"Timed out starting Apify actor {actor_id}") from exc
        except httpx.HTTPError as exc:
            raise ApifyError(f"HTTP error starting Apify actor {actor_id}: {exc}") from exc

        if response.status_code >= 400:
            raise ApifyError(
                f"Apify start failed ({response.status_code}): {response.text[:500]}"
            )

        payload = response.json()
        data = payload.get("data", payload)
        if not isinstance(data, dict):
            raise ApifyError("Unexpected Apify start-run response shape")
        logger.info("Started Apify run %s for actor %s", data.get("id"), actor_id)
        return data

    async def wait_for_run(self, run_id: str) -> dict[str, Any]:
        """Poll run status until terminal or overall timeout."""
        deadline = asyncio.get_running_loop().time() + self._timeout_seconds
        last: dict[str, Any] | None = None

        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise ApifyError(
                    f"Timed out waiting for Apify run {run_id} "
                    f"after {self._timeout_seconds:.0f}s"
                )

            wait_for_finish = min(60, max(0, int(remaining)))
            last = await self.get_run(run_id, wait_for_finish=wait_for_finish)
            status = str(last.get("status", "")).upper()
            if status in _TERMINAL_STATUSES:
                return last

            await asyncio.sleep(self._poll_interval_seconds)

    async def get_run(self, run_id: str, *, wait_for_finish: int = 0) -> dict[str, Any]:
        params = {"waitForFinish": wait_for_finish}
        try:
            response = await self._http.get(f"/actor-runs/{run_id}", params=params)
        except httpx.TimeoutException as exc:
            raise ApifyError(f"Timed out fetching Apify run {run_id}") from exc
        except httpx.HTTPError as exc:
            raise ApifyError(f"HTTP error fetching Apify run {run_id}: {exc}") from exc

        if response.status_code >= 400:
            raise ApifyError(
                f"Apify get-run failed ({response.status_code}): {response.text[:500]}"
            )

        payload = response.json()
        data = payload.get("data", payload)
        if not isinstance(data, dict):
            raise ApifyError("Unexpected Apify get-run response shape")
        return data

    async def get_dataset_items(self, dataset_id: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        offset = 0
        limit = 1000

        while True:
            params = {"format": "json", "clean": "true", "offset": offset, "limit": limit}
            try:
                response = await self._http.get(
                    f"/datasets/{dataset_id}/items",
                    params=params,
                )
            except httpx.TimeoutException as exc:
                raise ApifyError(
                    f"Timed out fetching dataset {dataset_id} items"
                ) from exc
            except httpx.HTTPError as exc:
                raise ApifyError(
                    f"HTTP error fetching dataset {dataset_id}: {exc}"
                ) from exc

            if response.status_code >= 400:
                raise ApifyError(
                    f"Apify dataset fetch failed ({response.status_code}): "
                    f"{response.text[:500]}"
                )

            batch = response.json()
            if batch is None:
                break
            if not isinstance(batch, list):
                raise ApifyError("Unexpected Apify dataset items response shape")

            for item in batch:
                if isinstance(item, dict):
                    items.append(item)
                else:
                    logger.warning(
                        "Skipping non-object dataset item from %s: %r",
                        dataset_id,
                        type(item).__name__,
                    )

            if len(batch) < limit:
                break
            offset += limit

        logger.info("Fetched %s dataset items from %s", len(items), dataset_id)
        return items
