# Anumantra (अनुमंत्र) — Pune environmental accountability

Citizens report an environmental issue → **Grok** triages it → the system maps the **chain of
accountability** (ward office → corporator → PMC department → MPCB → Commissioner/Collector →
NGT) → Grok drafts a petition email → a human reviewer approves → it is emailed, and the whole
thing is tracked publicly with a "days without reply" counter and one-click escalation.

## Run
    pip install -r requirements.txt
    cp .env.example .env   # set LLM_PROVIDERS + provider keys, SMTP_*, ADMIN_TOKEN; then `export $(cat .env | xargs)`
    uvicorn app.main:app --reload
    open /admin?token=$ADMIN_TOKEN     # review queue
    pytest

Without any LLM provider key it falls back to keyword triage and a fixed template; without `SMTP_HOST`
sending is a dry-run that is still logged on the public timeline.

## Design decisions
- **Human approves every email.** AI drafts; a reviewer edits/approves. Prevents hallucinated
  claims or legal citations going out under real names, and abuse of the mailer.
- **No invented contacts.** `data/*.csv` rows carry `verified` + `source_url`. Emails are blank
  and `verified=false` on purpose; sending to a stage with no email is refused. **Next step:
  fill these from pmc.gov.in / mpcb.gov.in and the PMC corporator list** (ward boundaries in
  `wards.csv` are approximate and need checking against the official prabhag map).
- Reporter email is private; used only as Reply-To so authorities answer the citizen.
- Prompts forbid inventing section numbers/statistics and accusing named individuals.

## Roadmap
Photo upload, WhatsApp intake, auto-draft escalations at 15 days (cron), RTI draft generator,
email-reply ingestion, ward-level scorecards (response time, resolution rate).
