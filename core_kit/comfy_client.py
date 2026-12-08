"""ComfyUI client for local image generation.

Talks to a local ComfyUI server's HTTP API:

* ``POST /prompt``          queue an API-format workflow
* ``GET  /history/{id}``    poll for completion and outputs
* ``GET  /view``            download a generated image
* ``GET  /object_info/...`` list installed checkpoints

Works with a *local* installation in ComfyUI Desktop, portable ComfyUI or a
manual install. Comfy Cloud has no local API and is not supported.
"""
from __future__ import annotations

import random
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

from core_kit.logger import get_logger
from core_kit.settings import get_settings

log = get_logger("comfyui")


class ComfyUIError(RuntimeError):
    """Raised when ComfyUI rejects or fails a job."""


@dataclass
class GeneratedImage:
    """One image produced by ComfyUI and saved locally."""

    path: Path
    prompt: str
    negative_prompt: str
    checkpoint: str
    seed: int
    width: int
    height: int
    prompt_id: str


def build_txt2img_workflow(
    prompt: str,
    checkpoint: str,
    seed: int,
    negative: str = "",
    width: int = 1024,
    height: int = 1024,
    steps: int = 25,
    cfg: float = 7.0,
    sampler: str = "euler",
    scheduler: str = "normal",
    filename_prefix: str = "aipcc",
) -> dict[str, Any]:
    """ComfyUI's default text-to-image graph in API format (SD 1.5 / SDXL checkpoints)."""
    return {
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": checkpoint}},
        "5": {
            "class_type": "EmptyLatentImage",
            "inputs": {"width": width, "height": height, "batch_size": 1},
        },
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["4", 1]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["4", 1]}},
        "3": {
            "class_type": "KSampler",
            "inputs": {
                "seed": seed,
                "steps": steps,
                "cfg": cfg,
                "sampler_name": sampler,
                "scheduler": scheduler,
                "denoise": 1.0,
                "model": ["4", 0],
                "positive": ["6", 0],
                "negative": ["7", 0],
                "latent_image": ["5", 0],
            },
        },
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {
            "class_type": "SaveImage",
            "inputs": {"filename_prefix": filename_prefix, "images": ["8", 0]},
        },
    }


class ComfyClient:
    """Synchronous client for a local ComfyUI server."""

    def __init__(self, base_url: str | None = None, timeout: int | None = None) -> None:
        settings = get_settings()
        self.settings = settings
        self.cfg = settings.comfyui
        self.base_url = (base_url or self.cfg.base_url).rstrip("/")
        self.timeout = timeout or self.cfg.timeout_seconds
        self.client_id = uuid.uuid4().hex

    # ------------------------------------------------------------- health
    def is_available(self) -> bool:
        """True if the ComfyUI server answers."""
        try:
            return requests.get(f"{self.base_url}/system_stats", timeout=1.5).ok
        except requests.RequestException:
            return False

    def list_checkpoints(self) -> list[str]:
        """Checkpoint files in ComfyUI's models/checkpoints folder."""
        try:
            resp = requests.get(f"{self.base_url}/object_info/CheckpointLoaderSimple", timeout=5)
            resp.raise_for_status()
            spec = resp.json()["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"]
        except (requests.RequestException, KeyError, ValueError):
            return []
        if spec and isinstance(spec[0], list):  # classic format: [[names...], {...}]
            return spec[0]
        if len(spec) > 1 and isinstance(spec[1], dict):  # newer: ["COMBO", {"options": [...]}]
            return list(spec[1].get("options", []))
        return []

    # ------------------------------------------------------------- jobs
    def queue(self, workflow: dict[str, Any]) -> str:
        """Queue an API-format workflow and return its prompt id."""
        try:
            resp = requests.post(
                f"{self.base_url}/prompt",
                json={"prompt": workflow, "client_id": self.client_id},
                timeout=30,
            )
        except requests.RequestException as exc:
            raise ComfyUIError(f"ComfyUI not reachable at {self.base_url}: {exc}") from exc
        if not resp.ok:
            raise ComfyUIError(f"ComfyUI rejected the workflow ({resp.status_code}): {resp.text[:500]}")
        return resp.json()["prompt_id"]

    def wait(self, prompt_id: str, poll_seconds: float = 1.0) -> dict[str, Any]:
        """Block until the job finishes; return its history entry."""
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            resp = requests.get(f"{self.base_url}/history/{prompt_id}", timeout=10)
            resp.raise_for_status()
            entry = resp.json().get(prompt_id)
            if entry:
                status = entry.get("status", {})
                if status.get("status_str") == "error":
                    raise ComfyUIError(f"ComfyUI job failed: {status.get('messages', '')}"[:800])
                if entry.get("outputs") or status.get("completed"):
                    return entry
            time.sleep(poll_seconds)
        raise ComfyUIError(f"Timed out after {self.timeout}s waiting for ComfyUI")

    def download_outputs(self, entry: dict[str, Any], dest_dir: Path) -> list[Path]:
        """Save every image in a history entry to ``dest_dir``."""
        dest_dir.mkdir(parents=True, exist_ok=True)
        paths = []
        for node_output in entry.get("outputs", {}).values():
            for image in node_output.get("images", []):
                resp = requests.get(
                    f"{self.base_url}/view",
                    params={
                        "filename": image["filename"],
                        "subfolder": image.get("subfolder", ""),
                        "type": image.get("type", "output"),
                    },
                    timeout=60,
                )
                resp.raise_for_status()
                path = dest_dir / image["filename"]
                path.write_bytes(resp.content)
                paths.append(path)
        return paths

    def txt2img(
        self,
        prompt: str,
        checkpoint: str | None = None,
        negative: str | None = None,
        width: int | None = None,
        height: int | None = None,
        steps: int | None = None,
        cfg: float | None = None,
        seed: int | None = None,
        output_dir: Path | None = None,
    ) -> list[GeneratedImage]:
        """Generate image(s) from a text prompt and save them to outputs/images."""
        checkpoint = checkpoint or self.cfg.default_checkpoint
        if not checkpoint:
            available = self.list_checkpoints()
            if not available:
                raise ComfyUIError("No checkpoints found in ComfyUI's models/checkpoints folder.")
            checkpoint = available[0]
        negative = self.cfg.negative_prompt if negative is None else negative
        width, height = width or self.cfg.width, height or self.cfg.height
        seed = random.randint(0, 2**32 - 1) if seed is None else seed
        workflow = build_txt2img_workflow(
            prompt,
            checkpoint,
            seed,
            negative=negative,
            width=width,
            height=height,
            steps=steps or self.cfg.steps,
            cfg=cfg or self.cfg.cfg,
            sampler=self.cfg.sampler,
            scheduler=self.cfg.scheduler,
        )
        prompt_id = self.queue(workflow)
        log.info("Queued ComfyUI job %s (%s)", prompt_id, checkpoint)
        entry = self.wait(prompt_id)
        dest = output_dir or self.settings.resolve(self.settings.paths.outputs) / "images"
        paths = self.download_outputs(entry, dest)
        log.info("ComfyUI job %s produced %d image(s)", prompt_id, len(paths))
        return [
            GeneratedImage(p, prompt, negative, checkpoint, seed, width, height, prompt_id)
            for p in paths
        ]
