"""Make one bounded live request per configured provider and print sanitized outcomes."""
import asyncio
import json
from datetime import UTC, datetime, timedelta

from app.agents.providers import provider_from_settings
from app.coingecko import CoinGeckoClient
from app.config import get_settings


async def main():
    settings = get_settings().model_copy(update={"agent_llm_max_retries": 0, "coingecko_max_retries": 0})
    results = {}
    try:
        provider = provider_from_settings(settings)
        try:
            turn = await provider.complete([{"role": "user", "content": "Reply with OK."}], [])
            results["openai_compatible"] = {"response_received": bool(turn.text)}
        finally:
            await provider.close()
    except Exception as exc:
        results["openai_compatible"] = {"error_type": type(exc).__name__, "code": getattr(exc, "code", None)}
    client = CoinGeckoClient(settings)
    try:
        end = datetime.now(UTC) - timedelta(days=2)
        history, _ = await client.history("solana", "usd", end - timedelta(days=1), end)
        results["coingecko"] = {"price_observations": len(history.prices)}
    except Exception as exc:
        results["coingecko"] = {"error_type": type(exc).__name__, "status": getattr(exc, "status_code", None)}
    finally:
        await client.close()
    print(json.dumps(results))


if __name__ == "__main__":
    asyncio.run(main())
