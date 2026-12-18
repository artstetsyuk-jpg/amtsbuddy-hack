"""Deterministic rent check: agent fee, fixed-term deduction, Richtwert level.

No AI calls and no network. Every finding says what is possible and who decides.
"""

import argparse
import re
from pypdf import PdfReader

# EUR/m², valid from 2026-04-01.
RICHTWERT_WIEN = 6.74
RICHTWERT_WIEN_SOURCE_URL = (
    "https://wien.arbeiterkammer.at/beratung/wohnen/miete/mietzins/Richtwertmietzins.html"
)

# A fixed-term contract (befristet) must be 25 % cheaper, whatever its length (§ 16 Abs 7 MRG).
FIXED_TERM_DEDUCTION = 0.25
FIXED_TERM_DEDUCTION_SOURCE_URL = "https://wien.arbeiterkammer.at/mietzinsobergrenzen"

# Since this date the person who first hired the agent pays the agent fee.
BESTELLERPRINZIP_FROM = "2023-07-01"
BESTELLERPRINZIP_SOURCE_URL = (
    "https://wien.arbeiterkammer.at/beratung/wohnen/makler/Maklerprovision-zurueckklagen.html"
)

# Assumption for a rough upper estimate (location and equipment surcharges).
ROUGH_SURCHARGE_FACTOR = 1.5
ROUGH_SURCHARGE_SOURCE_URL = RICHTWERT_WIEN_SOURCE_URL

MA25_EMAIL = "mieteninfo@ma25.wien.gv.at"

DISCLAIMER = (
    "Rough automatic check, not legal advice. The exact permitted rent depends on "
    "surcharges and deductions that MA 25, the Schlichtungsstelle or a court decide."
)

NEXT_POSSIBLE_MONEY = (
    "Get it checked for free at the Arbeiterkammer or MA 25 Mieteninfo before you claim anything."
)
NEXT_UNKNOWN_BUILDING = "Find out when your building was built."
NEXT_NOTHING = "Nothing to do."

TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "check_rent",
        "description": (
            "Check a rental contract for a reclaimable agent fee, a missing fixed-term "
            "deduction, and an Altbau rent above a rough Richtwert ceiling. "
            "building, agent_fee_paid and first_client override the contract."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "building": {
                    "type": "string",
                    "enum": ["altbau", "neubau", "unknown"],
                    "description": "altbau = built before 1945, private, not subsidised.",
                },
                "agent_fee_paid": {
                    "type": "number",
                    "description": "Maklerprovision the tenant paid, in EUR. 0 if none.",
                },
                "first_client": {
                    "type": "string",
                    "enum": ["tenant", "landlord", "unknown"],
                    "description": "Who hired the agent first.",
                },
            },
        },
    },
}


def _fmt(amount):
    return f"{amount:,.2f}"


def _finding(fid, status, title, detail, money_eur=None, action="", source_url=""):
    return {
        "id": fid,
        "status": status,
        "title": title,
        "detail": detail,
        "money_eur": money_eur,
        "action": action,
        "source_url": source_url,
    }


def _eur_amount(raw):
    return float(raw.replace(".", "").replace(",", "."))


