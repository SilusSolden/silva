"""Custom local brain: indexes every Python file under a project into SQLite
once, then answers keyword queries with sub-millisecond SQL lookups.

Designed to stay lightweight on a 32 GB / 7600X / RTX 5070 system:
- Only text metadata is stored (paths, function/class names, short keyword
  snippets) — never whole file contents.
- One indexing pass; after that all searches are plain SQL.
- Thread-safe: connections are created per call, WAL mode allows concurrent
  readers while a background indexer writes.
"""

from __future__ import annotations

import ast
import math
import os
import re
import sqlite3
import threading
import time
from collections import Counter
from dataclasses import dataclass
from typing import Optional

_DEFAULT_DB = "custom_ai_brain.db"
_IGNORE_DIRS = {
    ".venv", "venv", "__pycache__", ".git", ".kilo", "node_modules",
    "factorio", "factorio_bot", "split_instance", "split-instance",
}

_index_lock = threading.RLock()


def purge_old_topic(db_path: str = _DEFAULT_DB, keyword: str = "factorio") -> int:
    """Wipe stale old-topic rows from the AI memory/knowledge
    tables so they can never outscore new code again. Returns rows deleted."""
    keyword_pattern = f"%{keyword.lower()}%"
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        cur.execute(
            "DELETE FROM knowledge WHERE LOWER(topic) LIKE ? OR LOWER(idea_text) LIKE ? OR LOWER(code_template) LIKE ?",
            (keyword_pattern, keyword_pattern, keyword_pattern),
        )
        deleted = cur.rowcount
        conn.commit()
        return int(deleted)
    finally:
        conn.close()


def force_reindex(project_path: str, *, db_path: str = _DEFAULT_DB) -> int:
    """Drop and rebuild the file/keyword/symbol tables from scratch.

    Use this to clear out append-only stale index rows (old experiments,
    old update logs) before re-scanning so old records cannot linger.
    """
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        cur.execute("DROP TABLE IF EXISTS symbols")
        cur.execute("DROP TABLE IF EXISTS keywords")
        cur.execute("DROP TABLE IF EXISTS files")
        conn.commit()
    finally:
        conn.close()
    return index_project(project_path, db_path=db_path)


def scan_newest_files_first(
    project_path: str,
    keywords,
    *,
    max_age_days: int | None = 14,
    limit: int = 3,
    db_path: str = _DEFAULT_DB,
) -> list[tuple[str, float, list[str]]]:
    """Scan files for keywords, sort newest-modified-first so brand-new
    features always appear above old update logs.

    Returns up to `limit` entries of (path, mtime, [matched keywords]).
    """
    if not keywords:
        return []
    kw_lower = [str(k).lower() for k in keywords]
    ignore_dirs = set(_IGNORE_DIRS)
    cutoff_time = None
    if max_age_days is not None:
        cutoff_time = time.time() - (max_age_days * 86400)

    matches: list[tuple[bool, float, str, list[str]]] = []
    for root, dirs, files in os.walk(project_path):
        dirs[:] = [d for d in dirs if d not in ignore_dirs]
        for file in files:
            if not file.endswith(".py"):
                continue
            full_path = os.path.join(root, file)
            try:
                st = os.stat(full_path)
                mod_time = st.st_mtime
            except OSError:
                continue
            try:
                with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read().lower()
            except OSError:
                continue
            hit_kws = [k for k in kw_lower if k in content or k in file.lower()]
            if not hit_kws:
                continue
            is_recent = True if cutoff_time is None else mod_time >= cutoff_time
            matches.append((is_recent, mod_time, full_path, hit_kws))

    # newest & most recent first; old update logs sink to the bottom
    matches.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [(path, mod_time, kws) for _recent, mod_time, path, kws in matches[:limit]]


def clear_chat_history(path: str = "chat_history.json") -> bool:
    """Reset persisted chat history to empty on startup so yesterday's topic
    (old troubleshooting, old updates) never bleeds into today's session.
    Returns True if a file was removed/reset."""
    try:
        if os.path.exists(path):
            os.remove(path)
            return True
    except OSError:
        pass
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write("[]")
        return True
    except OSError:
        pass
    return False


