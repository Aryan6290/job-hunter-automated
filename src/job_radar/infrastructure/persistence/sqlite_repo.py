"""SQLite implementation of JobRepositoryPort (idempotent jobs + outreach history)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from job_radar.domain.models import (
    JobStatus,
    OutreachChannel,
    OutreachMessage,
    OutreachStatus,
    RawJobPosting,
    ScoreBreakdown,
    ScoredJob,
)


class SqliteJobRepository:
    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path))
        self._init_schema()

    def close(self) -> None:
        self._conn.close()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                job_key TEXT PRIMARY KEY,
                company TEXT NOT NULL,
                ats TEXT NOT NULL,
                slug TEXT NOT NULL,
                external_id TEXT NOT NULL,
                title TEXT NOT NULL,
                location TEXT NOT NULL,
                loc_kind TEXT NOT NULL,
                url TEXT NOT NULL,
                yoe_min INTEGER,
                yoe_max INTEGER,
                yoe_raw TEXT,
                score INTEGER NOT NULL,
                matched_skills TEXT,
                tier INTEGER DEFAULT 2,
                status TEXT NOT NULL DEFAULT 'new',
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                updated_at TEXT,
                contact_emails TEXT DEFAULT '',
                channel TEXT DEFAULT 'ats_form',
                jd_snippet TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS outreach_log (
                outreach_key TEXT PRIMARY KEY,
                job_key TEXT NOT NULL,
                recipient_email TEXT NOT NULL,
                company TEXT NOT NULL,
                role TEXT NOT NULL,
                subject TEXT NOT NULL,
                status TEXT NOT NULL,
                detail TEXT DEFAULT '',
                sent_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_outreach_email ON outreach_log(recipient_email);
            CREATE INDEX IF NOT EXISTS idx_jobs_status_score ON jobs(status, score DESC);
            """
        )
        # Forward-compatible column migrations for existing ~/career/jobs.db files
        existing_cols = {r[1] for r in self._conn.execute("PRAGMA table_info(jobs)").fetchall()}
        for col, ddl in (
            ("contact_emails", "TEXT DEFAULT ''"),
            ("channel", "TEXT DEFAULT 'ats_form'"),
            ("jd_snippet", "TEXT DEFAULT ''"),
        ):
            if col not in existing_cols:
                self._conn.execute(f"ALTER TABLE jobs ADD COLUMN {col} {ddl}")
        self._conn.commit()

    def get_existing_keys(self) -> set[str]:
        return {r[0] for r in self._conn.execute("SELECT job_key FROM jobs").fetchall()}

    def touch_seen(self, job_key: str, seen_at: str, updated_at: str) -> None:
        self._conn.execute(
            "UPDATE jobs SET last_seen_at = ?, updated_at = ? WHERE job_key = ?",
            (seen_at, updated_at, job_key),
        )
        self._conn.commit()

    def upsert_scored_job(self, job: ScoredJob) -> bool:
        p = job.posting
        s = job.score
        cur = self._conn.execute(
            """
            INSERT OR IGNORE INTO jobs (
                job_key, company, ats, slug, external_id, title, location, loc_kind,
                url, yoe_min, yoe_max, yoe_raw, score, matched_skills, tier, status,
                first_seen_at, last_seen_at, updated_at, contact_emails, channel, jd_snippet
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                p.job_key,
                p.company,
                p.source,
                p.board_slug,
                p.external_id,
                p.title,
                p.location,
                s.loc_kind,
                p.url,
                s.yoe_min,
                s.yoe_max,
                s.yoe_raw,
                s.total,
                ", ".join(s.matched_skills),
                p.tier,
                job.status.value,
                job.first_seen_at,
                job.last_seen_at,
                p.updated_at,
                ",".join(p.contact_emails),
                p.channel.value,
                p.jd_text[:1000],
            ),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def update_status(self, identifier: str, status: JobStatus) -> int:
        cur = self._conn.execute(
            "UPDATE jobs SET status = ? WHERE job_key = ? OR url = ? OR external_id = ?",
            (status.value, identifier, identifier, identifier),
        )
        self._conn.commit()
        return cur.rowcount

    def list_active_jobs(self, max_yoe: int, min_score: int, limit: int = 100) -> list[ScoredJob]:
        rows = self._conn.execute(
            """
            SELECT job_key, company, ats, slug, external_id, title, location, loc_kind,
                   url, yoe_min, yoe_max, yoe_raw, score, matched_skills, tier, status,
                   first_seen_at, last_seen_at, updated_at, contact_emails, channel, jd_snippet
            FROM jobs
            WHERE status IN ('new', 'queued')
              AND (yoe_min IS NULL OR yoe_min <= ?)
              AND score >= ?
            ORDER BY score DESC, first_seen_at DESC
            LIMIT ?
            """,
            (max_yoe, min_score, limit),
        ).fetchall()
        return [self._row_to_scored_job(r) for r in rows]

    def list_direct_email_jobs(self, min_score: int, limit: int = 50) -> list[ScoredJob]:
        rows = self._conn.execute(
            """
            SELECT job_key, company, ats, slug, external_id, title, location, loc_kind,
                   url, yoe_min, yoe_max, yoe_raw, score, matched_skills, tier, status,
                   first_seen_at, last_seen_at, updated_at, contact_emails, channel, jd_snippet
            FROM jobs
            WHERE status IN ('new', 'queued')
              AND contact_emails != ''
              AND score >= ?
            ORDER BY score DESC, first_seen_at DESC
            LIMIT ?
            """,
            (min_score, limit),
        ).fetchall()
        return [self._row_to_scored_job(r) for r in rows]

    def has_contacted_email(self, recipient_email: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM outreach_log WHERE lower(recipient_email) = ? AND status IN ('sent', 'drafted') LIMIT 1",
            (recipient_email.lower(),),
        ).fetchone()
        return row is not None

    def count_outreach_sent_today(self, today_iso_prefix: str) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) FROM outreach_log WHERE status = 'sent' AND sent_at LIKE ?",
            (f"{today_iso_prefix}%",),
        ).fetchone()
        return int(row[0]) if row else 0

    def record_outreach(
        self,
        msg: OutreachMessage,
        status: OutreachStatus,
        timestamp: str,
        detail: str = "",
    ) -> None:
        self._conn.execute(
            """
            INSERT OR REPLACE INTO outreach_log (
                outreach_key, job_key, recipient_email, company, role, subject, status, detail, sent_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                msg.outreach_key,
                msg.job_key,
                msg.recipient_email.lower(),
                msg.company,
                msg.role,
                msg.subject,
                status.value,
                detail[:300],
                timestamp,
            ),
        )
        self._conn.commit()

    def stats(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for st, cnt in self._conn.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status").fetchall():
            out[f"jobs_{st}"] = int(cnt)
        for st, cnt in self._conn.execute("SELECT status, COUNT(*) FROM outreach_log GROUP BY status").fetchall():
            out[f"outreach_{st}"] = int(cnt)
        return out

    @staticmethod
    def _row_to_scored_job(r: tuple[object, ...]) -> ScoredJob:
        emails = tuple(e for e in str(r[19] or "").split(",") if e)
        skills = tuple(s.strip() for s in str(r[13] or "").split(",") if s.strip())
        ch_raw = str(r[20] or "ats_form")
        channel = OutreachChannel(ch_raw) if ch_raw in OutreachChannel._value2member_map_ else OutreachChannel.ATS_FORM
        posting = RawJobPosting(
            source=str(r[2]),
            board_slug=str(r[3]),
            external_id=str(r[4]),
            company=str(r[1]),
            title=str(r[5]),
            location=str(r[6]),
            url=str(r[8]),
            jd_text=str(r[21] or ""),
            updated_at=str(r[18] or ""),
            tier=int(r[14] or 2),
            contact_emails=emails,
            channel=channel,
        )
        score = ScoreBreakdown(
            total=int(r[12]),
            matched_skills=skills,
            yoe_min=int(r[9]) if r[9] is not None else None,
            yoe_max=int(r[10]) if r[10] is not None else None,
            yoe_raw=str(r[11] or ""),
            loc_kind=str(r[7] or ""),
        )
        st_raw = str(r[15] or "new")
        status = JobStatus(st_raw) if st_raw in JobStatus._value2member_map_ else JobStatus.NEW
        return ScoredJob(
            posting=posting,
            score=score,
            status=status,
            first_seen_at=str(r[16] or ""),
            last_seen_at=str(r[17] or ""),
        )
