# tollfree (Python)

```python
from tollfree import build_chain, chat, chat_json

reply = chat("hi")

chain = build_chain([{"name": "deepseek", "model": "deepseek-v4-flash"}, "openrouter"])
result = chat("hi", providers=chain, return_result=True, attempts=3)
verdict = chat_json(chain, system="Reply in JSON.", user="...", parse=my_parser)
```

- Failover: each provider's models in order, then the next provider. 401/403 skips the provider; network, 408/409/429 and 5xx errors are retried up to `attempts`.
- `rate_limit_retries`: on 429, wait for `Retry-After` / `x-ratelimit-reset` (else back off 15s, doubling, capped at 65s).
- Images: a request with an `image_url` content part only tries each provider's `vision_models`. Models that are not in the registry are assumed to take images; override per provider with `{"name": ..., "vision_models": [...]}`.
- Keyless: registry entries marked `keyless` (`kilocode`, `ovh`, `aihorde`) stay in the chain with no key and are called without an `Authorization` header. `kilocode` is last in the default chain, so `chat()` works with no keys set. For a self-hosted endpoint: `{"name": "local", "base_url": ..., "model": ..., "keyless": True}`.
- Rate limits are respected across calls: when a 429 carries `Retry-After` / `x-ratelimit-reset`, that model is skipped without a request until the time passes (in-process, per API key). A wait longer than the cap is never slept through. Pass `cooldowns=Cooldowns()` to isolate the state.
- Extra kwargs go straight to `chat.completions.create`; `result.response` is the SDK response.
- `before_attempt` / `after_attempt` hooks; `chat_json` never raises and treats truncation as failure.
- CLI: `tollfree "prompt"`, `tollfree probe`.

Source: https://github.com/luarss/tollfree
