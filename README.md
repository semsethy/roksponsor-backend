# RokSponsor backend

FastAPI: business rules, AI (LangGraph + LangChain, Gemini or Claude), three AI agents, a job queue and email notifications.
The frontend is a separate repo (`roksponsor-frontend`); its Vercel project forwards `/api/*` to this backend.

```
Browser ─► roksponsor-frontend (Vercel, static) ── /api/* ──► roksponsor-backend (this repo, Vercel)
                                                                ├─ app/services   business rules: requests, credits, plans, privacy
                                                                ├─ app/graphs     LangGraph steps for each AI feature
                                                                ├─ app/ai/gateway every model call: routing, typed output, logging
                                                                ├─ app/agents     matching · inbox screening · follow-ups
                                                                ├─ app/jobs.py    job queue in Postgres (+ app/worker.py)
                                                                └─ app/services/mail.py      email (Resend)
                                                                        │
                                       Supabase: Postgres · Auth · Storage ◄┘   Gemini / Claude
```

## Deploy on Vercel (do this before the frontend)

### 1. Supabase
1. Create a project in **Southeast Asia (Singapore)**. The Free plan is fine for testing (it pauses after 7 days with no use); use Pro for real users.
2. In the **SQL Editor**, run `database/schema.sql`. You can run it again safely later.
3. Collect four values:
   - **Project URL:** Project Settings → Data API.
   - **Publishable key** (`sb_publishable_…`) and **secret key** (`sb_secret_…`): Project Settings → API Keys.
   - **Connection string:** the **Connect** button → **Direct** tab → **Transaction pooler** (port 6543). Put your database password in it.
4. Optional demo accounts (password `demo1234`): `SUPABASE_URL=… SUPABASE_SERVICE_ROLE_KEY=<secret key> node database/seed/seed.mjs`.
   Before launch, hide them: `update settings set value = 'false' where key = 'demo_accounts';`

### Sign-in: email without a confirmation email, and Google
- **No confirmation email:** Supabase → **Authentication → Sign In / Providers → Email**, turn **Confirm email** off. New accounts are signed in straight away.
- **Google:**
  1. In Google Cloud Console → APIs & Services → Credentials, create an **OAuth client ID** (type: Web application). Under Authorized redirect URIs add `https://<project-ref>.supabase.co/auth/v1/callback`.
  2. In Supabase → **Authentication → Sign In / Providers → Google**, switch it on and paste the Client ID and Client secret.
  3. In Supabase → **Authentication → URL Configuration**, add the website address (e.g. `https://roksponsor.vercel.app`) to **Redirect URLs**.

  A first-time Google user picks organizer or sponsor and names their organization on the "Finish setting up" step (`POST /v1/onboarding`).

### 2. Vercel
1. Push this repo to GitHub. `index.py`, `app/`, `vercel.json` and `requirements.txt` must be at the top of the repo.
2. In Vercel, choose **Add New → Project** and import it. Leave **Root Directory** empty; Vercel finds FastAPI in `index.py`.
3. **Environment Variables** (each is explained in `.env.example`):

   | Name | Value |
   |---|---|
   | `DATABASE_URL` | the Transaction pooler string |
   | `SUPABASE_URL` | Project URL |
   | `SUPABASE_ANON_KEY` | publishable key |
   | `SUPABASE_SERVICE_ROLE_KEY` | secret key |
   | `GEMINI_API_KEY` | from Google AI Studio |
   | `APP_URL` | the frontend's address, once you have it, e.g. `https://roksponsor.vercel.app` |
   | `CRON_SECRET` | any long random string |
   | `DB_POOL_MAX` | `3` |
   | `RESEND_API_KEY`, `MAIL_FROM` | to send emails (see Email below) |
   | `FX_RATES` | optional: rough exchange rates for packages priced in other currencies, e.g. `SGD=1.35,THB=34` (built-in rates are used otherwise) |

4. Deploy, then open `https://<backend>.vercel.app/health`. It should show `"ok": true` and `"database": true`. If `database` is false, check `DATABASE_URL` and redeploy.
5. **Copy the backend address.** The frontend repo needs it in its `vercel.json`.
6. After the frontend is live, set `APP_URL` to the frontend's address and redeploy. Links in the emails point there.

### 3. Email
The owner of a listing or an event gets an email when someone sends them a request, invites them, says they're
interested, agrees, declines or withdraws. Each email shows the sender's Telegram username and email, and a reply goes
straight to the sender.

1. Make a free account at [resend.com](https://resend.com) and verify your domain (Domains → Add).
2. Create an API key and set `RESEND_API_KEY` and `MAIL_FROM` (e.g. `RokSponsor <hello@roksponsor.com>`) in Vercel.
3. Redeploy. Until then, notifications show in the app's bell only.

### Telegram usernames
There's no Telegram bot. People add their Telegram username when they save an event or publish a listing (it's
required), and everyone signed in sees it on that event or listing with the owner's email, next to a "Message on
Telegram" button.

