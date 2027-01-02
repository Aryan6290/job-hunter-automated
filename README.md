# Job Radar

Zero-dependency Python CLI for **multi-ATS job discovery, weighted resume-fit scoring, and idempotent templated email outreach** — built with clean **DDD / Hexagonal (Ports & Adapters)** architecture.

> Read-only public API discovery + opt-in templated outreach. No headless browser scraping, no logged-in LinkedIn session hijacking, and zero external runtime dependencies (Python 3.11+ stdlib only).

---

## Architecture

```mermaid
flowchart TD
    CLI["CLI (scan · outreach · discover · mark · stats)"] --> App["Application Use Cases"]
    App --> Domain["Pure Domain Layer (models · policies · scoring · templates · ports)"]
    App --> Sources["JobSourcePort Adapters (ATS Boards · VC Boards: Consider/Getro/YC · LinkedIn Guest · HN · Serper)"]
    App --> Repo["JobRepositoryPort (SQLite jobs + outreach_log)"]
    App --> Outreach["OutreachPort (EmlDraftAdapter · SmtpOutreachAdapter)"]
    App --> Notify["NotifierPort (Discord / Slack Webhook)"]
```

### Design Principles
- **Domain-Driven Design (DDD) & Hexagonal Architecture:** `src/job_radar/domain/` has zero imports from `infrastructure/`, `sqlite3`, `urllib`, or `smtplib`. Policies, scoring, and template rendering are pure, deterministic, and unit-tested in isolation.
- **SOLID & High Cohesion:**
  - Every ATS or hiring-post channel implements `JobSourcePort` (`fetch_postings` + optional `enrich_posting`).
  - Every outreach delivery mechanism implements `OutreachPort` — swap between safe `.eml` drafts and automated SMTP without changing a single line of use-case logic.
  - Shared HTTP retry/backoff and per-host concurrency semaphores live in `ResilientHttpClient` (DRY).
- **Idempotency & Safety First:**
  - `jobs` deduplicates by canonical `job_key` (`source:slug:external_id`) and skips redundant JD enrichment for previously seen postings.
  - `outreach_log` guarantees **you never email the same recruiter/founder twice**, enforces a configurable daily send cap (`max_daily_sends`), strips junk addresses (`noreply@`, `support@`, `example.com`), and supports `--dry-run`.

---

## Quickstart

```bash
# 1. Install (Python 3.11+, zero third-party runtime dependencies)
pip install -e .

# 2. Initialize your private data directory (keep outside git!)
mkdir -p ~/my-job-radar
cp examples/profile.example.json ~/my-job-radar/profile.json
cp examples/companies.starter.json ~/my-job-radar/companies.json
cp examples/vc_boards.starter.json ~/my-job-radar/vc_boards.json
cp .env.example ~/my-job-radar/.env

# 3. Edit ~/my-job-radar/profile.json with your skills, target locations, and email template
```

### Run Commands

```bash
# Discover live Greenhouse / Ashby / Lever / SmartRecruiters boards
job-radar --data-dir ~/my-job-radar discover --names "Stripe,Databricks,Razorpay,CRED,Postman"
job-radar --data-dir ~/my-job-radar discover --from-kalaari
job-radar --data-dir ~/my-job-radar discover --from-global-remote

# Scan ATS + VC boards + Y Combinator + Global Foreign-Currency Remote (USD/GBP/EUR/AED) + LinkedIn + HN + Direct-Email Social Posts
job-radar --data-dir ~/my-job-radar scan --vc --yc --global-remote --linkedin --hn --posts --email-posts

# Preview templated outreach emails without sending or writing
job-radar --data-dir ~/my-job-radar outreach --mode smtp --dry-run

# Safe mode: generate ready-to-open .eml drafts (with PDF attached) + mailto queue
job-radar --data-dir ~/my-job-radar outreach --mode eml

# Automated mode: send templated emails over SMTP (requires SMTP_USER & SMTP_PASSWORD in .env)
job-radar --data-dir ~/my-job-radar outreach --mode smtp --limit 5 --delay 10

# Global high-currency fintech founder outreach (YC fintech discovery + MX validation + personalized bolded HTML drafts)
job-radar --data-dir ~/my-job-radar founders --mode review --limit 15
job-radar --data-dir ~/my-job-radar founders --mode smtp --limit 5 --delay 45

# Update status or inspect SQLite stats
job-radar --data-dir ~/my-job-radar mark <job_key_or_url> submitted
job-radar --data-dir ~/my-job-radar stats
```

---

## Automated Templated Email Outreach

When hiring posts (LinkedIn/X via Serper, HN "Who is hiring?") include a direct recruiter or founder email, `job-radar` extracts clean email addresses, ranks your `highlights` from `profile.json` by keyword relevance to that specific post, and renders your custom template.

### Supported Template Variables
`{{candidate_name}}`, `{{candidate_email}}`, `{{candidate_phone}}`, `{{linkedin_url}}`, `{{location}}`, `{{years_experience}}`, `{{notice_period}}`, `{{company}}`, `{{role}}`, `{{job_location}}`, `{{matched_skills}}`, `{{highlights}}`, `{{source_url}}`

### Gmail SMTP Setup (App Password)
1. Enable **2-Step Verification** on your Google account.
2. Create a dedicated **App Password** (16 characters) at Google Account -> Security -> App passwords.
3. Add credentials to your private `.env` (`chmod 600 .env`):
   ```dotenv
   SMTP_HOST=smtp.gmail.com
   SMTP_PORT=465
   SMTP_USER=you@gmail.com
   SMTP_PASSWORD=xxxx xxxx xxxx xxxx
   ```
4. Always run `--dry-run` first to verify rendered subjects, bodies, and attachment paths.

---

## Project Layout

```text
src/job_radar/
├── domain/          # Pure entities, JobFilterPolicy, WeightedJobScorer, OutreachTemplateRenderer, Ports
├── application/     # ScanUseCase, OutreachUseCase, DiscoverUseCase, ReportRenderer
├── infrastructure/  # ResilientHttpClient, SQLite repo, ATS/Social adapters, SMTP/EML outreach, Webhooks
└── cli/             # `job-radar` CLI entrypoint
tests/               # Fast, offline stdlib unittest suite (zero mocks of domain logic)
examples/            # Starter profile.example.json & companies.starter.json
.github/workflows/   # CI test matrix + optional daily GitHub Actions cron
```

---

## Development & Testing

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Responsible Use & Privacy
- Never commit your private `profile.json`, `.env`, `jobs.db`, or resume PDF to version control.
- Use conservative concurrency and daily email caps (`max_daily_sends <= 10`, `--delay >= 8`) to respect ATS APIs and avoid spam flags.
- `job-radar` intentionally omits automated browser form-filling or CAPTCHA interaction to stay compliant with ATS terms of service.

## License
MIT
