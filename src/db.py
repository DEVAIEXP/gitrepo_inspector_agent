import json
import os
from datetime import datetime, timezone

import psycopg2
from psycopg2.extras import DictCursor


def get_connection():
    """Establishes a connection to the shared PostgreSQL database."""
    url = os.getenv("DATABASE_URL")
    if not url:
        raise ValueError("DATABASE_URL not found in environment.")
    return psycopg2.connect(url, cursor_factory=DictCursor)


# RATE LIMITING (The "Brake")
def check_and_update_rate_limit(provider: str, cooldown_seconds: int = 10) -> float:
    """
    Checks if the provider is on cooldown based on DB logs.
    Returns seconds to wait (0.0 if ready).
    Updates timestamp immediately if ready (Optimistic locking).
    """
    conn = get_connection()
    cursor = conn.cursor()

    try:
        # Ensure row exists
        cursor.execute(
            """
            INSERT INTO api_limits (provider, last_used_at) VALUES (%s, '1970-01-01 00:00:00+00')
            ON CONFLICT (provider) DO NOTHING;
        """,
            (provider,),
        )

        cursor.execute("SELECT last_used_at FROM api_limits WHERE provider = %s", (provider,))
        row = cursor.fetchone()
        last_used = row["last_used_at"]

        now = datetime.now(timezone.utc)
        elapsed = (now - last_used).total_seconds()

        wait_time = 0.0
        if elapsed < cooldown_seconds:
            wait_time = cooldown_seconds - elapsed
        else:
            # Update usage time
            cursor.execute("UPDATE api_limits SET last_used_at = %s WHERE provider = %s", (now, provider))
            conn.commit()

        return wait_time

    except Exception as e:
        print(f"Rate limit check error: {e}")
        return 5.0  # Fail-safe wait
    finally:
        cursor.close()
        conn.close()


# TRACING (The "Memory")
def log_trace(run_id: str, event_type: str, message: str, details: dict = None, issue_number: int = None):
    """
    Logs the agent's thought process for the UI.
    """
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(
            """
            INSERT INTO agent_traces (run_id, event_type, message, details, issue_number, created_at)
            VALUES (%s, %s, %s, %s, %s, NOW())
        """,
            (str(run_id), event_type, message, json.dumps(details) if details else None, issue_number),
        )
        conn.commit()
        print(f"[{event_type.upper()}] {message}")
    except Exception as e:
        print(f"Error logging trace: {e}")
    finally:
        conn.close()


# REPORTING (The "Result")
def save_analysis_report(
    repo_url: str,
    issue_number: int,
    provider: str,
    model: str,
    verdict: str,
    body: str,
    thought: str = None,
    action: dict = None,
    priority: str = None,
    duplicate_of: int = None,
):
    """
    Saves the final analysis verdict and proposed action.
    """
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(
            """
            INSERT INTO issue_reports (repo_url, issue_number, llm_provider, llm_model, verdict, analysis_body, thought_process, proposed_action, priority, duplicate_of, updated_at, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), 'pending_approval')
            ON CONFLICT (repo_url, issue_number)
            DO UPDATE SET
                llm_provider = EXCLUDED.llm_provider,
                llm_model = EXCLUDED.llm_model,
                verdict = EXCLUDED.verdict,
                analysis_body = EXCLUDED.analysis_body,
                thought_process = EXCLUDED.thought_process,
                proposed_action = EXCLUDED.proposed_action,
                priority = EXCLUDED.priority,
                duplicate_of = EXCLUDED.duplicate_of,
                status = 'pending_approval',
                updated_at = NOW();
        """,
            (repo_url, issue_number, provider, model, verdict, body, thought, json.dumps(action) if action else None, priority, duplicate_of),
        )
        conn.commit()
    except Exception as e:
        print(f"Error saving report: {e}")
    finally:
        conn.close()


def fetch_issue_metadata(repo_url, issue_number):
    """Used when analyzing a specific issue manually."""
    conn = get_connection()
    cursor = conn.cursor()
    slug = repo_url.replace("https://github.com/", "").strip("/")
    try:
        cursor.execute("SELECT number, title, body FROM items WHERE repo = %s AND number = %s", (slug, issue_number))
        return cursor.fetchone()
    except Exception as e:
        print(f"Error fetching issue metadata: {e}")
        return None
    finally:
        conn.close()


