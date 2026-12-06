"""Read-only service probes; output contains no credential values or connection strings."""
import asyncio
import json

from sqlalchemy import text

from app.cache import Cache
from app.config import get_settings
from app.database import engine


async def main():
    settings = get_settings()
    result = {"credentials_present": {key: bool(getattr(settings, key) and getattr(settings, key).get_secret_value())
              for key in ("coingecko_api_key", "agent_llm_api_key", "agent_execute_token", "solana_signer_key")}}
    async def database():
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    cache = Cache()
    for name, probe in (("postgresql", database), ("redis", cache.ping)):
        try:
            await asyncio.wait_for(probe(), timeout=5)
            result[name] = "reachable"
        except Exception as exc:
            result[name] = {"status": "unavailable", "error_type": type(exc).__name__}
    await cache.close()
    await engine.dispose()
    print(json.dumps(result))


if __name__ == "__main__":
    asyncio.run(main())