def _connect(db_path: str = _DEFAULT_DB) -> sqlite3.Connection:
    """Open a thread-safe connection; enables WAL for concurrent reads."""
    conn = sqlite3.connect(db_path, check_same_thread=False, timeout=30.0)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            path TEXT UNIQUE NOT NULL,
            mtime REAL NOT NULL,
            size INTEGER NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS symbols (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_id INTEGER NOT NULL,
            kind TEXT NOT NULL,          -- 'function' or 'class'
            name TEXT NOT NULL,
            lineno INTEGER NOT NULL,
            FOREIGN KEY(file_id) REFERENCES files(id) ON DELETE CASCADE
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS keywords (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_id INTEGER NOT NULL,
            keyword TEXT NOT NULL,
            FOREIGN KEY(file_id) REFERENCES files(id) ON DELETE CASCADE
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_symbols_file ON symbols(file_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_symbols_name ON symbols(name)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_keywords_file ON keywords(file_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_keywords_word ON keywords(keyword)")
    conn.commit()
    return conn


def _extract_keywords(source: str) -> set[str]:
    """Cheap keyword set: identifiers + file-visible words from comments."""
    words = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", source))
    # Drop common noise so the index stays small.
    noise = {
        "the", "and", "or", "if", "else", "for", "while", "with", "as", "is",
        "not", "in", "to", "of", "a", "an", "on", "at", "by", "from", "import",
        "return", "def", "class", "self", "None", "True", "False",
    }
    return {w.lower() for w in words if len(w) >= 3 and w.lower() not in noise}


def _parse_file(path: str) -> tuple[list[tuple[str, int]], list[tuple[str, int]], set[str]]:
    """Return (functions, classes, keyword_set) for one Python file."""
    funcs: list[tuple[str, int]] = []
    classes: list[tuple[str, int]] = []
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            source = f.read()
        tree = ast.parse(source, filename=path)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                funcs.append((node.name, node.lineno))
            elif isinstance(node, ast.ClassDef):
                classes.append((node.name, node.lineno))
    except Exception:
        pass
    keywords = _extract_keywords(source)
    return funcs, classes, keywords


def index_project(
    project_path: str,
    *,
    db_path: str = _DEFAULT_DB,
    progress: Optional[callable] = None,
) -> int:
    """Index every .py file under project_path into SQLite.

    Skips files whose mtime/size already match (incremental re-index).
    Returns the number of files indexed (new or changed).
    """
    project_path = os.path.abspath(project_path)
    conn = _connect(db_path)
    indexed = 0
    try:
        cur = conn.cursor()
        for root, dirs, files in os.walk(project_path):
            dirs[:] = [d for d in dirs if d not in _IGNORE_DIRS]
            for file in files:
                if not file.endswith(".py"):
                    continue
                full_path = os.path.join(root, file)
                try:
                    st = os.stat(full_path)
                except OSError:
                    continue
                row = cur.execute(
                    "SELECT mtime, size FROM files WHERE path = ?", (full_path,)
                ).fetchone()
                if row and row[0] == st.st_mtime and row[1] == st.st_size:
                    continue  # already up to date
                funcs, classes, keywords = _parse_file(full_path)
                if row:
                    cur.execute("DELETE FROM symbols WHERE file_id = ?", (row[0],))
                    cur.execute("DELETE FROM keywords WHERE file_id = ?", (row[0],))
                    file_id = row[0]
                    cur.execute(
                        "UPDATE files SET mtime = ?, size = ? WHERE id = ?",
                        (st.st_mtime, st.st_size, file_id),
                    )
                else:
                    cur.execute(
                        "INSERT INTO files (path, mtime, size) VALUES (?, ?, ?)",
                        (full_path, st.st_mtime, st.st_size),
                    )
                    file_id = cur.lastrowid
                for name, lineno in funcs:
                    cur.execute(
                        "INSERT INTO symbols (file_id, kind, name, lineno) "
                        "VALUES (?, 'function', ?, ?)",
                        (file_id, name, lineno),
                    )
                for name, lineno in classes:
                    cur.execute(
                        "INSERT INTO symbols (file_id, kind, name, lineno) "
                        "VALUES (?, 'class', ?, ?)",
                        (file_id, name, lineno),
                    )
                for kw in keywords:
                    cur.execute(
                        "INSERT INTO keywords (file_id, keyword) VALUES (?, ?)",
                        (file_id, kw.lower()),
                    )
                conn.commit()
                indexed += 1
                if progress:
                    try:
                        progress(indexed)
                    except Exception:
                        pass
    finally:
        conn.close()
    return indexed


@dataclass
class SymbolMatch:
    path: str
    kind: str
    name: str
    lineno: int


def search_symbols(
    query: str,
    *,
    db_path: str = _DEFAULT_DB,
    limit: int = 10,
) -> list[SymbolMatch]:
    """Fast SQL lookup: find symbols whose name or file path contains query words."""
    words = [w.lower() for w in re.findall(r"\w+", query or "") if len(w) >= 2]
    if not words:
        return []
    conn = _connect(db_path)
    try:
        cur = conn.cursor()
        # Build a query that scores matches by how many query words appear.
        clauses = []
        params: list[str] = []
        for w in words:
            clauses.append("(LOWER(s.name) LIKE ? OR LOWER(f.path) LIKE ?)")
            params.extend([f"%{w}%", f"%{w}%"])
        where = " OR ".join(clauses)
        sql = (
            "SELECT DISTINCT f.path, s.kind, s.name, s.lineno "
            "FROM symbols s JOIN files f ON f.id = s.file_id "
            f"WHERE {where} "
            "ORDER BY f.path, s.lineno "
            f"LIMIT {int(limit)}"
        )
        rows = cur.execute(sql, params).fetchall()
        return [SymbolMatch(*r) for r in rows]
    finally:
        conn.close()


def search_keywords(
    keywords: list[str],
    *,
    db_path: str = _DEFAULT_DB,
    limit: int = 5,
) -> list[tuple[str, list[str]]]:
    """Return up to `limit` files that contain all of the given keywords.

    Each entry is (path, [matched keywords]).
    """
    if not keywords:
        return []
    kws = [k.lower() for k in keywords]
    conn = _connect(db_path)
    try:
        cur = conn.cursor()
        # Find file_ids that contain every keyword.
        placeholders = ",".join("?" for _ in kws)
        sql = (
            "SELECT k.file_id, GROUP_CONCAT(DISTINCT k.keyword) "
            f"FROM keywords k WHERE k.keyword IN ({placeholders}) "
            "GROUP BY k.file_id "
            "HAVING COUNT(DISTINCT k.keyword) = ? "
            f"LIMIT {int(limit)}"
        )
        rows = cur.execute(sql, (*kws, len(kws))).fetchall()
        results: list[tuple[str, list[str]]] = []
        for file_id, matched in rows:
            path_row = cur.execute(
                "SELECT path FROM files WHERE id = ?", (file_id,)
            ).fetchone()
            if path_row:
                results.append((path_row[0], matched.split(",")))
        return results
    finally:
        conn.close()


def get_symbols_for_file(
    path: str,
    *,
    db_path: str = _DEFAULT_DB,
) -> list[SymbolMatch]:
    """List all indexed symbols for a single file."""
    conn = _connect(db_path)
    try:
        cur = conn.cursor()
        row = cur.execute("SELECT id FROM files WHERE path = ?", (path,)).fetchone()
        if not row:
            return []
        file_id = row[0]
        rows = cur.execute(
            "SELECT kind, name, lineno FROM symbols WHERE file_id = ? "
            "ORDER BY lineno",
            (file_id,),
        ).fetchall()
        return [SymbolMatch(path, kind, name, lineno) for kind, name, lineno in rows]
    finally:
        conn.close()


def indexed_file_count(
    *,
    db_path: str = _DEFAULT_DB,
) -> int:
    conn = _connect(db_path)
    try:
        row = conn.execute("SELECT COUNT(*) FROM files").fetchone()
        return int(row[0]) if row else 0
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Local memory database: a small sqlite brain that lives next to your project.
# No pre-made weights, no network, no heavy models — just keyword cosine
# similarity over patterns you teach it once. Safe on 32 GB RAM / a 7600X /
# RTX 5070 because it only touches disk for tiny text rows.
# ---------------------------------------------------------------------------

_MEMORY_DB_PATH = "custom_ai_brain.db"
_memory_lock = threading.RLock()
_memory_conn_cache: Optional[sqlite3.Connection] = None


def _memory_conn() -> sqlite3.Connection:
    """Open (and create) the shared memory database connection."""
    global _memory_conn_cache
    with _memory_lock:
        if _memory_conn_cache is None:
            _memory_conn_cache = sqlite3.connect(_MEMORY_DB_PATH, check_same_thread=False)
            _memory_conn_cache.execute(
                """
                CREATE TABLE IF NOT EXISTS knowledge (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    topic TEXT,
                    idea_text TEXT,
                    code_template TEXT
                )
                """
            )
            _memory_conn_cache.commit()
        return _memory_conn_cache


def teach_ai(topic: str, idea_text: str, code_template: str = "") -> None:
    """Permanently remember a new idea or code pattern in the local brain."""
    conn = _memory_conn()
    with _memory_lock:
        conn.execute(
            "INSERT INTO knowledge (topic, idea_text, code_template) VALUES (?, ?, ?)",
            (str(topic).lower(), str(idea_text), str(code_template)),
        )
        conn.commit()


def search_knowledge(query: str):
    """Find the closest stored idea/template using pure-Python cosine similarity.

    Returns (topic, idea_text, code_template) or None when nothing matches.
    """
    query_words = Counter(re.findall(r"\w+", str(query or "").lower()))
    if not query_words:
        return None
    conn = _memory_conn()
    with _memory_lock:
        cursor = conn.cursor()
        cursor.execute("SELECT topic, idea_text, code_template FROM knowledge")
        rows = cursor.fetchall()

    best_match = None
    best_score = 0.0
    mag1 = math.sqrt(sum(v ** 2 for v in query_words.values()))

    for topic, idea, code in rows:
        doc_words = Counter(
            re.findall(r"\w+", f"{topic or ''} {idea or ''}".lower())
        )
        common = set(query_words.keys()) & set(doc_words.keys())
        dot_product = sum(query_words[w] * doc_words[w] for w in common)
        mag2 = math.sqrt(sum(v ** 2 for v in doc_words.values()))
        score = dot_product / (mag1 * mag2) if (mag1 and mag2) else 0.0
        if score > best_score:
            best_score = score
            best_match = (topic, idea, code)

    return best_match if best_score > 0.15 else None

