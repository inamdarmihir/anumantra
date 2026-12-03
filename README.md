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

## Auto-escalation
Run `python -m app.escalate` from cron (hourly is fine; it is idempotent).

| Severity | Escalates after |
|---|---|
| 5 (health emergency) | 2 days |
| 4 | 5 days |
| 3 | 10 days |
| 2 | 15 days |
| 1 | 21 days |

- Each escalation goes **To** the next level and **CC**s every earlier level, so nobody can say they weren't told.
- Severity 4-5 also copy the regulator (MPCB) and the Commissioner from the very first petition.
- The email states the deadline and who is copied, and cites the earlier petitions by date.
- With `AUTO_SEND=1`, escalations are sent without review **only for citizens who ticked the consent box**; everything else waits in `/admin`.
- It never auto-files anything with the tribunal. After the last email level it logs `ready_for_legal` for a human.
- Levels with no verified email are skipped (their draft is marked skipped), never guessed.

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

## Cloudflare version
`worker/` is a free-plan port (Workers + D1 + R2 + Workers AI). See `worker/README.md`.
