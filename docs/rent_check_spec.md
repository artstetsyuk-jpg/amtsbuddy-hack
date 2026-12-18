# Rent Check – spec for `agent/rent_check.py`

"The agent found you money": reads the rental contract facts and flags an agent fee the tenant should
not have paid, a missing fixed-term deduction, and an Altbau rent far above the legal base value.
Deterministic: **no AI calls, no network.** Tests: `tests/test_rent_check.py`.
It never promises money: every finding says "possible" and points to who decides (MA 25 Mieteninfo,
Schlichtungsstelle, Arbeiterkammer).

## Legal facts (constants at the top of the module, each with source_url)

- `RICHTWERT_WIEN = 6.74` EUR/m², valid from 2026-04-01 – https://wien.arbeiterkammer.at/beratung/wohnen/miete/mietzins/Richtwertmietzins.html
- `FIXED_TERM_DEDUCTION = 0.25` – a fixed-term contract (befristet) must be 25 % cheaper, whatever its length (§ 16 Abs 7 MRG) – https://wien.arbeiterkammer.at/mietzinsobergrenzen
- `BESTELLERPRINZIP_FROM = 2023-07-01` – since then the person who first hired the agent pays the agent fee, in practice usually the landlord; fees paid wrongly can be reclaimed – https://wien.arbeiterkammer.at/beratung/wohnen/makler/Maklerprovision-zurueckklagen.html
- `ROUGH_SURCHARGE_FACTOR = 1.5` – assumption for a *rough* upper estimate (location and equipment surcharges); labelled as an estimate everywhere.
- Advice contacts: MA 25 Mieteninfo `mieteninfo@ma25.wien.gv.at`, Schlichtungsstelle (MA 50), Arbeiterkammer Wien.

## Public API

```python
check_rent(contract: dict, today: str | None = None) -> dict
```
`contract` (all optional except rent_net and area_m2):
```python
{"rent_net": 560.0,          # Hauptmietzins per month, without operating costs and VAT
 "area_m2": 29.0,
 "start_date": "2026-12-15",
 "fixed_term": True,          # befristet
 "building": "altbau" | "neubau" | "unknown",   # altbau = built before 1945, private, not subsidised
 "agent_fee_paid": 1440.0,    # Maklerprovision the tenant paid (0/None = none)
 "first_client": "tenant" | "landlord" | "unknown"}   # who hired the agent first
```
Returns:
```python
{"rent_per_m2": float (2 decimals),
 "richtwert_applies": True | False | None,     # None = building unknown
 "findings": [{"id", "status": "ok" | "info" | "check" | "possible_money",
               "title", "detail", "money_eur": float | None, "action", "source_url"}],
 "possible_money_eur": float,                  # sum of money_eur of possible_money findings
 "summary_text": str, "next_step": str,
 "disclaimer": "Rough automatic check, not legal advice. The exact permitted rent depends on surcharges and deductions that MA 25, the Schlichtungsstelle or a court decide."}
```

### Findings

1. `richtwert_scope`
   - building `neubau` → status `info`, richtwert_applies False: "The legal rent cap (Richtwert) does not apply to this building – rent is agreed freely. The agent-fee check still applies."
   - building `unknown` → status `check`, richtwert_applies None: "Ask the landlord or house administration when the building was built – if before 1945, the rent cap applies."
   - `altbau` → richtwert_applies True, status `info`, detail names the Richtwert 6.74 €/m².
2. `fixed_term_deduction` – only if richtwert_applies True and fixed_term True: status `info`, detail
   "Fixed-term contract: the permitted rent must be 25 % lower than for an open-ended one."
3. `rent_level` – only if richtwert_applies True:
   - `base = 6.74 × (0.75 if fixed_term else 1)`; `rough_ceiling = base × 1.5`.
   - rent_per_m2 > rough_ceiling → status `possible_money`, money_eur = round((rent_per_m2 − rough_ceiling) × area_m2, 2)
     **per month**; title "Your rent looks too high"; detail shows the numbers ("19.31 €/m² vs a rough
     ceiling of 7.58 €/m² (6.74 € Richtwert − 25 % fixed-term deduction + up to 50 % surcharges)");
     action "Ask MA 25 Mieteninfo (mieteninfo@ma25.wien.gv.at) or the Arbeiterkammer to check it; a rent reduction and repayment can be claimed at the Schlichtungsstelle."
   - else status `ok`.
4. `agent_fee` – only if agent_fee_paid > 0:
   - start_date ≥ 2023-07-01 and first_client != "tenant" → status `possible_money`, money_eur = agent_fee_paid,
     title "You may get the agent fee back"; action "If you did not hire the agent yourself (e.g. you answered an ad), ask the agent for a refund in writing; the Arbeiterkammer helps."
   - first_client == "tenant" → status `ok` ("You hired the agent yourself, so the fee is due.")
   - start_date before 2023-07-01 → status `info` ("Contract before 1 July 2023 – the old rules applied.")

`possible_money_eur` = sum of money_eur where status is `possible_money` (rent_level counts its
**monthly** amount × 12 – say "per year" in the summary).

### summary_text (English, ≤ 700 chars, max one emoji)

- With possible money: `"I checked your rental contract and found up to <total> € you may be able to get back or save:"`
  then one line per possible_money finding ("• Agent fee: 1,440.00 €" / "• Rent: about 340.11 € per month above a rough ceiling (4,081.32 € per year)"),
  then the next step.
- Without: `"I checked your rental contract: nothing obviously wrong."` + any `check` finding's title.

Amounts formatted with thousands separator and 2 decimals: `1,440.00`.

### next_step
possible_money → "Get it checked for free at the Arbeiterkammer or MA 25 Mieteninfo before you claim anything." ;
building unknown → "Find out when your building was built." ; else "Nothing to do."

## Contract extraction

```python
extract_contract(pdf_path: str) -> dict
```
Reads the demo contracts with pypdf: `Hauptmietzins EUR 410,00` → rent_net 410.0; `Nutzfläche 34 m²` → 34.0;
`Mietbeginn 20.09.2025` → "2025-09-20"; `Befristung 3 Jahre` → fixed_term True (no Befristung line → False);
`Maklerprovision EUR …` → agent_fee_paid if present. building = "unknown" (not in the demo contracts).

## Tool and CLI

`TOOL_SCHEMA` (function `check_rent`; parameters `building`, `agent_fee_paid`, `first_client`) and
`run_tool(args, contract)` (args override contract fields).
CLI: `python -m agent.rent_check <contract.pdf> [--building altbau] [--agent-fee 1440] [--first-client landlord]`
prints summary_text.
