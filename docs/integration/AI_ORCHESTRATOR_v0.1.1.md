# AI Orchestrator v0.1.1: Group-Chat Layer

The v0.1 governance workflow, plus a shared room for the team:
- **The room:** `docs/project/GROUP_CHAT.md`.
- **@mention dispatch:** routes work to one agent, with ready-to-paste prompt packets that carry the latest room context.
- **Forward:** one click on an agent's trailing @mention handoff.
- **Automatic governance logging:** every human dispatch is recorded with no form to fill in.

It still uses no API keys and makes no network calls. Every prompt is pasted by hand.

## Files

| File | Change |
|---|---|
| `src/orchestrator/group_chat.py` | **New.** `GroupChat` (read/append `GROUP_CHAT.md`), `dispatch()`, `override_note()`, `forward_target()` |
| `src/orchestrator/classifier.py` | `find_mentions`, `trailing_mention`, `strip_mentions`, `route_message` → `MessageRoute`. v0.1 functions unchanged |
| `src/orchestrator/prompt_generator.py` | `generate_prompt(..., room_messages=None, verification_summary=None)` and `room_header()`. Without them, prompts are byte-identical to v0.1 (tested) |
| `src/orchestrator/models.py` | `ChatMessage` |
| `streamlit_pages/orchestrator.py` | Two tabs: **💬 Group Chat** (new) and **📋 Requests & Governance** (the v0.1 page, unchanged) |
| `core_kit/settings.py`, `config.yaml` | `group_chat_file`, `room_context_messages` (6), `log_chat_dispatches` (true) |
| `docs/project/GROUP_CHAT.md` | **New.** Empty room |
| `tests/test_group_chat.py` | **New.** 63 tests; the 3 page tests need Streamlit |
| `src/orchestrator/__init__.py` | Version 0.1.1; the pin moved from `test_orchestrator_models.py` |

**Unchanged:**
- The governance files' columns and parsing (`APPROVAL_QUEUE.md`, `ACTIVE_TASKS.md`, `DECISIONS.md`) and `governance.py` itself.
- Every MCP Auditor module. `src/orchestrator/` imports nothing from `projects/mcp_auditor/` (tested).

## The room

`GROUP_CHAT.md` holds one table, `Timestamp | Sender | Target | Task ID | Message`, and is append-only.

- **Who posts:**
  - Senders are `Andrew`, `Claude`, `Gem`, `Chat` and `Lot`.
  - Targets are `@claude`, `@gem`, `@chat`, `@lot` and `@all`, or empty.
  - Aliases are accepted: `@gemini`, `@chatgpt` and `@copilot`.
- **Escaping:** uses the governance convention (`|` → `\|`, newlines → `<br>`, Windows `\r\n` and lone `\r` normalised). Pasted tables, CLI output, code blocks and Windows paths stay on one row and read back exactly.
- **Safe appends:** each post appends one line and never rewrites earlier rows. If someone typed text below the table, posting stops with an error rather than appending into it.

## Routing

| Message | Route | Confidence | Logged |
|---|---|---|---|
| Andrew with `@claude` / `@gem` / `@chat` / `@lot` | That agent, reason "Explicit @mention" | 1.0 | Yes: dispatch |
| Andrew with `@all` | Broadcast to the room | 1.0 | No |
| Andrew, no mention | Keyword classifier suggestion shown with a **Dispatch** button (agent can be changed) | Keyword | When the button is clicked |
| Agent reply ending with `@handle` | Shows **Forward to @handle** | — | When Forward is clicked |
| Agent reply | Joins the task of the latest dispatch to that agent | — | No |

**Mention rules:**
- **The first mention wins.** Others are named in the reason.
- **These are not mentions:** mentions inside fenced or inline code, email addresses (`andrew@claude.ai`) and paths.
- **A handoff must end the message.** "Over to you @lot." is a handoff; "Thanks @gem for the research." is not.
- **No self-forwards or @all forwards.** An agent's handoff to itself or to `@all` gets no Forward button.

## Governance logging (no form)

Each human dispatch (an @mention, the Dispatch button or Forward) writes exactly **one queued task plus one APPROVE decision**, with the approver from `default_approver`, else `Andrew`.
- **No other rows:** no activate, complete or archive rows, so the decision count isn't inflated. Those steps stay manual in the governance tab.
- **What the queue row records:**
  - *Recommended Agent* is the keyword classifier's choice and *Confidence* is its confidence.
  - *Assigned Agent* is the human's choice.
  - *Reason* starts with "Explicit @mention" or "Human choice via …".
- **Decision outcome format:** `Approved for Copilot: chat @lot; override: Claude → Copilot; trigger: 'implement'`, or `…; matches the classifier`. The trigger lists the keywords that led the classifier elsewhere.
- **Long messages:** the request is cut to 280 characters in the queue; the room keeps the whole message.
- **Logging problems never lose the message.** If logging fails (for example a malformed governance file), the message is still posted and the page says why it wasn't logged. `log_chat_dispatches: false` turns logging off.

## Prompt packets

A dispatch builds a packet for the target agent: the agent's v0.1 layout with three sections on top.

1. **`### Recent Room Context`:** the last `room_context_messages` (default 6) messages, oldest first, quoted. They are labelled as context, not instructions, so one agent's reply can't instruct the next. Messages over 1,500 characters are trimmed in the packet only.
2. **`### Verification Gate Status`:** present only when `verification_summary` is given. **This is the v0.1.2 hook:** the caller renders an `mcp-auditor audit --baseline --format json` verdict as text and passes it in. The page passes `None` today.
3. **`### Room Voice`:** asks the agent to reply in 3–6 conversational sentences that name teammates, with long code in fenced blocks and a final @mention handoff when someone else should act next.

## Known limitations

- **A literal `<br>` typed in a message reads back as a line break.** This is the shared governance escaping, unchanged.
- **Forward measures the classifier on the handoff text.** The keyword recommendation for a forwarded task comes from the agent's reply, which describes finished work, so treat forward overrides as weaker evidence than @mention overrides.
- **Chat content can move architecture scores.** `GROUP_CHAT.md` sits inside the scanned repository, so a Markdown link to a file in a message becomes a `references` edge and can move a module's hotspot score.
- **Headroom is now small.** Against the Sprint 8 baseline, v0.1.1 used +4.13 of the 5.0 hotspot budget (`streamlit_pages.orchestrator`) and raised risk to 83.1 (advisory +1.7; absolute ceiling 85.0).
- **Two Streamlit sessions can interleave posts.** Each post is a single append, so rows don't corrupt, but their order follows the actual append order.

## Verification (cloud workspace, Python 3.13, no Streamlit)

| Check | Result |
|---|---|
| `tests/test_group_chat.py` | 60 passed, 3 skipped (the Streamlit page tests) |
| Full suite | 268 passed; the only failures are the same 5 Streamlit page tests that fail without Streamlit before this change |
| Page flows driven with a stub Streamlit module | Mention dispatch, agent reply, Forward, and the Dispatch button with an override all write the expected `GROUP_CHAT.md` rows, tasks and decisions |
| MCP Auditor drift gates vs the Sprint 8 baseline | Pass: no new cycles, max hotspot delta +4.13 ≤ 5.0. Risk +1.7 is an advisory warning |

**Expected on Windows:** `.venv\Scripts\python -m pytest -q` should give **463 passed, 12 skipped**: the Sprint 8 expectation of 400 plus 63 new tests.
