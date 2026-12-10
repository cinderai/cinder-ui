import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "services"))

import lora


class FakePipe:
    def __init__(self, fail=False):
        self.adapters = {}
        self.calls = []
        self.fail = fail

    def get_list_adapters(self):
        return self.adapters

    def load_lora_weights(self, path, adapter_name):
        self.calls.append(("load", path, adapter_name))
        if self.fail:
            raise ValueError("bad file")
        self.adapters = {"unet": [adapter_name]}

    def enable_lora(self):
        self.calls.append(("enable",))

    def disable_lora(self):
        self.calls.append(("disable",))

    def set_adapters(self, names, weights):
        self.calls.append(("set", names, weights))


@pytest.fixture
def weights(tmp_path, monkeypatch):
    f = tmp_path / "look.safetensors"
    f.write_bytes(b"x")
    monkeypatch.setenv("LOOK_LORA", str(f))
    monkeypatch.delenv("LOOK_LORA_SCALE", raising=False)
    monkeypatch.delenv("LOOK_LORA_TIERS", raising=False)
    return f


def test_loads_and_scales_for_self_portrait(weights):
    pipe = FakePipe()
    assert lora.apply(pipe, "sfw", True) is True
    assert pipe.calls == [("load", str(weights), "look"), ("enable",), ("set", ["look"], [0.8])]


def test_reuses_loaded_adapter(weights, monkeypatch):
    monkeypatch.setenv("LOOK_LORA_SCALE", "0.6")
    pipe = FakePipe()
    lora.apply(pipe, "sfw", True)
    pipe.calls.clear()
    lora.apply(pipe, "sfw", True)
    assert pipe.calls == [("enable",), ("set", ["look"], [0.6])]


def test_disables_when_not_self_portrait(weights):
    pipe = FakePipe()
    lora.apply(pipe, "sfw", True)
    pipe.calls.clear()
    assert lora.apply(pipe, "sfw", False) is False
    assert pipe.calls == [("disable",)]


def test_nothing_loaded_when_not_needed(weights):
    pipe = FakePipe()
    assert lora.apply(pipe, "sfw", False) is False
    assert pipe.calls == []


def test_missing_file_is_noop(tmp_path, monkeypatch):
    monkeypatch.setenv("LOOK_LORA", str(tmp_path / "nope.safetensors"))
    pipe = FakePipe()
    assert lora.apply(pipe, "sfw", True) is False
    assert pipe.calls == []
    assert lora.tag("1girl", "sfw") == "1girl"


def test_missing_file_disables_old_adapter(weights):
    pipe = FakePipe()
    lora.apply(pipe, "sfw", True)
    weights.unlink()
    pipe.calls.clear()
    assert lora.apply(pipe, "sfw", True) is False
    assert pipe.calls == [("disable",)]


def test_tier_filter(weights, monkeypatch):
    monkeypatch.setenv("LOOK_LORA_TIERS", "other")
    pipe = FakePipe()
    assert lora.apply(pipe, "sfw", True) is False
    assert lora.tag("1girl", "sfw") == "1girl"
    assert lora.tag("1girl", "other") == "cinderlook, 1girl"


def test_zero_or_bad_scale(weights, monkeypatch):
    monkeypatch.setenv("LOOK_LORA_SCALE", "0")
    assert lora.apply(FakePipe(), "sfw", True) is False
    monkeypatch.setenv("LOOK_LORA_SCALE", "abc")
    assert lora.scale() == 0.8


def test_load_failure_is_safe(weights):
    pipe = FakePipe(fail=True)
    assert lora.apply(pipe, "sfw", True) is False
    assert pipe.calls == [("load", str(weights), "look")]


def test_pipe_without_lora_support(weights):
    class Bare:
        def load_lora_weights(self, path, adapter_name):
            raise AttributeError("no peft")

    assert lora.apply(Bare(), "sfw", True) is False
