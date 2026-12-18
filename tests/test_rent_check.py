"""Tests for agent/rent_check.py (spec: docs/rent_check_spec.md). No network."""

from pathlib import Path

from agent import rent_check as rc

ROOT = Path(__file__).resolve().parent.parent / "demo_people"
PRIYA = {"rent_net": 560.0, "area_m2": 29.0, "start_date": "2026-12-15", "fixed_term": True,
         "building": "altbau", "agent_fee_paid": 1440.0, "first_client": "landlord"}


def _f(result, fid):
    return next(f for f in result["findings"] if f["id"] == fid)


def test_rent_per_m2_and_scope():
    result = rc.check_rent(PRIYA)
    assert result["rent_per_m2"] == 19.31
    assert result["richtwert_applies"] is True


def test_fixed_term_altbau_rent_flagged_with_money():
    result = rc.check_rent(PRIYA)
    level = _f(result, "rent_level")
    assert level["status"] == "possible_money"
    # ceiling = 6.74 * 0.75 * 1.5 = 7.5825 ; (19.3103 - 7.5825) * 29 = 340.11
    assert abs(level["money_eur"] - 340.11) < 0.05
    assert "6.74" in level["detail"] and "25 %" in level["detail"]
    assert _f(result, "fixed_term_deduction")["status"] == "info"


def test_agent_fee_after_july_2023_is_possible_money():
    result = rc.check_rent(PRIYA)
    fee = _f(result, "agent_fee")
    assert fee["status"] == "possible_money" and fee["money_eur"] == 1440.0
    assert fee["source_url"].startswith("https://wien.arbeiterkammer.at")


def test_total_counts_rent_per_year_plus_fee():
    result = rc.check_rent(PRIYA)
    assert abs(result["possible_money_eur"] - (340.11 * 12 + 1440.0)) < 1.0
    assert "1,440.00" in result["summary_text"] and "per year" in result["summary_text"]
    assert len(result["summary_text"]) <= 700


def test_tenant_hired_agent_fee_is_ok():
    result = rc.check_rent(dict(PRIYA, first_client="tenant"))
    assert _f(result, "agent_fee")["status"] == "ok"


def test_old_contract_agent_fee_is_info():
    result = rc.check_rent(dict(PRIYA, start_date="2023-03-01"))
    assert _f(result, "agent_fee")["status"] == "info"


def test_neubau_no_rent_cap_but_fee_check_still_runs():
    result = rc.check_rent(dict(PRIYA, building="neubau"))
    assert result["richtwert_applies"] is False
    assert all(f["id"] != "rent_level" for f in result["findings"])
    assert _f(result, "agent_fee")["status"] == "possible_money"


def test_unknown_building_asks_and_never_promises_rent_money():
    result = rc.check_rent(dict(PRIYA, building="unknown", agent_fee_paid=0))
    assert result["richtwert_applies"] is None
    assert _f(result, "richtwert_scope")["status"] == "check"
    assert result["possible_money_eur"] == 0
    assert result["next_step"] == "Find out when your building was built."


def test_fair_open_ended_rent_is_ok():
    result = rc.check_rent({"rent_net": 230.0, "area_m2": 30.0, "fixed_term": False, "building": "altbau"})
    assert _f(result, "rent_level")["status"] == "ok"
    assert result["summary_text"].startswith("I checked your rental contract: nothing obviously wrong.")


def test_disclaimer_always():
    assert "not legal advice" in rc.check_rent(PRIYA)["disclaimer"]


def test_extract_demo_contracts():
    olena = rc.extract_contract(str(ROOT / "1_Olena_nonEU_student/already_in_vault/rental_contract.pdf"))
    assert olena["rent_net"] == 410.0 and olena["area_m2"] == 34.0
    assert olena["start_date"] == "2025-09-20" and olena["fixed_term"] is True
    assert olena["building"] == "unknown"
    priya = rc.extract_contract(str(ROOT / "3_Priya_just_arrived/already_in_vault/rental_contract.pdf"))
    assert priya["rent_net"] == 560.0 and priya["area_m2"] == 29.0


def test_tool():
    assert rc.TOOL_SCHEMA["function"]["name"] == "check_rent"
    contract = dict(PRIYA, building="unknown", agent_fee_paid=None)
    result = rc.run_tool({"building": "altbau", "agent_fee_paid": 1440, "first_client": "landlord"}, contract)
    assert result["richtwert_applies"] is True and result["possible_money_eur"] > 1440
