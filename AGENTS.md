# AmtsBuddy – rules for every change

## What we are building
AmtsBuddy is an AI AGENT that takes care of official paperwork in Vienna, Austria (MA 35 residence
permits, Meldezettel, health insurance, bank, university, letters from authorities) for one person,
usually an international student. It is NOT a form app: the person mostly talks to the agent
(Telegram first, and a chat on the website), and the agent works on its own – it reads new letters,
asks for missing documents, prepares emails and appointments, and messages the person first when
something needs them. The website also has a dashboard that shows the plan and what the agent did.

## Tech
- Python 3.11+. Website: FastAPI backend (app.py, served with uvicorn) + ONE static page web/index.html
  (plain HTML + Tailwind from CDN + vanilla JS, no build step, no React). The page talks to JSON endpoints.
  requests for HTTP.
- AI: OpenAI-compatible chat completions at <XAI_BASE_URL>/chat/completions with NATIVE tool calling
  (the "tools" parameter). XAI_BASE_URL defaults to https://api.x.ai/v1. Model: GROK_MODEL. Key: XAI_API_KEY.
  Switching provider is a .env change only.
- Telegram Bot API with long polling (getUpdates) via requests. Gmail via IMAP + app password.
- Data: JSON files in data/ (profile, vault, plan, letters, chat history, state). All writes go
  through one threading.RLock and an atomic write (temp file + os.replace).
- Config from .env via python-dotenv. Never print or log keys.

## Code style
- Simple, readable code, short functions, comments only where something is not obvious.
- One file per job: app.py (website), agent/brain.py (agent loop), agent/tools.py, agent/prompts.py,
  agent/storage.py, agent/telegram.py, agent/gmail.py, agent/knowledge.py, agent/worker.py.
- Every new feature gets a tiny test in tests/ that runs without network (fake the AI and Telegram).

## Safety rules (the agent must follow these – enforce them IN CODE, not only in the prompt)
1. The agent never sends an email and never pays. It prepares everything up to the last click; the
   person confirms with a button (Telegram inline button or website button).
   Bookings: the same, UNLESS the person turned on "auto-book" in Settings (off by default). With
   auto-book on, the agent may click "Book" itself, but only on a weekday, inside office hours, not in
   the person's busy times, before the step's deadline and not earlier than the person's "earliest
   date". Right after booking it messages the person: what, when, where, booking number, how to cancel.
   The agent's text must never say "booked"/"sent" for something only prepared – the code checks the
   plan and adds "👉 Not booked yet – press ✅ Book it" (facts from the data, not from the AI).
2. Never invent facts: email addresses, reference numbers and dates only come from the letter text,
   the knowledge base or the person. If an email address is not literally in the letter, leave "to"
   empty and tell the person.
3. Real-world actions (open a bank account, pay a fee, apply at MA 35, answer a letter) can only be
   marked "done" by the person. The agent may set "docs_ready" when all documents are there.
4. A step is done automatically only when its proof is in the vault (e.g. a Meldebestätigung for the
   CURRENT address = registration done; never ask for the landlord form then).
5. A document counts if it is valid TODAY (valid_until >= today). If it expires before the step's
   deadline, keep it but show a warning.
6. Never read our own emails as letters: every email the app writes gets the header
   "X-AmtsBuddy: 1", and the Gmail check skips drafts and that header.
7. Block repeated identical tool calls within one agent run unless something changed.
8. If the AI API returns 429/500/503, retry with increasing waits (5s, 15s), then stop with a clear
   message – everything done so far stays saved.
9. Real systems, honest data: the agent fills in REAL booking pages, but the final "Book appointment"
   click only happens with the real person's real data and their OK. With demo people (Olena etc.)
   it always stops before that click – we never take a real slot with fake data.
