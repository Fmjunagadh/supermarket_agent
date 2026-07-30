# Supermarket Ops Agent

Runs a kirana store end-to-end from Telegram. No forms, no admin panel — the chat is the product.

**Telegram bot handle:** `@Firdous_general_store_bot` — *(fill in after deploying; see "Running it" below. BotFather gives you this the moment you create the bot with `/newbot`.)*

## 📐 System Architecture
![Architecture](docs/architecture.png)

## 🗄️ Database Schema
![DB Schema](docs/db_schema.png)

## Harness: OpenAI-compatible tool-use loop, running on Groq (free)

I built the control loop directly on a standard tool-calling chat-completions loop, rather than a packaged agent framework. Reasoning:

- The Agent SDK is built around a coding-agent shape (filesystem/bash-centric, spawns a Claude Code subprocess). This task needed the opposite: a thin, transactional loop around a handful of *business* tools backed by SQLite, with precise control over persistence, idempotency keys, and multi-turn draft-bill state — easier to reason about and test with the primitive directly.
- The brief explicitly allows "or equivalent," and this loop *is* the primitive every one of the listed harnesses (Agent SDK, deep agent, Vercel AI SDK) wraps. Building on it directly means nothing about oversell-guarding or idempotency is hidden behind framework magic — it's all in `agent/control_loop.py` and the tools themselves.
- **Model provider: [Groq](https://console.groq.com), model `openai/gpt-oss-20b`.** Groq's developer API is free indefinitely (no credit card, no expiring trial credit — just per-minute rate limits), which matters for a take-home that needs to stay live for review without an ongoing bill. It has solid native tool-calling and an OpenAI-compatible wire format. The loop's *shape* (observe → reason → act → feed result back → repeat) is provider-agnostic; swapping to Claude or GPT later only touches `agent/control_loop.py` — `tools/` and `agent/tool_registry.py` (the actual skill/tool surface being graded) are unchanged.
  - Note: `llama-3.3-70b-versatile` was tried first but hits a known, currently-open Groq bug where it occasionally emits tool calls wrapped in non-standard `<function=...>` tags instead of clean JSON, which the API then rejects (worse with larger tool lists — we have 19 tools). `gpt-oss-20b` doesn't have this issue in testing. `agent/control_loop.py` also retries automatically on that specific error before falling back to a plain-text-only response, so a rare model hiccup degrades gracefully instead of crashing the turn.
- It's ~130 lines (`agent/control_loop.py`) and fully inspectable: observe → reason → act → feed result back → repeat, exactly per the brief's §5.

## Control loop

`run_turn(chat_history, user_message, idempotency_key)`:
1. Appends the incoming message (tagged with this turn's idempotency key) to that chat's history.
2. Calls the model with the full tool list and a system prompt built fresh every turn from current owner preferences + skill files (`skills/*.md`).
3. If the model responds with `tool_use` blocks, executes each via `agent/tool_registry.py`'s dispatch table, feeds `tool_result`s back, and loops (up to 12 iterations) — so "make a bill: 2kg sugar, 1 atta, 4 maggi, UPI" resolves to `start_bill` + 3× `add_item_to_bill` + `finalize_bill` in one turn, chained by the model, not a hardcoded sequence.
4. Returns plain text once the model stops calling tools, plus any generated file paths (invoice/deck) for the bot layer to attach.

## Skill / tool design

Tools are deliberately thin and one-per-concern (`tools/inventory_tools.py`, `billing_tools.py`, `khata_tools.py`, `analytics_tools.py`, `document_tools.py`, `memory_tools.py`) — no tool encodes a multi-step workflow; the model composes them. Domain knowledge that shapes *reasoning* (GST slab conventions, the billing conversation flow) lives in `skills/*.md`, loaded into the system prompt — separate from the *mechanics* (tax math, stock decrement), which live in code and are never left to the model to compute.

## The hard parts

| Requirement | Where it's actually enforced |
|---|---|
| **Grounding** | Every tool reads/writes SQLite; nothing is hardcoded. `find_product`/`check_stock` must be called before quoting a price — enforced by system-prompt rule + the fact that the model has no other source of prices. |
| **Oversell guard** | `inventory_tools.decrement_stock_atomic`: a single conditional `UPDATE products SET quantity = quantity - ? WHERE quantity >= ?`. If `rowcount == 0`, it raises — at the SQL layer, not the prompt. Also backstopped by a DB `CHECK(quantity >= 0)` constraint. |
| **GST correctness** | One module, `tools/gst.py`, computes every line's CGST/SGST split and rounding (`ROUND_HALF_UP` to 2dp). Billing, the invoice PDF, and analytics all import it — never recomputed ad hoc. |
| **Multi-turn bills** | A bill is a DB row from `start_bill()` (`status='draft'`); edits are plain `UPDATE`s against that row. Stock is untouched until `finalize_bill()`. |
| **Idempotency** | Two layers. Outer: Telegram's `update_id` is checked against `processed_updates` before any work happens (`agent/chat_store.py`). Inner: the same `update_id` is passed as `idempotency_key` into `finalize_bill`/`receive_stock`; a retried finalize on an already-`finalized` bill returns the original result instead of re-decrementing stock (`billing_tools.finalize_bill`). |
| **Concurrency** | SQLite WAL mode + `busy_timeout=30000` (`db/database.py`) so concurrent writers queue instead of racing. The oversell-guarded `UPDATE` is a single atomic statement, so two simultaneous sales of the same SKU can't both read-then-write past each other. `tests/test_concurrency.py` fires 25 threads at 10 units of stock and asserts exactly 10 succeed, 15 are cleanly refused, and stock lands at exactly 0 — run it with `python tests/test_concurrency.py`. |
| **Guardrails** | Selling below cost is refused in `add_item_to_bill`. Settling a khata that doesn't exist, or overpaying one, is refused in `settle_khata` with an explicit reason. Nothing deletes stock — only `receive_stock` (+) and the atomic sale decrement (−) touch quantity. |
| **Real artifacts** | `tools/document_tools.py`: `generate_invoice_pdf` (reportlab, DejaVuSans font for correct ₹ rendering, full CGST/SGST breakup table) and `generate_analysis_deck` (python-pptx, real bar/pie charts from `analytics_tools.sales_between`, not screenshots). |
| **Memory across sessions** | `preferences` table (`tools/memory_tools.py`), loaded fresh into the system prompt on *every* turn regardless of chat/session — a `/new` chat clears Telegram-side history but the DB doesn't care what chat it's reading from. |

## Running it

```bash
python -m pip install -r requirements.txt
cp .env.example .env   # fill in GROQ_API_KEY (free, no card — console.groq.com) and TELEGRAM_BOT_TOKEN
python -m db.database  # creates data/store.db
python seed_demo_data.py   # optional: loads a starter catalogue
python -m bot.telegram_bot
```

Get `TELEGRAM_BOT_TOKEN` from [@BotFather](https://t.me/BotFather) (`/newbot`). Get `GROQ_API_KEY` free from [console.groq.com](https://console.groq.com/keys) — no credit card required. Runs as long-polling — no public HTTPS endpoint needed, works on any small VPS (Railway/Render/Fly.io/a $5 droplet) or just a laptop kept on during review.

## What's not done (stretch, §7)

Branded invoice templates, scheduled auto-sent decks, FEFO expiry tracking, voice-note orders, multi-language, and barcode lookup are not implemented — the core §3/§4 requirements were prioritized. Khata payment reminders and reorder-from-velocity would be the next two I'd add.