def get_next_issue_to_analyze(repo_url: str):
    """
    Queue Logic: Finds an OPEN issue that:
    1. Has NO report yet.
    OR
    2. Has a report with 'error' verdict (Retry logic).
    """
    conn = get_connection()
    cursor = conn.cursor()

    repo_slug = repo_url.replace("https://github.com/", "").replace("http://github.com/", "").strip("/")

    try:
        cursor.execute(
            """
            SELECT i.number, i.title, i.body
            FROM items i
            LEFT JOIN issue_reports r ON r.repo_url = %s AND i.number = r.issue_number
            WHERE i.repo = %s
              AND i.state = 'open'
              AND i.is_pr = FALSE
              AND (
                  r.id IS NULL
                  OR
                  r.verdict = 'error'
                  OR
                  r.verdict = 'unknown'
              )
            ORDER BY i.created_at DESC
            LIMIT 1
        """,
            (repo_url, repo_slug),
        )

        return cursor.fetchone()
    except Exception as e:
        print(f"Error fetching next issue: {e}")
        return None
    finally:
        conn.close()


def check_sync_needed(repo_url: str, sync_interval_hours: int = 1) -> bool:
    """
    Checks if the repository needs syncing based on the last sync timestamp.
    """
    conn = get_connection()
    cursor = conn.cursor()
    try:
        key = f"sync:{repo_url}"

        cursor.execute("SELECT last_used_at FROM api_limits WHERE provider = %s", (key,))
        row = cursor.fetchone()

        if not row:
            return True

        last_sync = row["last_used_at"]
        now = datetime.now(timezone.utc)
        elapsed_hours = (now - last_sync).total_seconds() / 3600

        return elapsed_hours >= sync_interval_hours

    except Exception as e:
        print(f"Sync check error: {e}")
        return True
    finally:
        conn.close()


def update_sync_timestamp(repo_url: str):
    """Updates the last sync timestamp."""
    conn = get_connection()
    cursor = conn.cursor()
    try:
        key = f"sync:{repo_url}"
        now = datetime.now(timezone.utc)
        cursor.execute(
            """
            INSERT INTO api_limits (provider, last_used_at) VALUES (%s, %s)
            ON CONFLICT (provider) DO UPDATE SET last_used_at = %s
        """,
            (key, now, now),
        )
        conn.commit()
    finally:
        conn.close()


def get_next_repository_for_batch():
    """
    Selects the repository that hasn't been processed for the longest time (LRU).
    Source of Truth: 'items' table (Actual Data).
    """
    conn = get_connection()
    cursor = conn.cursor()
    try:
        # 1. Look at the 'items' table to see which repositories we have data for.
        # 2. Cross-reference with 'api_limits' to see when the last Batch Run occurred.
        # 3. Order by oldest (or NULL if batch has never run).
        query = """
            WITH all_repos AS (
                -- Fonte 1: Repos com dados
                SELECT DISTINCT repo FROM items
                UNION
                -- Fonte 2: Repos registrados no sync (mesmo vazios)
                SELECT replace(provider, 'sync:https://github.com/', '') as repo
                FROM api_limits
                WHERE provider LIKE 'sync:%'
            )
            SELECT
                r.repo,
                b.last_used_at
            FROM all_repos r
            LEFT JOIN api_limits b ON b.provider = 'batch_run:' || r.repo
            ORDER BY b.last_used_at ASC NULLS FIRST
            LIMIT 1
        """
        cursor.execute(query)
        row = cursor.fetchone()

        if row:
            slug = row["repo"]
            # Reconstrói a URL completa (Assumindo GitHub)
            return f"https://github.com/{slug}"

        return None
    except Exception as e:
        print(f"Error selecting next repo: {e}")
        return None
    finally:
        conn.close()


def mark_repository_as_processed(repo_url: str):
    """
    Updates the timestamp for the repository batch run.
    """
    conn = get_connection()
    cursor = conn.cursor()
    try:
        slug = repo_url.replace("https://github.com/", "").strip("/")
        key = f"batch_run:{slug}"
        now = datetime.now(timezone.utc)

        cursor.execute(
            """
            INSERT INTO api_limits (provider, last_used_at) VALUES (%s, %s)
            ON CONFLICT (provider) DO UPDATE SET last_used_at = %s
        """,
            (key, now, now),
        )
        conn.commit()
    finally:
        conn.close()
