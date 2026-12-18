# AmtsBuddy – team status

_Last update: Fri 18.12., 17:10 – docs only_

## What AmtsBuddy is
An AI agent on the **website** that helps one person with Vienna paperwork. You upload a letter in the chat. The agent explains it. For an **MA 35 renewal** it also runs the full document check, writes the German reply and builds the PDF. Other letters are explained. It does **not** read the inbox and **never sends** anything.

ID Austria: it checks one police station at a time (Floridsdorf for Olena) on the real Interior Ministry system and stops before Book.

Main demo person: **Olena** (fictional, files in `demo_people/`).

The app runs on the **Grok API**. It was built with **Grok Build**. Early in the day the agent was pointed at Gemini through the same OpenAI-compatible URL.

## Limits for the demo
- Website only.
- Full check, German reply and PDF: MA 35 renewal only.
- Other letters: explained.
- No inbox reading. No sending.
- JPG or PNG photos of letters are read with the vision model. Unclear photos are refused. Tested with fictional letters only.
- Demo script (max 3 minutes): Olena's letter → 1,820.96 € short → new statement → green → German letter and PDF → the scam letter is caught. See [`docs/DEMO.md`](docs/DEMO.md).

## What is in the repo
| Piece | Status |
|---|---|
| Website chat + dashboard (`app.py`, `web/index.html`) | in `main` |
| Agent loop (`agent/brain.py`) | in `main` |
| Letter decoder, pre-flight, scam check, submission pack | in `main` |
| Extension request, timeline, rent check, other offices | in `main` |
| Booking on citizen.bmi.gv.at, one station at a time (Floridsdorf for Olena), stop before Book | in `main` |
| Evals (23 scenarios) + CI | in `main` |

## How to run
```bash
pip install -r requirements.txt
playwright install chromium
cp .env.example .env     # fill in the keys – never commit .env
uvicorn app:app --reload
# → http://localhost:8000
```

`.env` is not in GitHub. Never paste keys into a chat.

## Team
- **Artem** – agent brain, tools, booking, merges
- **Yaroslav** – website chat and dashboard
- **Nikol** – Letter Decoder, Pre-flight Check, evals, Submission Pack, extension request, timeline, rent check, scam check, other offices, knowledge base, CI, demo

All people and documents in `demo_people/` are fictional and marked MUSTER / SAMPLE.
AmtsBuddy is not legal advice.
