"""Tests for the ComfyUI client against a faked HTTP API."""
from core_kit import comfy_client
from core_kit.comfy_client import ComfyClient, build_txt2img_workflow
from tests.helpers import FakeResponse


def test_workflow_graph_is_wired():
    wf = build_txt2img_workflow("a cat", "sdxl.safetensors", seed=42, width=512, height=768)
    assert wf["4"]["inputs"]["ckpt_name"] == "sdxl.safetensors"
    assert wf["3"]["inputs"]["seed"] == 42
    assert wf["5"]["inputs"]["width"] == 512
    assert wf["9"]["inputs"]["images"] == ["8", 0]


def test_txt2img_end_to_end(monkeypatch, tmp_path):
    queued = {}

    def fake_get(url, params=None, timeout=None):
        if url.endswith("/object_info/CheckpointLoaderSimple"):
            spec = {"CheckpointLoaderSimple": {"input": {"required": {"ckpt_name": [["sdxl.safetensors"], {}]}}}}
            return FakeResponse(spec)
        if "/history/" in url:
            images = [{"filename": "aipcc_00001_.png", "subfolder": "", "type": "output"}]
            return FakeResponse({"pid-1": {"status": {"status_str": "success", "completed": True},
                                           "outputs": {"9": {"images": images}}}})
        if url.endswith("/view"):
            return FakeResponse(content=b"PNGDATA")
        raise AssertionError(url)

    def fake_post(url, json, timeout):
        queued.update(json)
        return FakeResponse({"prompt_id": "pid-1"})

    monkeypatch.setattr(comfy_client.requests, "get", fake_get)
    monkeypatch.setattr(comfy_client.requests, "post", fake_post)
    images = ComfyClient(base_url="http://c").txt2img("a cat", seed=7, output_dir=tmp_path)

    assert queued["prompt"]["4"]["inputs"]["ckpt_name"] == "sdxl.safetensors"
    assert len(images) == 1 and images[0].seed == 7
    assert images[0].path.read_bytes() == b"PNGDATA"


def test_newer_combo_checkpoint_format(monkeypatch):
    spec = {"CheckpointLoaderSimple": {"input": {"required": {"ckpt_name": ["COMBO", {"options": ["a.safetensors"]}]}}}}
    monkeypatch.setattr(comfy_client.requests, "get", lambda url, timeout: FakeResponse(spec))
    assert ComfyClient(base_url="http://c").list_checkpoints() == ["a.safetensors"]
