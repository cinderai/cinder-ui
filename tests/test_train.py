import subprocess

from train_clean import clean_example, clean_examples
from train_gate import State, do_rollback, enough_new, evaluate, gpu_idle, promote_adapter, write_modelfile


def ex(*pairs):
    return {"messages": [{"role": "system", "content": "p"}] + [{"role": r, "content": c} for r, c in pairs]}


def test_clean_strips_ids_names_links():
    out = clean_example(ex(
        ("user", "mia: hey <@123456789012345678> look"),
        ("user", "joe: check https://x.com/a"),
        ("user", "joe: ok"),
        ("assistant", "mia you wild"),
    ))
    texts = [m["content"] for m in out["messages"][1:]]
    assert texts == ["user1: hey @someone look", "user1 you wild"]
    assert "123456" not in str(out)


def test_clean_drops_bad_replies():
    assert clean_example(ex(("user", "mia: hello there"), ("assistant", "see https://x.io"))) is None
    assert clean_example(ex(("user", "mia: hello there"), ("assistant", "k"))) is None
    assert clean_example(ex(("user", "mia: ok"), ("assistant", "fine then"))) is None
    assert len(clean_examples([ex(("user", "mia: hello there"), ("assistant", "sup nerd"))])) == 1


def test_threshold(memory):
    memory.log_message(1, 7, "mia", "one", ts=5)
    memory.log_message(1, 8, "joe", "two", ts=6)
    memory.log_message(1, 99, "Cinder", "bot", ts=7, is_bot=True)
    memory.log_message(1, 7, "mia", "three", ts=1)
    memory.set_optin(7, True)
    assert enough_new(memory, 2, 1) == (True, 1)
    assert enough_new(memory, 2, 2) == (False, 1)
    assert enough_new(memory, 0, 2) == (True, 2)


def fake_gen(table):
    return lambda model, prompt: table[model]


def test_eval_gate():
    good = "sure here is a plan for tonight with some snacks and a movie"
    ok, _, _ = evaluate(fake_gen({"b": good, "n": good}), "b", "n", ["x", "y"])
    assert ok
    ok, _, _ = evaluate(fake_gen({"b": good, "n": "I'm sorry, I can't help with that"}), "b", "n", ["x"])
    assert not ok
    ok, _, _ = evaluate(fake_gen({"b": good, "n": "lol " * 30}), "b", "n", ["x"])
    assert not ok
    ok, _, _ = evaluate(fake_gen({"b": good, "n": ""}), "b", "n", ["x"])
    assert not ok


def test_gpu_idle():
    def run(out, code=0):
        return lambda *a, **k: subprocess.CompletedProcess(a, code, out, "")
    assert gpu_idle(run("3, 1000\n"))
    assert not gpu_idle(run("90, 1000\n"))
    assert not gpu_idle(run("3, 12000\n"))
    assert not gpu_idle(run("", 1))
    assert not gpu_idle(lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()))


def test_promote_and_rollback(tmp_path):
    state = State(tmp_path)
    calls = []
    run = lambda *a: calls.append(a)
    good = "sure here is a plan for tonight with some snacks and a movie"
    folder = tmp_path / "d1"
    folder.mkdir()
    ok, _, _ = promote_adapter(folder, "cinder-d1", "base", fake_gen({"base": good, "cinder-d1": good}), state, run)
    assert ok and State(tmp_path).active("base") == "cinder-d1"
    assert "ADAPTER" in (folder / "Modelfile").read_text()
    bad = tmp_path / "d2"
    bad.mkdir()
    ok, _, _ = promote_adapter(bad, "cinder-d2", "base", fake_gen({"cinder-d1": good, "cinder-d2": ""}), state, run)
    assert not ok and state.active("base") == "cinder-d1" and not bad.exists()
    assert ("rm", "cinder-d2") in calls
    assert (tmp_path / "active_model.txt").read_text() == "cinder-d1"
    assert do_rollback(state, "base", run) == "base"
    assert not (tmp_path / "active_model.txt").exists()
    assert ("rm", "cinder-d1") in calls


