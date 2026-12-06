"""Deterministic generation of questions and reference answers from stored snapshots."""

import hashlib
import json
import random
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pydantic import ValidationError

from app.challenges.models import (
    Challenge,
    ChallengeCategory,
    ChallengeDifficulty,
    ChallengeEvidence,
    ChallengeGenerationConfig,
    ChallengeStatus,
    ChallengeTemplate,
    ReferenceAnswer,
    ScoringRubric,
    VerificationCriteria,
    finite_number,
)
from app.models import EvidenceSnapshot


class ChallengeGenerationError(ValueError):
    """Raised when source snapshots cannot support a reproducible challenge."""


DEFAULT_TEMPLATES = (
    ChallengeTemplate(
        template_id="price-return-v1",
        version="1.0",
        category=ChallengeCategory.PRICE_MOVEMENT,
        difficulty=ChallengeDifficulty.EASY,
        title_template="Measure {asset} price performance",
        description_template="Calculate the price return for {asset} over the supplied historical period.",
        question_template="What was the percentage price return for {asset} from {start} through {end}?",
        answer_schema={
            "type": "object",
            "properties": {
                "start_price": {"type": "number"},
                "end_price": {"type": "number"},
                "price_return_pct": {"type": "number"},
            },
            "required": ["start_price", "end_price", "price_return_pct"],
            "additionalProperties": False,
        },
        required_fields=["start_price", "end_price", "price_return_pct"],
        tolerance=0.01,
    ),
    ChallengeTemplate(
        template_id="volume-change-v1",
        version="1.0",
        category=ChallengeCategory.VOLUME_MOVEMENT,
        difficulty=ChallengeDifficulty.MEDIUM,
        title_template="Compare {asset} trading volume",
        description_template="Compare the first and last observed 24-hour volume values for {asset}.",
        question_template="What was the percentage change in observed 24-hour volume for {asset} across the period?",
        answer_schema={
            "type": "object",
            "properties": {
                "start_volume": {"type": "number"},
                "end_volume": {"type": "number"},
                "volume_change_pct": {"type": "number"},
            },
            "required": ["start_volume", "end_volume", "volume_change_pct"],
            "additionalProperties": False,
        },
        required_fields=["start_volume", "end_volume", "volume_change_pct"],
        tolerance=0.01,
    ),
    ChallengeTemplate(
        template_id="market-cap-change-v1",
        version="1.0",
        category=ChallengeCategory.MARKET_CAP_MOVEMENT,
        difficulty=ChallengeDifficulty.MEDIUM,
        title_template="Measure {asset} market capitalization change",
        description_template="Calculate the change in observed market capitalization for {asset}.",
        question_template="What was the percentage change in observed market capitalization for {asset} over the period?",
        answer_schema={
            "type": "object",
            "properties": {
                "start_market_cap": {"type": "number"},
                "end_market_cap": {"type": "number"},
                "market_cap_change_pct": {"type": "number"},
            },
            "required": ["start_market_cap", "end_market_cap", "market_cap_change_pct"],
            "additionalProperties": False,
        },
        required_fields=["start_market_cap", "end_market_cap", "market_cap_change_pct"],
        tolerance=0.01,
    ),
)


def _canonical(value: Any) -> bytes:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ChallengeGenerationError("challenge contains a non-canonical value") from exc


def challenge_integrity_hash(challenge: Challenge | dict[str, Any]) -> str:
    """Hash challenge contents excluding the digest field itself."""
    validated = challenge if isinstance(challenge, Challenge) else Challenge.model_validate(challenge)
    payload = validated.model_dump(mode="json")
    payload.pop("integrity_sha256", None)
    return hashlib.sha256(_canonical(payload)).hexdigest()


