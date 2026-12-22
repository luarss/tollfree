# tollfree (Node / TypeScript)

```ts
import { buildChain, callJson, chat } from "tollfree";

const reply = await chat("hi");

const chain = buildChain([{ name: "deepseek", model: "deepseek-v4-flash" }, "openrouter"]);
const result = await chat({ prompt: "hi", providers: chain, returnResult: true, attempts: 3 });
const verdict = await callJson(chain, { system: "Reply in JSON.", user: "...", parse: myParser });
```

- Failover: each provider's models in order, then the next provider. 401/403 skips the provider; network, 408/409/429 and 5xx errors are retried up to `attempts`.
- `rateLimitRetries`: on 429, wait for `Retry-After` / `x-ratelimit-reset` (else back off 15s, doubling, capped at 65s).
- Images: a request with an `image_url` content part only tries each provider's `vision_models`. Models that are not in the registry are assumed to take images; override per provider with `{ name, visionModels: [...] }`.
- Keyless: registry entries marked `keyless` (`kilocode`, `ovh`, `aihorde`) stay in the chain with no key and are called without an `Authorization` header. `kilocode` is last in the default chain, so `chat()` works with no keys set. For a self-hosted endpoint: `{ name: "local", baseUrl, model, keyless: true }`.
- Rate limits are respected across calls: when a 429 carries `Retry-After` / `x-ratelimit-reset`, that model is skipped without a request until the time passes (in-process, per API key). A wait longer than the cap is never slept through. Pass `cooldowns: new Cooldowns()` to isolate the state.
- Extra options go straight to `chat.completions.create`; `result.response` is the SDK response.
- `beforeAttempt` / `afterAttempt` hooks; `callJson` never throws and treats truncation as failure.
- CLI: `npx tollfree "prompt"`, `npx tollfree probe`. Node 18+.

Source: https://github.com/luarss/tollfree