### Background jobs on Vercel
Vercel has no always-on worker. Queued jobs (matching, screening, follow-ups, emails) run:
- every 30 seconds while someone has the app open (the frontend calls `POST /v1/jobs/tick`);
- once a day from the cron in `vercel.json`.

For quicker jobs at any time, make a free job at cron-job.org that calls `https://<backend>.vercel.app/cron/tick` every 5 minutes, with the header `Authorization: Bearer <CRON_SECRET>`.

Later, to move to an always-on server, deploy the same code with `render.yaml` (Render, Singapore) or the `Dockerfile` anywhere. Use the **Session pooler** string there, set `WORKER_IN_API=true` or run `python -m app.worker`, and change the address in the frontend's `vercel.json`.

## Models
| Setting | Default | Used for |
|---|---|---|
| `MODEL_SMART` | gemini-2.5-flash | reading proposals and policies (incl. scanned PDFs), scoring requests, suggesting tiers |
| `MODEL_FAST` | gemini-2.5-flash-lite | reasons, notes, reports, declines, follow-ups, chat |
| `MODEL_EMBED` | gemini-embedding-001 | similarity for matching |

Set `MODEL_SMART=claude-…` with `ANTHROPIC_API_KEY` to use Claude. Every call is logged in `ai_calls` (task, model, time, tokens, errors).

## Run locally
```sh
docker compose up --build                  # Postgres + API + worker → http://localhost:8000/health
```
Or without Docker: `pip install -r requirements.txt`, load `database/test/supabase_stub.sql`, `database/schema.sql` and `database/demo-seed.sql` into Postgres, then
`DATABASE_URL=postgresql://… DEV_AUTH=true WORKER_IN_API=true uvicorn app.main:app --port 8000`.

## Tests
```sh
pip install -r requirements.txt -r requirements-dev.txt
PG_TEST_ADMIN="postgresql://postgres@localhost:5432/postgres" pytest      # 38 tests; needs Postgres and Node
```
The tests cover:
- the AI graphs, against a deliberately imperfect fake model;
- real PDF, Word and scanned files;
- matching rules that agree with the frontend's `fit.js` (a copy is in `tests/frontend_copy`);
- the full request loop on a real Postgres;
- privacy, credits and refunds;
- the bot, the job queue, and all three agents.

## API
Errors are always `{"error": "plain message"}`. The frontend calls these as `/api/...`; the backend accepts both forms.

| | |
|---|---|
| Session and org | `GET/PATCH /v1/me` · `POST /v1/onboarding` · `PATCH /v1/org` · `GET /v1/orgs/{id}` |
| Events and listings | `GET /v1/events/mine`, `/open`, `/{id}` · `POST /v1/events` · `DELETE /v1/events/{id}` (refused while a request is open or agreed) · `GET /v1/listings`, `/mine`, `/{id}` · `PUT /v1/listings/mine` |
| Requests | `GET /v1/requests`, `/{id}`, `/find` · `POST /v1/requests` · `POST /v1/requests/{id}/open · talk · agree · undo-agree · report · decline · reopen · withdraw` (`reopen` undoes "Not a fit" for 7 days) |
| Drafts, invites | `GET/PUT/DELETE /v1/drafts/{event}/{listing}` · `GET /v1/drafts` · `GET/POST /v1/invites` |
| Money | `GET /v1/wallet` · `POST /v1/wallet/buy` · `GET /v1/billing` · `POST /v1/billing/plan` · `GET/PUT /v1/budget` |
| Agents | `GET /v1/suggestions` · `POST /v1/suggestions/{id}` · `GET /v1/approvals` · `POST /v1/approvals/{id}/approve · dismiss` |
| AI | `POST /v1/proposals/process` · `/events/describe` · `/events/rewrite-description` · `/match/listings` · `/match/events` · `/requests/suggest-tiers` · `/requests/score` · `/requests/draft-note` · `/reports/draft` · `/requests/draft-decline` · `/listings/draft-from-policy` · `/listings/interpret-requirement` · `/listings/suggest-criteria` · `/ai/chat` |
| Other | `GET /` · `GET /health` · `GET /config` · `GET /v1/demo-accounts` · `GET /v1/notifications` · `POST /v1/notifications/read` · `GET /v1/changes` · `POST /v1/jobs/tick` · `GET /cron/tick` |

## Before launch
- Payments are still simulated. Connect ABA PayWay, Bakong KHQR or Stripe; its webhook should call `money.add_credits`.
- Turn off the demo accounts, and set `DEMO_BANNER=false`.
- Rotate any key that was ever shared in a chat or a file.
