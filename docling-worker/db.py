"""Postgres access layer: schema setup, user accounts, and document records."""
import psycopg2
import psycopg2.extras

DB_CONFIG = {
    "host": "postgres",
    "port": 5432,
    "dbname": "docpipeline",
    "user": "docuser",
    "password": "docpass",
}


def get_conn():
    return psycopg2.connect(**DB_CONFIG)


def init_db() -> None:
    """Create tables if they don't exist yet. Safe to call on every app startup."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY,
            email TEXT UNIQUE NOT NULL,
            hashed_password TEXT NOT NULL,
            created_at TIMESTAMPTZ DEFAULT now()
        );
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS documents (
            id SERIAL PRIMARY KEY,
            user_id INTEGER REFERENCES users(id),
            filename TEXT NOT NULL,
            s3_key TEXT NOT NULL,
            markdown_text TEXT,
            synthesis_text TEXT,
            status TEXT NOT NULL,
            created_at TIMESTAMPTZ DEFAULT now()
        );
    """)
    # Upgrade path: `documents` already existed before auth/markdown storage
    # were added, so older deployments won't have these columns yet.
    cur.execute("ALTER TABLE documents ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id);")
    cur.execute("ALTER TABLE documents ADD COLUMN IF NOT EXISTS markdown_text TEXT;")
    conn.commit()
    cur.close()
    conn.close()


# -- users --------------------------------------------------------------

def create_user(email: str, hashed_password: str) -> int:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO users (email, hashed_password) VALUES (%s, %s) RETURNING id;",
        (email, hashed_password),
    )
    user_id = cur.fetchone()[0]
    conn.commit()
    cur.close()
    conn.close()
    return user_id


def get_user_by_email(email: str) -> dict | None:
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM users WHERE email = %s;", (email,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return dict(row) if row else None


# -- documents ------------------------------------------------------------

def insert_document(user_id: int | None, filename: str, s3_key: str,
                     markdown_text: str, synthesis_text: str,
                     status: str = "completed") -> int:
    """
    Insert a processed document record into Postgres.
    Returns the inserted row's id. user_id may be None for legacy/ungrouped
    uploads that didn't go through the authenticated /upload endpoint.
    """
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO documents (user_id, filename, s3_key, markdown_text, synthesis_text, status)
        VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING id;
        """,
        (user_id, filename, s3_key, markdown_text, synthesis_text, status),
    )
    inserted_id = cur.fetchone()[0]
    conn.commit()
    cur.close()
    conn.close()
    return inserted_id


def get_documents_for_user(user_id: int) -> list[dict]:
    """Returns only the given user's own documents, newest first.
    Does NOT include markdown_text -- that field can be large, so the list
    view only needs the summary. Use get_document_for_user() for the full
    detail page."""
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        "SELECT id, filename, status, synthesis_text, created_at "
        "FROM documents WHERE user_id = %s ORDER BY created_at DESC;",
        (user_id,),
    )
    rows = [dict(r) for r in cur.fetchall()]
    cur.close()
    conn.close()
    return rows


def get_document_for_user(doc_id: int, user_id: int) -> dict | None:
    """Returns a single document (including markdown_text) if it belongs to
    the given user. Returns None if it doesn't exist or belongs to someone
    else -- the API layer turns that into a 404 either way, so a caller can
    never tell the difference between "not found" and "not yours"."""
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        "SELECT id, filename, status, markdown_text, synthesis_text, created_at "
        "FROM documents WHERE id = %s AND user_id = %s;",
        (doc_id, user_id),
    )
    row = cur.fetchone()
    cur.close()
    conn.close()
    return dict(row) if row else None


# Quick test / manual migration runner when run directly
if __name__ == "__main__":
    init_db()
    print("Tables ready.")