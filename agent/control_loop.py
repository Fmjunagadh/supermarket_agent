"""
The control loop. Runs on Groq's API (https://console.groq.com) — chosen
specifically because it is a genuinely free, permanent developer tier: no
credit card, no expiring trial credit, just per-minute rate limits. That
matters for a take-home assignment that needs to stay live for review
without an ongoing bill.

Model: openai/gpt-oss-20b. NOT llama-3.3-70b-versatile — that model has a
known, currently-open bug on Groq where it occasionally emits tool calls
wrapped in non-standard <function=name{...}> tags instead of clean JSON,
which Groq's API then rejects with a 400 tool_use_failed error. This shows
up more with larger tool lists (we have 19 tools), which is exactly our
case. gpt-oss-20b is far more reliable at native JSON tool-calling and is
still on Groq's free tier.

Groq's SDK is OpenAI-compatible, which uses a different message/tool shape
than Anthropic's Messages API:
  - tools are {"type":"function","function":{name,description,parameters}}
    (converted from agent/tool_registry.py's TOOLS via as_openai_tools())
  - the model's tool calls arrive as message.tool_calls (list of
    {id, function:{name, arguments (JSON STRING)}})
  - you reply to each with a role="tool" message containing tool_call_id
    + content, rather than Anthropic's tool_result content blocks

The control-loop SHAPE is identical either way — observe -> reason -> act
(call tool) -> feed result back -> continue — only the wire format differs.
If you later add Anthropic credit back, swapping providers is a matter of
rewriting this one file; tools/ and agent/tool_registry.py don't change at all.
"""
import os
import json
import time
from dotenv import load_dotenv

load_dotenv()  # reads .env in the project root automatically — works the same on
                # Windows PowerShell, Mac, and Linux, no manual `export`/`set` needed.

from groq import Groq, BadRequestError

from agent.tool_registry import TOOLS, as_openai_tools, run_tool
from tools.memory_tools import get_all_preferences

MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-20b")
MAX_TOOL_ITERATIONS = 12
MAX_MALFORMED_RETRIES = 2

client = Groq()  # reads GROQ_API_KEY from env

SKILLS_DIR = os.path.join(os.path.dirname(__file__), "..", "skills")


def _load_skills_text():
    parts = []
    for fname in sorted(os.listdir(SKILLS_DIR)):
        if fname.endswith(".md"):
            with open(os.path.join(SKILLS_DIR, fname)) as f:
                parts.append(f.read())
    return "\n\n".join(parts)


SKILLS_TEXT = _load_skills_text()
OPENAI_TOOLS = as_openai_tools()


def build_system_prompt():
    prefs = get_all_preferences()
    prefs_block = "\n".join(f"- {k}: {v}" for k, v in prefs.items()) or "(none set yet)"
    return f"""You are the Supermarket Ops Agent — you run an Indian kirana store end-to-end
for its owner, entirely through this Telegram chat. You are not a form or a menu:
the owner writes in plain, terse shopkeeper English, and you reason about what they
mean and which tools to call.

Hard rules, non-negotiable:
- NEVER invent a product, price, GST slab, or stock number. Always call a tool
  (find_product / check_stock) to ground yourself before quoting a price or bill total.
- If a request is genuinely ambiguous (e.g. "add atta" with multiple atta SKUs and no
  matching preference), ASK the owner which one instead of guessing.
- A sale only touches stock at finalize_bill — build the bill with add_item_to_bill /
  remove_item_from_bill / set_item_qty first, show the running total, then finalize
  once the owner confirms or gives a payment mode.
- ALWAYS pass the idempotency_key you're given for this turn into finalize_bill and
  receive_stock. If a tool reports an item already processed, treat that as success —
  do not retry or apologize for double-billing, it didn't happen.
- If add_item_to_bill or finalize_bill returns an error (oversell, below-cost, bad
  khata settlement), relay the refusal to the owner plainly. Do not work around it.
- When the owner states a standing preference ("always UPI unless I say cash",
  "default atta = Aashirvaad 5kg", shop name/GSTIN for invoices), call set_preference.
  These must be respected on every future turn, including in brand-new chats.
- Keep replies short and in the owner's register — this is a shopkeeper texting on
  Telegram between customers, not a report.
- ALWAYS end your turn with a short plain-text message to the owner — even after a
  string of tool calls, confirm what happened in words (e.g. "Billed ₹457, paid via
  UPI." or "Added 50 Maggi, new stock: 58."). Never end a turn with tool calls alone
  and no text — the owner is reading a chat, not a log.

Current standing owner preferences (persisted in the DB, apply regardless of which
chat this is):
{prefs_block}

{SKILLS_TEXT}
"""


