import json
import random
import re
import time
from pathlib import Path

from db import tokens

GOOD = {"👍", "❤", "😂", "🔥", "✅", "💯", "🤣", "😹", "⭐"}
BAD = {"👎", "❌", "🤮", "😬", "🙄", "💀", "🚫", "😐"}
FRIEND = 0.5
CUT = 160
BACK = 4
WEEK = 7 * 86400
LIKED = "Replies your friends liked, do more of this kind of thing (the vibe, never copy them word for word):"
DISLIKED = "Replies they disliked, don't do this:"
HOW = "react 👍 or 👎 on my messages (❤️ 😂 🔥 💯 count as good, 💀 🙄 😬 as bad). ned's reactions always count, yours count once you ran /cinder optin"

SCHEMA = """
CREATE TABLE IF NOT EXISTS feedback (
    id INTEGER PRIMARY KEY,
    message_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    rater_id INTEGER NOT NULL,
    rating INTEGER NOT NULL,
    weight REAL NOT NULL,
    emoji TEXT NOT NULL,
    ts REAL NOT NULL,
    reply TEXT NOT NULL,
    ask TEXT NOT NULL DEFAULT '',
    ask_id INTEGER NOT NULL DEFAULT 0,
    snap TEXT NOT NULL DEFAULT '[]',
    clean INTEGER NOT NULL DEFAULT 0,
    UNIQUE(message_id, rater_id)
);
CREATE INDEX IF NOT EXISTS feedback_ts ON feedback(ts);
"""


def ensure(memory):
    if getattr(memory, "feedback_ready", False):
        return
    memory.db.executescript(SCHEMA)
    memory.db.commit()
    memory.feedback_ready = True


def plain_emoji(emoji):
    text = str(emoji or "")
    return re.sub("[️\U0001F3FB-\U0001F3FF]", "", text)


def rating_of(emoji):
    e = plain_emoji(emoji)
    return 1 if e in GOOD else -1 if e in BAD else 0


def unsafe(text):
    import memory as mind
    import safety_terms
    import tools
    text = str(text or "")
    if not text:
        return False
    return bool(tools.has_slur(text) or mind.private(text) or tools.SPICY.search(text) or tools.ADULT_ASK.search(text) or safety_terms.minor(text))


def hider(memory, allow):
    from train_export import hide
    others = sorted({n for uid, n in memory.authors() if uid not in allow and len(n) >= 3}, key=len, reverse=True)
    return lambda text: hide(str(text or ""), others)


def snapshot(memory, row, allow):
    hide = hider(memory, allow)
    before = memory.db.execute(
        "SELECT * FROM messages WHERE channel_id=? AND (ts<? OR (ts=? AND id<?)) ORDER BY ts DESC, id DESC LIMIT ?",
        (row["channel_id"], row["ts"], row["ts"], row["id"], BACK),
    ).fetchall()
    turns = []
    for r in reversed(before):
        if r["is_bot"]:
            turns.append({"id": 0, "who": "Cinder", "text": hide(r["text"]), "bot": 1})
        elif r["author_id"] in allow:
            turns.append({"id": r["author_id"], "who": r["author_name"], "text": hide(r["text"]), "bot": 0})
        else:
            turns.append({"id": 0, "who": "someone", "text": "someone", "bot": 0})
    return hide(row["text"]), turns


def last_ask(turns):
    from memory import injected
    for t in reversed(turns):
        if t["bot"]:
            continue
        if not t["id"] or unsafe(t["text"]) or injected(t["text"]):
            return "", 0
        return t["text"], t["id"]
    return "", 0


def react(memory, message_id, channel_id, rater_id, emoji, added, owner_id=0, self_id=None, author_id=None, now=None):
    ensure(memory)
    if self_id is not None and rater_id == self_id:
        return None
    if author_id is not None and self_id is not None and author_id != self_id:
        return None
    rating = rating_of(emoji)
    if not rating:
        return None
    e = plain_emoji(emoji)
    if not added:
        cur = memory.db.execute("DELETE FROM feedback WHERE message_id=? AND rater_id=? AND emoji=?", (message_id, rater_id, e))
        memory.db.commit()
        return 0 if cur.rowcount else None
    owner = bool(owner_id) and rater_id == owner_id
    if not owner and not memory.is_opted_in(rater_id):
        return None
    row = memory.db.execute("SELECT * FROM messages WHERE message_id=? AND is_bot=1 ORDER BY id LIMIT 1", (message_id,)).fetchone()
    if row is None:
        return None
    allow = set(memory.opted_in_ids())
    if owner_id:
        allow.add(owner_id)
    reply, turns = snapshot(memory, row, allow)
    ask, ask_id = last_ask(turns)
    memory.db.execute(
        "INSERT INTO feedback(message_id, channel_id, rater_id, rating, weight, emoji, ts, reply, ask, ask_id, snap, clean) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(message_id, rater_id) DO UPDATE SET rating=excluded.rating, "
        "weight=excluded.weight, emoji=excluded.emoji, ts=excluded.ts",
        (message_id, channel_id or row["channel_id"], rater_id, rating, 1.0 if owner else FRIEND, e,
         now if now is not None else time.time(), reply, ask, ask_id, json.dumps(turns, ensure_ascii=False), int(not unsafe(reply))),
    )
    memory.db.commit()
    return rating


def counted(memory):
    opted = sorted(memory.opted_in_ids())
    return "(weight>=1 OR rater_id IN (%s))" % ",".join("?" * len(opted)) if opted else "weight>=1", opted


