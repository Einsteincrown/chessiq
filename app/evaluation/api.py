"""Deterministic scoring from persisted records; all routes require service authorization."""
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.api import authorize
from app.arena.models import CompetitionRecord, CompetitionSubmissionRecord, CompetitionEventRecord
from app.challenges.models import Challenge
from app.database import get_db
from app.evaluation.engine import VERSION, digest, evaluate
from app.evaluation.models import EvaluationRecord
from app.models import EvidenceSnapshot

router = APIRouter(tags=["evaluation"], dependencies=[Depends(authorize)])


def output(row):
    if digest(row.report) != row.result_sha256:
        raise HTTPException(409, "Evaluation integrity check failed")
    return {"competition_id": str(row.competition_id), "result_sha256": row.result_sha256,
            "report": row.report, "created_at": row.created_at}


@router.post("/competitions/{competition_id}/evaluate")
async def evaluate_competition(competition_id: UUID, db: AsyncSession = Depends(get_db)):
    row = await db.scalar(select(CompetitionRecord).where(CompetitionRecord.competition_id == competition_id)
                          .with_for_update().execution_options(populate_existing=True))
    if row is None:
        raise HTTPException(404, "Competition not found")
    existing = await db.get(EvaluationRecord, competition_id)
    if existing:
        return output(existing)
    if row.status != "AWAITING_EVALUATION":
        raise HTTPException(409, "Competition must be awaiting evaluation")
    records = (await db.scalars(select(CompetitionSubmissionRecord).where(
        CompetitionSubmissionRecord.competition_id == competition_id))).all()
    snapshots = (await db.scalars(select(EvidenceSnapshot).where(EvidenceSnapshot.id.in_(
        [UUID(item) for item in row.evidence_snapshot_ids])))).all()
    try:
        report = evaluate(Challenge.model_validate(row.challenge_public), {str(s.id): s for s in snapshots},
                          row.participant_ids, [{"agent_id": s.agent_id, "submission_type": s.submission_type,
                          "payload": s.payload, "locked": s.locked, "integrity_sha256": s.integrity_sha256} for s in records],
                          row.configuration["per_agent_token_budget"])
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(422, "Stored competition cannot be evaluated: " + str(exc)) from exc
    report.update({"competition_id": str(competition_id), "competition_sha256": row.integrity_sha256,
                   "configuration_sha256": digest(row.configuration)})
    result = EvaluationRecord(competition_id=competition_id, evaluator_version=VERSION,
                              report=report, result_sha256=digest(report))
    db.add(result)
    row.status = "COMPLETED"
    seq = await db.scalar(select(func.max(CompetitionEventRecord.sequence_number)).where(
        CompetitionEventRecord.competition_id == competition_id))
    db.add(CompetitionEventRecord(competition_id=competition_id, sequence_number=(seq or 0) + 1,
                                  event_type="evaluation_completed", payload={"result_sha256": result.result_sha256,
                                  "winner_ids": report["winner_ids"], "evaluator_version": VERSION}))
    await db.commit()
    await db.refresh(result)
    await db.refresh(row)
    return output(result)


@router.get("/competitions/{competition_id}/evaluation")
async def get_evaluation(competition_id: UUID, db: AsyncSession = Depends(get_db)):
    row = await db.get(EvaluationRecord, competition_id)
    if row is None:
        raise HTTPException(404, "Evaluation not found")
    return output(row)


@router.get("/competitions/{competition_id}/attestation-payload")
async def attestation_payload(competition_id: UUID, db: AsyncSession = Depends(get_db)):
    row = await db.get(EvaluationRecord, competition_id)
    if row is None:
        raise HTTPException(404, "Evaluation not found")
    output(row)
    return {"schema": "chessiq.attestation.v1", "network": "devnet", "competition_id": str(competition_id),
            "result_sha256": row.result_sha256, "evaluator_version": row.evaluator_version,
            "evidence_commitment_sha256": digest(row.report["evidence_commitments"]),
            "submission_commitment_sha256": digest(row.report["submission_commitments"])}


@router.get("/leaderboard")
async def leaderboard(limit: int = Query(50, ge=1, le=100), db: AsyncSession = Depends(get_db)):
    rows = (await db.scalars(select(EvaluationRecord).order_by(EvaluationRecord.competition_id))).all()
    totals = {}
    for row in rows:
        output(row)
        for result in row.report["rankings"]:
            item = totals.setdefault(result["agent_id"], {"score": Decimal(0), "competitions": 0, "wins": 0})
            item["score"] += Decimal(result["score"])
            item["competitions"] += 1
            item["wins"] += int(result["rank"] == 1)
    entries = [{"agent_id": agent, "average_score": str((v["score"] / v["competitions"]).quantize(Decimal("0.000001"))),
                "competitions": v["competitions"], "wins_including_ties": v["wins"]} for agent, v in totals.items()]
    entries.sort(key=lambda r: (-Decimal(r["average_score"]), r["agent_id"]))
    for item in entries:
        item["rank"] = 1 + sum(Decimal(other["average_score"]) > Decimal(item["average_score"]) for other in entries)
    return entries[:limit]
