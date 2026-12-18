# Offline demo

One command runs the AmtsBuddy agent from a letter to a draft, with no API key and no network.
    python3 -m demo.run olena
    python3 -m demo.run lukas
    python3 -m demo.run priya
    python3 -m demo.run all
Olena: MA 35 letter, pre-flight red then green, German extension, pack, email draft, timeline, rent, scam stop.
Lukas: parking fine, Finanzamt refund, EU registration timeline, scam stop.
Priya: Meldezettel due today, ÖGK reminder, ORF letter, Altbau rent check.
Files appear only under output/demo_run/<person>/: the pack PDF, amtsbuddy.ics, and a draft .eml.
The real data/ folder is never used. Nothing is sent, paid, or booked.
--live calls the real model only when XAI_API_KEY is set. Otherwise the explainer is deterministic.
Exit code 0 means every expected outcome happened.
A missing module prints "skipped – module not merged yet" and the run continues.
