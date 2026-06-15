from dataclasses import replace

from prompt_framework.schemas.tech import LLMAdvisorAdjustment
from prompt_framework.validators import post_validate_advisor


def test_should_keep_hard_veto_when_risk_active() -> None:
    parsed = LLMAdvisorAdjustment(
        score_adjustment=8,
        should_keep_hard_veto=False,
    )
    out = post_validate_advisor(parsed, hard_veto=True)
    assert out.should_keep_hard_veto is True


def test_borderline_zone() -> None:
    from app.strategy.llm_advisor import borderline_llm_needed
    from app.strategy.scoring import ScoreBreakdown

    breakdown = ScoreBreakdown(
        trend_score=40,
        momentum_score=40,
        volume_flow_score=40,
        orderbook_liquidity_score=40,
        alerts_score=0,
        hi2_risk_adjustment=0,
        risk_penalty=0,
        technical_score=55,
        confidence=0.5,
        reasons=[],
        negative_factors=[],
    )
    assert borderline_llm_needed(
        breakdown, hard_veto=False, buy_threshold=70, hold_threshold=45
    )
    assert not borderline_llm_needed(
        replace(breakdown, technical_score=80),
        hard_veto=False,
        buy_threshold=70,
        hold_threshold=45,
    )
