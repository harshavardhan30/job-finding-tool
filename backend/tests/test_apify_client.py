"""Apify client unit tests with mocked HTTP (no real API calls)."""

from unittest.mock import AsyncMock

import httpx
import pytest

from app.integrations.apify.client import ApifyClient, ApifyError


def _response(status_code: int, payload) -> httpx.Response:
    request = httpx.Request("GET", "https://api.apify.com/v2/test")
    return httpx.Response(status_code, json=payload, request=request)


@pytest.mark.asyncio
async def test_run_actor_and_get_items_success() -> None:
    http = AsyncMock(spec=httpx.AsyncClient)
    http.post = AsyncMock(
        return_value=_response(
            201,
            {"data": {"id": "run-1", "status": "RUNNING", "defaultDatasetId": "ds-1"}},
        )
    )
    http.get = AsyncMock(
        side_effect=[
            _response(
                200,
                {
                    "data": {
                        "id": "run-1",
                        "status": "SUCCEEDED",
                        "defaultDatasetId": "ds-1",
                    }
                },
            ),
            _response(200, [{"id": "j1", "title": "Engineer"}]),
        ]
    )

    client = ApifyClient(token="test-token", http_client=http, poll_interval_seconds=0)
    items = await client.run_actor_and_get_items("RIGGeqD6RqKmlVoQU", {"keywords": "x"})
    assert items == [{"id": "j1", "title": "Engineer"}]
    http.post.assert_awaited_once()


@pytest.mark.asyncio
async def test_failed_actor_run_raises() -> None:
    http = AsyncMock(spec=httpx.AsyncClient)
    http.post = AsyncMock(
        return_value=_response(201, {"data": {"id": "run-2", "status": "RUNNING"}})
    )
    http.get = AsyncMock(
        return_value=_response(
            200,
            {"data": {"id": "run-2", "status": "FAILED", "defaultDatasetId": "ds-2"}},
        )
    )

    client = ApifyClient(token="test-token", http_client=http, poll_interval_seconds=0)
    with pytest.raises(ApifyError, match="FAILED"):
        await client.run_actor_and_get_items("RIGGeqD6RqKmlVoQU", {})


@pytest.mark.asyncio
async def test_start_actor_http_error_raises() -> None:
    http = AsyncMock(spec=httpx.AsyncClient)
    http.post = AsyncMock(return_value=_response(401, {"error": "unauthorized"}))

    client = ApifyClient(token="bad", http_client=http)
    with pytest.raises(ApifyError, match="start failed"):
        await client.start_actor_run("RIGGeqD6RqKmlVoQU", {})


@pytest.mark.asyncio
async def test_timeout_waiting_for_run() -> None:
    http = AsyncMock(spec=httpx.AsyncClient)
    http.get = AsyncMock(
        return_value=_response(
            200,
            {"data": {"id": "run-3", "status": "RUNNING"}},
        )
    )

    client = ApifyClient(
        token="test-token",
        http_client=http,
        timeout_seconds=0.01,
        poll_interval_seconds=0,
    )
    with pytest.raises(ApifyError, match="Timed out waiting"):
        await client.wait_for_run("run-3")


@pytest.mark.asyncio
async def test_empty_dataset_returns_empty_list() -> None:
    http = AsyncMock(spec=httpx.AsyncClient)
    http.get = AsyncMock(return_value=_response(200, []))

    client = ApifyClient(token="test-token", http_client=http)
    items = await client.get_dataset_items("ds-empty")
    assert items == []


@pytest.mark.asyncio
async def test_missing_token_raises() -> None:
    with pytest.raises(ApifyError, match="token is required"):
        ApifyClient(token="")
