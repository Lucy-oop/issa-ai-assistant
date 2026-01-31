import sqlite3
import os
from typing import List, Dict, Optional

DB_PATH = os.getenv("PROMPT_DB_PATH", "prompt.db")


def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    # Current prompt (single row per name)
    cur.execute("""
      CREATE TABLE IF NOT EXISTS prompts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE,
        prompt TEXT
      )
    """)

    # Prompt history / versions (append-only)
    cur.execute("""
      CREATE TABLE IF NOT EXISTS prompt_versions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT,
        prompt TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
      )
    """)

    conn.commit()
    conn.close()


def get_prompt(name: str = "base_prompt") -> Optional[str]:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT prompt FROM prompts WHERE name=?", (name,))
    row = cur.fetchone()
    conn.close()
    return row[0] if row else None


def set_prompt(prompt_text: str, name: str = "base_prompt"):
    """
    Updates the current prompt AND saves a version snapshot.
    """
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    # Upsert current prompt
    cur.execute("""
      INSERT INTO prompts (name, prompt) VALUES (?, ?)
      ON CONFLICT(name) DO UPDATE SET prompt=excluded.prompt
    """, (name, prompt_text))

    # Save version snapshot
    cur.execute("""
      INSERT INTO prompt_versions (name, prompt) VALUES (?, ?)
    """, (name, prompt_text))

    conn.commit()
    conn.close()


def get_prompt_versions(name: str = "base_prompt", limit: int = 10) -> List[Dict]:
    """
    Returns latest versions (most recent first).
    """
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
      SELECT id, created_at, prompt
      FROM prompt_versions
      WHERE name=?
      ORDER BY id DESC
      LIMIT ?
    """, (name, limit))
    rows = cur.fetchall()
    conn.close()

    return [
        {"id": r[0], "created_at": r[1], "prompt": r[2]}
        for r in rows
    ]


def get_latest_version(name: str = "base_prompt") -> Optional[Dict]:
    versions = get_prompt_versions(name=name, limit=1)
    return versions[0] if versions else None


def rollback_prompt(version_id: int, name: str = "base_prompt") -> Optional[str]:
    """
    Rollback current prompt to a previous version_id.
    Also saves a new version snapshot after rollback.
    """
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    cur.execute("""
      SELECT prompt FROM prompt_versions
      WHERE id=? AND name=?
    """, (version_id, name))
    row = cur.fetchone()

    if not row:
        conn.close()
        return None

    prompt_text = row[0]

    # Set as current prompt
    cur.execute("""
      INSERT INTO prompts (name, prompt) VALUES (?, ?)
      ON CONFLICT(name) DO UPDATE SET prompt=excluded.prompt
    """, (name, prompt_text))

    # Save snapshot of rollback
    cur.execute("""
      INSERT INTO prompt_versions (name, prompt) VALUES (?, ?)
    """, (name, prompt_text))

    conn.commit()
    conn.close()
    return prompt_text
