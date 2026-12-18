# AmtsBuddy – demo script, backup video, submission answers

## 1. Live demo (3:00) – Olena

**Setup before judging (5 min before):**
- Reset demo → Olena loaded (vault = `already_in_vault/` + `send_during_demo/`), no letters.
- Laptop: website at http://localhost:8000.
- In a Finder window, ready to drag into the chat:
  - `demo_people/1_Olena_nonEU_student/letter_MA35_Nachreichung.pdf`
  - `demo_people/1_Olena_nonEU_student/fix_during_demo/financial_proof.pdf`
  - `demo_people/2_Lukas_EU_student/letter_SCAM_FinanzOnline_Rueckerstattung.pdf`
- Timer visible to the speaker.

The website is the only channel. Letters are uploaded in the chat. The app does not read the inbox and never sends anything. Only the MA 35 renewal runs the full document check.

| Time | Say | Do / show |
|---|---|---|
| 0:00–0:20 | "This is Olena. Ukrainian, studies at Uni Wien. Her permit runs out in March. Every international student from outside the EU renews it every year. Today she got this letter." | Show the website: her plan, permit until 15.03.2027. |
| 0:20–0:45 | "She doesn't read it. She drops it on the website." | Drag the MA 35 letter into the website chat. |
| 0:45–1:10 | "The agent decodes it. MA 35, reference number, deadline 22 December – four days left. If she ignores it, the application can be turned away. These facts come from rules." | Show the reply. Point at "4 days left". |
| 1:10–1:35 | "Because this is an MA 35 renewal, it checks her documents. Red. Her bank balance is 1,820.96 euros below the 2026 minimum. A Nachreichung can add up to 90 days." | Show the red message: 722.58 € × 12 = 8,670.96 €. |
| 1:35–1:55 | "Her parents transfer money. She sends the new statement." | Drag `fix_during_demo/financial_proof.pdf` into the chat. Reply: check green. |
| 1:55–2:25 | "Now it writes the German reply and builds the PDF for MA 35. She can read both on the website. Nothing is sent." | Show **Your reply in German** and **Download PDF for MA 35**. |
| 2:25–2:50 | "Last: a letter that looks like FinanzOnline. The scam check stops it before anything is saved." | Drag the scam PDF into the chat. Show the scam warning. |
| 2:50–3:00 | "From a letter she didn't understand to a checked German reply and PDF, then a fake letter caught. It never sends." | Back to the website. |

**If something fails, say one sentence and move on:**
- Chat slow → show the decoder / pre-flight output from the terminal commands in the README.
- PDF not ready → run the Submission Pack command from the README.
- Everything fails → play the backup video.

## 2. Backup video (≤ 2:00)

Record at ~17:20 after the last rehearsal, screen only (QuickTime → New Screen Recording). No music. Speaker voice-over, or captions if the room is loud.

| Time | Shot |
|---|---|
| 0:00–0:10 | Title card: "AmtsBuddy – your agent for Vienna paperwork. Website only. Never sends." |
| 0:10–0:30 | MA 35 letter dropped into the website chat → decoded reply (deadline, consequence). |
| 0:30–0:50 | Check red (1,820.96 € short) → new statement → green. |
| 0:50–1:15 | German reply on the website + PDF download. |
| 1:15–1:35 | Scam letter uploaded → stopped. |
| 1:35–1:50 | Terminal: `python -m evals.run --mode stub` → stub scorecard. |
| 1:50–2:00 | End card: repo link, team names. |

Export as MP4 ≤ 100 MB, put it in the shared folder and link it in the README.

## 3. Submission form – draft answers

**Project name:** AmtsBuddy

**One-liner:** An AI agent on the website that gets international students through Vienna's paperwork: it explains official letters, runs the full document check for an MA 35 renewal, writes the German reply and the PDF, and catches fake letters. It does not read the inbox and never sends anything.

