import json

from train_export import build_examples, main


def seed(memory):
    memory.log_message(10, 7, "mia", "what's for dinner", ts=1)
    memory.log_message(10, 8, "joe", "tacos", ts=2)
    memory.log_message(10, 99, "Cinder", "tacos again? sure", ts=3, is_bot=True)
    memory.log_message(10, 8, "joe", "i said tacos", ts=4)
    memory.log_message(10, 99, "Cinder", "ok ok", ts=5, is_bot=True)


def test_default_off(memory):
    seed(memory)
    assert build_examples(memory, "persona") == []


def test_optin_only(memory):
    seed(memory)
    memory.set_optin(7, True)
    examples = build_examples(memory, "persona")
    flat = json.dumps(examples)
    assert "what's for dinner" in flat
    assert "tacos" not in flat.replace("tacos again? sure", "")
    assert examples[0]["messages"][0] == {"role": "system", "content": "persona"}
    assert examples[0]["messages"][-1] == {"role": "assistant", "content": "tacos again? sure"}


def test_optout_forget(memory):
    seed(memory)
    memory.set_optin(7, True)
    memory.set_optin(7, False)
    assert build_examples(memory, "persona") == []
    memory.set_optin(8, True)
    assert memory.forget_user(8) == 2
    assert not memory.is_opted_in(8)
    assert build_examples(memory, "persona") == []


def test_cli_writes_jsonl(tmp_path, monkeypatch):
    from config import Config
    import train_export
    from db import Memory

    cfg = Config(db_path=str(tmp_path / "c.db"), persona_path=str(tmp_path / "p.md"))
    (tmp_path / "p.md").write_text("persona")
    memory = Memory(cfg.db_path)
    seed(memory)
    memory.set_optin(7, True)
    memory.db.close()
    monkeypatch.setattr(train_export, "load", lambda: cfg)
    out = tmp_path / "out.jsonl"
    main([str(out)])
    lines = out.read_text().splitlines()
    assert len(lines) == 2 and "messages" in json.loads(lines[0])


def test_private_lines_and_names_of_people_who_never_opted_in_stay_out(memory):
    memory.set_optin(7, True)
    memory.log_message(1, 8, "joe", "hi", message_id=1)
    memory.log_message(1, 7, "mia", "joe is so bad at this game", message_id=2)
    memory.log_message(1, 7, "mia", "my password is hunter2", message_id=3)
    memory.log_message(1, 99, "Cinder", "lmao poor joe", message_id=4, is_bot=True)
    text = json.dumps(build_examples(memory, "persona"))
    assert "joe" not in text.lower() and "hunter2" not in text
    assert "someone is so bad" in text
