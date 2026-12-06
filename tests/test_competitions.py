from app.arena.schemas import CompetitionConfiguration, CompetitionStatus
from app.arena.service import TRANSITIONS, digest


def test_competition_configuration_has_unique_bounded_participants():
    cfg = CompetitionConfiguration()
    assert {item.value for item in cfg.participants} == {"knight", "bishop", "rook"}
    assert cfg.total_token_budget >= cfg.per_agent_token_budget


def test_competition_transition_graph_requires_all_debate_rounds():
    assert CompetitionStatus.RESEARCH in TRANSITIONS[CompetitionStatus.INITIALIZING]
    assert CompetitionStatus.CROSS_EXAMINATION in TRANSITIONS[CompetitionStatus.RESEARCH]
    assert CompetitionStatus.DEFENSE in TRANSITIONS[CompetitionStatus.CROSS_EXAMINATION]
    assert CompetitionStatus.CORRECTION in TRANSITIONS[CompetitionStatus.DEFENSE]
    assert CompetitionStatus.FINAL_SUBMISSION in TRANSITIONS[CompetitionStatus.CORRECTION]
    assert CompetitionStatus.AWAITING_EVALUATION in TRANSITIONS[CompetitionStatus.FINAL_SUBMISSION]
    assert not TRANSITIONS[CompetitionStatus.COMPLETED]


def test_competition_digest_is_canonical_and_sensitive_to_content():
    assert digest({"a": 1, "b": 2}) == digest({"b": 2, "a": 1})
    assert digest({"a": 1}) != digest({"a": 2})
