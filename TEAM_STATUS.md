# AmtsBuddy – team status (read me first)

_Last update: Fri 18.12., 13:05 – by Artem_

## What AmtsBuddy is
An AI agent you talk to (Telegram + website chat) that runs your Vienna paperwork: reads official
letters, collects documents, drafts the email to the office, and finds + prepares REAL appointments
(e.g. ID Austria at all 13 police stations) – stopping before the last click.
Main demo person: **Olena** (fictional, files in `demo_people/`).

## Done so far (Artem, branch `main`)
| Step | What | Status |
|---|---|---|
| Prompt 0 | `AGENTS.md` – the rules every change follows (read it!) | ✅ |
| Prompt 1 | Project skeleton: `agent/config.py`, `agent/storage.py` (thread-safe JSON), tests | ✅ test passed |
| Prompt 2 | Agent brain: `agent/brain.py` (tool-calling loop), `agent/prompts.py` (system prompt from `docs/system_prompt.txt`) | ✅ fake + real test passed |
| Prompt 3 | Vienna knowledge + tools (plan, documents, offices) | ⏳ in progress |
| Prompt 4 | Letters + documents intake | next |
| Prompt 6 | Email drafts + real booking (citizen.bmi.gv.at) | ~15:15 |

**AI brain:** runs on Gemini for now through an OpenAI-compatible URL (xAI API keys need a payment
method). Switching to Grok = change 3 lines in `.env`, no code change. The code itself is built with
Grok Build (that's what the judges score: "Use of Grok Build", 15%).

## How to get the code
1. Accept the GitHub invite (email / bell icon on github.com).
2. In Grok Build → New Chat:
   `Clone https://github.com/artstetsyuk-jpg/amtsbuddy-hack.git into my Desktop and open it`
3. To get Artem's newest changes later: write `git pull` in Grok.
4. `.env` (keys) is **not** in GitHub on purpose. Artem shares it in person. Never commit it, never
   paste keys into a chat.

## What each of us does now
**Yaroslav – Telegram + simple website** (branch `ui`)
- After cloning: `create a branch ui and switch to it`
- Then Prompt 5 (Telegram) from the kit (`05_prompts/01_grok_build_prompts.md`). Until Artem's tools
  are ready, use the existing `agent.brain.run_agent()` – it already answers (with 2 test tools).
- Push to `ui`. Artem merges at **14:30** and **16:15**.
- Then Prompt 7 (simple dashboard: plan, activity log, Reset demo).

**Nikol – scout, demo, judges, submission**
- Real booking scout on citizen.bmi.gv.at → Wien → "ID Austria – Registration": earliest slot at
  4–5 stations (Floridsdorf, Brigittenau, Josefstadt, Innere Stadt, Liesing). Demo data only, NEVER
  press "Book appointment". Write down exact button texts. → send to Artem before 15:15.
- Keep a log of how we used Grok Build (AGENTS.md as rules, prompts 0–N, tests, fixes) – the
  submission asks 3–4 questions about it.
- Find one real number: international students / expats in Vienna (with source).
- Own the demo script (`03_demo_script.md`) and the 2-minute backup video (record ~17:15–17:40).

## Deadlines
- **17:15** feature freeze (only fixes)
- **17:30** repo → Public (required for submission), submit at **cursoraustria.com/submit**
- **18:00** submissions close (hard). Live demo or ≤ 2-min pitch video.

## Judging (each 1–10)
Agent capability 30% · Usefulness & impact 25% · Use of Grok Build 15% · Creativity 15% · Demo & pitch 15%

## For your Claude / Grok (paste this as context)
> I'm on team AmtsBuddy at the Grok Build Hackathon Vienna (build 12:00–18:00, submit by 18:00).
> Repo: github.com/artstetsyuk-jpg/amtsbuddy-hack. Read `TEAM_STATUS.md` and `AGENTS.md` in the repo
> first – AGENTS.md has the rules every change must follow (never send/book/pay without the person,
> never invent facts, demo people only, stop before the last click on real booking sites).
> My role: <Yaroslav: Telegram + website on branch `ui` / Nikol: scout, demo, judges, submission>.
> Help me with my part, keep changes small, and don't touch other people's files.
