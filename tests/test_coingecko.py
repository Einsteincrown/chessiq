from datetime import UTC, datetime
from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import SecretStr

from app.coingecko import CoinGeckoClient
from app.config import Settings
from app.exceptions import UpstreamError


def settings(**kwargs):
    return Settings(_env_file=None, **{"coingecko_api_key": SecretStr("test"), **kwargs})


@pytest.mark.asyncio
async def test_history_parses_and_deduplicates_points():
    payload = {"prices": [[1704067200000, 1], [1704067200000, 1]],
               "market_caps": [[1704067200000, 2]], "total_volumes": [[1704067200000, 3]]}
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload)))
    cg = CoinGeckoClient(settings(), client=client)
    result, _ = await cg.history("solana", "usd", datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 2, tzinfo=UTC))
    assert len(result.prices) == 1
    assert result.prices[0].timestamp.tzinfo == UTC
    await client.aclose()


@pytest.mark.asyncio
async def test_credentials_missing_is_reported():
    cg = CoinGeckoClient(settings(coingecko_api_key=None), client=AsyncMock())
    with pytest.raises(UpstreamError, match="not configured"):
        await cg._get("/coins/list", {})


@pytest.mark.asyncio
async def test_rate_limit_exhaustion_is_reported_without_sleeping():
    transport = httpx.MockTransport(lambda request: httpx.Response(429, headers={"Retry-After": "0"}, json={"error": "limited"}))
    client = httpx.AsyncClient(transport=transport)
    cg = CoinGeckoClient(settings(coingecko_max_retries=0), client=client)
    with pytest.raises(UpstreamError, match="rate limit"):
        await cg._get("/coins/list", {})
    await client.aclose()


@pytest.mark.asyncio
async def test_malformed_payload_and_missing_series_are_reported():
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"prices": [[1704067200000, 1]]})))
    cg = CoinGeckoClient(settings(), client=client)
    with pytest.raises(UpstreamError, match="missing market_caps"):
        await cg.history("solana", "usd", datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 2, tzinfo=UTC))
    await client.aclose()


@pytest.mark.asyncio
async def test_network_failure_is_reported():
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: (_ for _ in ()).throw(httpx.ConnectError("offline"))))
    cg = CoinGeckoClient(settings(coingecko_max_retries=0), client=client)
    with pytest.raises(UpstreamError, match="network request failed"):
        await cg._get("/coins/list", {})
    await client.aclose()