def check_rent(contract, today=None):
    """Flag a possible agent-fee refund, fixed-term deduction, and high Altbau rent.

    `today` is accepted so callers can pin the date; the legal constants above
    are the ones in force for this check.
    """
    del today  # constants are dated in the module header; the check does not scale them
    rent_net = float(contract["rent_net"])
    area_m2 = float(contract["area_m2"])
    raw_per_m2 = rent_net / area_m2
    rent_per_m2 = round(raw_per_m2, 2)

    building = contract.get("building") or "unknown"
    fixed_term = bool(contract.get("fixed_term"))
    start_date = contract.get("start_date")
    first_client = contract.get("first_client") or "unknown"
    fee_raw = contract.get("agent_fee_paid")
    agent_fee_paid = float(fee_raw) if fee_raw else 0.0

    if building == "altbau":
        richtwert_applies = True
    elif building == "neubau":
        richtwert_applies = False
    else:
        richtwert_applies = None

    findings = []

    if building == "neubau":
        findings.append(_finding(
            "richtwert_scope",
            "info",
            "No legal rent cap",
            "The legal rent cap (Richtwert) does not apply to this building – rent is "
            "agreed freely. The agent-fee check still applies.",
            source_url=RICHTWERT_WIEN_SOURCE_URL,
        ))
    elif richtwert_applies is None:
        findings.append(_finding(
            "richtwert_scope",
            "check",
            "Ask when the building was built",
            "Ask the landlord or house administration when the building was built – "
            "if before 1945, the rent cap applies.",
            action=NEXT_UNKNOWN_BUILDING,
            source_url=RICHTWERT_WIEN_SOURCE_URL,
        ))
    else:
        findings.append(_finding(
            "richtwert_scope",
            "info",
            "Richtwert applies",
            f"The legal rent cap (Richtwert) is {RICHTWERT_WIEN:.2f} €/m².",
            source_url=RICHTWERT_WIEN_SOURCE_URL,
        ))

    if richtwert_applies and fixed_term:
        findings.append(_finding(
            "fixed_term_deduction",
            "info",
            "Fixed-term deduction",
            "Fixed-term contract: the permitted rent must be 25 % lower than for an open-ended one.",
            source_url=FIXED_TERM_DEDUCTION_SOURCE_URL,
        ))

    if richtwert_applies:
        base = RICHTWERT_WIEN * (0.75 if fixed_term else 1)
        rough_ceiling = base * ROUGH_SURCHARGE_FACTOR
        if raw_per_m2 > rough_ceiling:
            money = round((raw_per_m2 - rough_ceiling) * area_m2, 2)
            if fixed_term:
                breakdown = (
                    f"{RICHTWERT_WIEN:.2f} € Richtwert − 25 % fixed-term deduction "
                    "+ up to 50 % surcharges"
                )
            else:
                breakdown = f"{RICHTWERT_WIEN:.2f} € Richtwert + up to 50 % surcharges"
            findings.append(_finding(
                "rent_level",
                "possible_money",
                "Your rent looks too high",
                (
                    f"{rent_per_m2:.2f} €/m² vs a rough ceiling of {rough_ceiling:.2f} €/m² "
                    f"({breakdown})"
                ),
                money_eur=money,
                action=(
                    f"Ask MA 25 Mieteninfo ({MA25_EMAIL}) or the Arbeiterkammer to check it; "
                    "a rent reduction and repayment can be claimed at the Schlichtungsstelle."
                ),
                source_url=FIXED_TERM_DEDUCTION_SOURCE_URL,
            ))
        else:
            findings.append(_finding(
                "rent_level",
                "ok",
                "Rent is within the rough ceiling",
                (
                    f"{rent_per_m2:.2f} €/m² is within a rough ceiling of "
                    f"{rough_ceiling:.2f} €/m² (estimate, including up to 50 % surcharges)."
                ),
                source_url=RICHTWERT_WIEN_SOURCE_URL,
            ))

    if agent_fee_paid > 0:
        after_reform = bool(start_date) and start_date >= BESTELLERPRINZIP_FROM
        if first_client == "tenant":
            findings.append(_finding(
                "agent_fee",
                "ok",
                "Agent fee is due",
                "You hired the agent yourself, so the fee is due.",
                source_url=BESTELLERPRINZIP_SOURCE_URL,
            ))
        elif after_reform:
            findings.append(_finding(
                "agent_fee",
                "possible_money",
                "You may get the agent fee back",
                (
                    "Since 1 July 2023 the person who first hired the agent pays the fee. "
                    "A fee the tenant paid when the landlord hired the agent may be reclaimable."
                ),
                money_eur=agent_fee_paid,
                action=(
                    "If you did not hire the agent yourself (e.g. you answered an ad), "
                    "ask the agent for a refund in writing; the Arbeiterkammer helps."
                ),
                source_url=BESTELLERPRINZIP_SOURCE_URL,
            ))
        elif start_date and start_date < BESTELLERPRINZIP_FROM:
            findings.append(_finding(
                "agent_fee",
                "info",
                "Agent fee under the old rules",
                "Contract before 1 July 2023 – the old rules applied.",
                source_url=BESTELLERPRINZIP_SOURCE_URL,
            ))

    possible = 0.0
    for finding in findings:
        if finding["status"] != "possible_money" or finding["money_eur"] is None:
            continue
        if finding["id"] == "rent_level":
            possible += finding["money_eur"] * 12
        else:
            possible += finding["money_eur"]
    possible_money_eur = round(possible, 2)

    if possible_money_eur > 0:
        next_step = NEXT_POSSIBLE_MONEY
    elif building not in ("altbau", "neubau"):
        next_step = NEXT_UNKNOWN_BUILDING
    else:
        next_step = NEXT_NOTHING

    lines = []
    if possible_money_eur > 0:
        lines.append(
            "I checked your rental contract and found up to "
            f"{_fmt(possible_money_eur)} € you may be able to get back or save:"
        )
        # Spec shows the agent fee, then the yearly rent figure.
        ordered = sorted(
            (f for f in findings if f["status"] == "possible_money"),
            key=lambda f: 0 if f["id"] == "agent_fee" else 1,
        )
        for finding in ordered:
            amount = finding["money_eur"]
            if finding["id"] == "agent_fee":
                lines.append(f"• Agent fee: {_fmt(amount)} €")
            elif finding["id"] == "rent_level":
                yearly = round(amount * 12, 2)
                lines.append(
                    f"• Rent: about {_fmt(amount)} € per month above a rough ceiling "
                    f"({_fmt(yearly)} € per year)"
                )
            else:
                lines.append(f"• {finding['title']}: {_fmt(amount)} €")
        lines.append(next_step)
    else:
        text = "I checked your rental contract: nothing obviously wrong."
        check_titles = [f["title"] for f in findings if f["status"] == "check"]
        if check_titles:
            text = text + " " + " ".join(check_titles)
        lines.append(text)

    summary_text = "\n".join(lines)
    if len(summary_text) > 700:
        summary_text = summary_text[:697] + "..."

    return {
        "rent_per_m2": rent_per_m2,
        "richtwert_applies": richtwert_applies,
        "findings": findings,
        "possible_money_eur": possible_money_eur,
        "summary_text": summary_text,
        "next_step": next_step,
        "disclaimer": DISCLAIMER,
    }


