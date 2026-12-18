from agent import facts


def test_every_fact_has_source_date_and_text():
    for fact in facts.load_facts():
        assert fact["sources"] and fact["sources"][0].startswith("https://"), fact["id"]
        assert fact["checked_on"] == "2026-12-18", fact["id"]
        assert fact["topic"] in facts.TOPICS, fact["id"]
        assert len(fact["fact"]) > 20, fact["id"]


def test_ids_are_unique():
    ids = [f["id"] for f in facts.load_facts()]
    assert len(ids) == len(set(ids))


def test_meldezettel_question_finds_3_day_rule():
    found = facts.lookup_facts(query="I just moved into a new flat, when do I have to register my address?")
    assert found[0]["id"] == "meldezettel_deadline"
    assert found[0]["numbers"]["days"] == 3


def test_eu_citizen_never_gets_non_eu_rules():
    found = facts.lookup_facts(query="renew permit ECTS funds", citizenship="eu")
    assert all(f["applies_to"] != "non_eu" for f in found)


def test_ukrainian_gets_tuition_waiver_first():
    found = facts.lookup_facts(topic="tuition_fee", query="tuition fee", citizenship="non_eu", nationality="Ukraine")
    assert found[0]["id"] == "tuition_fee_ukraine_univie"


def test_waiver_hidden_for_other_nationalities():
    found = facts.lookup_facts(topic="tuition_fee", citizenship="non_eu", nationality="India")
    assert all(f["id"] != "tuition_fee_ukraine_univie" for f in found)


def test_financial_minimum_values_2026():
    fact = next(f for f in facts.load_facts() if f["id"] == "student_financial_minimum_2026")
    assert fact["numbers"]["under_24_eur_month"] == 722.58
    assert fact["numbers"]["from_24_eur_month"] == 1308.39


def test_run_tool_returns_sources_and_handles_no_match():
    result = facts.run_tool({"topic": "health_insurance"}, {"citizenship": "non_eu"})
    assert result["facts"] and all(f["source"].startswith("https://") for f in result["facts"])
    empty = facts.run_tool({"query": "zzzz qqqq"}, {})
    assert empty["facts"] == [] and "not sure" in empty["note"]


def test_stale_facts_after_2026():
    assert facts.stale_facts(2026) == []
    assert any(f["id"] == "oegk_student_insurance_2026" for f in facts.stale_facts(2027))


def test_format_fact_contains_source():
    line = facts.format_fact(facts.load_facts()[0])
    assert "Source: https://" in line and "checked 2026-12-18" in line
