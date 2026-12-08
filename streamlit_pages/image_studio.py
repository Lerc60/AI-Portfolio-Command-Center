"""Image Studio page: text-to-image generation through a local ComfyUI server."""
from __future__ import annotations

from pathlib import Path

import streamlit as st

from core_kit.comfy_client import ComfyClient, ComfyUIError
from core_kit.llm_client import LLMClient
from core_kit.settings import Settings
from core_kit.sqlite_store import SQLiteStore

SETUP_HELP = """
**To connect ComfyUI**

1. In **ComfyUI Desktop**, add a **local** installation. *Comfy Cloud* has no local API.
2. Download a checkpoint (for example SDXL base) into its `models/checkpoints` folder.
3. Start the installation and note the port in its server settings.
4. Set `comfyui.base_url` in `config.yaml` (or `COMFYUI_URL` in `.env`) to that address, e.g.
   `http://127.0.0.1:8188`, then refresh this page.
"""

ENHANCE_PROMPT = (
    "Rewrite the idea below as one detailed image-generation prompt covering subject, style, "
    "lighting and composition. Reply with the prompt only, no preamble.\n\nIdea: {idea}"
)


def _gallery(store: SQLiteStore) -> None:
    rows = store.query("SELECT prompt, file_path, checkpoint, seed FROM generated_images ORDER BY id DESC LIMIT 12")
    rows = [r for r in rows if Path(r["file_path"]).exists()]
    if not rows:
        return
    st.subheader("Recent images")
    columns = st.columns(4)
    for index, row in enumerate(rows):
        columns[index % 4].image(row["file_path"], caption=row["prompt"][:80])


def render(store: SQLiteStore, settings: Settings) -> None:
    """Render the Image Studio."""
    st.title("🎨 Image Studio")
    client = ComfyClient()
    st.write(f"Generate images locally with ComfyUI at `{client.base_url}`.")

    if not client.is_available():
        st.warning(f"ComfyUI is not reachable at {client.base_url}.")
        st.markdown(SETUP_HELP)
        _gallery(store)
        return

    checkpoints = client.list_checkpoints()
    if not checkpoints:
        st.warning("ComfyUI is running but has no checkpoints in `models/checkpoints`.")
        _gallery(store)
        return

    cfg = settings.comfyui
    with st.form("image_form"):
        idea = st.text_area("Prompt", height=100, placeholder="A neon-lit command center at night, isometric")
        negative = st.text_input("Negative prompt", value=cfg.negative_prompt)
        default_index = checkpoints.index(cfg.default_checkpoint) if cfg.default_checkpoint in checkpoints else 0
        checkpoint = st.selectbox("Checkpoint", checkpoints, index=default_index)
        c1, c2, c3, c4 = st.columns(4)
        width = c1.number_input("Width", 256, 2048, cfg.width, step=64)
        height = c2.number_input("Height", 256, 2048, cfg.height, step=64)
        steps = c3.number_input("Steps", 1, 150, cfg.steps)
        cfg_scale = c4.number_input("CFG", 1.0, 30.0, float(cfg.cfg), step=0.5)
        enhance = st.checkbox("Expand the prompt with the text model first")
        submitted = st.form_submit_button("Generate", type="primary")

    if submitted and idea.strip():
        prompt = idea.strip()
        if enhance:
            with st.spinner("Expanding prompt…"):
                response = LLMClient().generate(ENHANCE_PROMPT.format(idea=prompt))
            if not response.offline and response.text:
                prompt = response.text.strip().strip('"')
            st.caption(f"Prompt used: {prompt}")
        with st.spinner("ComfyUI is generating…"):
            try:
                images = client.txt2img(
                    prompt, checkpoint=checkpoint, negative=negative, width=int(width),
                    height=int(height), steps=int(steps), cfg=float(cfg_scale),
                )
            except (ComfyUIError, Exception) as exc:
                st.error(f"Generation failed: {exc}")
                images = []
        for image in images:
            store.insert(
                "generated_images",
                {
                    "prompt": image.prompt,
                    "negative_prompt": image.negative_prompt,
                    "checkpoint": image.checkpoint,
                    "seed": image.seed,
                    "width": image.width,
                    "height": image.height,
                    "file_path": str(image.path),
                },
            )
            st.image(str(image.path), caption=f"{image.checkpoint} · seed {image.seed}")
        if images:
            store.log_audit("image.generate", f"{len(images)} image(s): {prompt[:80]}")

    _gallery(store)