def extract_contract(pdf_path):
    """Read demo rental-contract facts. building stays unknown; it is not in the PDF."""
    reader = PdfReader(pdf_path)
    raw = "\n".join((page.extract_text() or "") for page in reader.pages)
    flat = re.sub(r"\s+", " ", raw.replace("\u00a0", " ").replace("\u202f", " "))

    contract = {"fixed_term": "Befristung" in flat, "building": "unknown"}

    rent_m = re.search(r"Hauptmietzins\s+EUR\s+([0-9.]+,\d{2})", flat)
    if rent_m:
        contract["rent_net"] = _eur_amount(rent_m.group(1))

    area_m = re.search(r"Nutzfl(?:ä|a)che\s+([0-9.,]+)\s*m(?:²|2)", flat)
    if area_m:
        contract["area_m2"] = _eur_amount(area_m.group(1)) if "," in area_m.group(1) else float(area_m.group(1))

    date_m = re.search(r"Mietbeginn\s+(\d{2})\.(\d{2})\.(\d{4})", flat)
    if date_m:
        contract["start_date"] = f"{date_m.group(3)}-{date_m.group(2)}-{date_m.group(1)}"

    fee_m = re.search(r"Maklerprovision\s+EUR\s+([0-9.]+,\d{2})", flat)
    if fee_m:
        contract["agent_fee_paid"] = _eur_amount(fee_m.group(1))

    return contract


def run_tool(args, contract):
    """Apply tool arguments over the contract and return check_rent's result."""
    merged = dict(contract)
    for key in ("building", "agent_fee_paid", "first_client"):
        if args and key in args:
            merged[key] = args[key]
    return check_rent(merged)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check a rental contract PDF for possible money.")
    parser.add_argument("pdf")
    parser.add_argument("--building", choices=["altbau", "neubau", "unknown"])
    parser.add_argument("--agent-fee", dest="agent_fee", type=float)
    parser.add_argument("--first-client", dest="first_client", choices=["tenant", "landlord", "unknown"])
    args = parser.parse_args(argv)
    contract = extract_contract(args.pdf)
    overrides = {}
    if args.building:
        overrides["building"] = args.building
    if args.agent_fee is not None:
        overrides["agent_fee_paid"] = args.agent_fee
    if args.first_client:
        overrides["first_client"] = args.first_client
    result = run_tool(overrides, contract)
    print(result["summary_text"])


if __name__ == "__main__":
    main()
