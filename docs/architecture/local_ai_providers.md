# Local AI providers

| App | Role in the Command Center | Default address | API used |
|---|---|---|---|
| **Ollama** | Text models for agents, RAG, Plex enrichment | `http://localhost:11434` | Native REST (`/api/generate`, `/api/chat`, `/api/tags`) |
| **LM Studio** | Alternative text-model provider | `http://localhost:1234/v1` | OpenAI-compatible (`/v1/chat/completions`, `/v1/models`) |
| **ComfyUI** | Image generation (Image Studio) | `http://127.0.0.1:8188` | ComfyUI HTTP API (`/prompt`, `/history`, `/view`) |

## Choosing the text provider

- Default: `llm.provider` in `config.yaml` (`ollama` or `lmstudio`), or `LLM_PROVIDER` in `.env`.
- At runtime: the **Text model provider** switch in the sidebar.
- Model: `llm.<provider>.default_model`. For LM Studio, leave it empty to use the first chat
  model the server lists (LM Studio loads it on demand). The Research Factory page also offers a model picker.

## VRAM on a 16 GB card

Ollama and LM Studio each keep a model loaded in GPU memory, and ComfyUI needs several GB for
SDXL. Running all three at once can exhaust 16 GB. Ollama unloads idle models after
5 minutes. In LM Studio you can eject models or enable auto-unload (JIT TTL).

## ComfyUI notes

- ComfyUI Desktop's **Comfy Cloud** entry runs in the cloud and has no local API. Add a *local*
  installation to use the Image Studio.
- The built-in workflow is ComfyUI's default text-to-image graph (`CheckpointLoaderSimple` →
  `KSampler` → `SaveImage`), which suits SD 1.5 and SDXL single-file checkpoints. Models that
  need different graphs (e.g. Flux with separate encoders) need a custom workflow built with
  `core_kit.comfy_client.ComfyClient.queue()`.