class ChallengeGenerationService:
    """Pure deterministic engine; it reads supplied snapshots and writes no state."""

    def __init__(self, templates: tuple[ChallengeTemplate, ...] = DEFAULT_TEMPLATES):
        self.templates = {template.template_id: template for template in templates}
        if len(self.templates) != len(templates):
            raise ValueError("template IDs must be unique")

    def generate(
        self,
        snapshots: list[EvidenceSnapshot | dict[str, Any]],
        config: ChallengeGenerationConfig,
    ) -> list[Challenge]:
        if not snapshots:
            raise ChallengeGenerationError("at least one evidence snapshot is required")
        selected_templates: list[ChallengeTemplate] = []
        for template_id in config.template_ids:
            template = self.templates.get(template_id)
            if template is None:
                raise ChallengeGenerationError(f"unknown challenge template: {template_id}")
            selected_templates.append(template)

        evidence = [self._evidence(item) for item in snapshots]
        normalized = [self._normalized(item) for item in snapshots]
        candidates: list[tuple[ChallengeTemplate, int, dict[str, Any], str, str, datetime, datetime, dict[str, Any]]] = []
        for snapshot_index, (item, series) in enumerate(zip(snapshots, normalized, strict=True)):
            coin_id = str(self._get(item, "asset_identifiers")[0])
            candidate_template = next((template for template in selected_templates if self._series_key(template.category) in series), None)
            dataset = series.get(self._series_key(candidate_template.category)) if candidate_template else None
            if not isinstance(dataset, list) or len(dataset) < 2:
                continue
            points = sorted(dataset, key=lambda point: self._timestamp(point.get("timestamp")))
            start_at = self._timestamp(points[0].get("timestamp"))
            end_at = self._timestamp(points[-1].get("timestamp"))
            if start_at >= end_at:
                continue
            for template in selected_templates:
                try:
                    answer, metric = self._answer(template, series)
                except ChallengeGenerationError:
                    continue
                candidates.append((template, snapshot_index, answer, metric, coin_id, start_at, end_at, {}))
        if not candidates:
            raise ChallengeGenerationError("snapshots do not contain enough valid data for the selected templates")

        rng = random.Random(config.seed)
        # Seeded ordering gives reproducible sampling; challenge IDs are deterministic too.
        candidates.sort(key=lambda row: (row[0].template_id, row[4], row[1]))
        rng.shuffle(candidates)
        count = min(config.challenge_count, len(candidates))
        created: list[Challenge] = []
        for ordinal, candidate in enumerate(candidates[:count]):
            template, snapshot_index, answer, metric, coin_id, start_at, end_at, _ = candidate
            snapshot_id = evidence[snapshot_index].snapshot_id
            deterministic_id = UUID(bytes=hashlib.sha256(
                _canonical([config.seed, ordinal, template.template_id, template.version, str(snapshot_id), answer])
            ).digest()[:16])
            deterministic_id = UUID(int=(deterministic_id.int & ~(0xF << 76)) | (5 << 76))
            evidence_item = evidence[snapshot_index]
            reference = ReferenceAnswer(
                answer=answer,
                methodology=(f"Using the first and last chronologically sorted normalized {metric} observations; "
                             "percentage change = (end - start) / start * 100."),
                evidence_snapshot_ids=[snapshot_id],
                calculated_at=config.start_at,
            )
            criteria = VerificationCriteria(
                answer_schema=template.answer_schema,
                required_fields=template.required_fields,
                tolerance=template.tolerance,
                comparison="absolute",
            )
            draft = {
                "challenge_id": deterministic_id,
                "title": template.title_template.format(asset=coin_id),
                "description": template.description_template.format(asset=coin_id),
                "category": template.category,
                "difficulty": template.difficulty,
                "asset_identifiers": [coin_id],
                "historical_start": start_at,
                "historical_end": end_at,
                "evidence": [evidence_item],
                "research_question": template.question_template.format(
                    asset=coin_id, start=start_at.isoformat(), end=end_at.isoformat()
                ),
                "expected_response_schema": template.answer_schema,
                "reference_answer": reference,
                "verification_criteria": criteria,
                "scoring_rubric": config.scoring_rubric,
                "generation_seed": config.seed,
                "template_id": template.template_id,
                "template_version": template.version,
                "created_at": config.start_at,
                "integrity_sha256": "0" * 64,
                "status": ChallengeStatus.DRAFT,
            }
            draft["integrity_sha256"] = challenge_integrity_hash(draft)
            created.append(Challenge.model_validate(draft))
        return created

    @staticmethod
    def _get(snapshot: EvidenceSnapshot | dict[str, Any], field: str) -> Any:
        return snapshot.get(field) if isinstance(snapshot, dict) else getattr(snapshot, field)

    @classmethod
    def _evidence(cls, snapshot: EvidenceSnapshot | dict[str, Any]) -> ChallengeEvidence:
        try:
            return ChallengeEvidence(
                snapshot_id=cls._get(snapshot, "id"),
                asset_identifiers=cls._get(snapshot, "asset_identifiers"),
                sha256=cls._get(snapshot, "sha256"),
                schema_version=cls._get(snapshot, "schema_version"),
            )
        except (KeyError, AttributeError, ValidationError) as exc:
            raise ChallengeGenerationError("snapshot is missing valid identity, assets, digest, or schema version") from exc

    @classmethod
    def _normalized(cls, snapshot: EvidenceSnapshot | dict[str, Any]) -> dict[str, Any]:
        value = cls._get(snapshot, "normalized_dataset")
        if hasattr(value, "model_dump"):
            value = value.model_dump(mode="json")
        if not isinstance(value, dict):
            raise ChallengeGenerationError("snapshot normalized_dataset must be an object")
        # Accept validated HistoryResponse dumps and schema-versioned wrappers.
        if "data" in value and isinstance(value["data"], dict):
            value = value["data"]
        return value

    @staticmethod
    def _timestamp(value: Any) -> datetime:
        if isinstance(value, str):
            try:
                value = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError as exc:
                raise ChallengeGenerationError("normalized evidence contains an invalid timestamp") from exc
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise ChallengeGenerationError("normalized evidence timestamps must include a timezone")
        return value.astimezone(UTC)

    @staticmethod
    def _answer(template: ChallengeTemplate, series: dict[str, Any]) -> tuple[dict[str, Any], str]:
        metric = ChallengeGenerationService._metric_by_category(template.category)
        if metric is None:
            raise ChallengeGenerationError(f"category {template.category.value} has no reference calculator")
        series_key, prefix = metric
        points = series.get(series_key)
        if not isinstance(points, list) or len(points) < 2:
            raise ChallengeGenerationError(f"snapshot must contain at least two {series_key} observations")
        ordered = sorted(points, key=lambda point: ChallengeGenerationService._timestamp(point.get("timestamp")))
        first = finite_number(ordered[0].get("value"), f"{series_key}[0].value")
        last = finite_number(ordered[-1].get("value"), f"{series_key}[-1].value")
        if first == 0:
            raise ChallengeGenerationError(f"first {series_key} observation cannot be zero for percentage change")
        value_name = "price_return_pct" if prefix == "price" else f"{prefix}_change_pct"
        answer = {
            f"start_{prefix}": first,
            f"end_{prefix}": last,
            value_name: (last - first) / first * 100.0,
        }
        _canonical(answer)
        return answer, series_key

    @staticmethod
    def _metric_by_category(category: ChallengeCategory) -> tuple[str, str] | None:
        return {
            ChallengeCategory.PRICE_MOVEMENT: ("prices", "price"),
            ChallengeCategory.MARKET_CAP_MOVEMENT: ("market_caps", "market_cap"),
            ChallengeCategory.VOLUME_MOVEMENT: ("total_volumes", "volume"),
        }.get(category)

    @classmethod
    def _series_key(cls, category: ChallengeCategory) -> str | None:
        metric = cls._metric_by_category(category)
        return metric[0] if metric else None


def verify_challenge_integrity(challenge: Challenge) -> bool:
    return challenge_integrity_hash(challenge) == challenge.integrity_sha256