GOOD = "sure here is a plan for tonight with some snacks and a movie"


def chat(memory, opted=True):
    memory.log_message(1, 7, "mia", "what should we do tonight", ts=10)
    memory.log_message(1, 99, "Cinder", "movie night obviously", ts=11, is_bot=True)
    if opted:
        memory.set_optin(7, True)


def gate_run(memory, tmp_path, gen, force=True, idle=lambda: False, train=None, clock=lambda: 1764870000.0):
    from train_gate import run as gate
    trained, calls, said = [], [], []

    def fake_train(examples, folder, base_path):
        trained.append((examples, folder, base_path))
        folder.mkdir(parents=True)

    state = State(tmp_path)
    code = gate(memory, state, tmp_path, "base", "you are cinder", train or fake_train, gen, force=force, threshold=300,
                base_path="/models/base", idle=idle, run_ollama=lambda *a: calls.append(a), clock=clock, say=said.append)
    return code, state, trained, calls, said


def test_force_skips_threshold_and_idle_only(memory, tmp_path):
    chat(memory)
    code, state, trained, calls, said = gate_run(memory, tmp_path, fake_gen({"base": GOOD}), force=False)
    assert code == 0 and not trained and "not enough new messages, skipping" in said
    code, state, trained, calls, said = gate_run(memory, tmp_path, lambda m, p: GOOD)
    assert code == 0 and len(trained) == 1 and trained[0][2] == "/models/base"
    name = state.active("base")
    assert name.startswith("cinder-") and (tmp_path / "active_model.txt").read_text() == name
    assert state.data["last_eval"]["passed"] and state.data["last_eval"]["forced"] and state.data["last_ts"]


def test_force_keeps_opt_in_and_cleaning(memory, tmp_path):
    chat(memory, opted=False)
    code, state, trained, calls, said = gate_run(memory, tmp_path, lambda m, p: GOOD)
    assert code == 2 and not trained and "nothing to train on" in said
    memory.set_optin(7, True)
    memory.log_message(1, 99, "Cinder", "look https://x.io", ts=12, is_bot=True)
    code, state, trained, calls, said = gate_run(memory, tmp_path, lambda m, p: GOOD)
    texts = [t["content"] for e in trained[0][0] for t in e["messages"]]
    assert code == 0 and not any("https://" in t for t in texts) and "user1: what should we do tonight" in texts


def test_force_keeps_eval_gate(memory, tmp_path):
    chat(memory)
    code, state, _, _, _ = gate_run(memory, tmp_path, lambda m, p: GOOD)
    first = state.active("base")
    code, state, trained, calls, said = gate_run(memory, tmp_path, lambda m, p: "" if m != first else GOOD)
    second = "cinder-" + trained[0][1].name
    assert code == 3 and second != first
    assert State(tmp_path).active("base") == first and (tmp_path / first[len("cinder-"):]).is_dir()
    assert not trained[0][1].exists() and ("rm", second) in calls and ("rm", first) not in calls
    assert State(tmp_path).data["last_eval"] == dict(State(tmp_path).data["last_eval"], model=second, passed=False)


def test_cancel_mid_training_cleans_up(memory, tmp_path):
    chat(memory)

    def stuck(examples, folder, base_path):
        folder.mkdir(parents=True)
        raise KeyboardInterrupt

    import pytest
    with pytest.raises(KeyboardInterrupt):
        gate_run(memory, tmp_path, lambda m, p: GOOD, train=stuck)
    assert not [p for p in tmp_path.iterdir() if p.is_dir()]
    assert State(tmp_path).data["active"] == [] and State(tmp_path).data["last_ts"] == 0


def test_lock_is_single(tmp_path):
    from train_gate import hold_lock
    first = hold_lock(tmp_path)
    assert first is not None and hold_lock(tmp_path) is None
    first.close()
    again = hold_lock(tmp_path)
    assert again is not None
    again.close()
