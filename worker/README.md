# Anumantra on Cloudflare (Workers + D1 + R2 + Workers AI)

Free-plan friendly port of the Python app. Same routing, deadlines and CC rules (`../data/*.csv` is the source of truth).

## What changed vs the Python app, and why
- **Citizens send from their own inbox.** Free Workers can only email *verified* addresses; emailing arbitrary
  officials needs Workers Paid + your own sending domain. So the app prepares the petition and opens Gmail / the
  mail app prefilled (To, CC, subject, body). The citizen presses Send, then "I've sent it" to start the public clock.
  Bonus: it is truly *their* email, and **we never collect or store citizen emails**.
- **Private manage link.** Filing returns `/manage/<id>?t=<secret>`. Only a hash is stored. Losing the link means
  losing control of the report (we have no email to resend it to), so the page says "bookmark this".
- **Photos** are re-encoded to JPEG in the browser (strips GPS) and the server strips EXIF/XMP/IPTC again before R2.
- **No auto-send yet.** The hourly cron prepares the next level's petition when a deadline passes; the citizen
  (or an admin) sees it on the manage / admin page. True auto-send needs Workers Paid + a sending domain.
- **Photo AI is not wired up.** Triage and drafting use text only (model: `AI_TEXT_MODEL`).

## Deploy
    cd worker && npm install
    npx wrangler login
    npx wrangler d1 create anumantra            # paste database_id into wrangler.toml
    npx wrangler r2 bucket create anumantra-photos
    npx wrangler d1 execute anumantra --remote --file=schema.sql
    npx wrangler secret put ADMIN_TOKEN
    npm run deploy

Local: `npx wrangler d1 execute anumantra --local --file=schema.sql && npm run dev` (Workers AI is not available
locally; the app falls back to keyword triage + a fixed template, and flags low confidence).

## Test
`npm test` (pure logic) and `npm run typecheck`. Edit `../data/*.csv` then `npm run build:data`.

## Free-plan limits to know
100k requests/day, 10 ms CPU per request, D1 5 GB / 100k writes a day, R2 10 GB, 5 cron triggers,
Workers AI 10k Neurons/day. Cloudflare retired many Workers AI models on 2026-11-20: confirm `AI_TEXT_MODEL` is current.
