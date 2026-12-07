# E-commerce Multi-Agent Support (Supervisor-Worker Pattern)

A Python multi-agent system that handles customer **order queries**, **refund requests** and
**complaints** for an e-commerce platform. One supervisor routes each message to specialist
workers and reviews their output before anything reaches the customer.

## Architecture

```
                    Customer message
                           |
                 +---------v----------+
                 |  SupervisorAgent   |  1. extract order ID
                 |                    |  2. classify intent(s)  (LLM or keyword rules)
                 +----+-----+-----+---+  3. delegate to worker(s)
                      |     |     |
       +--------------+     |     +---------------+
       v                    v                     v
 OrderQueryAgent       RefundAgent          ComplaintAgent
 status, tracking,     30-day window,       category, priority,
 ETA, order list       amount cap, >$500    ticket creation,
                       needs approval       high priority escalates
       |                    |                     |
       +--------------+-----+-----+---------------+
                      v
                 +----------+
                 | Reviewer |  required facts present, no forbidden promises,
                 +----------+  refund amount valid, large refunds escalated
                      |
                      v
          Final reply (+ human hand-off if escalated)
```

A single message can trigger several workers, e.g. *"My TV arrived damaged, I want a refund"*
runs both `ComplaintAgent` and `RefundAgent`.

### Design choices

- **Decisions are deterministic.** Refund eligibility, amounts and ticket priority are plain
  Python. The optional LLM only classifies intent and rephrases replies.
- **Reviewer guards the LLM.** Each worker records `required_facts` (IDs, amounts, dates). If a
  rephrased reply drops one or adds a forbidden phrase, the reviewer falls back to the worker's
  draft. If the draft also fails, the request is escalated to a human.
- **Workers run once.** Their actions have side effects (refunds, tickets), so the review loop
  never re-executes them.
- **Ownership check.** Workers only act on orders owned by the requesting customer, and return
  the same message for "not found" and "not yours".

## Conversation memory

Every chat runs in a **session**. After each turn the supervisor saves the customer message,
the agent reply and the session context (the last confirmed order ID and intents).

- **Within a session:** follow-ups like *"When will it arrive?"* or *"Refund it"* reuse the
  last order. The order is only reused when the message refers back to it ("it", "this",
  "that", "same", "the order"), so a bare *"I want a refund"* still asks which order.
  An order is only remembered after a worker confirms it belongs to the customer. With an
  LLM enabled, the classifier also gets the last 6 turns of the session.
- **Across sessions:** with `DATABASE_URL` set, sessions and messages are stored in
  PostgreSQL. Resume a session with `--session <id>`, or list all of a customer's past
  conversations with `--history`.
- Without `DATABASE_URL`, memory is kept in-process and lost when the program exits.
- If saving a turn fails, the customer still gets the reply (refunds may already have
  happened) and the error is logged.

### PostgreSQL setup

```bash
brew install postgresql@17 && brew services start postgresql@17
createdb ecommerce_agents
pip install -r requirements.txt
export DATABASE_URL=postgresql://$USER@localhost:5432/ecommerce_agents
python3 main.py --customer CUST-1
```

The tables (`chat_sessions`, `chat_messages`) are created automatically on startup from
`ecommerce_agents/memory/schema.sql`. Orders, refunds and tickets are still in-memory sample
data; only conversations are persisted.

## Project layout

```
main.py                         CLI (demo + interactive)
ecommerce_agents/
  models.py                     dataclasses and enums
  data_store.py                 in-memory orders/refunds/tickets + sample data
  llm.py                        optional OpenAI client
  memory/
    base.py                     ConversationStore interface + Message/SessionInfo/Turn
    in_memory.py                default store (no persistence)
    postgres.py                 PostgreSQL store (psycopg 3)
    schema.sql                  tables and indexes
  agents/
    base.py                     WorkerAgent base class
    supervisor.py               SupervisorAgent + Reviewer
    order_agent.py              OrderQueryAgent
    refund_agent.py             RefundAgent
    complaint_agent.py          ComplaintAgent
```

## Running

Requires Python 3.10+. No dependencies are needed for rule-based mode.

```bash
python3 main.py --demo            # scripted scenarios
python3 main.py --demo --trace    # show supervisor/worker/reviewer steps
python3 main.py --customer CUST-1 # interactive chat (prints the new session ID)
python3 main.py --customer CUST-1 --session <id>  # resume a session
python3 main.py --customer CUST-1 -m "Where is ORD-1001?"  # one message, print reply, exit
python3 main.py --customer CUST-1 --session <id> -m "When will it arrive?"  # follow-up (needs PostgreSQL)
python3 main.py --customer CUST-1 --history       # all past sessions (needs PostgreSQL)
```

### LLM mode (optional)

Each agent uses its own model:

| Agent | Default model | Override |
|---|---|---|
| Supervisor (intent classification) | `openai:gpt-6-astra` | `SUPERVISOR_MODEL` |
| Order query | `openai:gpt-4.1` | `ORDER_QUERY_MODEL` |
| Refund | `openai:gpt-6-astra` | `REFUND_MODEL` |
| Complaint | `gemini:gemini-pro-latest` | `COMPLAINT_MODEL` |

```bash
pip install -r requirements.txt
export OPENAI_API_KEY=sk-...
export GEMINI_API_KEY=...                  # for the complaint agent
export ORDER_QUERY_MODEL=openai:gpt-6-luna # optional override, format provider:model
python3 main.py --demo --trace
```

An agent whose API key is missing runs rule-based. Gemini is called through Google's
OpenAI-compatible endpoint, so only the `openai` package is needed. `gpt-4.1` shuts down in
the OpenAI API on 14 January 2027.

## Sample data

| Order    | Customer | Status     | Total   | Notes                                |
|----------|----------|------------|---------|--------------------------------------|
| ORD-1001 | CUST-1   | shipped    | $89.99  | refund not allowed until delivered   |
| ORD-1002 | CUST-1   | delivered  | $49.00  | within window, auto-approved refund  |
| ORD-1003 | CUST-1   | delivered  | $649.00 | over $500, needs human approval      |
| ORD-1004 | CUST-2   | delivered  | $120.00 | delivered 55 days ago, outside window|
| ORD-1005 | CUST-2   | processing | $35.00  | refund cancels the order             |

## Extending

To add a worker (e.g. product questions): add an `Intent`, subclass `WorkerAgent` and implement
`process()`, then register it in `SupervisorAgent.workers` and add keywords to
`INTENT_KEYWORDS`. To use a real database, replace `DataStore` with a class that has the same
methods.
