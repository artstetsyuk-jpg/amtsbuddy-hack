# "Is this letter real?" – spec for `agent/scam_check.py`

Fake "MA 35", "FinanzOnline refund", "police" or "ÖGK" letters and emails target international students.
Before the agent acts on any letter, it checks whether the letter looks genuine. Deterministic:
**no AI calls, no network.** Tests: `tests/test_scam_check.py`.

## Public API

```python
check_authenticity(text: str) -> dict
# {"verdict": "looks_genuine" | "suspicious" | "likely_scam",
#  "score": int,
#  "claimed_authority": str | None,
#  "signals": [{"id": str, "weight": int, "detail": str (English), "quote": str (≤ 120 chars)}],
#  "advice": [str],               # English
#  "summary_text": str,           # ≤ 600 chars, max one emoji
#  "source_url": "https://www.watchlist-internet.at/"}
```

Verdict: score ≥ 5 → `likely_scam`; 2–4 → `suspicious`; else `looks_genuine`.

### Signals (each counted once)

| id | weight | Detect (case-insensitive) |
|---|---|---|
| `credentials_request` | 4 | asks for password/Passwort, PIN, TAN, Kreditkarte/credit card/Kartennummer, CVV/Prüfziffer, ID Austria code/Signatur – offices never ask for these |
| `unusual_payment` | 4 | Paysafecard, gift card/Gutschein-Code, Bitcoin/Krypto/crypto, Western Union, MoneyGram |
| `foreign_iban` | 3 | an IBAN (`[A-Z]{2}\d{2}` + groups) whose country code is not `AT` while the letter claims an Austrian authority |
| `unofficial_link` | 3 | a URL or email address whose domain is not official while the letter claims an Austrian authority. Official: ends with `.gv.at`, `.ac.at`, or is `oegk.at`, `sozialversicherung.at`, `orf-beitrag.at`, `bmf.gv.at`, `finanzonline.bmf.gv.at`, `oesterreich.gv.at` (and their subdomains) |
| `refund_bait` | 2 | Rückerstattung/Gutschrift/refund + a link or "Daten bestätigen/confirm your data" |
| `pressure` | 2 | (allow any whitespace or line break between words – PDF text wraps) "innerhalb von 24 Stunden", "within 24 hours", "sofort", "immediately", "Haftbefehl", "warrant", "Verhaftung", "Konto gesperrt", "account blocked" |
| `lookalike_name` | 2 | authority names with a capital I instead of l or a digit instead of a letter: e.g. "FinanzOnIine", "0GK", "MA 3S" |
| `generic_greeting` | 1 | "Sehr geehrter Kunde", "Dear customer", "Sehr geehrte Kundin" (offices address you by name) |
| `no_reference` | 1 | claims an authority but has no reference (Geschäftszahl/GZ/Aktenzahl/Zahl/Steuernummer/Versicherungsnummer/Beitragsnummer/Matrikelnummer) |

`claimed_authority`: first match of MA 35, Finanzamt / FinanzOnline / Bundesministerium für Finanzen → "Finanzamt",
ÖGK / Gesundheitskasse, OBS / ORF-Beitrag, Polizei / Landespolizeidirektion, BMI, a university (Universität …).
Lookalike spellings count as a claim of the real authority. None found → None (then `foreign_iban`,
`unofficial_link` and `no_reference` do not apply).

### Advice (always these, in this order, for suspicious and likely_scam)
1. "Do not pay, click any link or enter any data from this letter."
2. "Call the office on the number from its official website – not the number in the letter."
   For MA 35 add " (MA 35: +43 1 4000-3535)".
3. "Check known scams at watchlist-internet.at."
looks_genuine → ["No typical scam signs found. If something feels wrong, call the office using its official website."]

### summary_text
likely_scam → "🚨 This looks like a scam, not a real letter from <authority or 'an office'>." + up to 3 signal details + advice 1.
suspicious → "This letter has some warning signs:" + details + advice 2.
looks_genuine → "This letter looks genuine."

Also: `TOOL_SCHEMA` (function `check_authenticity`, parameter `text`) and `run_tool(args)`.
CLI: `python -m agent.scam_check <letter.pdf>` (pypdf) prints summary_text.

## Agent behaviour (one line for the system prompt, added at merge)
> Before acting on a new letter, call check_authenticity. If it is likely_scam, do not decode, draft or
> pay anything – warn the person and give the advice.
