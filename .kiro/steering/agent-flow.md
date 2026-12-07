---
inclusion: always
---

# E-commerce Multi-Agent Project: Agent Flow and Rules

Python 3.10+ multi-agent customer support system using the **supervisor-worker pattern**.
It handles order queries, refund requests and complaints. Core code uses only the standard
library; `openai` (LLM clients for OpenAI and Gemini) and `psycopg` (PostgreSQL memory) are
optional.

## Components

| Component | File | Role |
|---|---|---|
| `SupervisorAgent` | `ecommerce_agents/agents/supervisor.py` | Entry point. Loads session, finds order ID, classifies intents, delegates, reviews, combines replies, saves the turn |
| `Reviewer` | `ecommerce_agents/agents/supervisor.py` | Checks every worker reply before the customer sees it |
| `WorkerAgent` | `ecommerce_agents/agents/base.py` | Base class: `handle()` = `process()` + optional LLM rewording; ownership check helper |
| `OrderQueryAgent` | `ecommerce_agents/agents/order_agent.py` | Status, items, ETA, tracking, order list |
| `RefundAgent` | `ecommerce_agents/agents/refund_agent.py` | Refund policy and refund records |
| `ComplaintAgent` | `ecommerce_agents/agents/complaint_agent.py` | Category, priority, ticket creation |
| `DataStore` | `ecommerce_agents/data_store.py` | In-memory orders, refunds, tickets (sample data in `seed_store()`) |
| LLM clients | `ecommerce_agents/llm.py` | `build_llms()` returns `AgentLLMs`, one client (or `None`) per agent; see "LLM per agent" |
| Conversation memory | `ecommerce_agents/memory/` | `build_conversation_store()`: PostgreSQL if `DATABASE_URL` is set, else in-memory |
| Data models | `ecommerce_agents/models.py` | `CustomerRequest`, `Task`, `WorkerResult`, `ReviewResult`, `SupervisorResponse` |
| CLI | `main.py` | `--demo`, `--customer`, `--session`, `--message`/`-m`, `--history`, `--trace` |

## Flow of one customer message (`SupervisorAgent.handle`)

1. **Load session.** If `request.session_id` is set, fetch it from memory. If it is missing or
   belongs to another customer, raise `ValueError` with the same message for both cases.
2. **Find the order ID.** Regex `ORD-\d+` on the message. If none is found, reuse
   `context["last_order_id"]` only when the message refers back to it (`it`, `this`, `that`,
   `same`, `the order`).
3. **Classify intents.** The supervisor's own LLM (with the last 6 session turns as context)
   when available, else keyword rules. Keyword order is fixed: complaint, then refund, then order query. One
   message can produce several intents. No intent: return a "tell me more" reply.
4. **Delegate.** For each intent, build a `Task` and call the matching worker's `handle()`
   **once**.
   - The worker runs deterministic `process()` logic and returns a `WorkerResult` with
     `message`, `data`, `required_facts` and `needs_escalation`.
   - If that worker has an LLM, the reply is reworded by the worker's own model; the
     original is kept in `result.draft`.
5. **Review.** `Reviewer.review()` checks required facts are present, no forbidden phrases
   (`guarantee`, `100% refund`, ...), and for refunds that the amount is within the
   refundable range and amounts over $500 are escalated.
   - Fail: swap in `draft` and review again.
   - Fail again: replace with a generic message and escalate.
6. **Combine.** Join approved replies with blank lines. If anything escalated, append the
   human hand-off note.
7. **Save the turn.** Store customer message, reply and updated context (`last_order_id`
   only if a worker succeeded with that order, `last_intents`). A save failure is logged and
   added to the trace; the reply is still returned.
8. Return `SupervisorResponse(reply, results, escalated, trace, session_id)`.

## LLM per agent

Each agent has its own model, set in `DEFAULT_MODELS` in `ecommerce_agents/llm.py`:

| Agent | Default | Used for | Override env var |
|---|---|---|---|
| Supervisor | `openai:gpt-6-astra` | Intent classification (JSON mode) | `SUPERVISOR_MODEL` |
| `OrderQueryAgent` | `openai:gpt-4.1` | Rewording replies | `ORDER_QUERY_MODEL` |
| `RefundAgent` | `openai:gpt-6-astra` | Rewording replies | `REFUND_MODEL` |
| `ComplaintAgent` | `gemini:gemini-pro-latest` | Rewording replies | `COMPLAINT_MODEL` |

- Model specs are `provider:model`. Providers: `openai` (key `OPENAI_API_KEY`) and
  `gemini` (key `GEMINI_API_KEY`). A bare name starting with `gemini` goes to Gemini,
  anything else to OpenAI. Unknown providers or empty model names raise `ValueError`, and
  `main.py` exits with "Invalid model setting".