def scores(memory):
    ensure(memory)
    where, args = counted(memory)
    rows = memory.db.execute("SELECT message_id, SUM(rating*weight) AS s, MIN(clean) AS c FROM feedback WHERE %s GROUP BY message_id" % where, args)
    return {r["message_id"]: (r["s"], bool(r["c"])) for r in rows}


def squash(text):
    return re.sub(r"[^a-z0-9]+", "", str(text).lower())


def cut(text):
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text if len(text) <= CUT else text[:CUT - 3].rstrip() + "..."


def pick(rows, text, n, rng):
    mine = tokens(text)
    seen = set()
    out = []

    def take(r):
        key = squash(r["reply"])
        if key and key not in seen and len(out) < n:
            seen.add(key)
            out.append(r)

    if mine:
        ranked = []
        for r in rows:
            theirs = tokens(r["ask"] + " " + r["reply"])
            overlap = len(mine & theirs) / len(mine | theirs) if theirs else 0
            if overlap > 0:
                ranked.append((overlap, r["t"], r))
        for _, _, r in sorted(ranked, key=lambda x: (x[0], x[1]), reverse=True):
            take(r)
    rest = [r for r in rows[:30] if squash(r["reply"]) not in seen]
    rng.shuffle(rest)
    for r in rest:
        take(r)
    return out


def lines(rows):
    out = []
    for r in rows:
        if r["ask"]:
            out.append("them: %s\nyou: %s" % (cut(r["ask"]), cut(r["reply"])))
        else:
            out.append("you: %s" % cut(r["reply"]))
    return "\n".join(out)


def note(memory, text, rng=random):
    try:
        ensure(memory)
        where, args = counted(memory)
        rows = memory.db.execute(
            "SELECT message_id, SUM(rating*weight) AS s, MAX(ts) AS t, reply, ask FROM feedback "
            "WHERE clean=1 AND %s GROUP BY message_id ORDER BY t DESC LIMIT 200" % where, args,
        ).fetchall()
        liked = pick([r for r in rows if r["s"] > 0], text or "", 3, rng)
        disliked = pick([r for r in rows if r["s"] < 0], text or "", 2, rng)
    except Exception as err:
        print("feedback note failed: %r" % err, flush=True)
        return []
    out = []
    if liked:
        out.append(LIKED + "\n" + lines(liked))
    if disliked:
        out.append(DISLIKED + "\n" + lines(disliked))
    return out


def stats(memory, since=None, now=None):
    ensure(memory)
    now = time.time() if now is None else now
    where, args = counted(memory)
    row = memory.db.execute(
        "SELECT COALESCE(SUM(rating>0),0) AS liked, COALESCE(SUM(rating<0),0) AS disliked, COALESCE(SUM(ts>=?),0) AS week, "
        "COALESCE(SUM(ts>?),0) AS new FROM feedback WHERE %s" % where, [now - WEEK, since or 0] + args,
    ).fetchone()
    return {k: row[k] for k in ("liked", "disliked", "week", "new")}


def recent(memory, limit=20):
    ensure(memory)
    where, args = counted(memory)
    rows = memory.db.execute("SELECT * FROM feedback WHERE %s ORDER BY ts DESC, id DESC LIMIT ?" % where, args + [limit]).fetchall()
    return [{"id": r["id"], "message_id": str(r["message_id"]), "rating": r["rating"], "weight": r["weight"], "ts": r["ts"],
             "rater": "owner" if r["weight"] >= 1 else memory.name_of(r["rater_id"]) or "friend",
             "ask": cut(r["ask"]), "reply": cut(r["reply"])} for r in rows]


def remove(memory, fid):
    ensure(memory)
    cur = memory.db.execute("DELETE FROM feedback WHERE id=?", (fid,))
    memory.db.commit()
    return cur.rowcount


def forget(memory, user_id):
    ensure(memory)
    from train_export import hide
    names = sorted({r["author_name"] for r in memory.db.execute("SELECT DISTINCT author_name FROM messages WHERE author_id=? AND is_bot=0", (user_id,))
                    if len(r["author_name"]) >= 3}, key=len, reverse=True)
    gone = memory.db.execute("DELETE FROM feedback WHERE rater_id=?", (user_id,)).rowcount
    for r in memory.db.execute("SELECT id, reply, ask, ask_id, snap FROM feedback").fetchall():
        turns = json.loads(r["snap"] or "[]")
        turns = [{"id": 0, "who": "someone", "text": "someone", "bot": 0} if t.get("id") == user_id else dict(t, text=hide(t["text"], names)) for t in turns]
        ask, ask_id = (r["ask"], r["ask_id"]) if r["ask_id"] != user_id else ("", 0)
        memory.db.execute("UPDATE feedback SET reply=?, ask=?, ask_id=?, snap=? WHERE id=?",
                          (hide(r["reply"], names), hide(ask, names), ask_id, json.dumps(turns, ensure_ascii=False), r["id"]))
    memory.db.commit()
    return gone


def summary(memory, now=None):
    s = stats(memory, now=now)
    return "liked: %d, disliked: %d, this week: %d\n%s" % (s["liked"], s["disliked"], s["week"], HOW)


def status_line(db_path, since=0):
    if not Path(db_path).exists():
        return "feedback: no database yet"
    from db import Memory
    memory = Memory(db_path)
    try:
        s = stats(memory, since=since)
    finally:
        memory.db.close()
    return "feedback: %d liked, %d disliked, %d new since the last run" % (s["liked"], s["disliked"], s["new"])
