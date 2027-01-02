"""Command-line interface for Job Radar (`job-radar scan|outreach|mark|stats`)."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from job_radar.application.discover_use_case import (
    GLOBAL_REMOTE_COMPANIES,
    DiscoverUseCase,
    fetch_kalaari_portfolio_names,
)
from job_radar.application.founder_outreach_use_case import FounderOutreachUseCase
from job_radar.application.outreach_use_case import OutreachUseCase
from job_radar.application.report_use_case import ReportRenderer
from job_radar.application.scan_use_case import ScanUseCase
from job_radar.domain.models import JobStatus
from job_radar.domain.ports import JobSourcePort, OutreachPort
from job_radar.infrastructure.config_loader import load_boards, load_dotenv, load_profile, load_vc_boards
from job_radar.infrastructure.http_client import ResilientHttpClient
from job_radar.infrastructure.notifiers.webhook import WebhookNotifier
from job_radar.infrastructure.outreach.eml_draft import EmlDraftAdapter
from job_radar.infrastructure.outreach.smtp_sender import SmtpOutreachAdapter
from job_radar.infrastructure.persistence.sqlite_repo import SqliteJobRepository
from job_radar.infrastructure.sources.ats_boards import build_board_source
from job_radar.infrastructure.sources.founder_discovery import (
    SerperRegionalFintechDiscovery,
    YcFintechFounderDiscovery,
    enrich_leads_concurrent,
)
from job_radar.infrastructure.sources.global_remote import build_global_remote_sources
from job_radar.infrastructure.sources.hackernews import HackerNewsHiringSource
from job_radar.infrastructure.sources.linkedin_guest import LinkedInGuestSource
from job_radar.infrastructure.sources.serper_posts import SerperPostsSource
from job_radar.infrastructure.sources.vc_boards import (
    DEFAULT_VC_BOARDS,
    YCJobsSource,
    build_vc_board_source,
)

DEFAULT_SERPER_QUERIES = [
    (
        "LinkedIn · SDE-2 Backend",
        'site:linkedin.com/posts ("hiring" OR "looking for") ("SDE 2" OR "SDE-2" OR "Backend Engineer") ("Bengaluru" OR "Bangalore") ("Java" OR "Golang" OR "Python")',
    ),
    (
        "LinkedIn · Fintech / Payments",
        'site:linkedin.com/posts ("hiring" OR "openings") ("fintech" OR "payments" OR "UPI" OR "Spring Boot") ("Bengaluru" OR "Bangalore")',
    ),
    (
        "LinkedIn · Founding Engineer",
        'site:linkedin.com/posts ("hiring" OR "looking for") ("Founding Engineer" OR "Founding Backend") ("Bengaluru" OR "Bangalore" OR "Remote India")',
    ),
    (
        "LinkedIn · Solutions / AI",
        'site:linkedin.com/posts ("hiring") ("Solutions Engineer" OR "Forward Deployed" OR "AI Engineer" OR "MCP") ("Bengaluru" OR "Bangalore" OR "Remote India")',
    ),
    (
        "X · Founding & Backend",
        'site:x.com ("hiring") ("Founding Engineer" OR "Backend Engineer" OR "SDE-2") ("Bengaluru" OR "Bangalore" OR "Remote India")',
    ),
]

GLOBAL_REMOTE_SERPER_QUERIES = [
    (
        "LinkedIn · Global Remote USD/GBP/EUR",
        'site:linkedin.com/posts ("hiring" OR "looking for") ("remote worldwide" OR "remote anywhere" OR "global remote" OR "contractor") ("backend" OR "golang" OR "python" OR "java") ("USD" OR "$" OR "EUR" OR "GBP")',
    ),
    (
        "LinkedIn · UAE/Dubai Remote & AED",
        'site:linkedin.com/posts ("hiring") ("Dubai" OR "UAE" OR "AED") ("remote" OR "relocation") ("backend engineer" OR "software engineer" OR "AI engineer")',
    ),
    (
        "X · Global Remote USD & Founding",
        'site:x.com ("hiring") ("remote" AND ("worldwide" OR "anywhere" OR "contractor" OR "async")) ("backend" OR "golang" OR "python" OR "AI engineer")',
    ),
]

DIRECT_EMAIL_SERPER_QUERIES = [
    (
        "LinkedIn · Email SDE-2 Backend BLR",
        'site:linkedin.com/posts ("hiring" OR "looking for") ("SDE 2" OR "SDE-2" OR "Backend Engineer" OR "Software Engineer") ("Bengaluru" OR "Bangalore" OR "Remote") ("send your resume" OR "share your resume" OR "share your cv" OR "drop your resume" OR "email me" OR "careers@" OR "hiring@" OR "talent@")',
    ),
    (
        "LinkedIn · Email Fintech / AI / Founding",
        'site:linkedin.com/posts ("hiring" OR "looking for") ("fintech" OR "payments" OR "founding engineer" OR "AI engineer" OR "MCP") ("Bengaluru" OR "Bangalore" OR "Remote") ("@" OR "email" OR "send your resume" OR "share your cv")',
    ),
    (
        "LinkedIn · Email Global Remote USD/EUR/AED",
        'site:linkedin.com/posts ("hiring" OR "looking for") ("remote worldwide" OR "remote anywhere" OR "contractor" OR "Dubai" OR "USD") ("backend" OR "golang" OR "python" OR "java") ("email" OR "send your resume" OR "hiring@" OR "careers@")',
    ),
    (
        "X · Email Founding & Backend",
        'site:x.com ("hiring" OR "looking for") ("backend" OR "founding engineer" OR "golang" OR "python" OR "AI engineer") ("email" OR "hiring@" OR "founders@" OR "jobs@" OR "send") ("Bengaluru" OR "Bangalore" OR "remote" OR "worldwide")',
    ),
    (
        "Reddit · Email Hiring Backend/AI",
        'site:reddit.com ("hiring" OR "[Hiring]") ("backend" OR "python" OR "golang" OR "java" OR "AI engineer") ("email" OR "send resume" OR "hiring@" OR "careers@") ("remote" OR "Bengaluru" OR "Bangalore" OR "India")',
    ),
]


def _build_sources(
    data_dir: Path,
    http: ResilientHttpClient,
    *,
    include_ats: bool,
    include_vc: bool,
    include_yc: bool,
    include_global_remote: bool,
    include_linkedin: bool,
    include_hn: bool,
    include_posts: bool,
    include_email_posts: bool,
    linkedin_hours: int,
    posts_tbs: str,
    blocked_emails: tuple[str, ...],
) -> list[JobSourcePort]:
    sources: list[JobSourcePort] = []
    if include_ats:
        boards = load_boards(data_dir / "companies.json", data_dir / "extra_ats.json")
        sources.extend(build_board_source(b, http) for b in boards)
    if include_vc:
        vc_boards = load_vc_boards(data_dir / "vc_boards.json") or list(DEFAULT_VC_BOARDS)
        sources.extend(build_vc_board_source(b, http) for b in vc_boards)
    if include_yc:
        sources.append(YCJobsSource(http))
    if include_global_remote:
        sources.extend(build_global_remote_sources(http))
        api_key = os.environ.get("SERPER_API_KEY", "").strip()
        if api_key:
            sources.append(
                SerperPostsSource(
                    http,
                    api_key,
                    GLOBAL_REMOTE_SERPER_QUERIES,
                    tbs=posts_tbs,
                    blocked_emails=blocked_emails,
                )
            )
    if include_linkedin:
        queries = [
            ("Backend Software Engineer OR SDE 2", "Bengaluru, Karnataka, India", None, 2),
            ("Java Spring Boot OR Golang Backend", "Bengaluru, Karnataka, India", None, 1),
            ("Solutions Engineer OR Forward Deployed", "Bengaluru, Karnataka, India", None, 1),
            ("Backend Software Engineer", "India", "2", 2),
        ]
        sources.append(LinkedInGuestSource(http, queries, hours=linkedin_hours))
    if include_hn:
        sources.append(HackerNewsHiringSource(http, blocked_emails=blocked_emails))
    if include_posts or include_email_posts:
        api_key = os.environ.get("SERPER_API_KEY", "").strip()
        if api_key:
            q_list: list[tuple[str, str]] = []
            if include_posts:
                q_list.extend(DEFAULT_SERPER_QUERIES)
            if include_email_posts:
                q_list.extend(DIRECT_EMAIL_SERPER_QUERIES)
            sources.append(
                SerperPostsSource(
                    http,
                    api_key,
                    q_list,
                    tbs=posts_tbs,
                    blocked_emails=blocked_emails,
                )
            )
    return sources


def cmd_scan(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir).expanduser().resolve()
    load_dotenv(data_dir / ".env")
    profile = load_profile(data_dir / "profile.json")
    http = ResilientHttpClient()
    repo = SqliteJobRepository(data_dir / "jobs.db")
    try:
        blocked = profile.outreach.blocked_email_patterns if profile.outreach else ()
        sources = _build_sources(
            data_dir,
            http,
            include_ats=not args.no_ats,
            include_vc=args.vc,
            include_yc=args.yc,
            include_global_remote=args.global_remote,
            include_linkedin=args.linkedin,
            include_hn=args.hn,
            include_posts=args.posts,
            include_email_posts=args.email_posts,
            linkedin_hours=args.linkedin_hours,
            posts_tbs=args.posts_tbs,
            blocked_emails=blocked,
        )
        webhook_url = os.environ.get("NOTIFY_WEBHOOK_URL", "").strip()
        notifier = WebhookNotifier(webhook_url, http) if webhook_url else None
        uc = ScanUseCase(profile, sources, repo, notifier=notifier, max_workers=args.workers)
        summary = uc.execute()
        active = repo.list_active_jobs(profile.max_required_yoe, profile.min_score, limit=100)
        report_path = data_dir / "daily_matches.md"
        ReportRenderer.write_markdown(report_path, summary, active)

        if args.json:
            print(ReportRenderer.to_json(summary))
        else:
            print(
                f"Scanned {summary.sources_ok}/{summary.sources_ok + summary.sources_failed} sources | "
                f"{summary.candidates_inspected} candidates | {len(summary.new_matches)} new matches -> {report_path}"
            )
            for j in summary.new_matches[:20]:
                yoe = f"{j.score.yoe_min}+y" if j.score.yoe_min is not None else "n/a"
                print(f"  [{j.score.total:3d}] {j.posting.company} — {j.posting.title} ({j.posting.location} | {yoe}) -> {j.posting.url}")
    finally:
        repo.close()
    return 0


def cmd_outreach(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir).expanduser().resolve()
    load_dotenv(data_dir / ".env")
    profile = load_profile(data_dir / "profile.json")
    repo = SqliteJobRepository(data_dir / "jobs.db")
    try:
        port: OutreachPort
        if args.mode == "smtp":
            port = SmtpOutreachAdapter(
                host=os.environ.get("SMTP_HOST", "smtp.gmail.com"),
                port=int(os.environ.get("SMTP_PORT", "465")),
                username=os.environ.get("SMTP_USER", profile.email),
                password=os.environ.get("SMTP_PASSWORD", ""),
                sender_name=profile.full_name,
                delay_seconds=args.delay,
            )
        else:
            port = EmlDraftAdapter(
                drafts_dir=data_dir / "outreach_drafts",
                sender_name=profile.full_name,
                sender_email=profile.email,
            )
        uc = OutreachUseCase(profile, repo, port)
        res = uc.execute(dry_run=args.dry_run, limit=args.limit)
        print(
            f"Outreach ({port.name}, dry_run={args.dry_run}): attempted={res.attempted} "
            f"ok={res.sent_or_drafted} skipped_dup={res.skipped_duplicate} "
            f"skipped_cap={res.skipped_cap} failed={res.failed}"
        )
        for line in res.details:
            print(f"  {line}")
    finally:
        repo.close()
    return 0


def cmd_discover(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir).expanduser().resolve()
    profile = load_profile(data_dir / "profile.json")
    http = ResilientHttpClient()
    names: list[str] = []
    if args.names:
        names.extend(n.strip() for n in args.names.split(",") if n.strip())
    if args.names_file:
        names.extend(
            line.strip()
            for line in Path(args.names_file).expanduser().read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        )
    if args.from_kalaari:
        names.extend(fetch_kalaari_portfolio_names(http))
    if args.from_global_remote:
        names.extend(GLOBAL_REMOTE_COMPANIES)
    if not names:
        print("Provide --names 'CompanyA,CompanyB', --names-file, --from-kalaari, or --from-global-remote", file=sys.stderr)
        return 2
    uc = DiscoverUseCase(
        profile,
        http,
        max_workers=args.workers,
        require_location_match=not args.all_locations,
    )
    res = uc.execute(names, data_dir / "companies.json")
    print(
        f"Probed {res.probed_companies} companies | discovered {len(res.discovered_boards)} live boards | "
        f"added {res.added_to_catalog} new (catalog total: {res.total_catalog_size})"
    )
    for b in res.discovered_boards:
        print(f"  + [{b.ats}] {b.name} ({b.slug})")
    return 0


def cmd_founders(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir).expanduser().resolve()
    load_dotenv(data_dir / ".env")
    profile = load_profile(data_dir / "profile.json")
    http = ResilientHttpClient()
    repo = SqliteJobRepository(data_dir / "jobs.db")
    try:
        discovery = YcFintechFounderDiscovery(
            http,
            min_batch_year=args.min_batch_year,
            max_team_size=args.max_team_size,
            limit=args.probe_limit,
        )
        raw_leads = discovery.discover()
        api_key = os.environ.get("SERPER_API_KEY", "").strip()
        if api_key:
            seen_dom = {ld.domain for ld in raw_leads}
            for reg_lead in SerperRegionalFintechDiscovery(http, api_key, limit=18).discover():
                if reg_lead.domain not in seen_dom:
                    seen_dom.add(reg_lead.domain)
                    raw_leads.append(reg_lead)
        enriched = enrich_leads_concurrent(
            raw_leads,
            http,
            allow_inferred_email=args.allow_inferred_email,
        )
        port: OutreachPort
        if args.mode == "smtp":
            port = SmtpOutreachAdapter(
                host=os.environ.get("SMTP_HOST", "smtp.gmail.com"),
                port=int(os.environ.get("SMTP_PORT", "465")),
                username=os.environ.get("SMTP_USER", profile.email),
                password=os.environ.get("SMTP_PASSWORD", ""),
                sender_name=profile.full_name,
                delay_seconds=args.delay,
            )
            default_limit = 5
        else:
            port = EmlDraftAdapter(
                drafts_dir=data_dir / "founder_drafts",
                sender_name=profile.full_name,
                sender_email=profile.email,
            )
            default_limit = 15

        uc = FounderOutreachUseCase(profile, repo, port)
        res = uc.execute(
            enriched,
            queue_md_path=data_dir / "founder_outreach_queue.md",
            dry_run=args.dry_run,
            limit=args.limit or default_limit,
        )
        print(
            f"Founders ({port.name}, dry_run={args.dry_run}): inspected={res.leads_inspected} "
            f"mx_with_email={res.mx_verified_with_email} processed={res.processed} "
            f"skipped_dup={res.skipped_duplicate} skipped_cap={res.skipped_cap} failed={res.failed}"
        )
        if res.queue_markdown_path:
            print(f"Queue report -> {res.queue_markdown_path}")
        for line in res.details:
            print(f"  {line}")
    finally:
        repo.close()
    return 0


def cmd_mark(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir).expanduser().resolve()
    repo = SqliteJobRepository(data_dir / "jobs.db")
    try:
        updated = repo.update_status(args.identifier, JobStatus(args.status))
        print(f"Updated {updated} row(s) to status='{args.status}'.")
    finally:
        repo.close()
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir).expanduser().resolve()
    repo = SqliteJobRepository(data_dir / "jobs.db")
    try:
        for k, v in sorted(repo.stats().items()):
            print(f"{k}: {v}")
    finally:
        repo.close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="job-radar", description="Multi-ATS & Social Hiring-Post Radar")
    parser.add_argument("--data-dir", default=".", help="Directory containing profile.json, companies.json, .env, jobs.db")
    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="Scan enabled ATS, VC portfolio, & hiring-post sources")
    p_scan.add_argument("--no-ats", action="store_true", help="Skip companies.json / extra_ats.json boards")
    p_scan.add_argument("--vc", action="store_true", help="Include VC portfolio boards (Lightspeed, Peak XV, Accel, Bessemer, Sequoia, General Catalyst, Khosla, Kleiner Perkins, 3one4)")
    p_scan.add_argument("--yc", action="store_true", help="Include Y Combinator Jobs (Bengaluru/India/Remote)")
    p_scan.add_argument("--global-remote", action="store_true", help="Include global remote foreign-currency boards (Himalayas, RemoteOK, Remotive, Jobicy, WeWorkRemotely + USD/GBP/EUR/AED posts)")
    p_scan.add_argument("--linkedin", action="store_true", help="Include LinkedIn Public Guest Jobs")
    p_scan.add_argument("--linkedin-hours", type=int, default=36, help="LinkedIn lookback hours")
    p_scan.add_argument("--hn", action="store_true", help="Include latest HN Who is Hiring thread")
    p_scan.add_argument("--posts", action="store_true", help="Include Serper indexed LinkedIn/X hiring posts")
    p_scan.add_argument("--email-posts", action="store_true", help="Include email-intent LinkedIn/X/Reddit hiring posts (extracts recruiter/founder emails from full posts)")
    p_scan.add_argument("--posts-tbs", default="qdr:d", help="Serper time window (qdr:d, qdr:w, qdr:m)")
    p_scan.add_argument("--workers", type=int, default=32, help="Concurrent source workers")
    p_scan.add_argument("--json", action="store_true", help="Print JSON summary to stdout")
    p_scan.set_defaults(func=cmd_scan)

    p_out = sub.add_parser("outreach", help="Draft or send templated emails for direct-email posts")
    p_out.add_argument("--mode", choices=["eml", "smtp"], default="eml", help="Delivery mode: eml drafts (safe) or smtp (auto-send)")
    p_out.add_argument("--dry-run", action="store_true", help="Preview rendered emails without sending/writing")
    p_out.add_argument("--limit", type=int, default=None, help="Override max emails for this run")
    p_out.add_argument("--delay", type=float, default=8.0, help="Seconds between SMTP sends")
    p_out.set_defaults(func=cmd_outreach)

    p_disc = sub.add_parser("discover", help="Probe public ATS boards and append verified companies to companies.json")
    p_disc.add_argument("--names", default="", help="Comma-separated company names to probe")
    p_disc.add_argument("--names-file", default="", help="Text file with one company name per line")
    p_disc.add_argument("--from-kalaari", action="store_true", help="Fetch Kalaari Capital portfolio companies from kalaari.com/portfolio and probe their ATS boards")
    p_disc.add_argument("--from-global-remote", action="store_true", help="Probe 45+ global-first remote companies (USD/EUR/GBP/AED) and add live boards to companies.json")
    p_disc.add_argument("--all-locations", action="store_true", help="Keep boards even if no jobs currently match target_locations")
    p_disc.add_argument("--workers", type=int, default=16, help="Concurrent probe workers")
    p_disc.set_defaults(func=cmd_discover)

    p_fnd = sub.add_parser("founders", help="Discover global high-currency fintech startups and draft/send personalized founder outreach")
    p_fnd.add_argument("--mode", choices=["review", "smtp"], default="review", help="review writes .eml drafts + Markdown queue; smtp auto-sends with strict rate limits")
    p_fnd.add_argument("--dry-run", action="store_true", help="Preview matched founder leads without writing or sending")
    p_fnd.add_argument("--limit", type=int, default=None, help="Max founder emails to draft/send (defaults: 15 review, 5 smtp)")
    p_fnd.add_argument("--probe-limit", type=int, default=35, help="Max startup websites to probe for public emails & MX records")
    p_fnd.add_argument("--min-batch-year", type=int, default=2023, help="Earliest YC batch year to include")
    p_fnd.add_argument("--max-team-size", type=int, default=45, help="Max startup team size")
    p_fnd.add_argument("--delay", type=float, default=45.0, help="Seconds between SMTP sends (default 45s for Gmail deliverability)")
    p_fnd.add_argument("--allow-inferred-email", action="store_true", help="Fallback to founders@<domain> when MX is valid but no public email is on site")
    p_fnd.set_defaults(func=cmd_founders)

    p_mark = sub.add_parser("mark", help="Update a job's tracking status")
    p_mark.add_argument("identifier", help="job_key, URL, or external_id")
    p_mark.add_argument("status", choices=[s.value for s in JobStatus])
    p_mark.set_defaults(func=cmd_mark)

    p_stats = sub.add_parser("stats", help="Print SQLite database counters")
    p_stats.set_defaults(func=cmd_stats)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
