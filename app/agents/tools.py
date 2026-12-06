"""Allowlisted, read-only research tools over challenge-authorized evidence."""

import asyncio
import math
import statistics
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Awaitable, Callable
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.coingecko import _canonical
from app.evidence import snapshot_payload
from app.models import EvidenceSnapshot


class ToolInputError(ValueError):
    pass


class ToolExecutionFailure(RuntimeError):
    pass


class ToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SnapshotArgs(ToolArgs):
    snapshot_id: UUID


class SeriesArgs(ToolArgs):
    snapshot_id: UUID
    metric: str = Field(default="prices", pattern=r"^(prices|market_caps|total_volumes)$")
    start: datetime | None = None
    end: datetime | None = None
    limit: int = Field(default=100, ge=1, le=500)

    @model_validator(mode="after")
    def valid_range(self):
        if self.start and (self.start.tzinfo is None or self.start.utcoffset() is None):
            raise ValueError("start must be timezone-aware")
        if self.end and (self.end.tzinfo is None or self.end.utcoffset() is None):
            raise ValueError("end must be timezone-aware")
        if self.start and self.end and self.start >= self.end:
            raise ValueError("start must precede end")
        return self


class CalculateArgs(ToolArgs):
    snapshot_id: UUID
    metric: str = Field(default="prices", pattern=r"^(prices|market_caps|total_volumes)$")
    comparison_snapshot_id: UUID | None = None


class CompareArgs(ToolArgs):
    snapshot_a: UUID
    snapshot_b: UUID
    metric: str = Field(pattern=r"^(prices|market_caps|total_volumes)$")


@dataclass(frozen=True)
class ToolContext:
    session: AsyncSession
    authorized_snapshot_ids: frozenset[UUID]
    timeout_seconds: float = 10


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    input_model: type[BaseModel]
    handler: Callable[[ToolContext, BaseModel], Awaitable[dict[str, Any]]]

    def provider_schema(self) -> dict[str, Any]:
        return {"type": "function", "function": {"name": self.name, "description": self.description,
                "parameters": self.input_model.model_json_schema()}}


