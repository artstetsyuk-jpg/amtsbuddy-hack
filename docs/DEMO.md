# AmtsBuddy – demo script, backup video, submission answers

## 1. Live demo (3:00) – Olena

**Setup before judging (5 min before):**
- Reset demo → Olena loaded (vault = `already_in_vault/` + `send_during_demo/`), no letters.
- Laptop: website at http://localhost:8000 (chat left, dashboard right) + Gmail drafts of the demo account in a second tab.
- In a Finder window, ready to drag into the chat: `letter_MA35_Nachreichung.pdf` and `fix_during_demo/financial_proof.pdf`.
- BMI page tested in the last 30 min. Screenshot of the 18.05.2027 slot ready as a fallback.
- Timer visible to the speaker.

| Time | Say | Do / show |
|---|---|---|
| 0:00–0:20 | "This is Olena. Ukrainian, studies at Uni Wien. Her permit runs out in March. Every international student in Vienna renews it every year – MA 35 closed over 165,000 cases last year. Today she got this letter." | Show the dashboard: her plan, permit until 15.03.2027. |
| 0:20–0:45 | "She doesn't read it. She just sends it to AmtsBuddy." | Drag the MA 35 letter into the website chat. The agent replies "Got it, checking…" |
| 0:45–1:10 | "The agent decodes it. MA 35, reference number, deadline 22 December – four days left. And what happens if she ignores it: the application is turned away. These facts come from rules, not from the AI guessing." | Show the reply + the agent log (decode_letter). Point at "4 days left". |
| 1:10–1:35 | "Before writing to MA 35, it checks her documents like an expert would. Red. Her bank balance is 1,820.96 euros below the 2026 minimum. MA 35 would have sent this back – and a Nachreichung adds up to 90 days." | Show the Pre-flight red message: 722.58 € × 12 = 8,670.96 €. |
| 1:35–1:55 | "Her parents transfer money. She sends the new statement." | Drag `fix_during_demo/financial_proof.pdf` into the chat. Reply: Pre-flight green. |
| 1:55–2:20 | "Now it writes the email to MA 35 – formal German, reference in the subject, all documents attached. As a draft. It never sends. Olena reviews it and presses send herself." | Gmail tab: open the draft. Point at GZ in the subject and the attachments. |
| 2:20–2:50 | "Last: an ID Austria appointment. A person checks one police station. The agent checked all 13 on the real Interior Ministry system. Earliest slot: 18 May 2027. It fills in the real form – and stops before 'Book'. Olena is a demo person, so we never take a real slot." | Chat: "Book me an ID Austria appointment" → slots → pick 18.05.2027 → screenshot of the filled form, ✅ Book it / ❌ No. |
| 2:50–3:00 | "From a letter she didn't understand to a checked, ready submission in two minutes. It always stops before the last click." | Back to the dashboard: all steps updated. |

**If something fails, say one sentence and move on:**
- Chat slow → "It's checking 13 stations, here's the result from earlier" → screenshot.
- Gmail draft not visible → show the `.eml` / draft in the dashboard.
- BMI slow or changed → "Here's the run from 20 minutes ago" → screenshot.
- Everything fails → play the backup video.

## 2. Backup video (≤ 2:00)

Record at ~17:20 after the last rehearsal, screen only (QuickTime → New Screen Recording). No music. Speaker voice-over, or captions if the room is loud.

| Time | Shot |
|---|---|
| 0:00–0:10 | Title card: "AmtsBuddy – your agent for Vienna paperwork. Stops before the last click." |
| 0:10–0:30 | Letter dropped into the website chat → decoded reply (deadline, consequence). |
| 0:30–0:50 | Pre-flight red (1,820.96 € short) → new statement → green. |
| 0:50–1:10 | Gmail draft: German text, GZ in subject, attachments. |
| 1:10–1:35 | ID Austria: 13 stations checked → 18.05.2027 → filled real form → stops at "Book". |
| 1:35–1:50 | Terminal: `python -m evals.run --mode stub` → "22/22 passed (critical 7/7) – mode: stub" (show real mode only once it passes). |
| 1:50–2:00 | End card: repo link, team names. |

Export as MP4 ≤ 100 MB, put it in the shared folder and link it in the README.

## 3. Submission form – draft answers

**Project name:** AmtsBuddy

**One-liner:** An AI agent that handles Vienna's paperwork for international students: it reads official letters, checks documents against MA 35 rules, drafts the German email and prepares real appointments – and always stops before the last click.

**Problem:** Every non-EU student in Austria renews their residence permit every year. Letters are in bureaucratic German, deadlines are short, and one missing document triggers a Nachreichung that can add up to 90 days to the decision. MA 35 in Vienna closed over 165,000 cases in 2025.

**What it does:**
- Website chat; the agent acts on its own on new letters, documents and deadlines.
- Letter Decoder: deadlines under Austrian procedural law (§ 33 AVG: weekends, holidays, 24 Dec), appeal periods, consequences – rule-based, so these facts can't be hallucinated.
- Pre-flight Check: 12 checks against official 2026 rules (e.g. funds 722.58 € × 12, insurance coverage, name and address consistency) before anything is submitted.
- Verified knowledge base: every rule with an official source link and check date.
- Formal German email drafts in Gmail; never sends.
- Real Interior Ministry (BMI) booking system: checks all 13 police stations, fills the form, stops before "Book".

**Safety:** Never sends, pays or books without the person's button press (enforced in code). Never invents email addresses or reference numbers. Demo people are fictional; real slots are never taken with fake data. An eval suite (22 scenarios incl. prompt injection in a letter) plus a static check that no send path exists in the code.

**Tech:** Python, FastAPI + one HTML page, OpenAI-compatible LLM API with native tool calling (runtime model: Gemini Flash Lite; switch to xAI Grok via .env), Gmail IMAP drafts, Playwright for the BMI system.

**Who pays:** Universities' international offices and relocation companies (B2B), freemium for students.

**What's next:** More authorities (ÖGK, Finanzamt), more cities, rental-law checks, voice.

### Grok Build questions (fill with your own numbers from the Grok usage page)

**How did you use Grok Build?**
We wrote the spec, the safety rules and the prompts before the event, then built the app in Grok Build prompt by prompt. An `AGENTS.md` file holds the rules Grok Build re-reads on every change (never send, never invent addresses, tests without network). Three of us worked in parallel: core agent, website chat, and extra modules. Spec, tests and knowledge base were written with Claude; the implementation was done in Grok Build.

**What worked best?**
Running several Grok Build agents at once in separate git worktrees (one branch per feature: letter decoder, pre-flight check, evals), with Multitask for coordination. They never touched each other's files, and every branch merged into main without conflicts. "Steer without interrupting" let us fix course mid-task. Writing the tests first and asking Grok Build to make them pass was the fastest pattern.

**What was hard / what would you improve?**
Long prompts led to long exploration and thinking phases (15–20 min per feature); short prompts that name the exact files were much faster. We'd like a clearer view of credit use per chat while several agents run in parallel.

**Numbers (Nikol's sessions):** 4 Grok Build feature chats (2 as parallel worktree agents via Multitask), ~9.5M tokens, $6.34 of $30 credits used. Repo after merge: 66 tests + 22 eval scenarios.

> Honesty note for whoever submits: the verified knowledge base facts and the Submission Pack spec/tests were researched and prepared outside Grok Build (with Claude); the code of the Letter Decoder, Pre-flight Check, Evals and Submission Pack implementation was written by Grok Build. Don't claim otherwise in the form.