- Gemini is called through Google's OpenAI-compatible endpoint
  (`https://generativelanguage.googleapis.com/v1beta/openai/`) using the same
  `OpenAICompatibleClient`, so no Google SDK is needed.
- An agent whose provider key is missing gets `None` and runs rule-based; the other agents
  still use their LLMs. With no keys at all, the whole system is rule-based.
- `SupervisorAgent(store, llms, memory)` accepts `AgentLLMs` or a single client (shared by all
  agents, `AgentLLMs.same()`); tests pass fake clients this way.
- Every client has a `name` (`provider:model`). Traces show the supervisor's classifier and
  each worker's model, e.g. `delegating to RefundAgent (openai:gpt-6-astra)`.
- Don't send `temperature`: reasoning models such as `gpt-6-astra` may reject it.
- `gpt-4.1` shuts down in the OpenAI API on 2027-01-14 (OpenAI suggests `gpt-6-luna`).
  Change the default in `DEFAULT_MODELS` before then.
- To add a provider, add it to `PROVIDERS` (key env var, base URL). If it isn't
  OpenAI-compatible, write a client class with `name` and
  `complete(system, user, json_mode)`.

## Business rules (deterministic, never decided by the LLM)

- **Order ownership:** workers act only on orders owned by `request.customer_id`
  (`_load_owned_order`). "Not found" and "not yours" return the same message.
- **Refunds:** delivered within 30 days (`REFUND_WINDOW_DAYS`); not while shipped; not for
  cancelled or fully refunded orders; not if a pending refund exists. A `$` amount in the
  message is capped at the refundable amount. Over $500 (`AUTO_APPROVE_LIMIT`) becomes
  `pending_approval` and escalates. Fully refunding a processing order cancels it.
- **Complaints:** category from keywords (delivery, product_quality, customer_service,
  billing, general). Priority high/medium/low from keywords; high escalates. Response
  times: 4h / 24h / 48h.

## Rules for changing this code

- Keep business decisions in plain Python. The LLM may only classify intents and reword
  replies. Every LLM call must fall back gracefully on failure.
- Never re-run a worker to fix a rejected reply. Workers have side effects (refunds,
  tickets); fix the wording only.
- Every fact a reply must keep (IDs, amounts, dates, tracking numbers) goes in
  `required_facts` so the reviewer can enforce it.
- Use the same error message for missing and not-owned resources (orders, sessions).
- PostgreSQL code uses parameterized queries only (`%s`), and the connection string comes
  only from `DATABASE_URL`. Schema changes go in `ecommerce_agents/memory/schema.sql` and
  must stay idempotent (`IF NOT EXISTS`).
- Memory stores implement the `ConversationStore` protocol in `memory/base.py`;
  `save_turn` must write both messages and the context atomically.

## Adding a new worker

1. Add a value to `Intent` in `models.py`.
2. Subclass `WorkerAgent`, set `name` and `intent`, implement `process()`; use
   `_load_owned_order` and `_fail` helpers and fill `required_facts`.
3. Give it a model: add a field to `AgentLLMs` and an entry to `DEFAULT_MODELS` in `llm.py`
   (the key becomes the `<KEY>_MODEL` override env var).
4. Register it in `SupervisorAgent.workers` with its own `llms.<field>`, and add keywords to
   `INTENT_KEYWORDS` and the intent description in `CLASSIFY_PROMPT`.
5. Add any domain checks to `Reviewer.review()`.

## Running

```bash
python3 main.py --demo --trace              # scripted scenarios with agent trace
python3 main.py --customer CUST-1           # interactive, prints session ID
python3 main.py --customer CUST-1 --session <id>
python3 main.py --customer CUST-1 -m "Where is ORD-1001?"   # one message, then exit
python3 main.py --customer CUST-1 --session <id> -m "..."   # follow-up, needs DATABASE_URL
python3 main.py --customer CUST-1 --history # needs DATABASE_URL
```

Startup prints the model each agent uses (`Models: supervisor=..., complaint=rule-based`).
Environment variables: `OPENAI_API_KEY`, `GEMINI_API_KEY`, `SUPERVISOR_MODEL`,
`ORDER_QUERY_MODEL`, `REFUND_MODEL`, `COMPLAINT_MODEL`, `DATABASE_URL`.

Sample customers: `CUST-1` (ORD-1001 shipped, ORD-1002 $49, ORD-1003 $649),
`CUST-2` (ORD-1004 outside window, ORD-1005 processing). Data resets on each run; only
conversations persist (in PostgreSQL).
