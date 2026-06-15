from prompt_framework.registry import get_registry


def test_trader_prompts_load() -> None:
    reg = get_registry()
    tpl = reg.get("trader.rank")
    assert tpl.prompt_id == "trader.rank"
    assert tpl.version == "1"
    assert tpl.output_schema_name == "LLMRankOutput"
    system = tpl.render_system()
    assert "SECURITY RULE" in system
    assert "allowed_candidates" in tpl.component_rules or "decisions" in tpl.component_rules
