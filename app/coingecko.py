import asyncio
import hashlib
import json
import random
import re
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import structlog
from pydantic import ValidationError
from redis.exceptions import RedisError

from app.cache import Cache
from app.config import Settings, get_settings
from app.exceptions import UpstreamError
from app.schemas import Coin, CoinDetail, HistoryResponse, MarketPoint

log = structlog.get_logger(__name__)
_SAFE_COIN_ID = re.compile(r"^[a-zA-Z0-9-]+$")


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


class CoinGeckoClient:
    def __init__(self, settings: Settings | None = None, cache: Cache | None = None,
                 client: httpx.AsyncClient | None = None):
        self.settings = settings or get_settings()
        self.cache = cache
        self.client = client or httpx.AsyncClient(timeout=self.settings.coingecko_timeout_seconds)
        self._owns_client = client is None

    def _headers(self) -> dict[str, str]:
        key = self.settings.coingecko_api_key
        if key is None or not key.get_secret_value():
            raise UpstreamError("CoinGecko API key is not configured", 503)
        header = "x-cg-pro-api-key" if self.settings.coingecko_api_tier in {"basic", "paid", "enterprise"} else "x-cg-demo-api-key"
        return {header: key.get_secret_value(), "accept": "application/json"}

    async def _get(self, path: str, params: dict[str, Any], model: Any = None) -> Any:
        cache_key = "cg:" + hashlib.sha256(_canonical([path, params])).hexdigest()
        if self.cache and self.settings.coingecko_cache_ttl_seconds:
            try:
                cached = await self.cache.get(cache_key)
                if cached is not None:
                    return model.model_validate(cached) if model else cached
            except (RedisError, OSError, ValueError):
                log.warning("cache_read_failed", endpoint=path)
        headers = self._headers()
        url = self.settings.coingecko_api_base_url.rstrip("/") + path
        for attempt in range(self.settings.coingecko_max_retries + 1):
            try:
                response = await self.client.get(url, params=params, headers=headers)
            except httpx.TimeoutException as exc:
                if attempt >= self.settings.coingecko_max_retries:
                    raise UpstreamError("CoinGecko request timed out", 504) from exc
                await asyncio.sleep(min(8, 0.5 * (2 ** attempt)) + random.random() * 0.2)
                continue
            except httpx.RequestError as exc:
                if attempt >= self.settings.coingecko_max_retries:
                    raise UpstreamError("CoinGecko network request failed", 502) from exc
                await asyncio.sleep(min(8, 0.5 * (2 ** attempt)) + random.random() * 0.2)
                continue
            if response.status_code in (429, 500, 502, 503, 504) and attempt < self.settings.coingecko_max_retries:
                retry_after = response.headers.get("Retry-After")
                delay = min(30, float(retry_after)) if retry_after and retry_after.isdigit() else min(8, 0.5 * 2 ** attempt)
                await asyncio.sleep(delay + random.random() * 0.2)
                continue
            if response.is_error:
                status = response.status_code
                message = "CoinGecko rate limit exceeded" if status == 429 else f"CoinGecko returned HTTP {status}"
                raise UpstreamError(message, 503 if status == 429 else 502,
                                    int(response.headers["Retry-After"]) if response.headers.get("Retry-After", "").isdigit() else None)
            try:
                data = response.json()
                parsed = model.model_validate(data) if model else data
            except (ValueError, ValidationError, TypeError) as exc:
                raise UpstreamError("CoinGecko returned malformed data", 502) from exc
            if self.cache and self.settings.coingecko_cache_ttl_seconds:
                try:
                    await self.cache.set(cache_key, data, self.settings.coingecko_cache_ttl_seconds)
                except (RedisError, OSError, ValueError):
                    log.warning("cache_write_failed", endpoint=path)
            return parsed
        raise UpstreamError("CoinGecko retries exhausted", 502)

    async def list_coins(self, vs_currency: str, per_page: int, page: int, category: str | None = None) -> list[Coin]:
        params: dict[str, Any] = {"vs_currency": vs_currency.lower(), "order": "market_cap_desc",
                                  "per_page": per_page, "page": page, "sparkline": "false"}
        if category:
            params["category"] = category
        result = await self._get("/coins/markets", params)
        if not isinstance(result, list):
            raise UpstreamError("CoinGecko returned malformed coin list", 502)
        try:
            return [Coin.model_validate(item) for item in result]
        except (ValidationError, TypeError) as exc:
            raise UpstreamError("CoinGecko returned malformed coin metadata", 502) from exc

    async def get_coin(self, coin_id: str) -> CoinDetail:
        self._validate_coin_id(coin_id)
        return await self._get(f"/coins/{coin_id}", {"localization": "false", "tickers": "false",
            "market_data": "true", "community_data": "false", "developer_data": "false", "sparkline": "false"}, CoinDetail)

    @staticmethod
    def _validate_coin_id(coin_id: str) -> None:
        if not _SAFE_COIN_ID.fullmatch(coin_id):
            raise ValueError("coin_id must contain only letters, numbers, and hyphens")

    def validate_range(self, start: datetime, end: datetime) -> tuple[datetime, datetime]:
        if start.tzinfo is None or end.tzinfo is None:
            raise ValueError("from_date and to_date must include a timezone")
        start, end = start.astimezone(UTC), end.astimezone(UTC)
        now = datetime.now(UTC)
        if start >= end or end > now:
            raise ValueError("date range must be increasing and cannot end in the future")
        if end - start > timedelta(days=self.settings.max_history_days or 3650):
            raise ValueError(f"date range exceeds configured {self.settings.coingecko_api_tier} plan limit")
        return start, end

    async def history(self, coin_id: str, vs_currency: str, start: datetime, end: datetime) -> tuple[HistoryResponse, dict[str, Any]]:
        self._validate_coin_id(coin_id)
        start, end = self.validate_range(start, end)
        params = {"vs_currency": vs_currency.lower(), "from": int(start.timestamp()), "to": int(end.timestamp())}
        raw = await self._get(f"/coins/{coin_id}/market_chart/range", params)
        if not isinstance(raw, dict):
            raise UpstreamError("CoinGecko returned malformed history", 502)

        def parse_series(name: str) -> list[MarketPoint]:
            values = raw.get(name)
            if not isinstance(values, list):
                raise UpstreamError(f"CoinGecko history is missing {name}", 502)
            points: list[MarketPoint] = []
            seen: set[int] = set()
            for item in values:
                if not isinstance(item, list) or len(item) != 2:
                    raise UpstreamError(f"CoinGecko returned malformed {name} point", 502)
                try:
                    stamp, value = int(item[0]), float(item[1])
                    if stamp in seen:
                        continue
                    seen.add(stamp)
                    points.append(MarketPoint(timestamp=datetime.fromtimestamp(stamp / 1000, UTC), value=value))
                except (ValueError, TypeError, OverflowError) as exc:
                    raise UpstreamError(f"CoinGecko returned malformed {name} point", 502) from exc
            if not points:
                raise UpstreamError(f"No historical {name} data is available for this range", 404)
            points.sort(key=lambda point: point.timestamp)
            return points

        response = HistoryResponse(coin_id=coin_id, vs_currency=vs_currency.lower(), from_date=start, to_date=end,
                                   prices=parse_series("prices"), market_caps=parse_series("market_caps"),
                                   total_volumes=parse_series("total_volumes"))
        return response, raw

    async def close(self) -> None:
        if self._owns_client:
            await self.client.aclose()