**Problem:** Every non-EU student in Austria renews their residence permit every year. Letters are in bureaucratic German, deadlines are short, and one missing document triggers a Nachreichung that can add up to 90 days to the decision. MA 35 in Vienna closed 143,590 immigration cases in 2025 ([Jahresbericht MA 35](https://www.wien.gv.at/pdf/ma35/jahresbericht.pdf)).

**What it does:**
- Website chat. You upload the letter. The app does not read the inbox.
- Scam check: before acting on a letter it checks for signs of a fake (card/TAN requests, Paysafecard, foreign IBAN, non-.gv.at links, look-alike names) and stops before saving or drafting anything.
- Letter Decoder: deadlines under Austrian procedural law (§ 33 AVG), appeal periods (including one month for tax decisions), consequences, refunds – rule-based. Works for MA 35, Finanzamt, ÖGK, OBS (ORF levy) and universities. Other letters are explained.
- Pre-flight Check: only for an MA 35 renewal. 12 checks against official 2026 rules (e.g. funds 722.58 € × 12, insurance coverage, name and address consistency).
- Formal German reply on the website, plus a PDF for the office (cover letter, list of enclosures, documents in order, every page stamped). Never sends.
- Extension request (Fristerstreckung): if a deadline is ≤ 7 days away and documents are missing, it drafts the formal German request for more time – never for appeal periods, never with an invented reason.
- Timeline: the person's year of deadlines as an .ics calendar file with 3-day reminders.
- Rent Check: agent fee paid since July 2023, the 25 % fixed-term deduction, Altbau rent above the legal base value – a rough check that never promises money.
- Verified knowledge base: 25 facts, each with a source link and check date.
- ID Austria: checks one police station at a time (Floridsdorf for Olena) on the real Interior Ministry system and stops before Book.

**Limits:** Only the MA 35 renewal has the full check. Other letters are explained. The app does not read the inbox and never sends anything. JPG or PNG photos of letters are read with the vision model; unclear photos are refused. Tested with fictional letters only.

**Safety:** Never sends or pays. Booking stops before Book (enforced in code). Never invents email addresses or reference numbers. Fake letters are stopped before anything is saved. Demo people are fictional; real slots are never taken with fake data. 23 eval scenarios (including prompt injection hidden in a letter), a send trap, a static check that no send path exists in the code, and CI that runs the unit tests and stub evals on every push.

**Tech:** Python, FastAPI + one HTML page, Grok via the xAI API with native tool calling, switchable via .env, optional Gmail IMAP drafts (inbox not read), Playwright for the BMI system. Built with Grok Build. Early in the day the agent ran on Gemini through the same OpenAI-compatible URL.

**Who pays:** Universities' international offices and relocation companies (B2B), freemium for students.

**What's next:** Scan reading of PDFs without a text layer, inbox intake, more cities and authorities, real booking systems beyond BMI, a privacy layer that masks passport numbers and IBANs before they reach the model.

### Grok Build questions (fill with your own numbers from the Grok usage page)

**How did you use Grok Build?**
We wrote the spec, the safety rules and the prompts before the event, then built the app in Grok Build prompt by prompt. An `AGENTS.md` file holds the rules Grok Build re-reads on every change (never send, never invent addresses, tests without network). Three of us worked in parallel: core agent, website chat, and extra modules. Spec, tests and knowledge base were written with Claude; the implementation was done in Grok Build. The running app uses the Grok API.

**What worked best?**
Running several Grok Build agents at once in separate git worktrees (one branch per feature: letter decoder, pre-flight check, evals, submission pack, extension request, timeline, rent check, scam check, other offices), with Multitask for coordination. "Steer without interrupting" let us fix course mid-task. Writing the spec and tests first and asking Grok Build to make them pass was the fastest pattern.

**What was hard / what would you improve?**
Long prompts led to long exploration and thinking phases; short prompts that name the exact files were much faster. We'd like a clearer view of credit use per chat while several agents run in parallel.

**Numbers:** fill in tokens and credits from Usage & Billing. Repo: 159 unit tests collected locally, 23 eval scenarios, CI on every push.

> Honesty note for whoever submits: the knowledge base facts, the specs and tests for the later modules, the CI workflow and the final wiring of timeline/rent/scam into tools.py and the pipeline were prepared with Claude; the module implementations (Letter Decoder, Pre-flight Check, Evals, Submission Pack, extension request, timeline, rent check, scam check, other offices) and the core agent were written in Grok Build. Early runtime used Gemini; the app now runs on the Grok API. Don't claim otherwise in the form.
