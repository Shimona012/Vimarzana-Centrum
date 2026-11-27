
"""
investigator / history.py
===========================
Case history storage — Firebase Firestore (cloud, syncs across devices)
with automatic SQLite fallback (local, works offline).

Setup (Firebase):
  1. Create a project at console.firebase.google.com
  2. Project Settings → Service Accounts → Generate new private key
  3. Save the downloaded JSON as firebase_key.json in the project folder
  4. Add to .env:  FIREBASE_CREDENTIALS_JSON=firebase_key.json

If FIREBASE_CREDENTIALS_JSON is not set, falls back to local SQLite
at data/history.db — everything still works, just not synced.

Public API (same regardless of backend):
  init_db()
  save_case(case_dict)   → bool
  list_cases(...)        → dict
  get_case(case_id)      → dict | None
  delete_case(case_id)   → bool
  get_stats()            → dict
"""

from contextlib import contextmanager
import datetime, json, os, sqlite3, tempfile
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# ── backend selection ──────────────────────────────────────────────────────────

_CREDS_FILE    = os.getenv("FIREBASE_CREDENTIALS_JSON", "")
_CREDS_CONTENT = os.getenv("FIREBASE_CREDENTIALS_JSON_CONTENT", "")
_USE_FIREBASE  = False

if _CREDS_CONTENT:
    try:
        import firebase_admin
        from firebase_admin import credentials, firestore
        cert_data = json.loads(_CREDS_CONTENT) if isinstance(_CREDS_CONTENT, str) and _CREDS_CONTENT.strip().startswith("{") else _CREDS_CONTENT
        _cred = credentials.Certificate(cert_data)
        if not firebase_admin._apps:
            firebase_admin.initialize_app(_cred)
        _db  = firestore.client()
        _COL = _db.collection("vimarzana_cases")
        _USE_FIREBASE = True
        print("[vimarzana] Firebase Firestore connected OK (from env content)")
    except Exception as e:
        print(f"[vimarzana] Firebase init from env failed ({e}) -- falling back to SQLite")
        _USE_FIREBASE = False
elif _CREDS_FILE and Path(_CREDS_FILE).exists():
    try:
        import firebase_admin
        from firebase_admin import credentials, firestore
        _cred = credentials.Certificate(_CREDS_FILE)
        if not firebase_admin._apps:
            firebase_admin.initialize_app(_cred)
        _db  = firestore.client()
        _COL = _db.collection("vimarzana_cases")
        _USE_FIREBASE = True
        print("[vimarzana] Firebase Firestore connected OK (from file)")
    except Exception as e:
        print(f"[vimarzana] Firebase init from file failed ({e}) -- falling back to SQLite")
        _USE_FIREBASE = False

# ── SQLite fallback setup ──────────────────────────────────────────────────────

_DB_PATH = (Path(os.environ["DATA_DIR"]) if os.environ.get("DATA_DIR") else Path(__file__).parent / "data") / "history.db"


@contextmanager
def _connect():
    _DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(_DB_PATH))
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ══════════════════════════════════════════════════════════════════════════════
#  PUBLIC API
# ══════════════════════════════════════════════════════════════════════════════

def init_db():
    """
    Initialise storage. Called once on server startup.
    Firebase: no-op (schema-less).
    SQLite: creates the cases table and indexes if not present.
    """
    if _USE_FIREBASE:
        return  # Firestore is schema-less, nothing to create
    with _connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS cases (
                id           TEXT PRIMARY KEY,
                created_at   TEXT NOT NULL,
                subject      TEXT NOT NULL,
                source_type  TEXT NOT NULL,
                source_label TEXT NOT NULL,
                category     TEXT NOT NULL DEFAULT 'General',
                status       TEXT NOT NULL DEFAULT 'open',
                score        INTEGER NOT NULL DEFAULT 0,
                verdict      TEXT NOT NULL DEFAULT '',
                case_json    TEXT NOT NULL,
                user_id      TEXT NOT NULL DEFAULT 'local-user',
                is_public    INTEGER NOT NULL DEFAULT 0
            )
        """)
        for col_sql in (
            "ALTER TABLE cases ADD COLUMN user_id TEXT NOT NULL DEFAULT 'local-user'",
            "ALTER TABLE cases ADD COLUMN is_public INTEGER NOT NULL DEFAULT 0",
        ):
            try:
                conn.execute(col_sql)
                conn.commit()
            except Exception:
                pass
        conn.execute("CREATE INDEX IF NOT EXISTS idx_created_at ON cases(created_at DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_category   ON cases(category)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_user_id    ON cases(user_id)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS contact_messages (
                id         TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                name       TEXT NOT NULL,
                email      TEXT NOT NULL,
                category   TEXT NOT NULL DEFAULT 'General',
                message    TEXT NOT NULL,
                user_id    TEXT NOT NULL DEFAULT 'anonymous'
            )
        """)
        conn.commit()


