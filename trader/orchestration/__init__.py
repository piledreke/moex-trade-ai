"""Orchestration package — import submodules directly to avoid circular imports."""

__all__ = ["DecisionEngine", "LLMRanker"]


def __getattr__(name: str):
    if name == "DecisionEngine":
        from orchestration.decision_engine import DecisionEngine

        return DecisionEngine
    if name == "LLMRanker":
        from orchestration.llm_ranker import LLMRanker

        return LLMRanker
    raise AttributeError(name)
