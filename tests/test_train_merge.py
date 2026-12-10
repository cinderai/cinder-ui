from pathlib import Path

import json

import pytest

torch = pytest.importorskip("torch")
st = pytest.importorskip("safetensors.torch")

import train_merge


def test_merge_adds_scaled_delta(tmp_path):
    base, adapter, out = tmp_path / "base", tmp_path / "adapter", tmp_path / "out"
    base.mkdir()
    adapter.mkdir()
    w = torch.randn(8, 8).to(torch.bfloat16)
    other = torch.randn(4).to(torch.bfloat16)
    st.save_file({"model.layers.0.self_attn.q_proj.weight": w, "model.norm.weight": other}, str(base / "model-00001-of-00001.safetensors"))
    (base / "config.json").write_text("{}")
    a, b = torch.randn(2, 8), torch.randn(8, 2)
    p = "base_model.model.model.layers.0.self_attn.q_proj"
    st.save_file({p + ".lora_A.weight": a, p + ".lora_B.weight": b}, str(adapter / "adapter_model.safetensors"))
    (adapter / "adapter_config.json").write_text(json.dumps({"r": 2, "lora_alpha": 4}))
    assert train_merge.merge(base, adapter, out) == 1
    got = st.load_file(str(out / "model-00001-of-00001.safetensors"))
    want = (w.float() + (b @ a) * 2).to(torch.bfloat16)
    assert torch.equal(got["model.layers.0.self_attn.q_proj.weight"], want)
    assert torch.equal(got["model.norm.weight"], other)
    assert (out / "config.json").exists()


def test_merge_refuses_unknown_weights(tmp_path):
    base, adapter = tmp_path / "base", tmp_path / "adapter"
    base.mkdir()
    adapter.mkdir()
    st.save_file({"x.weight": torch.zeros(2, 2)}, str(base / "m.safetensors"))
    p = "base_model.model.model.layers.9.self_attn.q_proj"
    st.save_file({p + ".lora_A.weight": torch.zeros(1, 2), p + ".lora_B.weight": torch.zeros(2, 1)}, str(adapter / "adapter_model.safetensors"))
    (adapter / "adapter_config.json").write_text(json.dumps({"r": 1, "lora_alpha": 1}))
    with pytest.raises(SystemExit):
        train_merge.merge(base, adapter, tmp_path / "out")


def test_dtype_follows_card_capability():
    import train_lora

    assert train_lora.pick_dtype(torch, (7, 5)) is torch.float16
    assert train_lora.pick_dtype(torch, (8, 6)) is torch.bfloat16


def test_old_cards_skip_the_fp32_output_matmul():
    pytest.importorskip("trl")
    from trl.kernels import chunked_logprob

    import train_lora

    before = chunked_logprob._MM_OUT_DTYPE
    try:
        train_lora.allow_old_cards((7, 5))
        assert chunked_logprob._MM_OUT_DTYPE is False
        acc = torch.zeros(2, 2)
        chunked_logprob._addmm_fp32(acc, torch.ones(2, 3, dtype=torch.float16), torch.ones(3, 2, dtype=torch.float16))
        assert acc.tolist() == [[3.0, 3.0], [3.0, 3.0]]
    finally:
        chunked_logprob._MM_OUT_DTYPE = before


def test_merge_scale_multiplies_the_delta(tmp_path):
    base, adapter = tmp_path / "base", tmp_path / "adapter"
    base.mkdir()
    adapter.mkdir()
    w = torch.randn(8, 8).to(torch.bfloat16)
    st.save_file({"model.layers.0.self_attn.q_proj.weight": w}, str(base / "m.safetensors"))
    a, b = torch.randn(2, 8), torch.randn(8, 2)
    p = "base_model.model.model.layers.0.self_attn.q_proj"
    st.save_file({p + ".lora_A.weight": a, p + ".lora_B.weight": b}, str(adapter / "adapter_model.safetensors"))
    (adapter / "adapter_config.json").write_text(json.dumps({"r": 2, "lora_alpha": 4}))
    for s in (0.0, 0.5, 0.7):
        train_merge.merge(base, adapter, tmp_path / ("out%s" % s), scale=s)
        got = st.load_file(str(tmp_path / ("out%s" % s) / "m.safetensors"))["model.layers.0.self_attn.q_proj.weight"]
        assert torch.equal(got, (w.float() + (b @ a) * 2 * s).to(torch.bfloat16))
    assert torch.equal(st.load_file(str(tmp_path / "out0.0" / "m.safetensors"))["model.layers.0.self_attn.q_proj.weight"], w)


def test_cli_scale_flag_in_any_position(tmp_path, monkeypatch):
    import runpy

    seen = {}
    monkeypatch.setattr(train_merge, "merge", lambda *a, scale=1.0: seen.update(args=a, scale=scale) or 1)
    monkeypatch.setattr(train_merge, "to_gguf", lambda *a: seen.update(gguf=a) or "g")
    for argv in (["x", "b", "a", "o", "--scale", "0.7", "--gguf", "/l", "q4"], ["x", "b", "a", "o", "--gguf", "/l", "q4", "--scale", "0.7"]):
        seen.clear()
        monkeypatch.setattr("sys.argv", argv)
        src = Path(train_merge.__file__).read_text().split('if __name__ == "__main__":')[1]
        exec("import sys\n" + "\n".join(l[4:] for l in src.splitlines()), vars(train_merge))
        assert seen["scale"] == 0.7 and seen["args"] == ("b", "a", "o") and seen["gguf"] == ("o", "/l", "q4")


def test_delta_add_cpu_matches_reference():
    w = torch.randn(16, 8).to(torch.bfloat16)
    a, b = torch.randn(3, 8), torch.randn(16, 3)
    want = (w.float() + (b @ a) * 0.7).to(torch.bfloat16)
    assert torch.equal(train_merge.delta_add(w, a, b, 0.7, "cpu"), want)


def test_delta_add_gpu_matches_cpu():
    if not torch.cuda.is_available():
        pytest.skip("no cuda")
    w = torch.randn(256, 128).to(torch.float16)
    a, b = torch.randn(8, 128), torch.randn(256, 8)
    cpu = train_merge.delta_add(w, a, b, 0.5, "cpu").float()
    gpu = train_merge.delta_add(w, a, b, 0.5, "cuda").float()
    assert gpu.device.type == "cpu"
    assert torch.allclose(cpu, gpu, atol=2e-2)
