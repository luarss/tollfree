# tollfree

One `chat()` call over free-tier LLM providers, with model-then-provider failover. Python and TypeScript, built on the official `openai` SDK.

LiteLLM routes between any providers; tollfree keeps you on free tiers, and its provider list is maintained so it stays that way.

## Install

```bash
pip install tollfree                                        # or: uv add tollfree
npm install "github:luarss/tollfree#<npm-dist commit>"     # not on npm yet
```

## Use

```python
from tollfree import chat
reply = chat("Explain the CAP theorem in two sentences.")
```

```ts
import { chat } from "tollfree";
const reply = await chat("Explain the CAP theorem in two sentences.");
```

Images work too: pass OpenAI-style `image_url` content parts in `messages`. A request carrying an image only tries the models listed under `vision_models` in [`providers.json`](providers.json), and skips providers that have none.

`chat()` works with no keys set: Kilo, last in the default chain, is called anonymously (rate-limited at 200 requests/hour per IP). Set a key for any provider below to try it first; providers without a key are skipped, except the keyless ones (Kilo, OVH, AI Horde), which are called anonymously. See [python/](python/) and [js/](js/) for custom chains, retries and JSON calls.

## Providers

Tried in this order:

| Provider | Key | Get a key |
|---|---|---|
| Groq | `GROQ_API_KEY` | https://console.groq.com/keys |
| Google Gemini | `GEMINI_API_KEY` | https://aistudio.google.com/apikey |
| OpenRouter | `OPENROUTER_API_KEY` | https://openrouter.ai/keys |
| Z.AI | `ZAI_API_KEY` | https://z.ai/manage-apikey/apikey-list |
| Requesty | `REQUESTY_API_KEY` | https://app.requesty.ai |
| AIHubMix | `AIHUBMIX_API_KEY` | https://aihubmix.com |
| Vercel AI Gateway | `AI_GATEWAY_API_KEY` | https://vercel.com/ai-gateway |
| MegaNova | `MEGANOVA_API_KEY` | https://meganova.ai |
| SEA-LION | `SEA_LION_API_KEY` | https://playground.sea-lion.ai |
| Kado | `KADO_API_KEY` | https://kado.so |
| Inferbase | `INFERBASE_API_KEY` | https://inferbase.ai |
| Hanzo | `HANZO_API_KEY` | https://platform.hanzo.ai/api-keys |
| BazaarLink | `BAZAARLINK_API_KEY` | https://bazaarlink.ai/free |
| CLōD | `CLOD_API_KEY` | https://app.clod.io |
| Plugsky | `PLUGSKY_API_KEY` | https://plugsky.com |
| Kilo | none needed (`KILOCODE_API_KEY` optional) | https://kilo.ai |

Opt-in (only used when named in `build_chain` / `buildChain`):

| Provider | Key | Get a key | Note |
|---|---|---|---|
| Cloudflare Workers AI | `CLOUDFLARE_API_TOKEN` + `CLOUDFLARE_AI_BASE_URL` | https://dash.cloudflare.com/profile/api-tokens | free daily quota |
| NVIDIA | `NVIDIA_API_KEY` | https://build.nvidia.com | free |
| OVH AI Endpoints | none needed | https://endpoints.ai.cloud.ovh.net | keyless only: a key makes it pay-as-you-go. Documented anonymous limit is 2 requests/minute per IP per model; in December 2026 the API enforced 1 request per model per year |
| AI Horde | none needed (`AI_HORDE_API_KEY` optional) | https://aihorde.net/register | volunteer-run queue: anonymous requests have the lowest priority, and the model list changes with the workers online |
| Runcrate | `RUNCRATE_API_KEY` | https://runcrate.ai | free requests were paused in December 2026 |
| Cohere | `COHERE_API_KEY` | https://dashboard.cohere.com/api-keys | trial key: 1,000 calls/month, non-commercial |
| Routeway | `ROUTEWAY_API_KEY` | https://routeway.ai/dashboard | free models are community fine-tunes that can be removed without notice; frequent 502s |
| Cerebras | `CEREBRAS_API_KEY` | https://cloud.cerebras.ai | paid |
| Mistral | `MISTRAL_API_KEY` | https://console.mistral.ai/api-keys | paid |
| DeepSeek | `DEEPSEEK_API_KEY` | https://platform.deepseek.com/api_keys | paid |
| Xiaomi MiMo | `MIMO_API_KEY` | https://platform.xiaomimimo.com | paid |
| Ollama Cloud | `OLLAMA_API_KEY` | https://ollama.com/settings/keys | paid |

[`providers.json`](providers.json) is the single registry. An entry marked `keyless` works with no key and sends no `Authorization` header unless a key is present: `chat()` reaches `kilocode` with nothing set, and `build_chain(["ovh"])` / `buildChain(["ovh"])` runs with nothing set too. Kado requires a stable `safety_identifier` on every request; tollfree sends the SHA-256 of your Kado key. An app serving many end users should pass its own per-user value instead: `{"name": "kado", "extra_body": {"safety_identifier": ...}}` (`extraBody` in TypeScript). For `cloudflare`, set `CLOUDFLARE_AI_BASE_URL` to your account's `/ai/v1` URL. It is the only copy in git: the npm build and the Python build hook copy it into each package.

A weekly `model-check` workflow compares each configured model with its provider's `/models` list (for providers whose key is a repo secret, and keyless ones) and opens a draft PR removing any that disappeared. Run it locally with `python3 scripts/check_models.py`.

A weekly `listing-check` workflow compares the two community listings tracked in [#29](https://github.com/luarss/tollfree/issues/29) with the last commits it checked and comments there with new free providers, ended free tiers, and model, limit or sign-up changes. It posts nothing when nothing changed, and never edits `providers.json`. Preview it with `python3 scripts/check_listings.py`.