def save_case(case_dict: dict, user_id: str = "local-user") -> bool:
    """Save or overwrite a case. Returns True on success."""
    try:
        if _USE_FIREBASE:
            return _fb_save(case_dict, user_id)
        return _sq_save(case_dict, user_id)
    except Exception as e:
        print(f"[history] save_case error: {e}")
        return False


def list_cases(
    limit: int = 20,
    offset: int = 0,
    category: str | None = None,
    search: str | None = None,
    user_id: str = "local-user",
) -> dict:
    """List past cases for this user, newest first."""
    try:
        if _USE_FIREBASE:
            return _fb_list(limit, offset, category, search, user_id)
        return _sq_list(limit, offset, category, search, user_id)
    except Exception as e:
        return {"cases": [], "total": 0, "limit": limit, "offset": offset, "error": str(e)}


def get_case(case_id: str, user_id: str = "local-user") -> dict | None:
    """Load a full case by ID, strictly verifying ownership by user_id."""
    if not case_id or not user_id or user_id == "any":
        return None
    try:
        if _USE_FIREBASE:
            return _fb_get(case_id, user_id)
        return _sq_get(case_id, user_id)
    except Exception as e:
        print(f"[history] get_case error: {e}")
        return None


def get_public_case(case_id: str) -> dict | None:
    """Load a case only if it has been explicitly marked is_public=True."""
    if not case_id:
        return None
    try:
        data = _fb_get_public(case_id) if _USE_FIREBASE else _sq_get_public(case_id)
        if not data:
            return None
        # Strip private internal fields before public return
        sanitized = {k: v for k, v in data.items() if k not in ("_user_id", "_source_text")}
        return sanitized
    except Exception as e:
        print(f"[history] get_public_case error: {e}")
        return None


def set_case_public(case_id: str, is_public: bool, user_id: str) -> bool:
    """Set whether a case owned by user_id is publicly accessible via /share/{case_id}."""
    if not case_id or not user_id or user_id == "any":
        return False
    try:
        case = get_case(case_id, user_id)
        if not case:
            return False
        case["is_public"] = bool(is_public)
        return save_case(case, user_id)
    except Exception as e:
        print(f"[history] set_case_public error: {e}")
        return False


def delete_case(case_id: str, user_id: str = "local-user") -> bool:
    """Delete a case strictly owned by this user."""
    if not case_id or not user_id or user_id == "any":
        return False
    try:
        if _USE_FIREBASE:
            return _fb_delete(case_id, user_id)
        return _sq_delete(case_id, user_id)
    except Exception:
        return False


def get_stats(user_id: str = "local-user") -> dict:
    """Summary stats for this user's history sidebar."""
    try:
        if _USE_FIREBASE:
            return _fb_stats(user_id)
        return _sq_stats(user_id)
    except Exception:
        return {"total_cases": 0, "avg_score": 0, "categories": []}


# ══════════════════════════════════════════════════════════════════════════════
#  FIREBASE FIRESTORE IMPLEMENTATION
# ══════════════════════════════════════════════════════════════════════════════

try:
    from google.cloud.firestore_v1.base_query import FieldFilter
    def _fs_where(query_or_col, field: str, op: str, value):
        return query_or_col.where(filter=FieldFilter(field, op, value))
except Exception:
    def _fs_where(query_or_col, field: str, op: str, value):
        return query_or_col.where(field, op, value)


def _parse_date(d_str: str) -> float:
    import datetime
    if not d_str:
        return 0.0
    for fmt in ("%d %b %Y %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%d %b %Y"):
        try:
            return datetime.datetime.strptime(d_str.strip(), fmt).timestamp()
        except Exception:
            pass
    return 0.0


def _fb_meta(case_dict: dict, user_id: str) -> dict:
    """Extract the lightweight metadata fields stored at Firestore doc level."""
    cred = case_dict.get("credibility", {})
    return {
        "id":           case_dict.get("case_id", "unknown"),
        "user_id":      user_id,
        "is_public":    bool(case_dict.get("is_public", False)),
        "created_at":   case_dict.get("created_at", ""),
        "subject":      case_dict.get("subject", "")[:300],
        "source_type":  case_dict.get("source_type", "text"),
        "source_label": case_dict.get("source_label", "")[:500],
        "category":     case_dict.get("category", "General"),
        "status":       case_dict.get("status", "open"),
        "score":        cred.get("score", 0),
        "verdict":      cred.get("verdict", "")[:300],
        "case_json":    json.dumps(case_dict),
    }