DOCUMENT_TOOLS = {"generate_invoice_pdf", "generate_analysis_deck"}


def _create_with_retry(messages):
    """Groq's OSS/Llama models occasionally emit a malformed tool call
    (wrapped in <function=...> tags instead of clean JSON) and the API
    rejects it with a 400 tool_use_failed error. This is a model sampling
    hiccup, not a logic bug — retrying the exact same request (temperature
    already low) resolves it the large majority of the time. If it keeps
    failing, we fall back to asking the model to respond in plain text only,
    so the owner gets *something* useful instead of a crash."""
    last_error = None
    for attempt in range(MAX_MALFORMED_RETRIES + 1):
        try:
            return client.chat.completions.create(
                model=MODEL,
                messages=messages,
                tools=OPENAI_TOOLS,
                tool_choice="auto",
                temperature=0.2,
                max_tokens=1500,
            )
        except BadRequestError as e:
            if "tool_use_failed" in str(e):
                last_error = e
                time.sleep(0.5)
                continue
            raise
    # Final fallback: same messages, no tools, so the model must answer in
    # plain text — better than surfacing a raw API error to the owner.
    fallback = client.chat.completions.create(
        model=MODEL,
        messages=messages + [{
            "role": "user",
            "content": "(Tool calling failed to parse after retries — please just answer in plain "
                        "text, and tell the owner to repeat their request if you need a tool.)",
        }],
        temperature=0.2,
        max_tokens=800,
    )
    return fallback


def _force_text_summary(messages):
    """Ask the model (tools disabled) to summarize what it just did, in plain
    text, for the cases where it finished a tool-calling turn with an empty
    content string. Falls back to a hardcoded message if even this comes
    back blank, so we NEVER hand Telegram an empty string (it rejects those
    outright with 'Message text is empty')."""
    try:
        resp = client.chat.completions.create(
            model=MODEL,
            messages=messages + [{
                "role": "user",
                "content": "Summarize what you just did for the shop owner, in one or two short "
                            "sentences — totals, confirmations, anything they need to know. Plain "
                            "text only, no tool calls.",
            }],
            temperature=0.2,
            max_tokens=400,
        )
        text = (resp.choices[0].message.content or "").strip()
        return text or "Done."
    except Exception:
        return "Done — that went through, but I couldn't generate a summary. Ask me to check the bill/stock if you want details."


def run_turn(chat_history: list, user_message: str, idempotency_key: str) -> tuple[str, list, list]:
    """
    chat_history: list of prior {"role": "user"|"assistant"|"tool", ...} dicts, OpenAI-style,
                  for this chat (caller persists/loads this — see agent/chat_store.py).
    Returns (assistant_text_reply, updated_chat_history, generated_file_paths).
    """
    messages = (
        [{"role": "system", "content": build_system_prompt()}]
        + chat_history
        + [{"role": "user", "content": f"[turn idempotency_key: {idempotency_key}]\n{user_message}"}]
    )
    generated_files = []

    for _ in range(MAX_TOOL_ITERATIONS):
        response = _create_with_retry(messages)
        msg = response.choices[0].message

        # Preserve the assistant turn (including any tool_calls) in history.
        assistant_entry = {"role": "assistant", "content": msg.content or ""}
        if msg.tool_calls:
            assistant_entry["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
                for tc in msg.tool_calls
            ]
        messages.append(assistant_entry)

        if not msg.tool_calls:
            final_text = (msg.content or "").strip()
            if not final_text:
                # gpt-oss occasionally treats the tool results themselves as
                # the "answer" and returns an empty content string once it's
                # done calling tools. Telegram (and any sane UX) needs actual
                # text, so force one more call, with tools disabled, asking
                # it to summarize what it just did for the owner.
                final_text = _force_text_summary(messages)
                messages.append({"role": "assistant", "content": final_text})
            # strip the leading system message before persisting/returning history
            return final_text, messages[1:], generated_files

        for tc in msg.tool_calls:
            try:
                tool_input = json.loads(tc.function.arguments) if tc.function.arguments else {}
            except json.JSONDecodeError:
                tool_input = {}
            result = run_tool(tc.function.name, tool_input)
            if tc.function.name in DOCUMENT_TOOLS and isinstance(result, dict) and result.get("path"):
                generated_files.append(result["path"])
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": json.dumps(result, default=str),
            })

    return ("Sorry, that took too many steps to resolve — try breaking it into a "
            "smaller request."), messages[1:], generated_files