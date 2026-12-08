# 🎨 Image Studio

**Status:** active

Generate images locally with ComfyUI, optionally with LLM-expanded prompts.

- Client: `core_kit/comfy_client.py` (queues ComfyUI's default text-to-image workflow over its HTTP API)
- Page: `streamlit_pages/image_studio.py`
- Images are saved to `outputs/images/` and recorded in the `generated_images` table.

Needs a **local** ComfyUI installation (ComfyUI Desktop local install, portable or manual) with at
least one SD 1.5 / SDXL checkpoint. Comfy Cloud has no local API. Configure the address with
`comfyui.base_url` in `config.yaml` or `COMFYUI_URL` in `.env`.
