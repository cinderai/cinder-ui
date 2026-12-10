import random
import os
import re
import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    message_id INTEGER,
    channel_id INTEGER NOT NULL,
    author_id INTEGER NOT NULL,
    author_name TEXT NOT NULL,
    text TEXT NOT NULL,
    ts REAL NOT NULL,
    is_bot INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS messages_channel_ts ON messages(channel_id, ts);
CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(text, content='messages', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS messages_ai AFTER INSERT ON messages BEGIN
    INSERT INTO messages_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS messages_ad AFTER DELETE ON messages BEGIN
    INSERT INTO messages_fts(messages_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
CREATE TABLE IF NOT EXISTS facts (
    id INTEGER PRIMARY KEY,
    text TEXT NOT NULL,
    ts REAL NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS facts_fts USING fts5(text, content='facts', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS facts_ai AFTER INSERT ON facts BEGIN
    INSERT INTO facts_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS facts_ad AFTER DELETE ON facts BEGIN
    INSERT INTO facts_fts(facts_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
CREATE TABLE IF NOT EXISTS summaries (
    channel_id INTEGER PRIMARY KEY,
    text TEXT NOT NULL,
    upto_message_id INTEGER NOT NULL DEFAULT 0,
    ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS memory_log (
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    op TEXT NOT NULL,
    text TEXT NOT NULL,
    source TEXT NOT NULL,
    about TEXT
);
CREATE TABLE IF NOT EXISTS consent (
    user_id INTEGER PRIMARY KEY,
    opted_in INTEGER NOT NULL DEFAULT 0,
    ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS gate_changes (
    channel_id INTEGER NOT NULL,
    target_id INTEGER NOT NULL,
    perm TEXT NOT NULL,
    before TEXT NOT NULL,
    PRIMARY KEY (channel_id, target_id, perm)
);
CREATE TABLE IF NOT EXISTS screen_log (
    id INTEGER PRIMARY KEY,
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    user_name TEXT NOT NULL,
    kind TEXT NOT NULL,
    ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS gate_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS web_audit (
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    action TEXT NOT NULL,
    ok INTEGER NOT NULL
);
"""


def fts_query(text):
    words = re.findall(r"\w+", text.lower())[:12]
    return " OR ".join('"%s"' % w for w in words)


FACT_COLUMNS = (
    ("about", "TEXT NOT NULL DEFAULT 'server'"),
    ("kind", "TEXT NOT NULL DEFAULT 'fact'"),
    ("weight", "INTEGER NOT NULL DEFAULT 3"),
    ("last_used", "REAL"),
    ("created", "REAL"),
    ("source_message_id", "INTEGER"),
)
FACT_INDEXES = """
CREATE INDEX IF NOT EXISTS facts_about ON facts(about, weight);
CREATE TRIGGER IF NOT EXISTS facts_text_au AFTER UPDATE OF text ON facts BEGIN
    INSERT INTO facts_fts(facts_fts, rowid, text) VALUES ('delete', old.id, old.text);
    INSERT INTO facts_fts(rowid, text) VALUES (new.id, new.text);
END;
"""
KINDS = ("preference", "fact", "event", "relationship", "joke", "rule")
PER_ABOUT = int(os.environ.get("MEMORY_PER_PERSON") or 60)
MERGE_AT = 0.75
LOG_KEEP = 5000


def tokens(text):
    return {w for w in re.findall(r"\w+", str(text).lower()) if len(w) > 1 and w not in FILLER}


def close(a, b):
    if len(a) < 3 or len(b) < 3:
        return False
    small, big = sorted((a, b), key=len)
    return len(a & b) / len(a | b) >= MERGE_AT or (small <= big and len(small) >= 3 and len(small) / len(big) >= 0.6)


def guess_about(text):
    return "self" if re.match(r"\s*(my|i|i'm|im)\b", text, re.I) else "server"


FILLER = {"a", "an", "the", "that", "this", "is", "are", "was", "about", "and", "of", "to", "for", "my", "his", "her", "their", "fact", "facts", "thing", "stuff"}
FACT_MAX = 500
SUMMARY_MAX = 600


def all_query(text, prefix=False):
    words = [w for w in re.findall(r"\w+", text.lower()) if len(w) > 1 and w not in FILLER][:12]
    return " AND ".join(('"%s"*' if prefix else '"%s"') % w for w in words)


DM_CHANNELS = "SELECT CAST(substr(key, 6) AS INTEGER) FROM gate_state WHERE key LIKE 'dmch:%'"


class Memory:
    def __init__(self, path):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.migrate()
        self.db.commit()

    def migrate(self):
        have = {r["name"] for r in self.db.execute("PRAGMA table_info(facts)")}
        for name, kind in FACT_COLUMNS:
            if name not in have:
                self.db.execute("ALTER TABLE facts ADD COLUMN %s %s" % (name, kind))
        self.db.execute("UPDATE facts SET created=ts WHERE created IS NULL")
        if "about" not in {r["name"] for r in self.db.execute("PRAGMA table_info(memory_log)")}:
            self.db.execute("ALTER TABLE memory_log ADD COLUMN about TEXT")
        self.db.execute("DROP TRIGGER IF EXISTS facts_au")
        self.db.executescript(FACT_INDEXES)

    def log_message(self, channel_id, author_id, author_name, text, message_id=None, ts=None, is_bot=False):
        cur = self.db.execute(
            "INSERT INTO messages(message_id, channel_id, author_id, author_name, text, ts, is_bot) VALUES (?,?,?,?,?,?,?)",
            (message_id, channel_id, author_id, author_name, text, ts if ts is not None else time.time(), int(is_bot)),
        )
        self.db.commit()
        return cur.lastrowid

    def recent(self, channel_id, limit=15):
        rows = self.db.execute(
            "SELECT * FROM messages WHERE channel_id=? ORDER BY ts DESC, id DESC LIMIT ?",
            (channel_id, limit),
        ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def search(self, query, channel_id=None, limit=5, exclude_ids=()):
        match = fts_query(query)
        if not match:
            return []
        sql = "SELECT m.* FROM messages_fts f JOIN messages m ON m.id = f.rowid WHERE messages_fts MATCH ?"
        args = [match]
        if channel_id is not None:
            sql += " AND m.channel_id = ?"
            args.append(channel_id)
        if exclude_ids:
            sql += " AND m.id NOT IN (%s)" % ",".join("?" * len(exclude_ids))
            args.extend(exclude_ids)
        sql += " ORDER BY rank LIMIT ?"
        args.append(limit)
        return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def add_fact(self, text, about=None, kind="fact", weight=3, source_message_id=None, merged=None):
        text = str(text).strip()[:FACT_MAX].strip()
        if not text:
            raise ValueError("empty fact")
        about = str(about).strip() if about not in (None, "") else guess_about(text)
        kind = kind if kind in KINDS else "fact"
        weight = max(1, min(5, int(weight)))
        now = time.time()
        dupe = self.db.execute("SELECT id, weight FROM facts WHERE text=? AND about=?", (text, about)).fetchone()
        if dupe is None:
            mine = tokens(text)
            for row in self.db.execute("SELECT id, text, weight FROM facts WHERE about=? ORDER BY ts DESC LIMIT 400", (about,)):
                if close(mine, tokens(row["text"])):
                    dupe = row
                    self.db.execute("UPDATE facts SET text=? WHERE id=?", (text, row["id"]))
                    break
        if dupe is not None:
            self.db.execute("UPDATE facts SET weight=?, ts=? WHERE id=?", (max(weight, dupe["weight"]), now, dupe["id"]))
            self.db.commit()
            if merged is not None:
                merged.append(dupe["id"])
            return dupe["id"]
        cur = self.db.execute(
            "INSERT INTO facts(text, ts, about, kind, weight, created, source_message_id) VALUES (?,?,?,?,?,?,?)",
            (text, now, about, kind, weight, now, source_message_id),
        )
        self.trim_about(about)
        self.db.commit()
        return cur.lastrowid

    def trim_about(self, about):
        if about in ("self", "server"):
            return
        self.db.execute(
            "DELETE FROM facts WHERE id IN (SELECT id FROM facts WHERE about=? "
            "ORDER BY weight DESC, COALESCE(last_used, created, ts) DESC, id DESC LIMIT -1 OFFSET ?)",
            (about, PER_ABOUT),
        )

    def get_fact(self, fact_id):
        row = self.db.execute("SELECT * FROM facts WHERE id=?", (fact_id,)).fetchone()
        return dict(row) if row else None

    def facts_about(self, about, limit=20):
        rows = self.db.execute(
            "SELECT * FROM facts WHERE about=? ORDER BY weight DESC, COALESCE(last_used, created, ts) DESC, id DESC LIMIT ?",
            (str(about), limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def top_facts(self, abouts, limit=20):
        abouts = [str(a) for a in abouts]
        if not abouts:
            return []
        rows = self.db.execute(
            "SELECT * FROM facts WHERE about IN (%s) ORDER BY weight DESC, COALESCE(last_used, created, ts) DESC, id DESC LIMIT ?" % ",".join("?" * len(abouts)),
            abouts + [limit],
        ).fetchall()
        return [dict(r) for r in rows]

    def mark_used(self, ids, ts=None):
        ids = list(ids)
        if ids:
            self.db.execute("UPDATE facts SET last_used=? WHERE id IN (%s)" % ",".join("?" * len(ids)), [ts or time.time()] + ids)
            self.db.commit()

    def fact_counts(self):
        return {r["about"]: r["n"] for r in self.db.execute("SELECT about, COUNT(*) AS n FROM facts GROUP BY about")}

    def name_of(self, user_id):
        try:
            user_id = int(user_id)
        except (TypeError, ValueError):
            return None
        row = self.db.execute("SELECT author_name FROM messages WHERE author_id=? AND is_bot=0 ORDER BY id DESC LIMIT 1", (user_id,)).fetchone()
        return row["author_name"] if row else None

    def id_of(self, name):
        name = str(name or "").strip().lstrip("@").lower()
        if not name:
            return None
        row = self.db.execute("SELECT author_id FROM messages WHERE lower(author_name)=? AND is_bot=0 ORDER BY id DESC LIMIT 1", (name,)).fetchone()
        return row["author_id"] if row else None

    def authors(self):
        rows = self.db.execute("SELECT author_id, author_name FROM messages WHERE is_bot=0 GROUP BY author_id, author_name").fetchall()
        return [(r["author_id"], r["author_name"]) for r in rows]

    def log_memory(self, op, text, source, ts=None, about=None):
        self.db.execute("INSERT INTO memory_log(ts, op, text, source, about) VALUES (?,?,?,?,?)",
                        (ts or time.time(), op, str(text)[:200], source, None if about is None else str(about)))
        self.db.execute("DELETE FROM memory_log WHERE id <= (SELECT MAX(id) FROM memory_log) - ?", (LOG_KEEP,))
        self.db.commit()

    def memory_log(self, limit=100):
        rows = self.db.execute("SELECT ts, op, text, source FROM memory_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def summary(self, channel_id):
        row = self.db.execute("SELECT * FROM summaries WHERE channel_id=?", (channel_id,)).fetchone()
        return dict(row) if row else None

    def summaries(self):
        return [dict(r) for r in self.db.execute("SELECT * FROM summaries ORDER BY ts DESC")]

    def set_summary(self, channel_id, text, upto, ts=None):
        self.db.execute(
            "INSERT INTO summaries(channel_id, text, upto_message_id, ts) VALUES (?,?,?,?) "
            "ON CONFLICT(channel_id) DO UPDATE SET text=excluded.text, upto_message_id=excluded.upto_message_id, ts=excluded.ts",
            (channel_id, str(text)[:SUMMARY_MAX], int(upto), ts or time.time()),
        )
        self.db.commit()

    def clear_summary(self, channel_id):
        cur = self.db.execute("DELETE FROM summaries WHERE channel_id=?", (channel_id,))
        self.db.commit()
        return cur.rowcount

    def search_facts(self, query, limit=5):
        match = fts_query(query)
        if not match:
            return []
        rows = self.db.execute(
            "SELECT f.* FROM facts_fts x JOIN facts f ON f.id = x.rowid WHERE facts_fts MATCH ? ORDER BY rank LIMIT ?",
            (match, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def latest_facts(self, limit=5):
        rows = self.db.execute("SELECT * FROM facts ORDER BY ts DESC, id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def count(self, table):
        return self.db.execute("SELECT COUNT(*) FROM %s" % table).fetchone()[0]

    def delete_facts(self, query):
        if not all_query(query):
            return ""
        row = None
        for prefix in (False, True):
            row = self.db.execute(
                "SELECT f.* FROM facts_fts x JOIN facts f ON f.id = x.rowid WHERE facts_fts MATCH ? ORDER BY rank LIMIT 1",
                (all_query(query, prefix),),
            ).fetchone()
            if row is not None:
                break
        if row is None:
            return ""
        self.db.execute("DELETE FROM facts WHERE id=?", (row["id"],))
        self.db.commit()
        self.last_deleted = dict(row)
        return row["text"]

    def list_facts(self, query="", limit=500, about=None, kind=None, weight=None):
        sql, args = "SELECT * FROM facts WHERE 1=1", []
        if query:
            sql += " AND text LIKE ? ESCAPE '\\'"
            args.append("%" + re.sub(r"([%_\\])", r"\\\1", query) + "%")
        if about is not None:
            abouts = [str(a) for a in (about if isinstance(about, (list, tuple, set)) else [about])]
            sql += " AND about IN (%s)" % ",".join("?" * len(abouts)) if abouts else " AND 0"
            args.extend(abouts)
        if kind:
            sql += " AND kind=?"
            args.append(kind)
        if weight:
            sql += " AND weight>=?"
            args.append(int(weight))
        rows = self.db.execute(sql + " ORDER BY ts DESC, id DESC LIMIT ?", args + [limit]).fetchall()
        return [dict(r) for r in rows]

    def update_fact(self, fact_id, text, kind=None, weight=None, about=None):
        text = text.strip()[:FACT_MAX].strip()
        if not text:
            raise ValueError("empty fact")
        cur = self.db.execute("UPDATE facts SET text=?, ts=? WHERE id=?", (text, time.time(), fact_id))
        if cur.rowcount:
            if kind in KINDS:
                self.db.execute("UPDATE facts SET kind=? WHERE id=?", (kind, fact_id))
            if weight is not None:
                self.db.execute("UPDATE facts SET weight=? WHERE id=?", (max(1, min(5, int(weight))), fact_id))
            if about not in (None, ""):
                self.db.execute("UPDATE facts SET about=? WHERE id=?", (str(about), fact_id))
        self.db.commit()
        return cur.rowcount

    def delete_fact(self, fact_id):
        cur = self.db.execute("DELETE FROM facts WHERE id=?", (fact_id,))
        self.db.commit()
        return cur.rowcount

    def audit(self, action, ok, ts=None):
        self.db.execute("INSERT INTO web_audit(ts, action, ok) VALUES (?,?,?)", (ts if ts is not None else time.time(), action, int(bool(ok))))
        self.db.execute("DELETE FROM web_audit WHERE id <= (SELECT MAX(id) FROM web_audit) - 2000")
        self.db.commit()

    def audit_rows(self, limit=100):
        rows = self.db.execute("SELECT ts, action, ok FROM web_audit ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def wipe_facts(self):
        self.db.execute("DELETE FROM facts")
        self.db.execute("DELETE FROM summaries")
        self.db.execute("DELETE FROM memory_log")
        self.db.execute("DELETE FROM gate_state WHERE key LIKE 'reflect_%'")
        self.db.commit()

    def set_optin(self, user_id, value):
        self.db.execute(
            "INSERT INTO consent(user_id, opted_in, ts) VALUES (?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET opted_in=excluded.opted_in, ts=excluded.ts",
            (user_id, int(value), time.time()),
        )
        self.db.commit()

    def is_opted_in(self, user_id):
        row = self.db.execute("SELECT opted_in FROM consent WHERE user_id=?", (user_id,)).fetchone()
        return bool(row and row["opted_in"])

    def opted_in_ids(self):
        rows = self.db.execute("SELECT user_id FROM consent WHERE opted_in=1").fetchall()
        return {r["user_id"] for r in rows}

    def mark_dm_channel(self, channel_id):
        self.set_state("dmch:%d" % channel_id, "1")

    def has_answered(self, user_id):
        return self.db.execute("SELECT 1 FROM consent WHERE user_id=?", (user_id,)).fetchone() is not None


    def forget_user(self, user_id):
        names = {r["author_name"] for r in self.db.execute("SELECT DISTINCT author_name FROM messages WHERE author_id=? AND is_bot=0", (user_id,))}
        channels = {r["channel_id"] for r in self.db.execute("SELECT DISTINCT channel_id FROM messages WHERE author_id=? AND is_bot=0", (user_id,))}
        count = self.db.execute("DELETE FROM messages WHERE author_id=? AND is_bot=0", (user_id,)).rowcount
        facts = self.db.execute("DELETE FROM facts WHERE about=?", (str(user_id),)).rowcount
        for name in names:
            if len(name) >= 3:
                for row in self.db.execute("SELECT id, text FROM facts").fetchall():
                    if re.search(r"(?<!\w)%s(?!\w)" % re.escape(name), row["text"], re.I):
                        facts += self.db.execute("DELETE FROM facts WHERE id=?", (row["id"],)).rowcount
        self.db.execute("DELETE FROM memory_log WHERE about=?", (str(user_id),))
        for name in names:
            if len(name) >= 3:
                for row in self.db.execute("SELECT id, text FROM memory_log").fetchall():
                    if re.search(r"(?<!\w)%s(?!\w)" % re.escape(name), row["text"], re.I):
                        self.db.execute("DELETE FROM memory_log WHERE id=?", (row["id"],))
        for row in self.db.execute("SELECT channel_id, text FROM summaries").fetchall():
            if row["channel_id"] in channels or any(re.search(r"(?<!\w)%s(?!\w)" % re.escape(n), row["text"], re.I) for n in names if len(n) >= 3):
                self.db.execute("DELETE FROM summaries WHERE channel_id=?", (row["channel_id"],))
        self.db.commit()
        self.set_optin(user_id, False)
        self.log_memory("forget", "forgot a user: %d facts" % facts, "user")
        return count

    def note_gate_change(self, channel_id, target_id, perm, before):
        self.db.execute(
            "INSERT OR IGNORE INTO gate_changes(channel_id, target_id, perm, before) VALUES (?,?,?,?)",
            (channel_id, target_id, perm, before),
        )
        self.db.commit()

    def gate_changes(self):
        return [dict(r) for r in self.db.execute("SELECT * FROM gate_changes ORDER BY channel_id, target_id, perm").fetchall()]

    def clear_gate_changes(self):
        self.db.execute("DELETE FROM gate_changes")
        self.db.commit()

    def set_state(self, key, value):
        self.db.execute(
            "INSERT INTO gate_state(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )
        self.db.commit()

    def get_state(self, key):
        row = self.db.execute("SELECT value FROM gate_state WHERE key=?", (key,)).fetchone()
        return row["value"] if row else None

    def state_keys(self, prefix):
        rows = self.db.execute("SELECT key FROM gate_state WHERE key LIKE ?", (prefix + "%",)).fetchall()
        return [r["key"] for r in rows]

    def drop_state(self, key):
        self.db.execute("DELETE FROM gate_state WHERE key=?", (key,))
        self.db.commit()

    def screen_on(self):
        return self.get_state("screen_on") == "1"

    def set_screen(self, value):
        self.set_state("screen_on", "1" if value else "0")

    def log_screen(self, guild_id, channel_id, user_id, user_name, kind, ts=None):
        self.db.execute(
            "INSERT INTO screen_log(guild_id, channel_id, user_id, user_name, kind, ts) VALUES (?,?,?,?,?,?)",
            (guild_id, channel_id, user_id, user_name, kind, ts if ts is not None else time.time()),
        )
        self.db.commit()

    def last_screen(self, guild_id):
        row = self.db.execute("SELECT MAX(ts) AS ts FROM screen_log WHERE guild_id=?", (guild_id,)).fetchone()
        return row["ts"]

    def screen_entries(self, limit=20):
        rows = self.db.execute("SELECT * FROM screen_log ORDER BY ts DESC, id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def all_messages(self):
        rows = self.db.execute("SELECT * FROM messages WHERE channel_id NOT IN (%s) ORDER BY channel_id, ts, id" % DM_CHANNELS).fetchall()
        return [dict(r) for r in rows]

    def style_samples(self, allow, limit=24, pool=1200):
        marks = ",".join("?" for _ in allow) or "NULL"
        rows = self.db.execute(
            "SELECT text FROM messages WHERE is_bot=0 AND author_id IN (%s) AND length(text) BETWEEN 4 AND 110 AND channel_id NOT IN (%s) ORDER BY id DESC LIMIT ?" % (marks, DM_CHANNELS),
            [*allow, pool],
        ).fetchall()
        seen = set()
        picks = []
        for row in rows:
            text = row["text"].strip()
            low = text.lower()
            if low in seen or "http" in low or "<@" in text or text.startswith(("/", "!", "?")) or low.startswith("cinder"):
                continue
            seen.add(low)
            picks.append(text)
        random.shuffle(picks)
        picks.sort(key=lambda t: len(t) < 20 or len(t.split()) < 4)
        return picks[:limit]

    def purge_bad_own(self):
        cur = self.db.execute(
            "DELETE FROM messages WHERE is_bot=1 AND (lower(text) LIKE 'react with%' OR lower(text) LIKE '%message id%' OR lower(text) LIKE '%let me try again%' OR lower(text) LIKE '%let me check that again%' OR lower(text) LIKE '%reaction:%' OR lower(text) LIKE '%reacts with%' OR length(trim(text)) <= 8)"
        )
        self.db.commit()
        return cur.rowcount