def _fb_save(case_dict: dict, user_id: str) -> bool:
    case_id = case_dict.get("case_id", "unknown")
    _COL.document(case_id).set(_fb_meta(case_dict, user_id))
    return True


def _fb_list(limit, offset, category, search, user_id) -> dict:
    query = _fs_where(_COL, "user_id", "==", user_id)
    if category:
        query = _fs_where(query, "category", "==", category)
    try:
        ordered = query.order_by("created_at", direction="DESCENDING")
        fetch_limit = limit + offset + (100 if search else 0)
        docs = list(ordered.limit(fetch_limit).stream())
    except Exception:
        docs = list(query.stream())

    rows = []
    for doc in docs:
        d = doc.to_dict()
        if d.get("user_id") != user_id:
            continue
        if search:
            s = search.lower()
            if not any(s in (d.get(f, "") or "").lower()
                       for f in ("subject", "source_label", "category", "id")):
                continue
        rows.append({k: d[k] for k in
                     ("id","created_at","subject","source_type",
                      "source_label","category","status","score","verdict")
                     if k in d})
    rows.sort(key=lambda x: _parse_date(x.get("created_at", "")), reverse=True)
    total = len(rows)
    paged = rows[offset: offset + limit]
    return {"cases": paged, "total": total, "limit": limit, "offset": offset}


def _fb_get(case_id: str, user_id: str) -> dict | None:
    doc = _COL.document(case_id).get()
    if doc.exists:
        d = doc.to_dict()
        if d.get("user_id") != user_id:
            return None
        return json.loads(d.get("case_json", "{}"))
    return None


def _fb_get_public(case_id: str) -> dict | None:
    doc = _COL.document(case_id).get()
    if doc.exists:
        d = doc.to_dict()
        if d.get("is_public") is not True:
            return None
        parsed = json.loads(d.get("case_json", "{}"))
        if not parsed.get("is_public"):
            return None
        return parsed
    return None


def _fb_delete(case_id: str, user_id: str) -> bool:
    doc_ref = _COL.document(case_id)
    doc = doc_ref.get()
    if not doc.exists:
        return False
    d = doc.to_dict()
    if d.get("user_id") != user_id:
        return False
    doc_ref.delete()
    return True


def _fb_stats(user_id: str) -> dict:
    docs  = list(_fs_where(_COL, "user_id", "==", user_id).stream())
    total = len(docs)
    if not total:
        return {"total_cases": 0, "avg_score": 0, "categories": []}
    scores = [d.to_dict().get("score", 0) for d in docs]
    avg    = round(sum(scores) / total)
    cat_counts: dict[str, int] = {}
    for d in docs:
        cat = d.to_dict().get("category", "General")
        cat_counts[cat] = cat_counts.get(cat, 0) + 1
    categories = sorted(
        [{"category": k, "count": v} for k, v in cat_counts.items()],
        key=lambda x: x["count"], reverse=True
    )[:8]
    return {"total_cases": total, "avg_score": avg, "categories": categories}


# ══════════════════════════════════════════════════════════════════════════════
#  SQLITE FALLBACK IMPLEMENTATION  (user_id stored in extra column)
# ══════════════════════════════════════════════════════════════════════════════

def _sq_ensure_columns(conn: sqlite3.Connection):
    for col_sql in (
        "ALTER TABLE cases ADD COLUMN user_id TEXT NOT NULL DEFAULT 'local-user'",
        "ALTER TABLE cases ADD COLUMN is_public INTEGER NOT NULL DEFAULT 0",
    ):
        try:
            conn.execute(col_sql)
            conn.commit()
        except Exception:
            pass


