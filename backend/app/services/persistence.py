"""
Local persistence layer.

User state is held in memory for fast access (centroids are numpy arrays, not 
worth round-tripping to disk on every read), but every mutation gets mirrored 
to SQLite so a backend restart doesn't lose the user's saves/dismisses/chat history.

Schema is intentionally narrow — just enough to reconstruct UserState on boot.
The 7-table canonical Supabase schema (see schema.sql) is what production uses;
this is the local-development analogue for the columns that actually mutate.

Toggle PERSISTENCE_DB env var to point elsewhere. Default: ./local_state.db.
"""

import json
import os
import sqlite3
import threading
import numpy as np
from pathlib import Path
from typing import Optional

DB_PATH = os.environ.get(
    "PERSISTENCE_DB", 
    str(Path(__file__).resolve().parent.parent.parent / "local_state.db")
)

_lock = threading.Lock()


def _conn():
    c = sqlite3.connect(DB_PATH, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


def init_db():
    """Create tables if they don't exist. Safe to call repeatedly."""
    with _lock, _conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS user_state (
            user_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            -- JSON-serialised priors. Centroids stored as base64 numpy arrays.
            hard_prior_json TEXT NOT NULL,
            declared_prior_json TEXT NOT NULL,
            emerging_prior_json TEXT NOT NULL,
            -- Saved/dismissed sets as JSON arrays
            saved_skus_json TEXT NOT NULL DEFAULT '[]',
            saved_outfits_json TEXT NOT NULL DEFAULT '[]',
            dismissed_skus_json TEXT NOT NULL DEFAULT '[]',
            cluster_engagement_json TEXT NOT NULL DEFAULT '{}'
        );

        CREATE TABLE IF NOT EXISTS events (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            target_type TEXT,
            target_id TEXT,
            payload_json TEXT,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_events_user ON events(user_id, created_at);

        CREATE TABLE IF NOT EXISTS chat_messages (
            chat_id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            parsed_intent_json TEXT,
            page_context_json TEXT,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_chat_user ON chat_messages(user_id, created_at);
        """)
    print(f"  SQLite ready at {DB_PATH}")


def _array_to_b64(arr) -> Optional[str]:
    if arr is None:
        return None
    import base64
    return base64.b64encode(arr.astype('float32').tobytes()).decode('ascii')


def _b64_to_array(s: Optional[str]):
    if s is None:
        return None
    import base64
    return np.frombuffer(base64.b64decode(s), dtype='float32').copy()


def _serialise_prior(prior: dict, has_centroids: bool = False) -> str:
    """JSON-serialise a prior dict, encoding centroids as base64 if present."""
    out = {}
    for k, v in prior.items():
        if isinstance(v, np.ndarray):
            out[k] = {"__np__": True, "data": _array_to_b64(v)}
        elif k == 'tag_distribution' or k == 'rejected_tags':
            # defaultdict -> regular nested dict
            out[k] = {field: dict(d) for field, d in v.items()}
        else:
            out[k] = v
    return json.dumps(out)


def _deserialise_prior(s: str) -> dict:
    raw = json.loads(s)
    out = {}
    for k, v in raw.items():
        if isinstance(v, dict) and v.get("__np__"):
            out[k] = _b64_to_array(v["data"])
        else:
            out[k] = v
    return out


def save_user_state(user):
    """Mirror in-memory UserState to SQLite. Called after every mutation."""
    from datetime import datetime
    now = datetime.utcnow().isoformat()
    
    hard_json = _serialise_prior(user.hard_prior)
    declared_json = _serialise_prior(user.declared_prior)
    emerging_json = _serialise_prior(user.emerging_prior)
    
    saved_skus = json.dumps(list(user.saved_skus))
    saved_outfits = json.dumps(list(user.saved_outfits))
    dismissed_skus = json.dumps(list(user.dismissed_skus))
    cluster_eng = json.dumps(dict(user.cluster_engagement))
    
    with _lock, _conn() as c:
        c.execute("""
            INSERT INTO user_state 
                (user_id, created_at, updated_at,
                 hard_prior_json, declared_prior_json, emerging_prior_json,
                 saved_skus_json, saved_outfits_json, dismissed_skus_json, cluster_engagement_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                updated_at = excluded.updated_at,
                hard_prior_json = excluded.hard_prior_json,
                declared_prior_json = excluded.declared_prior_json,
                emerging_prior_json = excluded.emerging_prior_json,
                saved_skus_json = excluded.saved_skus_json,
                saved_outfits_json = excluded.saved_outfits_json,
                dismissed_skus_json = excluded.dismissed_skus_json,
                cluster_engagement_json = excluded.cluster_engagement_json
        """, (
            user.user_id, now, now,
            hard_json, declared_json, emerging_json,
            saved_skus, saved_outfits, dismissed_skus, cluster_eng
        ))


def load_user_state(user_id: str):
    """Reconstruct UserState from SQLite. Returns None if not found."""
    from collections import defaultdict
    from .state import UserState  # local import to avoid circular
    
    with _lock, _conn() as c:
        row = c.execute(
            "SELECT * FROM user_state WHERE user_id = ?", (user_id,)
        ).fetchone()
    
    if row is None:
        return None
    
    user = UserState(user_id=user_id)
    
    # Hard prior
    hard = _deserialise_prior(row['hard_prior_json'])
    user.hard_prior = {
        "confidence": hard.get("confidence", 0.0),
        "tag_distribution": defaultdict(lambda: defaultdict(float),
            {field: defaultdict(float, d) for field, d in hard.get("tag_distribution", {}).items()}),
        "context": hard.get("context", {}),
        "exclusions": hard.get("exclusions", []),
    }
    
    # Declared prior
    decl = _deserialise_prior(row['declared_prior_json'])
    user.declared_prior = {
        "confidence":