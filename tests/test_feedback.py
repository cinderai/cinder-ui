import json
import random
from types import SimpleNamespace

import feedback
from db import Memory
from train_export import build_examples
from test_dash_tabs import KEY, build, post, run

OWNER = 5
ME = 99
CH = 10


def seed(memory):
    memory.set_optin(7, True)
    memory.log_message(CH, 7, "mia", "what game should we play", message_id=1, ts=1)
    memory.log_message(CH, 8, "joe", "joe secret thoughts here", message_id=2, ts=2)
    memory.log_message(CH, ME, "Cinder", "hades, and joe has to carry", message_id=3, ts=3, is_bot=True)
    memory.log_message(CH, 7, "mia", "cinder pizza or dumplings", message_id=4, ts=4)
    memory.log_message(CH, ME, "Cinder", "dumplings, not even close", message_id=5, ts=5, is_bot=True)


def react(memory, mid, who, emoji, added=True, **kw):
    return feedback.react(memory, mid, CH, who, emoji, added, owner_id=OWNER, self_id=ME, **kw)


def rows(memory):
    return [dict(r) for r in memory.db.execute("SELECT * FROM feedback ORDER BY id")]


def test_owner_add_and_remove(memory):
    seed(memory)
    assert react(memory, 5, OWNER, "👍") == 1
    r = rows(memory)[0]
    assert (r["rating"], r["weight"], r["message_id"], r["rater_id"]) == (1, 1.0, 5, OWNER)
    assert react(memory, 5, OWNER, "👎", False) is None
    assert len(rows(memory)) == 1
    assert react(memory, 5, OWNER, "👍", False) == 0
    assert rows(memory) == []


def test_heart_and_skin_tone_and_switch(memory):
    seed(memory)
    assert react(memory, 5, OWNER, "❤️") == 1
    assert react(memory, 5, OWNER, "👎🏽") == -1
    assert [r["rating"] for r in rows(memory)] == [-1]
    react(memory, 5, OWNER, "❤", False)
    assert len(rows(memory)) == 1


def test_opted_in_half_and_others_ignored(memory):
    seed(memory)
    assert react(memory, 5, 7, "😂") == 1
    assert rows(memory)[0]["weight"] == 0.5
    assert react(memory, 5, 8, "👍") is None
    assert react(memory, 5, 7, "🍕") is None
    assert react(memory, 5, ME, "👍") is None
    assert len(rows(memory)) == 1
    memory.set_optin(7, False)
    assert feedback.stats(memory)["liked"] == 0


def test_only_her_messages(memory):
    seed(memory)
    assert react(memory, 4, OWNER, "👍") is None
    assert react(memory, 404, OWNER, "👍") is None
    assert react(memory, 5, OWNER, "👍", author_id=7) is None
    assert rows(memory) == []


def test_snapshot_privacy(memory):
    seed(memory)
    react(memory, 3, OWNER, "👍")
    r = rows(memory)[0]
    flat = r["snap"] + r["reply"] + r["ask"]
    assert "secret thoughts" not in flat and "joe" not in flat.lower()
    turns = json.loads(r["snap"])
    assert turns[0]["who"] == "mia" and turns[1] == {"id": 0, "who": "someone", "text": "someone", "bot": 0}
    assert r["reply"] == "hades, and someone has to carry"
    assert r["ask"] == ""
    memory.log_message(CH, ME, "Cinder", "later reply", message_id=6, ts=6, is_bot=True)
    react(memory, 5, OWNER, "👍")
    assert rows(memory)[1]["ask"] == "cinder pizza or dumplings"


def test_forget_scrubs(memory):
    seed(memory)
    react(memory, 5, OWNER, "👍")
    react(memory, 3, 7, "👍")
    feedback.forget(memory, 7)
    left = rows(memory)
    assert len(left) == 1 and "mia" not in left[0]["snap"] and "pizza" not in left[0]["snap"] and left[0]["ask"] == ""


