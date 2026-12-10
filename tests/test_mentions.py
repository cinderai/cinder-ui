from types import SimpleNamespace

from gate import Gate
from mentions import resolve


def member(id, name, display=None, bot=False):
    return SimpleNamespace(id=id, name=name, display_name=display or name, global_name=None, bot=bot)


MEMBERS = [member(1, "nedusername", "ned"), member(2, "knot"), member(3, "quillpen", "Quill Pen"), member(9, "helper", bot=True)]


def test_names_become_mentions():
    assert resolve("@ned yo and @Knot hi", MEMBERS) == "<@1> yo and <@2> hi"


def test_first_word_and_username_match():
    assert resolve("@quill lol @nedusername", MEMBERS) == "<@3> lol <@1>"


def test_unknown_bots_and_existing_mentions_stay():
    assert resolve("@nobody @helper <@1> a@b.com", MEMBERS) == "@nobody @helper <@1> a@b.com"


def test_ping_timer_survives_restart(memory):
    gate = Gate(memory, SimpleNamespace(owner_id=1))
    assert gate.ping_due(2)
    gate.mark_pinged()
    assert not gate.ping_due(2)
    memory.set_state("last_ping", 0)
    assert Gate(memory, SimpleNamespace(owner_id=1)).ping_due(2)
