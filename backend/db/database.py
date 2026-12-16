import contextlib
import json
import os
import sqlite3
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from datetime import datetime, timezone

# Where data lives. Set PAPERPILOT_DATA_DIR to a persistent disk path in production (for example a
# Render disk mounted at /var/data); without it the data sits beside the code and is lost whenever an
# ephemeral host redeploys or restarts.
DATA_DIR = Path(os.getenv("PAPERPILOT_DATA_DIR", "").strip() or Path(__file__).resolve().parent.parent)
DB_PATH = DATA_DIR / "paperpilot.db"


@contextlib.contextmanager
def get_db_connection() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(str(DB_PATH), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        if conn.in_transaction:
            conn.commit()
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Creates database schema for users, papers, and structured sections."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with get_db_connection() as conn:
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                firebase_uid TEXT UNIQUE NOT NULL,
                name TEXT,
                email TEXT,
                username TEXT DEFAULT '',
                profile_picture TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_users_firebase_uid ON users(firebase_uid);
            CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);

            CREATE TABLE IF NOT EXISTS guest_sessions (
                id TEXT PRIMARY KEY,
                client_fingerprint TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'initialized',
                allowance_consumed INTEGER NOT NULL DEFAULT 0,
                file_path TEXT NOT NULL DEFAULT '',
                original_filename TEXT NOT NULL DEFAULT '',
                file_hash TEXT NOT NULL DEFAULT '',
                size_bytes INTEGER NOT NULL DEFAULT 0,
                page_count INTEGER NOT NULL DEFAULT 0,
                paper_title TEXT NOT NULL DEFAULT '',
                authors_json TEXT NOT NULL DEFAULT '[]',
                cleaned_text TEXT NOT NULL DEFAULT '',
                original_text TEXT NOT NULL DEFAULT '',
                sections_json TEXT NOT NULL DEFAULT '[]',
                summary_json TEXT,
                migrated_user_id INTEGER,
                migrated_paper_id TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_guest_fingerprint ON guest_sessions(client_fingerprint, expires_at);
            CREATE INDEX IF NOT EXISTS idx_guest_expires ON guest_sessions(expires_at);

            CREATE TABLE IF NOT EXISTS papers (
                id TEXT PRIMARY KEY,
                user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                is_demo INTEGER DEFAULT 0,
                title TEXT NOT NULL,
                authors TEXT,
                year INTEGER DEFAULT 2024,
                venue TEXT DEFAULT 'Preprint',
                doi TEXT,
                category TEXT DEFAULT 'Machine Learning',
                research_area TEXT DEFAULT 'Computer Science',
                tags TEXT,
                abstract TEXT DEFAULT '',
                summary TEXT DEFAULT '',
                methodology TEXT DEFAULT '',
                key_findings TEXT,
                limitations TEXT,
                dataset TEXT DEFAULT 'N/A',
                model TEXT DEFAULT 'N/A',
                status TEXT DEFAULT 'Indexed',
                citations_count INTEGER DEFAULT 0,
                pdf_size TEXT DEFAULT '0 MB',
                added_at TEXT,
                original_text TEXT DEFAULT '',
                cleaned_text TEXT DEFAULT '',
                file_path TEXT,
                original_filename TEXT,
                size_bytes INTEGER,
                page_count INTEGER,
                uploaded_at TEXT,
                content_hash TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_papers_user_id ON papers(user_id);
            CREATE INDEX IF NOT EXISTS idx_papers_is_demo ON papers(is_demo);
            CREATE INDEX IF NOT EXISTS idx_papers_title ON papers(title);
            CREATE INDEX IF NOT EXISTS idx_papers_category ON papers(category);

            CREATE TABLE IF NOT EXISTS paper_sections (
                id TEXT PRIMARY KEY,
                paper_id TEXT NOT NULL,
                section_type TEXT NOT NULL,
                heading TEXT NOT NULL,
                content TEXT NOT NULL,
                page_start INTEGER DEFAULT 1,
                page_end INTEGER DEFAULT 1,
                order_index INTEGER DEFAULT 0,
                FOREIGN KEY (paper_id) REFERENCES papers(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_sections_paper_id ON paper_sections(paper_id);
            CREATE INDEX IF NOT EXISTS idx_sections_type ON paper_sections(section_type);

            -- Research Mentor retrieval index: page-aware chunks with embeddings, per paper.
            CREATE TABLE IF NOT EXISTS paper_chunks (
                id TEXT PRIMARY KEY,
                paper_id TEXT NOT NULL,
                chunk_index INTEGER NOT NULL,
                section TEXT NOT NULL,
                page_start INTEGER NOT NULL,
                page_end INTEGER NOT NULL,
                text TEXT NOT NULL,
                embedding BLOB NOT NULL,
                FOREIGN KEY (paper_id) REFERENCES papers(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_chunks_paper_id ON paper_chunks(paper_id);

            CREATE TABLE IF NOT EXISTS paper_index (
                paper_id TEXT PRIMARY KEY,
                signature TEXT NOT NULL,
                status TEXT NOT NULL,
                chunk_count INTEGER NOT NULL DEFAULT 0,
                detail TEXT,
                FOREIGN KEY (paper_id) REFERENCES papers(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS paper_summaries (
                paper_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                model_version TEXT NOT NULL,
                structured_json TEXT NOT NULL,
                evidence_json TEXT NOT NULL,
                page_count INTEGER NOT NULL DEFAULT 0,
                chunk_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (paper_id) REFERENCES papers(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_summaries_user_id ON paper_summaries(user_id);

            CREATE TABLE IF NOT EXISTS review_jobs (
                id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                mode TEXT NOT NULL,
                topic TEXT NOT NULL DEFAULT '',
                instructions TEXT NOT NULL DEFAULT '',
                paper_ids_json TEXT NOT NULL,
                status TEXT NOT NULL,
                progress INTEGER NOT NULL DEFAULT 0,
                stage TEXT NOT NULL DEFAULT '',
                result_json TEXT,
                citations_json TEXT,
                error TEXT,
                model_version TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_review_jobs_user ON review_jobs(user_id, created_at);

            CREATE TABLE IF NOT EXISTS comparison_jobs (
                id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                objective TEXT NOT NULL DEFAULT '',
                criteria_json TEXT NOT NULL,
                paper_ids_json TEXT NOT NULL,
                status TEXT NOT NULL,
                progress INTEGER NOT NULL DEFAULT 0,
                stage TEXT NOT NULL DEFAULT '',
                result_json TEXT,
                citations_json TEXT,
                error TEXT,
                model_version TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_comparison_jobs_user ON comparison_jobs(user_id, created_at);

            CREATE TABLE IF NOT EXISTS citations (
                id TEXT PRIMARY KEY,
                job_id TEXT NOT NULL,
                job_type TEXT NOT NULL,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                paper_id TEXT NOT NULL,
                ref_label TEXT NOT NULL,
                page_start INTEGER DEFAULT 1,
                page_end INTEGER DEFAULT 1,
                excerpt TEXT NOT NULL DEFAULT '',
                verified INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_citations_job ON citations(job_id);

            CREATE TABLE IF NOT EXISTS model_versions (
                id TEXT PRIMARY KEY,
                task TEXT NOT NULL,
                model_name TEXT NOT NULL,
                provider TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS research_gap_syntheses (
                user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                synthesis TEXT NOT NULL,
                model_version TEXT NOT NULL,
                source_signature TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS research_gap_reports (
                id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title TEXT NOT NULL DEFAULT '',
                objective TEXT NOT NULL DEFAULT '',
                paper_ids_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL,
                stage TEXT NOT NULL DEFAULT '',
                result_json TEXT,
                error TEXT,
                model_version TEXT NOT NULL DEFAULT '',
                source_signature TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                completed_at TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_gap_reports_user ON research_gap_reports(user_id, created_at);

            CREATE TABLE IF NOT EXISTS summary_jobs (
                id TEXT PRIMARY KEY,
                paper_id TEXT NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                status TEXT NOT NULL,
                stage TEXT NOT NULL DEFAULT '',
                error TEXT,
                model_version TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                completed_at TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_summary_jobs_user ON summary_jobs(user_id, created_at);

            CREATE TABLE IF NOT EXISTS chat_sessions (
                id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title TEXT NOT NULL DEFAULT 'New Research Chat',
                paper_ids_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_chat_sessions_user ON chat_sessions(user_id, updated_at);

            CREATE TABLE IF NOT EXISTS chat_messages (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL REFERENCES chat_sessions(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                reply_json TEXT,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_chat_messages_session ON chat_messages(session_id, created_at);
        """
        )
        _add_missing_paper_columns(conn)
        user_cols = {row["name"] for row in conn.execute("PRAGMA table_info(users)")}
        if "username" not in user_cols:
            conn.execute("ALTER TABLE users ADD COLUMN username TEXT DEFAULT ''")
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username_ci ON users(LOWER(username)) "
            "WHERE username IS NOT NULL AND username != ''"
        )
        for tbl in ("review_jobs", "comparison_jobs"):
            t_cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({tbl})")}
            if "title" not in t_cols:
                conn.execute(f"ALTER TABLE {tbl} ADD COLUMN title TEXT DEFAULT ''")
            if "completed_at" not in t_cols:
                conn.execute(f"ALTER TABLE {tbl} ADD COLUMN completed_at TEXT DEFAULT ''")
        chunk_cols = {row["name"] for row in conn.execute("PRAGMA table_info(paper_chunks)")}
        if "location_label" not in chunk_cols:
            conn.execute("ALTER TABLE paper_chunks ADD COLUMN location_label TEXT NOT NULL DEFAULT ''")
        if "location_type" not in chunk_cols:
            conn.execute("ALTER TABLE paper_chunks ADD COLUMN location_type TEXT NOT NULL DEFAULT 'pdf_page'")
        guest_cols = {row["name"] for row in conn.execute("PRAGMA table_info(guest_sessions)")}
        if "file_type" not in guest_cols:
            conn.execute("ALTER TABLE guest_sessions ADD COLUMN file_type TEXT NOT NULL DEFAULT 'pdf'")
        existing_gap_cols = {row["name"] for row in conn.execute("PRAGMA table_info(research_gap_syntheses)")}
        if "source_signature" not in existing_gap_cols:
            conn.execute("ALTER TABLE research_gap_syntheses ADD COLUMN source_signature TEXT NOT NULL DEFAULT ''")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_papers_user_hash ON papers(user_id, content_hash)")
        _backfill_missing_content_hashes(conn)
        _seed_model_versions(conn)
        conn.commit()


# Columns added after the first release; applied in place so existing databases
# (and the rows in them) are preserved.
_UPLOAD_COLUMNS = {
    "original_filename": "TEXT",
    "size_bytes": "INTEGER",
    "page_count": "INTEGER",
    "uploaded_at": "TEXT",
    "content_hash": "TEXT",
    "processing_error": "TEXT DEFAULT ''",
    "processed_hash": "TEXT DEFAULT ''",
    "file_type": "TEXT DEFAULT 'pdf'",
    "mime_type": "TEXT DEFAULT 'application/pdf'",
    "unit_label": "TEXT DEFAULT 'pages'",
    "units_json": "TEXT DEFAULT '[]'",
    "tables_json": "TEXT DEFAULT '[]'",
    "doc_stats_json": "TEXT DEFAULT '{}'",
}


def _seed_model_versions(conn: sqlite3.Connection) -> None:
    now = datetime.now(timezone.utc).isoformat()
    entries = [
        ("pdf-pymupdf", "pdf_extraction", "PyMuPDF", "local", "Page-aware PDF text & block extraction", now),
        ("embed-minilm", "embeddings", "sentence-transformers/all-MiniLM-L6-v2", "local", "Semantic retrieval over paper chunks", now),
        ("lora-qwen-0.5b", "research_generation", "Qwen/Qwen2.5-0.5B-Instruct + PaperPilot LoRA", "local", "Primary engine for summarization, literature review, comparative analysis & research gaps", now),
        ("gemini-mentor", "research_mentor_chat", os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"), "google-genai", "Conversational Research Mentor grounded exclusively on uploaded paper chunks", now),
    ]
    conn.executemany(
        "INSERT OR REPLACE INTO model_versions (id, task, model_name, provider, notes, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        entries,
    )


def _add_missing_paper_columns(conn: sqlite3.Connection) -> None:
    existing = {row["name"] for row in conn.execute("PRAGMA table_info(papers)")}
    for column, col_type in _UPLOAD_COLUMNS.items():
        if column not in existing:
            conn.execute(f"ALTER TABLE papers ADD COLUMN {column} {col_type}")


def _sha256_file(path: Path) -> Optional[str]:
    import hashlib

    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _backfill_missing_content_hashes(conn: sqlite3.Connection) -> None:
    """Populate content_hash non-destructively for existing owned PDFs that predate hashing."""
    rows = conn.execute(
        "SELECT id, file_path FROM papers WHERE (is_demo = 0 OR is_demo IS NULL) AND (content_hash IS NULL OR content_hash = '') AND file_path IS NOT NULL AND file_path != ''"
    ).fetchall()
    for row in rows:
        try:
            digest = _sha256_file(Path(row["file_path"]))
            if digest:
                conn.execute("UPDATE papers SET content_hash = ? WHERE id = ?", (digest, row["id"]))
        except OSError:
            continue


# ==========================================
# User Management Helpers
# ==========================================

def get_or_create_user(
    firebase_uid: str,
    name: Optional[str] = None,
    email: Optional[str] = None,
    profile_picture: Optional[str] = None
) -> Dict[str, Any]:
    """Finds an existing user by Firebase UID, or creates a new application user."""
    now = datetime.now(timezone.utc).isoformat()
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM users WHERE firebase_uid = ?", (firebase_uid,)).fetchone()
        if row:
            # Update user profile if newer information is provided
            conn.execute(
                """
                UPDATE users
                SET name = COALESCE(?, name),
                    email = COALESCE(?, email),
                    profile_picture = COALESCE(?, profile_picture),
                    updated_at = ?
                WHERE firebase_uid = ?
                """,
                (name, email, profile_picture, now, firebase_uid)
            )
            conn.commit()
            updated_row = conn.execute("SELECT * FROM users WHERE firebase_uid = ?", (firebase_uid,)).fetchone()
            return dict(updated_row)

        cursor = conn.execute(
            """
            INSERT INTO users (firebase_uid, name, email, profile_picture, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (firebase_uid, name or "Researcher", email or "", profile_picture or "", now, now)
        )
        conn.commit()
        new_row = conn.execute("SELECT * FROM users WHERE id = ?", (cursor.lastrowid,)).fetchone()
        return dict(new_row)


def get_user_by_firebase_uid(firebase_uid: str) -> Optional[Dict[str, Any]]:
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM users WHERE firebase_uid = ?", (firebase_uid,)).fetchone()
        return dict(row) if row else None


def get_user_by_id(user_id: int) -> Optional[Dict[str, Any]]:
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return dict(row) if row else None


def is_username_available(username: str, exclude_user_id: Optional[int] = None) -> bool:
    clean = (username or "").strip().lower()
    if not clean:
        return False
    with get_db_connection() as conn:
        if exclude_user_id is not None:
            row = conn.execute(
                "SELECT id FROM users WHERE LOWER(username) = ? AND id != ?",
                (clean, exclude_user_id),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT id FROM users WHERE LOWER(username) = ?",
                (clean,),
            ).fetchone()
        return row is None


def set_user_profile_username(user_id: int, name: Optional[str], username: Optional[str]) -> Dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    clean_username = (username or "").strip()
    clean_name = (name or "").strip() or None
    with get_db_connection() as conn:
        if clean_username:
            taken = conn.execute(
                "SELECT id FROM users WHERE LOWER(username) = ? AND id != ?",
                (clean_username.lower(), user_id),
            ).fetchone()
            if taken:
                raise ValueError("This username is already taken.")
        conn.execute(
            """
            UPDATE users
            SET name = COALESCE(?, name),
                username = CASE WHEN ? != '' THEN ? ELSE username END,
                updated_at = ?
            WHERE id = ?
            """,
            (clean_name, clean_username, clean_username, now, user_id),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return dict(row)


def get_user_email_by_username(username: str) -> Optional[str]:
    """Server-internal lookup for username+password authentication verification."""
    clean = (username or "").strip().lower()
    if not clean:
        return None
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT email FROM users WHERE LOWER(username) = ?",
            (clean,),
        ).fetchone()
        if not row:
            return None
        email = (row["email"] or "").strip()
        return email or None


# ==========================================
# Paper Management & Ownership
# ==========================================

def save_paper(
    paper_data: Dict[str, Any],
    sections: List[Dict[str, Any]],
    user_id: Optional[int] = None,
    is_demo: Optional[bool] = None
) -> Dict[str, Any]:
    """Inserts or replaces a paper along with its structured sections and ownership."""
    demo_flag = 1 if (is_demo if is_demo is not None else (user_id is None)) else 0

    with get_db_connection() as conn:
        authors_json = json.dumps(paper_data.get("authors", []))
        tags_json = json.dumps(paper_data.get("tags", []))
        findings_json = json.dumps(paper_data.get("keyFindings", []))
        limitations_json = json.dumps(paper_data.get("limitations", []))
        units_json = json.dumps(paper_data.get("units", []))
        tables_json = json.dumps(paper_data.get("tables", []))
        doc_stats_json = json.dumps(paper_data.get("structuredStats", {}))

        conn.execute(
            """
            INSERT INTO papers (
                id, user_id, is_demo, title, authors, year, venue, doi, category, research_area,
                tags, abstract, summary, methodology, key_findings, limitations,
                dataset, model, status, citations_count, pdf_size, added_at,
                original_text, cleaned_text, file_path,
                original_filename, size_bytes, page_count, uploaded_at, content_hash,
                file_type, mime_type, unit_label, units_json, tables_json, doc_stats_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                user_id = COALESCE(excluded.user_id, papers.user_id),
                is_demo = excluded.is_demo,
                title = excluded.title,
                authors = excluded.authors,
                year = excluded.year,
                venue = excluded.venue,
                doi = COALESCE(excluded.doi, papers.doi),
                category = excluded.category,
                research_area = excluded.research_area,
                tags = excluded.tags,
                abstract = excluded.abstract,
                summary = excluded.summary,
                methodology = excluded.methodology,
                key_findings = excluded.key_findings,
                limitations = excluded.limitations,
                dataset = excluded.dataset,
                model = excluded.model,
                status = excluded.status,
                citations_count = excluded.citations_count,
                pdf_size = excluded.pdf_size,
                added_at = CASE WHEN excluded.added_at != '' THEN excluded.added_at ELSE papers.added_at END,
                original_text = CASE WHEN excluded.original_text != '' THEN excluded.original_text ELSE papers.original_text END,
                cleaned_text = CASE WHEN excluded.cleaned_text != '' THEN excluded.cleaned_text ELSE papers.cleaned_text END,
                file_path = CASE WHEN excluded.file_path != '' THEN excluded.file_path ELSE papers.file_path END,
                original_filename = COALESCE(excluded.original_filename, papers.original_filename),
                size_bytes = COALESCE(excluded.size_bytes, papers.size_bytes),
                page_count = COALESCE(excluded.page_count, papers.page_count),
                uploaded_at = COALESCE(excluded.uploaded_at, papers.uploaded_at),
                content_hash = COALESCE(excluded.content_hash, papers.content_hash),
                file_type = COALESCE(excluded.file_type, papers.file_type),
                mime_type = COALESCE(excluded.mime_type, papers.mime_type),
                unit_label = COALESCE(excluded.unit_label, papers.unit_label),
                units_json = CASE WHEN excluded.units_json != '[]' THEN excluded.units_json ELSE papers.units_json END,
                tables_json = CASE WHEN excluded.tables_json != '[]' THEN excluded.tables_json ELSE papers.tables_json END,
                doc_stats_json = CASE WHEN excluded.doc_stats_json != '{}' THEN excluded.doc_stats_json ELSE papers.doc_stats_json END
        """,
            (
                paper_data["id"],
                user_id,
                demo_flag,
                paper_data.get("title", "Untitled Document"),
                authors_json,
                paper_data.get("year", 2024),
                paper_data.get("venue", "Preprint"),
                paper_data.get("doi"),
                paper_data.get("category", "General"),
                paper_data.get("researchArea", "Science"),
                tags_json,
                paper_data.get("abstract", ""),
                paper_data.get("summary", ""),
                paper_data.get("methodology", ""),
                findings_json,
                limitations_json,
                paper_data.get("dataset", "N/A"),
                paper_data.get("model", "N/A"),
                paper_data.get("status", "Uploaded"),
                paper_data.get("citationsCount", 0),
                paper_data.get("pdfSize", "0 MB"),
                paper_data.get("addedAt", ""),
                paper_data.get("original_text", ""),
                paper_data.get("cleaned_text", ""),
                paper_data.get("file_path", ""),
                paper_data.get("originalFilename"),
                paper_data.get("sizeBytes"),
                paper_data.get("pageCount"),
                paper_data.get("uploadedAt"),
                paper_data.get("contentHash"),
                paper_data.get("fileType", "pdf"),
                paper_data.get("mimeType", "application/pdf"),
                paper_data.get("unitLabel", "pages"),
                units_json,
                tables_json,
                doc_stats_json,
            ),
        )

        # Remove existing sections for this paper before re-adding
        conn.execute("DELETE FROM paper_sections WHERE paper_id = ?", (paper_data["id"],))

        # Insert structured sections
        for idx, sec in enumerate(sections):
            conn.execute(
                """
                INSERT INTO paper_sections (
                    id, paper_id, section_type, heading, content, page_start, page_end, order_index
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
                (
                    sec.get("id", f"{paper_data['id']}-sec-{idx}"),
                    paper_data["id"],
                    sec.get("section_type", "other"),
                    sec.get("heading", "Untitled Section"),
                    sec.get("content", ""),
                    sec.get("page_start", 1),
                    sec.get("page_end", 1),
                    idx,
                ),
            )

        conn.commit()

    return get_paper(paper_data["id"], user_id=user_id)  # type: ignore


def _fetch_sections_by_paper_id(paper_id: str) -> List[Dict[str, Any]]:
    """Fetches raw structured sections for a paper from the database."""
    with get_db_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM paper_sections WHERE paper_id = ? ORDER BY order_index ASC",
            (paper_id,),
        ).fetchall()
        return [
            {
                "id": r["id"],
                "paper_id": r["paper_id"],
                "section_type": r["section_type"],
                "heading": r["heading"],
                "content": r["content"],
                "page_start": r["page_start"],
                "page_end": r["page_end"],
            }
            for r in rows
        ]


def _row_to_paper_dict(row: sqlite3.Row, include_sections: bool = False) -> Dict[str, Any]:
    data = dict(row)
    paper = {
        "id": data["id"],
        "userId": data.get("user_id"),
        "is_demo": bool(data.get("is_demo", 0)),
        "title": data["title"],
        "authors": json.loads(data["authors"]) if data.get("authors") else [],
        "year": data["year"],
        "venue": data["venue"],
        "doi": data.get("doi"),
        "category": data["category"],
        "researchArea": data["research_area"],
        "tags": json.loads(data["tags"]) if data.get("tags") else [],
        "abstract": data["abstract"],
        "summary": data["summary"],
        "methodology": data["methodology"],
        "keyFindings": json.loads(data["key_findings"]) if data.get("key_findings") else [],
        "limitations": json.loads(data["limitations"]) if data.get("limitations") else [],
        "dataset": data["dataset"],
        "model": data["model"],
        "status": data["status"],
        "citationsCount": data["citations_count"],
        "pdfSize": data["pdf_size"],
        "addedAt": data["added_at"],
        "original_text": data.get("original_text", ""),
        "cleaned_text": data.get("cleaned_text", ""),
        "originalFilename": data.get("original_filename"),
        "sizeBytes": data.get("size_bytes"),
        "pageCount": data.get("page_count"),
        "uploadedAt": data.get("uploaded_at"),
        "contentHash": data.get("content_hash"),
        "processingError": data.get("processing_error") or "",
        "processedHash": data.get("processed_hash") or "",
        "fileType": (data.get("file_type") or "pdf").lower(),
        "mimeType": data.get("mime_type") or "application/pdf",
        "unitLabel": data.get("unit_label") or "pages",
    }

    if include_sections:
        paper["sections"] = _fetch_sections_by_paper_id(data["id"])
        try:
            paper["units"] = json.loads(data.get("units_json") or "[]")
        except Exception:
            paper["units"] = []
        try:
            paper["tables"] = json.loads(data.get("tables_json") or "[]")
        except Exception:
            paper["tables"] = []
        try:
            paper["structuredStats"] = json.loads(data.get("doc_stats_json") or "{}")
        except Exception:
            paper["structuredStats"] = {}

    return paper


_LIST_PAPER_COLUMNS = (
    "id, user_id, is_demo, title, authors, year, venue, doi, category, research_area, "
    "tags, abstract, summary, methodology, key_findings, limitations, dataset, model, "
    "status, citations_count, pdf_size, added_at, original_filename, size_bytes, "
    "page_count, uploaded_at, content_hash, processing_error, processed_hash, "
    "file_type, mime_type, unit_label"
)


def get_all_papers(
    user_id: Optional[int] = None,
    include_demo: bool = False,
    search: Optional[str] = None,
    category: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Fetches papers with strict user ownership isolation.
    Omits heavy original_text/cleaned_text blobs from list queries for fast payload delivery.
    - If user_id is provided and include_demo is False: returns only papers owned by that user.
    - If user_id is provided and include_demo is True: returns user's papers + public demo papers.
    - If user_id is None and include_demo is True: returns only public demo benchmark papers.
    """
    params: List[Any] = []

    if user_id is not None:
        if include_demo:
            where_clauses = ["(user_id = ? OR is_demo = 1)"]
            params.append(user_id)
        else:
            where_clauses = ["user_id = ? AND (is_demo = 0 OR is_demo IS NULL)"]
            params.append(user_id)
    elif include_demo:
        where_clauses = ["is_demo = 1"]
    else:
        return []

    if category and category != "All":
        where_clauses.append("category = ?")
        params.append(category)

    if search:
        where_clauses.append("(title LIKE ? OR abstract LIKE ? OR authors LIKE ?)")
        term = f"%{search}%"
        params.extend([term, term, term])

    query = f"SELECT {_LIST_PAPER_COLUMNS} FROM papers WHERE {' AND '.join(where_clauses)} ORDER BY is_demo ASC, id ASC"

    with get_db_connection() as conn:
        rows = conn.execute(query, params).fetchall()
        return [_row_to_paper_dict(r) for r in rows]


def get_owned_papers_with_paths(user_id: int, requested_ids: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """Single-query lookup of owned non-demo papers that have a stored PDF file path."""
    with get_db_connection() as conn:
        if requested_ids is not None:
            if not requested_ids:
                return []
            placeholders = ",".join("?" for _ in requested_ids)
            rows = conn.execute(
                f"SELECT id, title, file_path, COALESCE(file_type, 'pdf') AS file_type, original_filename FROM papers "
                f"WHERE user_id = ? AND (is_demo = 0 OR is_demo IS NULL) AND file_path IS NOT NULL AND file_path != '' "
                f"AND id IN ({placeholders}) ORDER BY id ASC",
                [user_id, *requested_ids],
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, title, file_path, COALESCE(file_type, 'pdf') AS file_type, original_filename FROM papers "
                "WHERE user_id = ? AND (is_demo = 0 OR is_demo IS NULL) AND file_path IS NOT NULL AND file_path != '' "
                "ORDER BY id ASC",
                (user_id,),
            ).fetchall()
    return [
        {
            "id": r["id"],
            "title": r["title"] or "Untitled paper",
            "path": r["file_path"],
            "fileType": (r["file_type"] or "pdf").lower(),
            "originalFilename": r["original_filename"] or r["title"] or "document",
        }
        for r in rows
    ]


def get_paper(
    paper_id: str,
    user_id: Optional[int] = None,
    include_sections: bool = True
) -> Optional[Dict[str, Any]]:
    """
    Fetches a single paper by ID enforcing ownership security.
    Returns paper only if:
    - It is a public demo paper (is_demo = 1), OR
    - It belongs to the authenticated user (user_id == paper.user_id).
    Otherwise returns None (preventing existence leak).
    """
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM papers WHERE id = ?", (paper_id,)).fetchone()
        if not row:
            return None

        # Check access permission
        is_demo = bool(row["is_demo"])
        paper_user_id = row["user_id"]

        if is_demo:
            return _row_to_paper_dict(row, include_sections=include_sections)

        if user_id is not None and paper_user_id == user_id:
            return _row_to_paper_dict(row, include_sections=include_sections)

        # Access denied -> return None (results in 404)
        return None


def get_paper_sections(paper_id: str, user_id: Optional[int] = None) -> List[Dict[str, Any]]:
    """Fetches structured sections for a paper with ownership check."""
    paper = get_paper(paper_id, user_id=user_id, include_sections=False)
    if not paper:
        return []
    return _fetch_sections_by_paper_id(paper_id)


def delete_paper(paper_id: str, user_id: Optional[int] = None) -> bool:
    """
    Deletes paper and cascade-deletes its sections.
    Only allows deletion if the paper belongs to user_id and is not a demo paper.
    """
    if user_id is None:
        return False

    with get_db_connection() as conn:
        cursor = conn.execute(
            "DELETE FROM papers WHERE id = ? AND user_id = ? AND (is_demo = 0 OR is_demo IS NULL)",
            (paper_id, user_id),
        )
        conn.commit()
        return cursor.rowcount > 0


def get_owned_file_path(paper_id: str, user_id: int) -> Optional[str]:
    """Returns the stored PDF path for a paper owned by user_id (never for demo papers)."""
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT file_path FROM papers WHERE id = ? AND user_id = ? AND (is_demo = 0 OR is_demo IS NULL)",
            (paper_id, user_id),
        ).fetchone()
        return row["file_path"] if row and row["file_path"] else None


def get_user_stats(user_id: Optional[int] = None) -> Dict[str, Any]:
    """
    Real library counts straight from the database.
    - personalPapers: papers owned by user_id (always 0 when unauthenticated).
    - demoPapers: public benchmark papers, reported separately and never added to personal counts.
    """
    with get_db_connection() as conn:
        if user_id is not None:
            personal = conn.execute(
                "SELECT COUNT(*) FROM papers WHERE user_id = ? AND (is_demo = 0 OR is_demo IS NULL)",
                (user_id,),
            ).fetchone()[0]
            processed = conn.execute(
                "SELECT COUNT(*) FROM papers WHERE user_id = ? AND (is_demo = 0 OR is_demo IS NULL) AND status IN ('Indexed', 'Analyzed', 'Summary generated', 'Extracted')",
                (user_id,),
            ).fetchone()[0]
            summaries = conn.execute(
                "SELECT COUNT(*) FROM paper_summaries WHERE user_id = ?",
                (user_id,),
            ).fetchone()[0]
            reviews = conn.execute(
                "SELECT COUNT(*) FROM review_jobs WHERE user_id = ? AND status = 'completed'",
                (user_id,),
            ).fetchone()[0]
            comparisons = conn.execute(
                "SELECT COUNT(*) FROM comparison_jobs WHERE user_id = ? AND status = 'completed'",
                (user_id,),
            ).fetchone()[0]

            recent_rows = conn.execute(
                """
                SELECT 'paper' AS kind, id, title AS label, status, COALESCE(uploaded_at, added_at) AS ts
                FROM papers WHERE user_id = ? AND (is_demo = 0 OR is_demo IS NULL)
                UNION ALL
                SELECT 'summary' AS kind, ps.paper_id AS id, COALESCE(p.title, ps.paper_id) AS label, 'completed' AS status, ps.updated_at AS ts
                FROM paper_summaries ps LEFT JOIN papers p ON p.id = ps.paper_id
                WHERE ps.user_id = ?
                UNION ALL
                SELECT 'review' AS kind, id, CASE WHEN topic != '' THEN topic ELSE 'Literature Review' END AS label, status, updated_at AS ts
                FROM review_jobs WHERE user_id = ?
                UNION ALL
                SELECT 'comparison' AS kind, id, CASE WHEN objective != '' THEN objective ELSE 'Comparative Analysis' END AS label, status, updated_at AS ts
                FROM comparison_jobs WHERE user_id = ?
                ORDER BY ts DESC LIMIT 8
                """,
                (user_id, user_id, user_id, user_id),
            ).fetchall()
            recent_activity = [dict(r) for r in recent_rows]
        else:
            personal = 0
            processed = 0
            summaries = 0
            reviews = 0
            comparisons = 0
            recent_activity = []
        demo = conn.execute("SELECT COUNT(*) FROM papers WHERE is_demo = 1").fetchone()[0]

    return {
        "personalPapers": personal,
        "demoPapers": demo,
        "processedPapers": processed,
        "summariesGenerated": summaries,
        "reviewsCreated": reviews,
        "comparisonsCreated": comparisons,
        "recentActivity": recent_activity,
    }


def find_paper_by_hash(user_id: int, content_hash: str) -> Optional[Dict[str, Any]]:
    if not content_hash:
        return None
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT * FROM papers
            WHERE user_id = ? AND content_hash = ? AND (is_demo = 0 OR is_demo IS NULL)
            ORDER BY COALESCE(uploaded_at, added_at) DESC, id ASC
            """,
            (user_id, content_hash),
        ).fetchall()
        if not rows:
            return None
        # Prefer a matching record whose physical PDF file actually exists on disk.
        for row in rows:
            fp = row["file_path"]
            if fp and Path(fp).is_file():
                result = _row_to_paper_dict(row)
                result["file_path"] = fp
                return result
        first = _row_to_paper_dict(rows[0])
        first["file_path"] = rows[0]["file_path"] or ""
        return first


def update_paper_storage_metadata(
    paper_id: str,
    user_id: int,
    *,
    file_path: str,
    size_bytes: int,
    page_count: int,
    pdf_size: str,
    content_hash: str,
) -> Optional[Dict[str, Any]]:
    """Heals storage path & metadata on an existing owned paper without altering ownership."""
    with get_db_connection() as conn:
        cursor = conn.execute(
            """
            UPDATE papers
            SET file_path = ?, size_bytes = ?, page_count = ?, pdf_size = ?, content_hash = ?
            WHERE id = ? AND user_id = ? AND (is_demo = 0 OR is_demo IS NULL)
            """,
            (file_path, size_bytes, page_count, pdf_size, content_hash, paper_id, user_id),
        )
        conn.commit()
        if cursor.rowcount == 0:
            return None
    return get_paper(paper_id, user_id=user_id, include_sections=False)


def list_user_file_paths(user_id: int) -> List[str]:
    with get_db_connection() as conn:
        rows = conn.execute(
            "SELECT file_path FROM papers WHERE user_id = ? AND (is_demo = 0 OR is_demo IS NULL) AND file_path IS NOT NULL",
            (user_id,),
        ).fetchall()
        return [r["file_path"] for r in rows if r["file_path"]]


def save_paper_summary(
    paper_id: str,
    user_id: int,
    model_version: str,
    structured: Dict[str, Any],
    evidence: Dict[str, Any],
    page_count: int,
    chunk_count: int,
) -> Dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    with get_db_connection() as conn:
        existing = conn.execute("SELECT created_at FROM paper_summaries WHERE paper_id = ?", (paper_id,)).fetchone()
        created_at = existing["created_at"] if existing else now
        conn.execute(
            """
            INSERT OR REPLACE INTO paper_summaries
            (paper_id, user_id, model_version, structured_json, evidence_json, page_count, chunk_count, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                paper_id,
                user_id,
                model_version,
                json.dumps(structured),
                json.dumps(evidence),
                page_count,
                chunk_count,
                created_at,
                now,
            ),
        )
        conn.commit()
    return get_paper_summary(paper_id, user_id)  # type: ignore


def get_paper_summary(paper_id: str, user_id: int) -> Optional[Dict[str, Any]]:
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT * FROM paper_summaries WHERE paper_id = ? AND user_id = ?",
            (paper_id, user_id),
        ).fetchone()
        if not row:
            return None
        return {
            "paperId": row["paper_id"],
            "model": row["model_version"],
            "structured": json.loads(row["structured_json"]),
            "evidence": json.loads(row["evidence_json"]),
            "pageCount": row["page_count"],
            "chunkCount": row["chunk_count"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }


def list_paper_summaries(user_id: int) -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM paper_summaries WHERE user_id = ? ORDER BY updated_at DESC",
            (user_id,),
        ).fetchall()
        return [
            {
                "paperId": r["paper_id"],
                "model": r["model_version"],
                "structured": json.loads(r["structured_json"]),
                "evidence": json.loads(r["evidence_json"]),
                "pageCount": r["page_count"],
                "chunkCount": r["chunk_count"],
                "createdAt": r["created_at"],
                "updatedAt": r["updated_at"],
            }
            for r in rows
        ]


def create_review_job(
    job_id: str,
    user_id: int,
    mode: str,
    topic: str,
    instructions: str,
    paper_ids: List[str],
    model_version: str = "",
) -> Dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    with get_db_connection() as conn:
        conn.execute(
            """
            INSERT INTO review_jobs
            (id, user_id, mode, topic, instructions, paper_ids_json, status, progress, stage, model_version, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 'queued', 5, 'Queued', ?, ?, ?)
            """,
            (job_id, user_id, mode, topic, instructions, json.dumps(paper_ids), model_version, now, now),
        )
        conn.commit()
    return get_review_job(job_id, user_id)  # type: ignore


def update_review_job(
    job_id: str,
    *,
    status: Optional[str] = None,
    progress: Optional[int] = None,
    stage: Optional[str] = None,
    result: Optional[Dict[str, Any]] = None,
    citations: Optional[List[Dict[str, Any]]] = None,
    error: Optional[str] = None,
    model_version: Optional[str] = None,
) -> None:
    fields: List[str] = ["updated_at = ?"]
    params: List[Any] = [datetime.now(timezone.utc).isoformat()]
    if status is not None:
        fields.append("status = ?")
        params.append(status)
    if progress is not None:
        fields.append("progress = ?")
        params.append(progress)
    if stage is not None:
        fields.append("stage = ?")
        params.append(stage)
    if result is not None:
        fields.append("result_json = ?")
        params.append(json.dumps(result))
    if citations is not None:
        fields.append("citations_json = ?")
        params.append(json.dumps(citations))
    if error is not None:
        fields.append("error = ?")
        params.append(error)
    if model_version is not None:
        fields.append("model_version = ?")
        params.append(model_version)
    if status == "completed":
        fields.append("completed_at = ?")
        params.append(datetime.now(timezone.utc).isoformat())
    params.append(job_id)
    with get_db_connection() as conn:
        conn.execute(f"UPDATE review_jobs SET {', '.join(fields)} WHERE id = ?", params)
        conn.commit()


def _row_to_review_job(r: sqlite3.Row) -> Dict[str, Any]:
    keys = r.keys()
    return {
        "id": r["id"],
        "mode": r["mode"],
        "title": (r["title"] if "title" in keys else "") or "",
        "topic": r["topic"],
        "instructions": r["instructions"],
        "paperIds": json.loads(r["paper_ids_json"]),
        "status": r["status"],
        "progress": r["progress"],
        "stage": r["stage"],
        "result": json.loads(r["result_json"]) if r["result_json"] else None,
        "citations": json.loads(r["citations_json"]) if r["citations_json"] else [],
        "error": r["error"],
        "modelVersion": r["model_version"],
        "createdAt": r["created_at"],
        "completedAt": (r["completed_at"] if "completed_at" in keys else "") or None,
        "updatedAt": r["updated_at"],
    }


def get_review_job(job_id: str, user_id: int) -> Optional[Dict[str, Any]]:
    with get_db_connection() as conn:
        _reap_stale_active_jobs(conn, "review_jobs")
        row = conn.execute("SELECT * FROM review_jobs WHERE id = ? AND user_id = ?", (job_id, user_id)).fetchone()
        return _row_to_review_job(row) if row else None


def list_review_jobs(user_id: int) -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        _reap_stale_active_jobs(conn, "review_jobs")
        rows = conn.execute(
            "SELECT * FROM review_jobs WHERE user_id = ? ORDER BY created_at DESC LIMIT 20",
            (user_id,),
        ).fetchall()
        return [_row_to_review_job(r) for r in rows]


def create_comparison_job(
    job_id: str,
    user_id: int,
    objective: str,
    criteria: List[str],
    paper_ids: List[str],
    model_version: str = "",
) -> Dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    with get_db_connection() as conn:
        conn.execute(
            """
            INSERT INTO comparison_jobs
            (id, user_id, objective, criteria_json, paper_ids_json, status, progress, stage, model_version, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'queued', 5, 'Queued', ?, ?, ?)
            """,
            (job_id, user_id, objective, json.dumps(criteria), json.dumps(paper_ids), model_version, now, now),
        )
        conn.commit()
    return get_comparison_job(job_id, user_id)  # type: ignore


def update_comparison_job(
    job_id: str,
    *,
    status: Optional[str] = None,
    progress: Optional[int] = None,
    stage: Optional[str] = None,
    result: Optional[Dict[str, Any]] = None,
    citations: Optional[List[Dict[str, Any]]] = None,
    error: Optional[str] = None,
    model_version: Optional[str] = None,
) -> None:
    fields: List[str] = ["updated_at = ?"]
    params: List[Any] = [datetime.now(timezone.utc).isoformat()]
    if status is not None:
        fields.append("status = ?")
        params.append(status)
    if progress is not None:
        fields.append("progress = ?")
        params.append(progress)
    if stage is not None:
        fields.append("stage = ?")
        params.append(stage)
    if result is not None:
        fields.append("result_json = ?")
        params.append(json.dumps(result))
    if citations is not None:
        fields.append("citations_json = ?")
        params.append(json.dumps(citations))
    if error is not None:
        fields.append("error = ?")
        params.append(error)
    if model_version is not None:
        fields.append("model_version = ?")
        params.append(model_version)
    if status == "completed":
        fields.append("completed_at = ?")
        params.append(datetime.now(timezone.utc).isoformat())
    params.append(job_id)
    with get_db_connection() as conn:
        conn.execute(f"UPDATE comparison_jobs SET {', '.join(fields)} WHERE id = ?", params)
        conn.commit()


def _row_to_comparison_job(r: sqlite3.Row) -> Dict[str, Any]:
    keys = r.keys()
    return {
        "id": r["id"],
        "title": (r["title"] if "title" in keys else "") or "",
        "objective": r["objective"],
        "criteria": json.loads(r["criteria_json"]),
        "paperIds": json.loads(r["paper_ids_json"]),
        "status": r["status"],
        "progress": r["progress"],
        "stage": r["stage"],
        "result": json.loads(r["result_json"]) if r["result_json"] else None,
        "citations": json.loads(r["citations_json"]) if r["citations_json"] else [],
        "error": r["error"],
        "modelVersion": r["model_version"],
        "createdAt": r["created_at"],
        "completedAt": (r["completed_at"] if "completed_at" in keys else "") or None,
        "updatedAt": r["updated_at"],
    }


def get_comparison_job(job_id: str, user_id: int) -> Optional[Dict[str, Any]]:
    with get_db_connection() as conn:
        _reap_stale_active_jobs(conn, "comparison_jobs")
        row = conn.execute("SELECT * FROM comparison_jobs WHERE id = ? AND user_id = ?", (job_id, user_id)).fetchone()
        return _row_to_comparison_job(row) if row else None


def list_comparison_jobs(user_id: int) -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        _reap_stale_active_jobs(conn, "comparison_jobs")
        rows = conn.execute(
            "SELECT * FROM comparison_jobs WHERE user_id = ? ORDER BY created_at DESC LIMIT 20",
            (user_id,),
        ).fetchall()
        return [_row_to_comparison_job(r) for r in rows]


def save_job_citations(job_id: str, job_type: str, user_id: int, citation_rows: List[Dict[str, Any]]) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with get_db_connection() as conn:
        conn.execute("DELETE FROM citations WHERE job_id = ?", (job_id,))
        for idx, c in enumerate(citation_rows):
            conn.execute(
                """
                INSERT INTO citations (id, job_id, job_type, user_id, paper_id, ref_label, page_start, page_end, excerpt, verified, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"{job_id}-cit-{idx}",
                    job_id,
                    job_type,
                    user_id,
                    c.get("paperId", ""),
                    c.get("refLabel", f"[{idx + 1}]"),
                    c.get("pageStart", 1),
                    c.get("pageEnd", 1),
                    (c.get("excerpt") or "")[:400],
                    1 if c.get("verified", True) else 0,
                    now,
                ),
            )
        conn.commit()


def save_research_gap_synthesis(
    user_id: int,
    synthesis: str,
    model_version: str,
    source_signature: str = "",
) -> Dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    with get_db_connection() as conn:
        conn.execute(
            """
            INSERT INTO research_gap_syntheses (user_id, synthesis, model_version, source_signature, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                synthesis = excluded.synthesis,
                model_version = excluded.model_version,
                source_signature = excluded.source_signature,
                updated_at = excluded.updated_at
            """,
            (user_id, synthesis, model_version, source_signature, now),
        )
        conn.commit()
    return {
        "synthesis": synthesis,
        "modelVersion": model_version,
        "sourceSignature": source_signature,
        "updatedAt": now,
    }


def get_research_gap_synthesis(user_id: int) -> Optional[Dict[str, Any]]:
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT synthesis, model_version, source_signature, updated_at FROM research_gap_syntheses WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    if not row:
        return None
    return {
        "synthesis": row["synthesis"],
        "modelVersion": row["model_version"],
        "sourceSignature": row["source_signature"] or "",
        "updatedAt": row["updated_at"],
    }


# ==========================================
# Part 8 Helpers: Pipeline States, Job Cancel/Retry/History, Chat History & Backups
# ==========================================

def update_paper_processing_state(
    paper_id: str,
    user_id: int,
    status: str,
    *,
    processing_error: str = "",
    processed_hash: Optional[str] = None,
) -> None:
    with get_db_connection() as conn:
        if processed_hash is not None:
            conn.execute(
                "UPDATE papers SET status = ?, processing_error = ?, processed_hash = ? "
                "WHERE id = ? AND user_id = ? AND (is_demo = 0 OR is_demo IS NULL)",
                (status, processing_error, processed_hash, paper_id, user_id),
            )
        else:
            conn.execute(
                "UPDATE papers SET status = ?, processing_error = ? "
                "WHERE id = ? AND user_id = ? AND (is_demo = 0 OR is_demo IS NULL)",
                (status, processing_error, paper_id, user_id),
            )
        conn.commit()


STALE_JOB_SECONDS = max(30, int(os.getenv("PAPERPILOT_STALE_JOB_SECONDS", "180")))
_PROGRESS_TABLES = {"review_jobs", "comparison_jobs"}
_JOB_TABLES = {"review_jobs", "comparison_jobs", "research_gap_reports", "summary_jobs"}


def _parse_iso_utc(raw: str) -> Optional[datetime]:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _reap_stale_active_jobs(conn: sqlite3.Connection, table: str, stale_seconds: int = STALE_JOB_SECONDS) -> int:
    """Marks abandoned active jobs whose heartbeat stalled beyond stale_seconds as failed."""
    if table not in _JOB_TABLES:
        return 0
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()
    active_rows = conn.execute(
        f"SELECT id, updated_at FROM {table} WHERE status IN ('queued', 'processing', 'running')"
    ).fetchall()
    reaped = 0
    for row in active_rows:
        updated_dt = _parse_iso_utc(row["updated_at"] or "")
        if not updated_dt:
            continue
        age_sec = (now_dt - updated_dt).total_seconds()
        if age_sec > stale_seconds:
            msg = (
                f"Background generation stalled without heartbeat for {int(age_sec)}s "
                f"(timeout {stale_seconds}s). Click Retry to run again."
            )
            if table in _PROGRESS_TABLES:
                conn.execute(
                    f"UPDATE {table} SET status = 'failed', progress = 0, stage = 'Timed out', error = ?, updated_at = ? WHERE id = ?",
                    (msg, now_iso, row["id"]),
                )
            else:
                conn.execute(
                    f"UPDATE {table} SET status = 'failed', stage = 'Timed out', error = ?, updated_at = ? WHERE id = ?",
                    (msg, now_iso, row["id"]),
                )
            reaped += 1
    if reaped:
        conn.commit()
    return reaped


def fail_interrupted_jobs(
    reason: str = "Server restarted before background job completed. Click Retry to run again.",
) -> int:
    """Transitions any active jobs left behind by a prior server shutdown into failed state."""
    now_iso = datetime.now(timezone.utc).isoformat()
    cleaned = 0
    with get_db_connection() as conn:
        for table in _JOB_TABLES:
            if table in _PROGRESS_TABLES:
                cur = conn.execute(
                    f"UPDATE {table} SET status = 'failed', progress = 0, stage = 'Interrupted by restart', error = ?, updated_at = ? "
                    "WHERE status IN ('queued', 'processing', 'running')",
                    (reason, now_iso),
                )
            else:
                cur = conn.execute(
                    f"UPDATE {table} SET status = 'failed', stage = 'Interrupted by restart', error = ?, updated_at = ? "
                    "WHERE status IN ('queued', 'processing', 'running')",
                    (reason, now_iso),
                )
            cleaned += cur.rowcount or 0
        if cleaned:
            conn.commit()
    return cleaned


def touch_job_heartbeat(
    table: str,
    job_id: str,
    *,
    stage: Optional[str] = None,
    progress: Optional[int] = None,
) -> None:
    """Refreshes updated_at (and optionally stage/progress) only while the job is still active."""
    if table not in _JOB_TABLES:
        return
    now_iso = datetime.now(timezone.utc).isoformat()
    fields = ["updated_at = ?"]
    params: List[Any] = [now_iso]
    if stage is not None:
        fields.append("stage = ?")
        params.append(stage)
    if progress is not None and table in _PROGRESS_TABLES:
        fields.append("progress = ?")
        params.append(progress)
    params.append(job_id)
    with get_db_connection() as conn:
        conn.execute(
            f"UPDATE {table} SET {', '.join(fields)} WHERE id = ? AND status IN ('queued', 'processing', 'running')",
            params,
        )
        conn.commit()


def is_job_cancelled(table: str, job_id: str) -> bool:
    if table not in {"review_jobs", "comparison_jobs", "research_gap_reports", "summary_jobs"}:
        return False
    with get_db_connection() as conn:
        row = conn.execute(f"SELECT status FROM {table} WHERE id = ?", (job_id,)).fetchone()
    return bool(row and row["status"] == "cancelled")


def find_active_review_job(user_id: int, paper_ids: List[str], topic: str, instructions: str) -> Optional[Dict[str, Any]]:
    target = json.dumps(paper_ids)
    with get_db_connection() as conn:
        _reap_stale_active_jobs(conn, "review_jobs")
        rows = conn.execute(
            "SELECT * FROM review_jobs WHERE user_id = ? AND status IN ('queued', 'processing', 'running') ORDER BY created_at DESC",
            (user_id,),
        ).fetchall()
    for r in rows:
        if r["paper_ids_json"] == target and (r["topic"] or "") == topic and (r["instructions"] or "") == instructions:
            return _row_to_review_job(r)
    return None


def find_active_comparison_job(user_id: int, paper_ids: List[str], objective: str, criteria: List[str]) -> Optional[Dict[str, Any]]:
    target_ids = json.dumps(paper_ids)
    target_crit = json.dumps(criteria)
    with get_db_connection() as conn:
        _reap_stale_active_jobs(conn, "comparison_jobs")
        rows = conn.execute(
            "SELECT * FROM comparison_jobs WHERE user_id = ? AND status IN ('queued', 'processing', 'running') ORDER BY created_at DESC",
            (user_id,),
        ).fetchall()
    for r in rows:
        if r["paper_ids_json"] == target_ids and (r["objective"] or "") == objective and r["criteria_json"] == target_crit:
            return _row_to_comparison_job(r)
    return None


def cancel_review_job(job_id: str, user_id: int) -> Optional[Dict[str, Any]]:
    now = datetime.now(timezone.utc).isoformat()
    with get_db_connection() as conn:
        row = conn.execute("SELECT status FROM review_jobs WHERE id = ? AND user_id = ?", (job_id, user_id)).fetchone()
        if not row:
            return None
        if row["status"] in ("queued", "processing", "running"):
            conn.execute(
                "UPDATE review_jobs SET status = 'cancelled', stage = 'Cancelled by user', updated_at = ? WHERE id = ? AND user_id = ?",
                (now, job_id, user_id),
            )
            conn.commit()
    return get_review_job(job_id, user_id)


def cancel_comparison_job(job_id: str, user_id: int) -> Optional[Dict[str, Any]]:
    now = datetime.now(timezone.utc).isoformat()
    with get_db_connection() as conn:
        row = conn.execute("SELECT status FROM comparison_jobs WHERE id = ? AND user_id = ?", (job_id, user_id)).fetchone()
        if not row:
            return None
        if row["status"] in ("queued", "processing", "running"):
            conn.execute(
                "UPDATE comparison_jobs SET status = 'cancelled', stage = 'Cancelled by user', updated_at = ? WHERE id = ? AND user_id = ?",
                (now, job_id, user_id),
            )
            conn.commit()
    return get_comparison_job(job_id, user_id)


def update_review_job_report(
    job_id: str,
    user_id: int,
    *,
    title: Optional[str] = None,
    sections: Optional[List[Dict[str, Any]]] = None,
) -> Optional[Dict[str, Any]]:
    existing = get_review_job(job_id, user_id)
    if not existing:
        return None
    now = datetime.now(timezone.utc).isoformat()
    result = dict(existing["result"]) if existing.get("result") else None
    new_title = existing.get("title") or ""
    if title is not None:
        new_title = title.strip()[:300]
        if result is not None:
            result["title"] = new_title
    if sections is not None and result is not None:
        result["sections"] = sections
    with get_db_connection() as conn:
        conn.execute(
            "UPDATE review_jobs SET title = ?, result_json = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (new_title, json.dumps(result) if result is not None else None, now, job_id, user_id),
        )
        conn.commit()
    return get_review_job(job_id, user_id)


def delete_review_job(job_id: str, user_id: int) -> bool:
    with get_db_connection() as conn:
        cur = conn.execute("DELETE FROM review_jobs WHERE id = ? AND user_id = ?", (job_id, user_id))
        conn.commit()
        return cur.rowcount > 0


def update_comparison_job_title(job_id: str, user_id: int, title: str) -> Optional[Dict[str, Any]]:
    existing = get_comparison_job(job_id, user_id)
    if not existing:
        return None
    now = datetime.now(timezone.utc).isoformat()
    clean_title = title.strip()[:300]
    with get_db_connection() as conn:
        conn.execute(
            "UPDATE comparison_jobs SET title = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (clean_title, now, job_id, user_id),
        )
        conn.commit()
    return get_comparison_job(job_id, user_id)


def delete_comparison_job(job_id: str, user_id: int) -> bool:
    with get_db_connection() as conn:
        cur = conn.execute("DELETE FROM comparison_jobs WHERE id = ? AND user_id = ?", (job_id, user_id))
        conn.commit()
        return cur.rowcount > 0


def create_gap_report(
    report_id: str,
    user_id: int,
    title: str,
    objective: str = "",
    paper_ids: Optional[List[str]] = None,
    status: str = "queued",
    stage: str = "Queued",
) -> Dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    with get_db_connection() as conn:
        conn.execute(
            """
            INSERT INTO research_gap_reports
            (id, user_id, title, objective, paper_ids_json, status, stage, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (report_id, user_id, title, objective, json.dumps(paper_ids or []), status, stage, now, now),
        )
        conn.commit()
    return get_gap_report(report_id, user_id)  # type: ignore


def update_gap_report(
    report_id: str,
    *,
    title: Optional[str] = None,
    status: Optional[str] = None,
    stage: Optional[str] = None,
    result: Optional[Dict[str, Any]] = None,
    error: Optional[str] = None,
    model_version: Optional[str] = None,
    source_signature: Optional[str] = None,
) -> None:
    fields = ["updated_at = ?"]
    params: List[Any] = [datetime.now(timezone.utc).isoformat()]
    if title is not None:
        fields.append("title = ?")
        params.append(title)
    if status is not None:
        fields.append("status = ?")
        params.append(status)
    if stage is not None:
        fields.append("stage = ?")
        params.append(stage)
    if result is not None:
        fields.append("result_json = ?")
        params.append(json.dumps(result))
    if error is not None:
        fields.append("error = ?")
        params.append(error)
    if model_version is not None:
        fields.append("model_version = ?")
        params.append(model_version)
    if source_signature is not None:
        fields.append("source_signature = ?")
        params.append(source_signature)
    if status == "completed":
        fields.append("completed_at = ?")
        params.append(datetime.now(timezone.utc).isoformat())
    params.append(report_id)
    with get_db_connection() as conn:
        conn.execute(f"UPDATE research_gap_reports SET {', '.join(fields)} WHERE id = ?", params)
        conn.commit()


def _row_to_gap_report(r: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": r["id"],
        "title": r["title"],
        "objective": r["objective"],
        "paperIds": json.loads(r["paper_ids_json"]) if r["paper_ids_json"] else [],
        "status": r["status"],
        "stage": r["stage"],
        "result": json.loads(r["result_json"]) if r["result_json"] else None,
        "error": r["error"],
        "modelVersion": r["model_version"],
        "sourceSignature": r["source_signature"],
        "createdAt": r["created_at"],
        "completedAt": r["completed_at"] or None,
        "updatedAt": r["updated_at"],
    }


def get_gap_report(report_id: str, user_id: int) -> Optional[Dict[str, Any]]:
    with get_db_connection() as conn:
        _reap_stale_active_jobs(conn, "research_gap_reports")
        row = conn.execute("SELECT * FROM research_gap_reports WHERE id = ? AND user_id = ?", (report_id, user_id)).fetchone()
    return _row_to_gap_report(row) if row else None


def list_gap_reports(user_id: int) -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        _reap_stale_active_jobs(conn, "research_gap_reports")
        rows = conn.execute(
            "SELECT * FROM research_gap_reports WHERE user_id = ? ORDER BY created_at DESC LIMIT 20",
            (user_id,),
        ).fetchall()
    return [_row_to_gap_report(r) for r in rows]


def cancel_gap_report(report_id: str, user_id: int) -> Optional[Dict[str, Any]]:
    now = datetime.now(timezone.utc).isoformat()
    with get_db_connection() as conn:
        row = conn.execute("SELECT status FROM research_gap_reports WHERE id = ? AND user_id = ?", (report_id, user_id)).fetchone()
        if not row:
            return None
        if row["status"] in ("queued", "processing"):
            conn.execute(
                "UPDATE research_gap_reports SET status = 'cancelled', stage = 'Cancelled by user', updated_at = ? WHERE id = ? AND user_id = ?",
                (now, report_id, user_id),
            )
            conn.commit()
    return get_gap_report(report_id, user_id)


def delete_gap_report(report_id: str, user_id: int) -> bool:
    with get_db_connection() as conn:
        cur = conn.execute("DELETE FROM research_gap_reports WHERE id = ? AND user_id = ?", (report_id, user_id))
        conn.commit()
        return cur.rowcount > 0


def find_active_gap_report(user_id: int) -> Optional[Dict[str, Any]]:
    with get_db_connection() as conn:
        _reap_stale_active_jobs(conn, "research_gap_reports")
        row = conn.execute(
            "SELECT * FROM research_gap_reports WHERE user_id = ? AND status IN ('queued', 'processing') ORDER BY created_at DESC LIMIT 1",
            (user_id,),
        ).fetchone()
    return _row_to_gap_report(row) if row else None


def create_summary_job(job_id: str, paper_id: str, user_id: int) -> Dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    with get_db_connection() as conn:
        conn.execute(
            "INSERT INTO summary_jobs (id, paper_id, user_id, status, stage, created_at, updated_at) VALUES (?, ?, ?, 'queued', 'Queued', ?, ?)",
            (job_id, paper_id, user_id, now, now),
        )
        conn.commit()
    return get_summary_job(job_id, user_id)  # type: ignore


def update_summary_job(
    job_id: str,
    *,
    status: Optional[str] = None,
    stage: Optional[str] = None,
    error: Optional[str] = None,
    model_version: Optional[str] = None,
) -> None:
    fields = ["updated_at = ?"]
    params: List[Any] = [datetime.now(timezone.utc).isoformat()]
    if status is not None:
        fields.append("status = ?")
        params.append(status)
    if stage is not None:
        fields.append("stage = ?")
        params.append(stage)
    if error is not None:
        fields.append("error = ?")
        params.append(error)
    if model_version is not None:
        fields.append("model_version = ?")
        params.append(model_version)
    if status == "completed":
        fields.append("completed_at = ?")
        params.append(datetime.now(timezone.utc).isoformat())
    params.append(job_id)
    with get_db_connection() as conn:
        conn.execute(f"UPDATE summary_jobs SET {', '.join(fields)} WHERE id = ?", params)
        conn.commit()


def get_summary_job(job_id: str, user_id: int) -> Optional[Dict[str, Any]]:
    with get_db_connection() as conn:
        r = conn.execute("SELECT * FROM summary_jobs WHERE id = ? AND user_id = ?", (job_id, user_id)).fetchone()
    if not r:
        return None
    return {
        "id": r["id"],
        "paperId": r["paper_id"],
        "status": r["status"],
        "stage": r["stage"],
        "error": r["error"],
        "modelVersion": r["model_version"],
        "createdAt": r["created_at"],
        "completedAt": r["completed_at"] or None,
        "updatedAt": r["updated_at"],
    }


def list_studio_history(user_id: int) -> List[Dict[str, Any]]:
    reviews = list_review_jobs(user_id)
    comps = list_comparison_jobs(user_id)
    gaps = list_gap_reports(user_id)
    papers = {p["id"]: p["title"] for p in get_all_papers(user_id=user_id, include_demo=True)}
    items: List[Dict[str, Any]] = []
    for r in reviews:
        items.append(
            {
                "id": r["id"],
                "kind": "review",
                "title": r.get("title") or (r.get("result") or {}).get("title") or r["topic"] or "Literature Review",
                "subtitle": r["topic"],
                "instructions": r["instructions"],
                "paperIds": r["paperIds"],
                "paperTitles": [papers.get(pid, pid) for pid in r["paperIds"]],
                "status": r["status"],
                "stage": r["stage"],
                "modelVersion": r["modelVersion"],
                "createdAt": r["createdAt"],
                "completedAt": r.get("completedAt"),
                "error": r["error"],
            }
        )
    for c in comps:
        items.append(
            {
                "id": c["id"],
                "kind": "comparison",
                "title": c.get("title") or c["objective"] or "Comparative Analysis",
                "subtitle": c["objective"],
                "instructions": ", ".join(c["criteria"]),
                "paperIds": c["paperIds"],
                "paperTitles": [papers.get(pid, pid) for pid in c["paperIds"]],
                "status": c["status"],
                "stage": c["stage"],
                "modelVersion": c["modelVersion"],
                "createdAt": c["createdAt"],
                "completedAt": c.get("completedAt"),
                "error": c["error"],
            }
        )
    for g in gaps:
        items.append(
            {
                "id": g["id"],
                "kind": "gaps",
                "title": g["title"] or "Research Gaps Synthesis",
                "subtitle": g["objective"] or "Library-wide research gaps",
                "instructions": "",
                "paperIds": g["paperIds"],
                "paperTitles": [papers.get(pid, pid) for pid in g["paperIds"]],
                "status": g["status"],
                "stage": g["stage"],
                "modelVersion": g["modelVersion"],
                "createdAt": g["createdAt"],
                "completedAt": g.get("completedAt"),
                "error": g["error"],
            }
        )
    items.sort(key=lambda x: x["createdAt"], reverse=True)
    return items


def list_failed_jobs(limit: int = 25) -> Dict[str, Any]:
    with get_db_connection() as conn:
        revs = [dict(r) for r in conn.execute("SELECT id, mode, stage, error, updated_at FROM review_jobs WHERE status = 'failed' ORDER BY updated_at DESC LIMIT ?", (limit,)).fetchall()]
        cmps = [dict(r) for r in conn.execute("SELECT id, stage, error, updated_at FROM comparison_jobs WHERE status = 'failed' ORDER BY updated_at DESC LIMIT ?", (limit,)).fetchall()]
        gaps = [dict(r) for r in conn.execute("SELECT id, stage, error, updated_at FROM research_gap_reports WHERE status = 'failed' ORDER BY updated_at DESC LIMIT ?", (limit,)).fetchall()]
        papers = [dict(r) for r in conn.execute("SELECT id, status, processing_error, uploaded_at FROM papers WHERE status = 'Failed' ORDER BY uploaded_at DESC LIMIT ?", (limit,)).fetchall()]
    return {"reviewJobs": revs, "comparisonJobs": cmps, "gapReports": gaps, "failedPapers": papers}


# Persistent Research Mentor Chat Sessions
def create_chat_session(session_id: str, user_id: int, title: str = "New Research Chat", paper_ids: Optional[List[str]] = None) -> Dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    with get_db_connection() as conn:
        conn.execute(
            "INSERT INTO chat_sessions (id, user_id, title, paper_ids_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (session_id, user_id, title[:160], json.dumps(paper_ids or []), now, now),
        )
        conn.commit()
    return get_chat_session(session_id, user_id)  # type: ignore


def list_chat_sessions(user_id: int) -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT s.*, COUNT(m.id) AS message_count
            FROM chat_sessions s
            LEFT JOIN chat_messages m ON m.session_id = s.id
            WHERE s.user_id = ?
            GROUP BY s.id
            ORDER BY s.updated_at DESC
            LIMIT 30
            """,
            (user_id,),
        ).fetchall()
    return [
        {
            "id": r["id"],
            "title": r["title"],
            "paperIds": json.loads(r["paper_ids_json"]) if r["paper_ids_json"] else [],
            "messageCount": r["message_count"],
            "createdAt": r["created_at"],
            "updatedAt": r["updated_at"],
        }
        for r in rows
    ]


def get_chat_session(session_id: str, user_id: int) -> Optional[Dict[str, Any]]:
    with get_db_connection() as conn:
        s = conn.execute("SELECT * FROM chat_sessions WHERE id = ? AND user_id = ?", (session_id, user_id)).fetchone()
        if not s:
            return None
        msgs = conn.execute(
            "SELECT * FROM chat_messages WHERE session_id = ? AND user_id = ? ORDER BY created_at ASC, rowid ASC",
            (session_id, user_id),
        ).fetchall()
    return {
        "id": s["id"],
        "title": s["title"],
        "paperIds": json.loads(s["paper_ids_json"]) if s["paper_ids_json"] else [],
        "createdAt": s["created_at"],
        "updatedAt": s["updated_at"],
        "messages": [
            {
                "id": m["id"],
                "role": m["role"],
                "content": m["content"],
                "reply": json.loads(m["reply_json"]) if m["reply_json"] else None,
                "createdAt": m["created_at"],
            }
            for m in msgs
        ],
    }


def append_chat_message(
    msg_id: str,
    session_id: str,
    user_id: int,
    role: str,
    content: str,
    reply: Optional[Dict[str, Any]] = None,
    paper_ids: Optional[List[str]] = None,
    auto_title: Optional[str] = None,
) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with get_db_connection() as conn:
        conn.execute(
            "INSERT INTO chat_messages (id, session_id, user_id, role, content, reply_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (msg_id, session_id, user_id, role, content, json.dumps(reply) if reply else None, now),
        )
        if auto_title is not None:
            conn.execute(
                "UPDATE chat_sessions SET updated_at = ?, paper_ids_json = COALESCE(?, paper_ids_json), "
                "title = CASE WHEN title = 'New Research Chat' THEN ? ELSE title END WHERE id = ? AND user_id = ?",
                (now, json.dumps(paper_ids) if paper_ids is not None else None, auto_title[:80], session_id, user_id),
            )
        else:
            conn.execute(
                "UPDATE chat_sessions SET updated_at = ?, paper_ids_json = COALESCE(?, paper_ids_json) WHERE id = ? AND user_id = ?",
                (now, json.dumps(paper_ids) if paper_ids is not None else None, session_id, user_id),
            )
        conn.commit()


def clear_chat_session(session_id: str, user_id: int) -> bool:
    now = datetime.now(timezone.utc).isoformat()
    with get_db_connection() as conn:
        row = conn.execute("SELECT id FROM chat_sessions WHERE id = ? AND user_id = ?", (session_id, user_id)).fetchone()
        if not row:
            return False
        conn.execute("DELETE FROM chat_messages WHERE session_id = ? AND user_id = ?", (session_id, user_id))
        conn.execute("UPDATE chat_sessions SET title = 'New Research Chat', updated_at = ? WHERE id = ? AND user_id = ?", (now, session_id, user_id))
        conn.commit()
    return True


def delete_chat_session(session_id: str, user_id: int) -> bool:
    with get_db_connection() as conn:
        cur = conn.execute("DELETE FROM chat_sessions WHERE id = ? AND user_id = ?", (session_id, user_id))
        conn.commit()
        return cur.rowcount > 0


def _row_to_guest_session(row: sqlite3.Row) -> Dict[str, Any]:
    summary_raw = row["summary_json"]
    try:
        summary = json.loads(summary_raw) if summary_raw else None
    except Exception:
        summary = None
    try:
        authors = json.loads(row["authors_json"] or "[]")
    except Exception:
        authors = []
    try:
        sections = json.loads(row["sections_json"] or "[]")
    except Exception:
        sections = []
    return {
        "id": row["id"],
        "clientFingerprint": row["client_fingerprint"],
        "status": row["status"],
        "allowanceConsumed": bool(row["allowance_consumed"]),
        "filePath": row["file_path"] or "",
        "fileType": (row["file_type"] if "file_type" in row.keys() and row["file_type"] else "pdf"),
        "originalFilename": row["original_filename"] or "",
        "fileHash": row["file_hash"] or "",
        "sizeBytes": int(row["size_bytes"] or 0),
        "pageCount": int(row["page_count"] or 0),
        "paperTitle": row["paper_title"] or "",
        "authors": authors,
        "cleanedText": row["cleaned_text"] or "",
        "originalText": row["original_text"] or "",
        "sections": sections,
        "summary": summary,
        "migratedUserId": row["migrated_user_id"],
        "migratedPaperId": row["migrated_paper_id"] or "",
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
        "expiresAt": row["expires_at"],
    }


def create_guest_session(session_id: str, client_fingerprint: str, expires_at: str) -> Dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    with get_db_connection() as conn:
        conn.execute(
            """
            INSERT INTO guest_sessions (id, client_fingerprint, status, allowance_consumed, created_at, updated_at, expires_at)
            VALUES (?, ?, 'initialized', 0, ?, ?, ?)
            """,
            (session_id, client_fingerprint, now, now, expires_at),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM guest_sessions WHERE id = ?", (session_id,)).fetchone()
    return _row_to_guest_session(row)


def get_guest_session(session_id: str) -> Optional[Dict[str, Any]]:
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM guest_sessions WHERE id = ?", (session_id,)).fetchone()
        return _row_to_guest_session(row) if row else None


def find_guest_session_by_fingerprint(client_fingerprint: str, now_iso: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Finds the most recent active (non-expired) guest session for a client fingerprint, preferring consumed ones."""
    ts = now_iso or datetime.now(timezone.utc).isoformat()
    with get_db_connection() as conn:
        row = conn.execute(
            """
            SELECT * FROM guest_sessions
            WHERE client_fingerprint = ? AND expires_at > ?
            ORDER BY allowance_consumed DESC, updated_at DESC
            LIMIT 1
            """,
            (client_fingerprint, ts),
        ).fetchone()
        return _row_to_guest_session(row) if row else None


def update_guest_session(session_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
    allowed = {
        "status": "status",
        "allowance_consumed": "allowance_consumed",
        "file_path": "file_path",
        "file_type": "file_type",
        "original_filename": "original_filename",
        "file_hash": "file_hash",
        "size_bytes": "size_bytes",
        "page_count": "page_count",
        "paper_title": "paper_title",
        "authors": "authors_json",
        "cleaned_text": "cleaned_text",
        "original_text": "original_text",
        "sections": "sections_json",
        "summary": "summary_json",
        "migrated_user_id": "migrated_user_id",
        "migrated_paper_id": "migrated_paper_id",
    }
    sets: List[str] = ["updated_at = ?"]
    params: List[Any] = [datetime.now(timezone.utc).isoformat()]
    for key, val in fields.items():
        col = allowed.get(key)
        if not col:
            continue
        if col in ("authors_json", "sections_json", "summary_json"):
            val = json.dumps(val) if val is not None else None
        sets.append(f"{col} = ?")
        params.append(val)
    params.append(session_id)
    with get_db_connection() as conn:
        conn.execute(f"UPDATE guest_sessions SET {', '.join(sets)} WHERE id = ?", params)
        conn.commit()
        row = conn.execute("SELECT * FROM guest_sessions WHERE id = ?", (session_id,)).fetchone()
        return _row_to_guest_session(row) if row else None


def purge_expired_guest_sessions(now_iso: Optional[str] = None) -> int:
    """Removes expired guest records (only cleans un-migrated temporary guest PDFs on disk)."""
    ts = now_iso or datetime.now(timezone.utc).isoformat()
    with get_db_connection() as conn:
        expired = conn.execute(
            "SELECT id, file_path FROM guest_sessions WHERE expires_at <= ?",
            (ts,),
        ).fetchall()
        for row in expired:
            fp = row["file_path"]
            if fp:
                try:
                    p = Path(fp)
                    if p.is_file():
                        p.unlink(missing_ok=True)
                except OSError:
                    pass
        cur = conn.execute("DELETE FROM guest_sessions WHERE expires_at <= ?", (ts,))
        conn.commit()
        return int(cur.rowcount or 0)


def create_database_backup(reason: str = "manual", keep_last: int = 8) -> Dict[str, Any]:
    """Creates a consistent online SQLite snapshot inside DATA_DIR/backups/ without touching PDFs."""
    backup_dir = DATA_DIR / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    safe_reason = "".join(c if c.isalnum() or c in "-_" else "_" for c in reason)[:24] or "backup"
    dest_path = backup_dir / f"paperpilot_{stamp}_{safe_reason}.db"

    with get_db_connection() as src:
        dest = sqlite3.connect(str(dest_path), timeout=15.0)
        try:
            src.backup(dest)
        finally:
            dest.close()

    backups = sorted(backup_dir.glob("paperpilot_*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    for stale in backups[keep_last:]:
        try:
            stale.unlink(missing_ok=True)
        except OSError:
            pass

    stat = dest_path.stat()
    return {
        "filename": dest_path.name,
        "sizeBytes": stat.st_size,
        "createdAt": datetime.now(timezone.utc).isoformat(),
    }


def seed_default_papers() -> None:
    """Seeds the benchmark scientific papers from library if not already present."""
    initial_papers = [
        {
            "id": "paper-01",
            "title": "Attention Is All You Need",
            "authors": ["Ashish Vaswani", "Noam Shazeer", "Niki Parmar", "Jakob Uszkoreit", "Llion Jones", "Aidan N. Gomez", "Łukasz Kaiser", "Illia Polosukhin"],
            "year": 2017,
            "venue": "NeurIPS 2017",
            "doi": "10.48550/arXiv.1706.03762",
            "category": "NLP & LLMs",
            "researchArea": "Deep Learning / Machine Translation",
            "tags": ["Transformers", "Self-Attention", "Seq2Seq", "Translation"],
            "abstract": "The dominant sequence transduction models are based on complex recurrent or convolutional neural networks. We propose a new simple network architecture, the Transformer, based solely on attention mechanisms, dispensing with recurrence and convolutions entirely.",
            "summary": "Introduced the Transformer architecture relying exclusively on self-attention mechanisms, establishing the foundational paradigm for modern large language models.",
            "methodology": "Multi-Head Scaled Dot-Product Self-Attention with sinusoidal positional encodings and multi-layer feed-forward networks.",
            "keyFindings": [
                "Surpassed existing state-of-the-art BLEU scores on WMT 2014 English-to-German translation (28.4 BLEU).",
                "Reduced training time to 3.5 days on 8 P100 GPUs compared to recurrent architectures.",
                "Generalizes efficiently to English constituency parsing tasks."
            ],
            "limitations": [
                "Quadratic computational complexity O(n²) with respect to sequence length.",
                "Requires substantial computational scale and large batch sizes for stability."
            ],
            "dataset": "WMT 2014 English-to-German & English-to-French",
            "model": "Transformer (Base & Large)",
            "status": "Indexed",
            "citationsCount": 118400,
            "pdfSize": "2.2 MB",
            "addedAt": "2024-03-01",
            "original_text": "The dominant sequence transduction models are based on complex recurrent or convolutional neural networks...",
            "cleaned_text": "The dominant sequence transduction models are based on complex recurrent or convolutional neural networks...",
            "sections": [
                {"id": "paper-01-sec-0", "paper_id": "paper-01", "section_type": "title", "heading": "Title", "content": "Attention Is All You Need", "page_start": 1, "page_end": 1},
                {"id": "paper-01-sec-1", "paper_id": "paper-01", "section_type": "abstract", "heading": "Abstract", "content": "The dominant sequence transduction models are based on complex recurrent or convolutional neural networks. We propose a new simple network architecture, the Transformer, based solely on attention mechanisms, dispensing with recurrence and convolutions entirely.", "page_start": 1, "page_end": 1},
                {"id": "paper-01-sec-2", "paper_id": "paper-01", "section_type": "introduction", "heading": "1. Introduction", "content": "Recurrent neural networks, long short-term memory and gated recurrent neural networks in particular, have been firmly established as state of the art approaches in sequence modeling. Recurrent models inherently factor computation along the symbol positions of input and output sequences.", "page_start": 1, "page_end": 2},
                {"id": "paper-01-sec-3", "paper_id": "paper-01", "section_type": "methodology", "heading": "3. Model Architecture", "content": "The Transformer follows this overall architecture using stacked self-attention and point-wise, fully connected layers for both the encoder and decoder. Multi-head attention allows the model to jointly attend to information from different representation subspaces at different positions.", "page_start": 2, "page_end": 5},
                {"id": "paper-01-sec-4", "paper_id": "paper-01", "section_type": "results", "heading": "5. Results", "content": "On the WMT 2014 English-to-German translation task, the big transformer model achieves 28.4 BLEU, outperforming the best previously reported models by more than 2.0 BLEU, setting a new state-of-the-art record.", "page_start": 6, "page_end": 8},
                {"id": "paper-01-sec-5", "paper_id": "paper-01", "section_type": "conclusion", "heading": "6. Conclusion", "content": "In this work, we presented the Transformer, the first sequence transduction model based entirely on attention, replacing the recurrent layers most commonly used in encoder-decoder architectures with multi-headed self-attention.", "page_start": 9, "page_end": 9}
            ]
        },
        {
            "id": "paper-02",
            "title": "BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding",
            "authors": ["Jacob Devlin", "Ming-Wei Chang", "Kenton Lee", "Kristina Toutanova"],
            "year": 2018,
            "venue": "NAACL 2019",
            "doi": "10.48550/arXiv.1810.04805",
            "category": "NLP & LLMs",
            "researchArea": "Pre-trained Representations / Language Modeling",
            "tags": ["Masked LM", "Bidirectional", "Transformer", "Fine-Tuning"],
            "abstract": "We introduce a new language representation model called BERT. Unlike recent language representation models, BERT is designed to pre-train deep bidirectional representations from unlabeled text by jointly conditioning on both left and right context in all layers.",
            "summary": "Demonstrated that masked bidirectional self-attention pre-training enables superior transfer learning across 11 NLP benchmarks with simple task-specific output layers.",
            "methodology": "Masked Language Model (MLM) and Next Sentence Prediction (NSP) pre-training on BooksCorpus and English Wikipedia.",
            "keyFindings": [
                "Achieved 80.5% GLUE benchmark score, a 7.7% absolute point improvement over previous state-of-the-art.",
                "Pushed SQuAD v1.1 question answering F1 score to 93.2%, outperforming human performance.",
                "Established unified fine-tuning across both token-level and sentence-level downstream tasks."
            ],
            "limitations": [
                "Discrepancy between pre-training and fine-tuning due to artificial [MASK] token absence at inference.",
                "Next sentence prediction objective showed limited utility in subsequent ablation studies."
            ],
            "dataset": "BooksCorpus (800M words) & English Wikipedia (2,500M words)",
            "model": "BERT-Base & BERT-Large",
            "status": "Indexed",
            "citationsCount": 94100,
            "pdfSize": "1.8 MB",
            "addedAt": "2024-03-02",
            "original_text": "We introduce a new language representation model called BERT...",
            "cleaned_text": "We introduce a new language representation model called BERT...",
            "sections": [
                {"id": "paper-02-sec-0", "paper_id": "paper-02", "section_type": "title", "heading": "Title", "content": "BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding", "page_start": 1, "page_end": 1},
                {"id": "paper-02-sec-1", "paper_id": "paper-02", "section_type": "abstract", "heading": "Abstract", "content": "We introduce a new language representation model called BERT. Unlike recent language representation models, BERT is designed to pre-train deep bidirectional representations from unlabeled text by jointly conditioning on both left and right context in all layers.", "page_start": 1, "page_end": 1},
                {"id": "paper-02-sec-2", "paper_id": "paper-02", "section_type": "methodology", "heading": "3. BERT", "content": "BERT's model architecture is a multi-layer bidirectional Transformer encoder based on the original implementation described in Vaswani et al. (2017). We pre-train BERT using two unsupervised tasks: Masked LM and Next Sentence Prediction.", "page_start": 2, "page_end": 4},
                {"id": "paper-02-sec-3", "paper_id": "paper-02", "section_type": "results", "heading": "4. Experiments", "content": "BERT-Large outperforms all systems on 11 diverse tasks, setting new state-of-the-art benchmarks on GLUE, MultiNLI, SQuAD v1.1, and SQuAD v2.0.", "page_start": 4, "page_end": 7},
                {"id": "paper-02-sec-4", "paper_id": "paper-02", "section_type": "conclusion", "heading": "6. Conclusion", "content": "Recent empirical improvements due to transfer learning with language models have demonstrated that rich, unsupervised pre-training is an integral part of many language understanding systems.", "page_start": 8, "page_end": 8}
            ]
        },
        {
            "id": "paper-03",
            "title": "Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks",
            "authors": ["Patrick Lewis", "Ethan Perez", "Aleksandra Piktus", "Fabio Petroni", "Vladimir Karpukhin", "Naman Goyal", "Heinrich Küttler", "Mike Lewis", "Wen-tau Yih", "Tim Rocktäschel", "Sebastian Riedel", "Douwe Kiela"],
            "year": 2020,
            "venue": "NeurIPS 2020",
            "doi": "10.48550/arXiv.2005.11401",
            "category": "NLP & LLMs",
            "researchArea": "Knowledge Retrieval / Hallucination Mitigation",
            "tags": ["RAG", "Dense Passage Retrieval", "Grounded Generation", "Factuality"],
            "abstract": "Large pre-trained language models have been shown to store factual knowledge in their parameters. However, their ability to access and precisely manipulate knowledge is still limited. We explore general-purpose fine-tuning recipes for retrieval-augmented generation (RAG).",
            "summary": "Combined a pre-trained sequence-to-sequence generator with dense passage retrieval to ground responses in external documents and drastically mitigate hallucination.",
            "methodology": "Coupled Dense Passage Retriever (DPR) encoder with BART sequence-to-sequence generator via marginalization over top-K retrieved Wikipedia passages.",
            "keyFindings": [
                "Set new state-of-the-art on open-domain question answering benchmarks (Natural Questions: 44.5 EM).",
                "Generated significantly more specific, diverse, and factually grounded text than parametric-only seq2seq baselines.",
                "Demonstrated continuous non-parametric index updating without retraining the base generator."
            ],
            "limitations": [
                "Latency overhead introduced by top-K retrieval and cross-attention across retrieved passages.",
                "Vulnerable to retrieval noise when retriever surfaces unhelpful or conflicting contexts."
            ],
            "dataset": "Natural Questions, TriviaQA, WebQuestions, CuratedTREC, MS-MARCO",
            "model": "RAG-Token & RAG-Sequence (DPR + BART)",
            "status": "Indexed",
            "citationsCount": 4200,
            "pdfSize": "2.9 MB",
            "addedAt": "2024-03-03",
            "original_text": "Large pre-trained language models have been shown to store factual knowledge in their parameters...",
            "cleaned_text": "Large pre-trained language models have been shown to store factual knowledge in their parameters...",
            "sections": [
                {"id": "paper-03-sec-0", "paper_id": "paper-03", "section_type": "title", "heading": "Title", "content": "Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks", "page_start": 1, "page_end": 1},
                {"id": "paper-03-sec-1", "paper_id": "paper-03", "section_type": "abstract", "heading": "Abstract", "content": "Large pre-trained language models have been shown to store factual knowledge in their parameters. However, their ability to access and precisely manipulate knowledge is still limited. We explore general-purpose fine-tuning recipes for retrieval-augmented generation (RAG).", "page_start": 1, "page_end": 1},
                {"id": "paper-03-sec-2", "paper_id": "paper-03", "section_type": "methodology", "heading": "2. Methods", "content": "We propose RAG models, which use the input sequence x to retrieve text passages z and use them as additional context when generating the target sequence y. We leverage DPR as our neural retriever and BART as our seq2seq generator.", "page_start": 2, "page_end": 4},
                {"id": "paper-03-sec-3", "paper_id": "paper-03", "section_type": "results", "heading": "4. Results", "content": "RAG models establish a new state of the art on Natural Questions, TriviaQA, and WebQuestions, outperforming pure parametric models and previous extractive retrieval-based models.", "page_start": 5, "page_end": 8},
                {"id": "paper-03-sec-4", "paper_id": "paper-03", "section_type": "conclusion", "heading": "6. Conclusion", "content": "In this work, we presented RAG models which combine parametric and non-parametric memory. Our results demonstrate that non-parametric retrieval memory significantly improves knowledge-intensive generation tasks.", "page_start": 9, "page_end": 9}
            ]
        },
        {
            "id": "paper-04",
            "title": "Transformer-Based Methods for Scientific Document Summarization: A Multi-Scale Perspective",
            "authors": ["E. Cohan", "I. Cachola", "D. S. Weld"],
            "year": 2024,
            "venue": "Journal of Artificial Intelligence Research (JAIR)",
            "doi": "10.1613/jair.1.14201",
            "category": "Natural Language Processing",
            "researchArea": "Document Summarization",
            "tags": ["Summarization", "Transformers", "Document Analysis", "Long-Context"],
            "abstract": "Scientific papers represent long, complex documents with high information density, hierarchical section organization, and specialized vocabulary. We propose a hierarchical sparse-attention transformer capable of generating section-level and document-level multi-scale summaries.",
            "summary": "Introduces a hierarchical multi-scale attention network specifically engineered for 15,000+ token academic papers.",
            "methodology": "Hierarchical sparse attention with chunked sliding windows and cross-section global tokens.",
            "keyFindings": [
                "Explicit hierarchical section modeling improves ROUGE-L scores by 4.3 points over standard flat transformers.",
                "Reduces GPU memory footprint by 64% using adaptive token routing."
            ],
            "limitations": [
                "Sensitive to non-standard paper formatting and missing header tags.",
                "Requires pre-segmented documents."
            ],
            "dataset": "arXiv Long-Paper Benchmark, PubMed-100k",
            "model": "Hierarchical Longformer-Sci",
            "status": "Analyzed",
            "citationsCount": 189,
            "pdfSize": "4.2 MB",
            "addedAt": "2026-03-05",
            "original_text": "Scientific papers represent long, complex documents with high information density...",
            "cleaned_text": "Scientific papers represent long, complex documents with high information density...",
            "sections": [
                {"id": "paper-04-sec-0", "paper_id": "paper-04", "section_type": "title", "heading": "Title", "content": "Transformer-Based Methods for Scientific Document Summarization", "page_start": 1, "page_end": 1},
                {"id": "paper-04-sec-1", "paper_id": "paper-04", "section_type": "abstract", "heading": "Abstract", "content": "Scientific papers represent long, complex documents with high information density, hierarchical section organization, and specialized vocabulary. We propose a hierarchical sparse-attention transformer capable of generating section-level and document-level multi-scale summaries.", "page_start": 1, "page_end": 1},
                {"id": "paper-04-sec-2", "paper_id": "paper-04", "section_type": "methodology", "heading": "Methodology", "content": "Hierarchical sparse attention with chunked sliding windows and cross-section global tokens.", "page_start": 2, "page_end": 5},
                {"id": "paper-04-sec-3", "paper_id": "paper-04", "section_type": "results", "heading": "Results", "content": "Explicit hierarchical section modeling improves ROUGE-L scores by 4.3 points over standard flat transformers.", "page_start": 6, "page_end": 8}
            ]
        },
        {
            "id": "paper-05",
            "title": "Contrastive Self-Supervised Learning for Graph Neural Networks in Molecular Property Prediction",
            "authors": ["Y. Wang", "T. Kipf", "S. Bengio", "A. Grover"],
            "year": 2024,
            "venue": "Nature Machine Intelligence",
            "doi": "10.1038/s42256-024-00812-x",
            "category": "Bioinformatics & ChemAI",
            "researchArea": "Bioinformatics & ChemAI",
            "tags": ["Graph Neural Networks", "Drug Discovery", "Self-Supervised"],
            "abstract": "Accurate molecular property prediction is critical for accelerated pharmacological discovery. We present MolCL, a multi-view graph contrastive learning framework that captures sub-graph motifs and 3D conformal stereochemistry.",
            "summary": "Employs contrastive self-supervised graph neural networks to pre-train on 10M unlabeled molecular graphs.",
            "methodology": "Dual-level contrastive loss optimizing node-level chemical bond embeddings and graph-level scaffold representations.",
            "keyFindings": [
                "Self-supervised pre-training yields 14% improvement in ROC-AUC on low-data downstream drug targets.",
                "Robust to conformational rotations and chirality transformations."
            ],
            "limitations": [
                "High computational overhead for 3D coordinate relaxation.",
                "Limited generalization to large macromolecular complexes."
            ],
            "dataset": "ZINC15, MoleculeNet (Tox21, HIV, BACE)",
            "model": "MolCL (GNN + Graph Transformer)",
            "status": "Analyzed",
            "citationsCount": 215,
            "pdfSize": "4.7 MB",
            "addedAt": "2026-03-07",
            "original_text": "Accurate molecular property prediction is critical for accelerated pharmacological discovery...",
            "cleaned_text": "Accurate molecular property prediction is critical for accelerated pharmacological discovery...",
            "sections": [
                {"id": "paper-05-sec-0", "paper_id": "paper-05", "section_type": "title", "heading": "Title", "content": "Contrastive Self-Supervised Learning for Graph Neural Networks in Molecular Property Prediction", "page_start": 1, "page_end": 1},
                {"id": "paper-05-sec-1", "paper_id": "paper-05", "section_type": "abstract", "heading": "Abstract", "content": "Accurate molecular property prediction is critical for accelerated pharmacological discovery. We present MolCL, a multi-view graph contrastive learning framework that captures sub-graph motifs and 3D conformal stereochemistry.", "page_start": 1, "page_end": 1},
                {"id": "paper-05-sec-2", "paper_id": "paper-05", "section_type": "methodology", "heading": "Methods", "content": "Dual-level contrastive loss optimizing node-level chemical bond embeddings and graph-level scaffold representations using Weisfeiler-Lehman topological augmentations.", "page_start": 2, "page_end": 4},
                {"id": "paper-05-sec-3", "paper_id": "paper-05", "section_type": "results", "heading": "Results", "content": "Self-supervised pre-training yields 14% improvement in ROC-AUC on low-data downstream drug targets.", "page_start": 5, "page_end": 7}
            ]
        },
        {
            "id": "paper-06",
            "title": "Physics-Informed Neural Networks for High-Dimensional Climate Dynamics Emulation",
            "authors": ["M. Raissi", "G. E. Karniadakis", "S. Rasp", "L. Bretherton"],
            "year": 2024,
            "venue": "Geophysical Research Letters",
            "doi": "10.1029/2024GL10892",
            "category": "Earth & Climate Sciences",
            "researchArea": "Computational Climate Modeling",
            "tags": ["Physics-Informed ML", "Climate Modeling", "PDE Solvers"],
            "abstract": "Numerical global climate models (GCMs) solve Navier-Stokes and thermodynamic equations at immense supercomputing cost. We design a physics-informed neural operator (PINO) that integrates fluid conservation laws directly into the loss function for sub-seasonal precipitation forecasting.",
            "summary": "Develops a physics-informed neural operator embedding Navier-Stokes conservation laws into loss formulations.",
            "methodology": "Fourier Neural Operators constrained by Navier-Stokes vorticity and mass conservation differential equations.",
            "keyFindings": [
                "Maintains physical consistency over 30-day forecast horizons without unphysical energy divergence.",
                "Inference speedup of 450x compared to traditional finite-element numerical weather prediction models."
            ],
            "limitations": [
                "Struggles with chaotic boundary conditions during sudden stratospheric warming events.",
                "Resolution capped at 0.25° grid due to memory constraints."
            ],
            "dataset": "ERA5 Reanalysis (1979-2022), NOAA GFS",
            "model": "Physics-Informed Fourier Neural Operator (PINO)",
            "status": "Analyzed",
            "citationsCount": 164,
            "pdfSize": "6.3 MB",
            "addedAt": "2026-03-08",
            "original_text": "Numerical global climate models (GCMs) solve Navier-Stokes and thermodynamic equations...",
            "cleaned_text": "Numerical global climate models (GCMs) solve Navier-Stokes and thermodynamic equations...",
            "sections": [
                {"id": "paper-06-sec-0", "paper_id": "paper-06", "section_type": "title", "heading": "Title", "content": "Physics-Informed Neural Networks for High-Dimensional Climate Dynamics Emulation", "page_start": 1, "page_end": 1},
                {"id": "paper-06-sec-1", "paper_id": "paper-06", "section_type": "abstract", "heading": "Abstract", "content": "Numerical global climate models (GCMs) solve Navier-Stokes and thermodynamic equations at immense supercomputing cost. We design a physics-informed neural operator (PINO) that integrates fluid conservation laws directly into the loss function.", "page_start": 1, "page_end": 1},
                {"id": "paper-06-sec-2", "paper_id": "paper-06", "section_type": "methodology", "heading": "Methods", "content": "Fourier Neural Operators constrained by Navier-Stokes vorticity and mass conservation differential equations.", "page_start": 2, "page_end": 5},
                {"id": "paper-06-sec-3", "paper_id": "paper-06", "section_type": "results", "heading": "Results", "content": "Maintains physical consistency over 30-day forecast horizons with 450x speedup.", "page_start": 6, "page_end": 8}
            ]
        },
        {
            "id": "paper-07",
            "title": "Vision-Language Pre-training for Zero-Shot Medical Image Segmentation and Report Grounding",
            "authors": ["S. Rajpurkar", "E. Topol", "F. Wang", "A. Ng"],
            "year": 2023,
            "venue": "IEEE Transactions on Medical Imaging",
            "doi": "10.1109/TMI.2023.3289011",
            "category": "Medical Computer Vision",
            "researchArea": "Medical Computer Vision",
            "tags": ["Medical Vision", "Zero-Shot", "Multimodal", "Clinical AI"],
            "abstract": "Annotating medical images requires specialized clinician expertise and is bottlenecked by regulatory constraints. We formulate MedVLP, a vision-language foundation model trained on 1.2M radiograph-report pairs capable of open-vocabulary zero-shot anatomical segmentation.",
            "summary": "A multimodal foundation model trained on radiograph-report pairings capable of zero-shot pathology segmentation.",
            "methodology": "Contrastive vision-language pre-training with text-guided cross-attention mask decoders.",
            "keyFindings": [
                "Zero-shot Dice score reaches 84.1% on thoracic abnormality segmentation.",
                "Direct natural language prompts enable flexible queries without fine-tuning masks."
            ],
            "limitations": [
                "Susceptible to linguistic ambiguity in free-text clinical impressions.",
                "Performance drops on rare conditions with under 50 training references."
            ],
            "dataset": "MIMIC-CXR, CheXpert, VinDr-CXR",
            "model": "MedVLP (Swin-Transformer + BioClinicalBERT)",
            "status": "Embedding Ready",
            "citationsCount": 420,
            "pdfSize": "3.9 MB",
            "addedAt": "2026-03-10",
            "original_text": "Annotating medical images requires specialized clinician expertise...",
            "cleaned_text": "Annotating medical images requires specialized clinician expertise...",
            "sections": [
                {"id": "paper-07-sec-0", "paper_id": "paper-07", "section_type": "title", "heading": "Title", "content": "Vision-Language Pre-training for Zero-Shot Medical Image Segmentation", "page_start": 1, "page_end": 1},
                {"id": "paper-07-sec-1", "paper_id": "paper-07", "section_type": "abstract", "heading": "Abstract", "content": "Annotating medical images requires specialized clinician expertise and is bottlenecked by regulatory constraints. We formulate MedVLP, a vision-language foundation model trained on 1.2M radiograph-report pairs.", "page_start": 1, "page_end": 1},
                {"id": "paper-07-sec-2", "paper_id": "paper-07", "section_type": "methodology", "heading": "Methods", "content": "Contrastive vision-language pre-training with text-guided cross-attention mask decoders.", "page_start": 2, "page_end": 5},
                {"id": "paper-07-sec-3", "paper_id": "paper-07", "section_type": "results", "heading": "Results", "content": "Zero-shot Dice score reaches 84.1% on thoracic abnormality segmentation.", "page_start": 6, "page_end": 8}
            ]
        },
        {
            "id": "paper-08",
            "title": "Benchmarking Hallucination Mitigation Strategies in Scientific Question Answering",
            "authors": ["L. B. Smith", "D. Hendrycks", "K. Cho", "J. Weston"],
            "year": 2024,
            "venue": "Transactions of the Association for Computational Linguistics (TACL)",
            "doi": "10.1162/tacl_a_00619",
            "category": "Natural Language Processing",
            "researchArea": "Scientific Factuality & Alignment",
            "tags": ["Hallucination", "Factuality", "Evaluation", "Benchmarking"],
            "abstract": "Hallucinated citations and fictitious numerical claims pose catastrophic risks in scientific AI assistants. This paper presents SciFact-Bench, a diagnostic benchmark for evaluating citation precision, claim entailment, and counterfactual robustness in scientific QA.",
            "summary": "Rigorous empirical benchmark evaluating 8 hallucination mitigation techniques across scientific literature assistants.",
            "methodology": "Adversarial perturbation of scientific claims, counterfactual citation insertion, and multi-annotator fact-checking verification.",
            "keyFindings": [
                "Post-hoc verification pipelines reduce fictitious citations by 81% compared to greedy decoding.",
                "Explicit page and section citation grounding improves human expert trust scores from 3.1 to 4.7 out of 5."
            ],
            "limitations": [
                "Verification pipelines increase response latency by approximately 2.4x.",
                "High sensitivity to chunking granularity in source document vectorization."
            ],
            "dataset": "SciFact-Bench (3,500 expert-annotated scientific queries)",
            "model": "FactCheck-LM + Constrained Decoders",
            "status": "Analyzed",
            "citationsCount": 96,
            "pdfSize": "3.1 MB",
            "addedAt": "2026-03-11",
            "original_text": "Hallucinated citations and fictitious numerical claims pose catastrophic risks in scientific AI assistants...",
            "cleaned_text": "Hallucinated citations and fictitious numerical claims pose catastrophic risks in scientific AI assistants...",
            "sections": [
                {"id": "paper-08-sec-0", "paper_id": "paper-08", "section_type": "title", "heading": "Title", "content": "Benchmarking Hallucination Mitigation Strategies in Scientific Question Answering", "page_start": 1, "page_end": 1},
                {"id": "paper-08-sec-1", "paper_id": "paper-08", "section_type": "abstract", "heading": "Abstract", "content": "Hallucinated citations and fictitious numerical claims pose catastrophic risks in scientific AI assistants. This paper presents SciFact-Bench, a diagnostic benchmark for evaluating citation precision, claim entailment, and counterfactual robustness in scientific QA.", "page_start": 1, "page_end": 1},
                {"id": "paper-08-sec-2", "paper_id": "paper-08", "section_type": "methodology", "heading": "Methodology", "content": "Adversarial perturbation of scientific claims, counterfactual citation insertion, and multi-annotator fact-checking verification across biology, physics, and computer science.", "page_start": 2, "page_end": 5},
                {"id": "paper-08-sec-3", "paper_id": "paper-08", "section_type": "results", "heading": "Results", "content": "Post-hoc verification pipelines reduce fictitious citations by 81% compared to greedy decoding.", "page_start": 6, "page_end": 8}
            ]
        }
    ]

    for p in initial_papers:
        if not get_paper(p["id"]):
            sections = p.pop("sections", [])
            save_paper(p, sections, user_id=None, is_demo=True)

