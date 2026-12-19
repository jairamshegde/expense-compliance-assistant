# ADR-0002: Model providers and reasoning replay

Status: Accepted · Date: 2026-12-07

## Context

The agents run reasoning models with tools, on OpenAI or DeepSeek. Both providers need the
model's earlier reasoning sent back with the conversation:

- **OpenAI Responses API:** a function call is paired with the reasoning item that produced it.
  By default LangChain replays reasoning as item ids that point to state OpenAI stored. That
  fails when the stored items are not available, and it ties a conversation to OpenAI's
  storage.
- **DeepSeek thinking mode:** with `tools` in the request, the `reasoning_content` of every
  earlier assistant message must be sent back, or the API returns 400. `langchain-deepseek`
  1.2.1 reads `reasoning_content` into the message but does not send it back.

Our conversation state lives in our own checkpointer (in memory now, Postgres from M3), and the
supervisor adds its own messages to the history.

## Options

| | Kept state | Works with our history | Streaming |
| --- | --- | --- | --- |
| OpenAI, `store=False` + `reasoning.encrypted_content` | In our messages | Yes | Yes |
| OpenAI, `use_previous_response_id` | At OpenAI | No: drops messages before the last response | Yes |
| DeepSeek, Chat Completions + write-back | In our messages | Yes | Yes: `langchain-deepseek` joins the deltas |
| DeepSeek, Responses API through `ChatOpenAI` | In our messages | Yes | No: `langchain-openai` 1.8.5 ignores `reasoning_text` events, so streamed reasoning is lost |

## Decision

One factory, `make_chat_model(settings)`, selected by `LLM_PROVIDER`:

- **OpenAI:** Responses API, `store=False`, `include=["reasoning.encrypted_content"]`,
  `reasoning={"effort": REASONING_EFFORT}`. Encrypted reasoning travels in our own history.
- **DeepSeek:** Chat Completions through `ReasoningChatDeepSeek`, a `ChatDeepSeek` subclass that
  copies `reasoning_content` back onto each earlier assistant message. Thinking is on, with
  `reasoning_effort=REASONING_EFFORT`.
- **Router:** the same factory with `for_routing=True`. On DeepSeek, thinking is off for the
  router, because structured output forces a tool call and the docs do not say that a forced
  tool call works in thinking mode.

## Consequences

- Any checkpointer or process can continue a run; no provider holds conversation state.
- The write-back depends on `ChatOpenAI` building one request message per input message. The
  subclass pairs them with `zip(strict=True)`, so a change in that behaviour fails loudly.
- Re-check the DeepSeek choice when `langchain-openai` handles `reasoning_text` events, or when
  `langchain-deepseek` sends `reasoning_content` back.
- M3 tiers map to `(provider, model, reasoning effort)`; the factory is the one place that reads
  them.
- The DeepSeek path is tested offline (the request carries the reasoning) and was run live on
  2026-12-19 with `deepseek-flash`, as the presenter's fallback model. Over one conversation it
  added an expense with the policy check, answered a policy question with citations, and paused
  for a delete approval and finished it after the resume, with no 400 errors.
