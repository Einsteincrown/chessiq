from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

from app.coingecko import _canonical
from app.evidence import snapshot_payload


def snapshot():
    now = datetime(2024, 1, 1, tzinfo=UTC)
    return SimpleNamespace(id=uuid4(), provider="coingecko", source_endpoint="/coins/solana/market_chart/range",
        request_parameters={"vs_currency": "usd"}, asset_identifiers=["solana"], range_start=now,
        range_end=now, retrieved_at=now, raw_response={"prices": [[1, 2]]}, normalized_dataset={"prices": []},
        schema_version="1.0")


def test_snapshot_hash_input_is_deterministic_and_tamper_evident():
    item = snapshot()
    first = _canonical(snapshot_payload(item))
    assert first == _canonical(snapshot_payload(item))
    item.raw_response = {"prices": [[1, 3]]}
    assert first != _canonical(snapshot_payload(item))
