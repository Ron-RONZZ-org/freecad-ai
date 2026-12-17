# AGENTS.md — llm Agent Instructions

## Summary

LLM provider registry, the stdlib-only client (streaming SSE, tool calls,
Anthropic/OpenAI styles), profile/params resolution, and the fallback walker
that tries profiles in list order.

## Purpose and Expected Behavior

- **`providers.py`** — `PROVIDERS` registry: `base_url`, `default_model`,
  `api_style` (`"openai"` or `"anthropic"`), `supports_tools`, and optional
  `default_params` / `default_rerank`. Order is the Settings dropdown order
  only; no position is persisted (legacy positions live frozen in
  `config._LEGACY_PARAM_PROVIDERS`). Adding a provider is a one-entry change
  (+ README table row / tests).
- **`client.py`** — `LLMClient` using only `urllib`/`json`/`ssl`; `stream_with_tools`
  yields `LLMStreamEvent`s (`text_delta`, `thinking_delta`, `tool_call_start`,
  `tool_call_end`, `done`), handles OpenAI-compatible and Anthropic payloads,
  retries/backoff, capability detection (`vision_probe`,
  `detect_capabilities`), and raises `LLMError` with `kind` (`unreachable`,
  `config`, …). Helpers: `resolve_profile(cfg, utility)`,
  `resolve_params(cfg, profile)`, `take_max_tokens_row`, `should_strip_thinking`,
  `create_client(cfg, utility=...)`, `create_client_from_config`.
- **`fallback.py`** — `fallback_chain(cfg)` = active profile first, then the
  remaining profiles top-to-bottom (the Profile-tab list order);
  `FallbackWalker` tries each once per turn with a forward-only cursor, treats
  the first stream event as success, skips profiles missing required
  tools/vision, retries only the last eligible profile, and emits one note
  naming the profile that answered.

## Constraints and Invariants

- **No third-party HTTP/SDK dependency** — keep the client stdlib-only.
- **Profile key resolution:** a profile's own `api_key` wins; if blank fall
  back to `cfg.provider_keys[profile.name]`. Never log the resolved key.
- **Params merging:** profile `params` are merged into the request body; a
  `max_tokens` row overrides the profile/window cap and is removed from the
  request body. Do not reintroduce the legacy `cfg.model_params` layering.
- **Temperature/thinking rules:** DeepSeek ignores `temperature` in thinking
  mode (omit it); Anthropic thinking values are sent as typed; provider
  defaults come from `PROVIDERS` and are only a fallback when the profile
  states no params.
- **Prefix/caching invariants:** requests must stay byte-identical for the
  cached prefix between turns; `cache_key` is the conversation id; reasoning
  persistence follows `core.loop_control.reasoning_to_persist`.
- **Fallback walks the profile list**, never a separate fallback list
  (`fallback_profiles` is migrated and removed).
- **Errors are explicit:** raise `LLMError` (or specific subclasses) with a
  useful message; no silent fallback to another model/provider except through
  `FallbackWalker`. Probes (`test_connection`, `detect_capabilities`) report
  results on the probed profile, never rewrite the active profile.

## Input/Output Expectations

`create_client(cfg, utility=None, cache_key=...)` returns a configured
`LLMClient`; `stream_with_tools(messages, system, tools)` yields events;
`resolve_profile/resolve_params` return profile objects/dicts and respect
utility overrides. Messages arrive in the provider-neutral format from
`core/conversation.py`.

## Documentation Reference

`README.md` §Supported Providers / §Connection profiles / §Model Parameters,
`freecad_ai/ui/AGENTS.md` (profile settings UI),
`tests/unit/test_fallback.py`, `test_create_client.py`,
`test_prompt_cache_prefix.py`.

## Domain-Specific Rules for Agents

- New provider: add to `PROVIDERS` only, keep `api_style` and `supports_tools`
  accurate, and add/update tests + README provider table.
- Never introduce direct `requests`/`httpx`/vendor SDK imports; keep
  streaming lazy and cancellable via `isInterruptionRequested`/interrupt
  checks from the worker.
- Keep response-shape test coverage (`test_golden_request_bodies.py`,
  `test_deepseek_v4.py`, etc.) updated when payloads change.