def test_note_similarity_caps_and_safety(memory):
    for i in range(6):
        memory.log_message(CH, OWNER, "ned", "ask number %d" % i, message_id=100 + i, ts=100 + i * 2)
        memory.log_message(CH, ME, "Cinder", "reply about topic%d %s" % (i, "x" * 300 if i == 0 else ""), message_id=200 + i, ts=101 + i * 2, is_bot=True)
        react(memory, 200 + i, OWNER, "👍", now=1000 + i)
    memory.log_message(CH, ME, "Cinder", "reply about topic9", message_id=209, ts=150, is_bot=True)
    react(memory, 209, OWNER, "👍", now=1100)
    memory.log_message(CH, ME, "Cinder", "send nudes lol", message_id=300, ts=160, is_bot=True)
    react(memory, 300, OWNER, "🔥")
    memory.log_message(CH, ME, "Cinder", "i am an assistant how can i help", message_id=301, ts=170, is_bot=True)
    react(memory, 301, OWNER, "🙄")
    out = feedback.note(memory, "tell me about topic0", rng=random.Random(1))
    assert len(out) == 2
    liked, disliked = out
    assert liked.startswith(feedback.LIKED) and liked.count("you: ") == 3
    assert "topic0" in liked.split("\n")[2] and "nudes" not in liked
    assert all(len(line) <= 165 for line in liked.split("\n")[1:])
    assert liked.count("topic9") <= 1
    assert "assistant" in disliked and disliked.startswith(feedback.DISLIKED)
    assert feedback.note(Memory(":memory:"), "") == []


def test_training_weighting_and_exclusion(memory):
    seed(memory)
    base = build_examples(memory, "p")
    assert len(base) == 2
    react(memory, 5, OWNER, "👍")
    react(memory, 3, OWNER, "👎")
    ex = build_examples(memory, "p")
    targets = [e["messages"][-1]["content"] for e in ex]
    assert targets == ["dumplings, not even close"] * 3
    memory.set_optin(7, False)
    assert build_examples(memory, "p") == []


def test_counts_and_summary(memory):
    seed(memory)
    react(memory, 5, OWNER, "👍", now=100)
    react(memory, 3, 7, "💀", now=10 ** 9)
    s = feedback.stats(memory, since=50, now=10 ** 9)
    assert s == {"liked": 1, "disliked": 1, "week": 1, "new": 2}
    assert "liked: 1, disliked: 1" in feedback.summary(memory, now=10 ** 9) and "👍" in feedback.summary(memory)


def test_migration_idempotent(tmp_path):
    path = tmp_path / "c.db"
    m = Memory(path)
    seed(m)
    react(m, 5, OWNER, "👍")
    m.db.close()
    m = Memory(path)
    feedback.ensure(m)
    m.feedback_ready = False
    feedback.ensure(m)
    assert len(rows(m)) == 1
    assert "1 liked" in feedback.status_line(str(path))
    assert "no database" in feedback.status_line(str(tmp_path / "none.db"))


def test_dashboard_lists_and_removes(memory, tmp_path):
    seed(memory)
    react(memory, 5, OWNER, "👍")
    d = build(memory, tmp_path)
    fid = rows(memory)[0]["id"]

    async def go(c):
        r = await c.get("/cinder/api/training")
        assert r.status == 401
        r = await c.get("/cinder/api/training", headers={"X-Cinder-Key": KEY})
        data = await r.json()
        assert data["feedback"]["liked"] == 1 and data["rated"][0]["reply"] == "dumplings, not even close"
        assert data["rated"][0]["rater"] == "owner"
        r = await c.post("/cinder/api/training/unrate", json={"id": fid}, headers={"X-Cinder-Key": KEY, "X-Cinder-Ask": "1"})
        assert r.status == 403
        assert len(rows(memory)) == 1
        assert (await post(c, d, "/api/training/unrate", {"id": "x"}))[0] == 400
        assert (await post(c, d, "/api/training/unrate", {"id": fid}))[0] == 200
        assert (await post(c, d, "/api/training/unrate", {"id": fid}))[0] == 404

    run(d, go)
    assert rows(memory) == []
    audit = [a["action"] for a in memory.audit_rows()]
    assert "/api/training/unrate" in audit


def test_bot_hook_filters_guild_and_self(memory):
    import asyncio
    import bot
    seed(memory)
    feedback.ensure(memory)
    fake = SimpleNamespace(config=SimpleNamespace(allowed_guild_id=1), user=SimpleNamespace(id=ME), memory=memory, owner_cache=OWNER)

    async def is_owner(uid):
        return uid == OWNER

    fake.is_owner = is_owner

    def payload(guild, user, emoji="👍"):
        return SimpleNamespace(guild_id=guild, user_id=user, message_id=5, channel_id=CH, emoji=emoji)

    asyncio.run(bot.CinderClient.rated(fake, payload(2, OWNER), True))
    asyncio.run(bot.CinderClient.rated(fake, payload(1, ME), True))
    assert rows(memory) == []
    asyncio.run(bot.CinderClient.rated(fake, payload(1, OWNER), True))
    assert len(rows(memory)) == 1
    asyncio.run(bot.CinderClient.rated(fake, payload(1, OWNER), False))
    assert rows(memory) == []