class ResearchToolRegistry:
    def __init__(self):
        self.tools = {
            "get_snapshot": ToolSpec("get_snapshot", "Read authorized snapshot identity and available metrics.", {}, SnapshotArgs, self._get_snapshot),
            "inspect_series": ToolSpec("inspect_series", "Inspect price, volume, or market-cap observations, optionally filtered by timestamp.", {}, SeriesArgs, self._inspect_series),
            "calculate_change": ToolSpec("calculate_change", "Calculate percentage change; optionally compare a second series.", {}, CalculateArgs, self._calculate_change),
            "statistics": ToolSpec("statistics", "Calculate count, mean, median, min, max, and population standard deviation.", {}, SeriesArgs, self._statistics),
            "historical_volatility": ToolSpec("historical_volatility", "Calculate annualized volatility from sequential observed prices.", {}, SeriesArgs, self._volatility),
            "compare_snapshots": ToolSpec("compare_snapshots", "Compare start/end metric values for two authorized snapshots.", {}, CompareArgs, self._compare),
            "missing_observations": ToolSpec("missing_observations", "Inspect timestamp gaps using the median observed interval.", {}, SeriesArgs, self._missing),
            "detect_anomalies": ToolSpec("detect_anomalies", "Identify outlier observations by a three-IQR rule.", {}, SeriesArgs, self._anomalies),
            "validate_evidence_reference": ToolSpec("validate_evidence_reference", "Verify snapshot digest and authorization for evidence citation.", {}, SnapshotArgs, self._validate_reference),
        }

    def schemas(self) -> list[dict[str, Any]]:
        return [tool.provider_schema() for tool in self.tools.values()]

    async def execute(self, name: str, arguments: dict[str, Any], context: ToolContext) -> dict[str, Any]:
        spec = self.tools.get(name)
        if spec is None:
            raise ToolInputError("tool is not available")
        try:
            parsed = spec.input_model.model_validate(arguments)
        except ValidationError as exc:
            raise ToolInputError("invalid tool arguments") from exc
        try:
            return await asyncio.wait_for(spec.handler(context, parsed), timeout=context.timeout_seconds)
        except asyncio.TimeoutError as exc:
            raise ToolExecutionFailure("tool execution timed out") from exc
        except (ToolInputError, ToolExecutionFailure):
            raise
        except Exception as exc:
            raise ToolExecutionFailure("tool execution failed") from exc

    @staticmethod
    async def _load(context: ToolContext, snapshot_id: UUID) -> EvidenceSnapshot:
        if snapshot_id not in context.authorized_snapshot_ids:
            raise ToolInputError("snapshot is not authorized for this challenge")
        snapshot = await context.session.scalar(select(EvidenceSnapshot).where(EvidenceSnapshot.id == snapshot_id))
        if snapshot is None:
            raise ToolExecutionFailure("authorized snapshot is unavailable")
        actual = __import__("hashlib").sha256(_canonical(snapshot_payload(snapshot))).hexdigest()
        if actual != snapshot.sha256:
            raise ToolExecutionFailure("snapshot integrity check failed")
        return snapshot

    @staticmethod
    async def _get_snapshot(context: ToolContext, args: BaseModel) -> dict[str, Any]:
        item = await ResearchToolRegistry._load(context, args.snapshot_id)
        return {"snapshot_id": str(item.id), "sha256": item.sha256, "assets": item.asset_identifiers,
                "range_start": item.range_start.astimezone(UTC).isoformat(), "range_end": item.range_end.astimezone(UTC).isoformat(),
                "metrics": [key for key in ("prices", "market_caps", "total_volumes") if key in item.normalized_dataset],
                "schema_version": item.schema_version}

    @staticmethod
    async def _series(context: ToolContext, args: SeriesArgs, metric: str = "prices") -> tuple[EvidenceSnapshot, list[dict[str, Any]]]:
        item = await ResearchToolRegistry._load(context, args.snapshot_id)
        raw = item.normalized_dataset.get(metric)
        if not isinstance(raw, list):
            raise ToolExecutionFailure("requested metric is unavailable")
        points = sorted(raw, key=lambda point: point.get("timestamp", ""))
        if args.start:
            if args.start.tzinfo is None:
                raise ToolInputError("start must be timezone-aware")
            points = [point for point in points if datetime.fromisoformat(point["timestamp"].replace("Z", "+00:00")) >= args.start]
        if args.end:
            if args.end.tzinfo is None:
                raise ToolInputError("end must be timezone-aware")
            points = [point for point in points if datetime.fromisoformat(point["timestamp"].replace("Z", "+00:00")) <= args.end]
        return item, points[:args.limit]

    @staticmethod
    async def _inspect_series(context: ToolContext, args: SeriesArgs) -> dict[str, Any]:
        item, points = await ResearchToolRegistry._series(context, args, args.metric)
        return {"snapshot_id": str(item.id), "metric": args.metric, "observations": points, "count": len(points)}

    @staticmethod
    async def _validate_reference(context: ToolContext, args: BaseModel) -> dict[str, Any]:
        item = await ResearchToolRegistry._load(context, args.snapshot_id)
        return {"snapshot_id": str(item.id), "sha256": item.sha256, "valid": True}

    @staticmethod
    async def _calculate_change(context: ToolContext, args: BaseModel) -> dict[str, Any]:
        snapshot = await ResearchToolRegistry._load(context, args.snapshot_id)
        points = snapshot.normalized_dataset.get(args.metric)
        if not isinstance(points, list) or len(points) < 2:
            raise ToolExecutionFailure("at least two observations are required")
        ordered = sorted(points, key=lambda point: point.get("timestamp", ""))
        start, end = float(ordered[0]["value"]), float(ordered[-1]["value"])
        if start == 0:
            raise ToolInputError("start_value cannot be zero")
        result: dict[str, Any] = {"snapshot_id": str(snapshot.id), "metric": args.metric,
            "start_timestamp": ordered[0]["timestamp"], "end_timestamp": ordered[-1]["timestamp"],
            "start_value": start, "end_value": end, "change_pct": (end - start) / start * 100}
        if args.comparison_snapshot_id is not None:
            other = await ResearchToolRegistry._load(context, args.comparison_snapshot_id)
            other_points = other.normalized_dataset.get(args.metric)
            if not isinstance(other_points, list) or len(other_points) < 2:
                raise ToolExecutionFailure("comparison snapshot requires at least two observations")
            other_ordered = sorted(other_points, key=lambda point: point.get("timestamp", ""))
            other_start, other_end = float(other_ordered[0]["value"]), float(other_ordered[-1]["value"])
            if other_start == 0:
                raise ToolInputError("comparison first observation cannot be zero")
            result["comparison_snapshot_id"] = str(other.id)
            result["comparison_change_pct"] = (other_end - other_start) / other_start * 100
        return result

    @staticmethod
    async def _statistics(context: ToolContext, args: BaseModel) -> dict[str, Any]:
        item = await ResearchToolRegistry._load(context, args.snapshot_id)
        output = {}
        for metric in ("prices", "market_caps", "total_volumes"):
            raw = item.normalized_dataset.get(metric, [])
            values = [float(point["value"]) for point in raw if isinstance(point, dict) and "value" in point]
            if not values:
                continue
            mean = sum(values) / len(values)
            output[metric] = {"count": len(values), "mean": mean, "median": statistics.median(values),
                              "min": min(values), "max": max(values),
                              "stddev_population": math.sqrt(sum((value - mean) ** 2 for value in values) / len(values))}
        return {"snapshot_id": str(item.id), "statistics": output}

    @staticmethod
    async def _volatility(context: ToolContext, args: BaseModel) -> dict[str, Any]:
        item, points = await ResearchToolRegistry._series(context, args, "prices")
        prices = [float(point["value"]) for point in points]
        if len(prices) < 3 or any(value <= 0 for value in prices):
            raise ToolExecutionFailure("at least three positive price observations are required")
        returns = [math.log(after / before) for before, after in zip(prices, prices[1:])]
        avg = sum(returns) / len(returns)
        variance = sum((value - avg) ** 2 for value in returns) / len(returns)
        stamps = [datetime.fromisoformat(point["timestamp"].replace("Z", "+00:00")) for point in points]
        interval_days = max((stamps[-1] - stamps[0]).total_seconds() / 86400 / (len(stamps) - 1), 1 / 24)
        return {"snapshot_id": str(item.id), "log_return_stddev": math.sqrt(variance),
                "observed_interval_days": interval_days, "annualized_volatility": math.sqrt(variance) * math.sqrt(365 / interval_days)}

    @staticmethod
    async def _compare(context: ToolContext, args: BaseModel) -> dict[str, Any]:
        first = await ResearchToolRegistry._load(context, args.snapshot_a)
        second = await ResearchToolRegistry._load(context, args.snapshot_b)
        def endpoints(item):
            points = item.normalized_dataset.get(args.metric, [])
            if len(points) < 2:
                raise ToolExecutionFailure("comparison metric requires at least two observations")
            ordered = sorted(points, key=lambda point: point["timestamp"])
            return {"start": float(ordered[0]["value"]), "end": float(ordered[-1]["value"])}
        return {"metric": args.metric, "snapshot_a": str(first.id), "snapshot_b": str(second.id),
                "values_a": endpoints(first), "values_b": endpoints(second)}

    @staticmethod
    async def _missing(context: ToolContext, args: BaseModel) -> dict[str, Any]:
        item, points = await ResearchToolRegistry._series(context, args, args.metric)
        stamps = [datetime.fromisoformat(point["timestamp"].replace("Z", "+00:00")) for point in points]
        gaps = [(b - a).total_seconds() for a, b in zip(stamps, stamps[1:])]
        median_gap = sorted(gaps)[len(gaps) // 2] if gaps else 0
        threshold = median_gap * 1.5
        missing = [{"after": a.isoformat(), "before": b.isoformat(), "gap_seconds": gap}
                   for a, b, gap in zip(stamps, stamps[1:], gaps) if threshold and gap > threshold]
        return {"snapshot_id": str(item.id), "observations": len(points), "median_interval_seconds": median_gap, "large_gaps": missing}

    @staticmethod
    async def _anomalies(context: ToolContext, args: BaseModel) -> dict[str, Any]:
        item, points = await ResearchToolRegistry._series(context, args, args.metric)
        values = sorted(float(point["value"]) for point in points)
        if len(values) < 4:
            return {"snapshot_id": str(item.id), "anomalies": [], "method": "1.5*IQR", "reason": "insufficient observations"}
        q1, q3 = values[len(values) // 4], values[(3 * len(values)) // 4]
        spread = q3 - q1
        low, high = q1 - 1.5 * spread, q3 + 1.5 * spread
        anomalies = [point for point in points if float(point["value"]) < low or float(point["value"]) > high]
        return {"snapshot_id": str(item.id), "method": "1.5*IQR", "lower_bound": low, "upper_bound": high, "anomalies": anomalies}