def _sq_save(case_dict: dict, user_id: str) -> bool:
    cred = case_dict.get("credibility", {})
    with _connect() as conn:
        _sq_ensure_columns(conn)
        conn.execute("""
            INSERT OR REPLACE INTO cases
              (id, created_at, subject, source_type, source_label,
               category, status, score, verdict, case_json, user_id, is_public)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            case_dict.get("case_id", "unknown"),
            case_dict.get("created_at", ""),
            case_dict.get("subject", "")[:300],
            case_dict.get("source_type", "text"),
            case_dict.get("source_label", "")[:500],
            case_dict.get("category", "General"),
            case_dict.get("status", "open"),
            cred.get("score", 0),
            cred.get("verdict", "")[:300],
            json.dumps(case_dict),
            user_id,
            1 if case_dict.get("is_public") else 0,
        ))
        conn.commit()
    return True


def _sq_owner_clause(user_id: str) -> tuple[str, list]:
    if user_id == "local-user":
        return "(user_id = ? OR user_id IS NULL)", [user_id]
    return "user_id = ?", [user_id]


def _sq_list(limit, offset, category, search, user_id) -> dict:
    with _connect() as conn:
        _sq_ensure_columns(conn)
        owner_sql, params = _sq_owner_clause(user_id)
        where_parts = [owner_sql]
        if category:
            where_parts.append("category = ?")
            params.append(category)
        if search:
            where_parts.append("(subject LIKE ? OR source_label LIKE ? OR category LIKE ?)")
            s = f"%{search}%"
            params.extend([s, s, s])
        where = "WHERE " + " AND ".join(where_parts)
        total = conn.execute(f"SELECT COUNT(*) FROM cases {where}", params).fetchone()[0]
        rows  = conn.execute(
            f"""SELECT id, created_at, subject, source_type,
                       source_label, category, status, score, verdict
                FROM cases {where} ORDER BY created_at DESC LIMIT ? OFFSET ?""",
            params + [limit, offset],
        ).fetchall()
        return {"cases": [dict(r) for r in rows], "total": total,
                "limit": limit, "offset": offset}


def _sq_get(case_id: str, user_id: str) -> dict | None:
    with _connect() as conn:
        _sq_ensure_columns(conn)
        row = conn.execute(
            "SELECT case_json, user_id FROM cases WHERE id = ?", (case_id,)
        ).fetchone()
        if row:
            if user_id == "local-user":
                if row["user_id"] not in ("local-user", None):
                    return None
            elif row["user_id"] != user_id:
                return None
            return json.loads(row["case_json"])
    return None


def _sq_get_public(case_id: str) -> dict | None:
    with _connect() as conn:
        _sq_ensure_columns(conn)
        row = conn.execute(
            "SELECT case_json, is_public FROM cases WHERE id = ? AND is_public = 1", (case_id,)
        ).fetchone()
        if row:
            data = json.loads(row["case_json"])
            if data.get("is_public"):
                return data
    return None


def _sq_delete(case_id: str, user_id: str) -> bool:
    with _connect() as conn:
        _sq_ensure_columns(conn)
        owner_sql, params = _sq_owner_clause(user_id)
        cursor = conn.execute(
            f"DELETE FROM cases WHERE id = ? AND {owner_sql}",
            [case_id] + params,
        )
        conn.commit()
        return cursor.rowcount > 0


def _sq_stats(user_id: str) -> dict:
    with _connect() as conn:
        _sq_ensure_columns(conn)
        owner_sql, params = _sq_owner_clause(user_id)
        total = conn.execute(
            f"SELECT COUNT(*) FROM cases WHERE {owner_sql}", params
        ).fetchone()[0]
        avg_score = conn.execute(
            f"SELECT AVG(score) FROM cases WHERE {owner_sql}", params
        ).fetchone()[0] or 0
        cats = conn.execute(
            f"""SELECT category, COUNT(*) as count FROM cases
                WHERE {owner_sql}
                GROUP BY category ORDER BY count DESC LIMIT 8""",
            params,
        ).fetchall()
        return {"total_cases": total, "avg_score": round(avg_score),
                "categories": [dict(r) for r in cats]}


def save_contact_message(
    name: str,
    email: str,
    category: str,
    message: str,
    user_id: str = "anonymous",
) -> str:
    """Persist an investigative desk dispatch to Firestore (or SQLite fallback)."""
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    msg_id = f"MSG-{now_utc.strftime('%Y%m%d%H%M%S')}-{os.urandom(3).hex().upper()}"
    created_at = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    payload = {
        "id": msg_id,
        "created_at": created_at,
        "name": (name or "").strip()[:120],
        "email": (email or "").strip()[:200],
        "category": (category or "General").strip()[:60] or "General",
        "message": (message or "").strip()[:4000],
        "user_id": (user_id or "anonymous").strip()[:120] or "anonymous",
    }
    if _USE_FIREBASE:
        _db.collection("contact_messages").document(msg_id).set(payload)
        return msg_id

    with _connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS contact_messages (
                id         TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                name       TEXT NOT NULL,
                email      TEXT NOT NULL,
                category   TEXT NOT NULL DEFAULT 'General',
                message    TEXT NOT NULL,
                user_id    TEXT NOT NULL DEFAULT 'anonymous'
            )
        """)
        conn.execute(
            """INSERT INTO contact_messages
               (id, created_at, name, email, category, message, user_id)
               VALUES (?,?,?,?,?,?,?)""",
            (
                payload["id"],
                payload["created_at"],
                payload["name"],
                payload["email"],
                payload["category"],
                payload["message"],
                payload["user_id"],
            ),
        )
        conn.commit()
    return msg_id
