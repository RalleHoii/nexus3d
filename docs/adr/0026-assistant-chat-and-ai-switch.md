# 0026: Assistant chat and switching AI off

Status: accepted (2026-10-23). Requested by the maintainer on 2026-10-23 ("a chat of
its own on the right that folds in and out, or AI hidden entirely in the settings for
people who want none"); the details below are Claude's choice and open to change.

## Context

AI appears today inside two workflows: the AI stage of an investigation (ADR 0012)
and proposals from a description (ADR 0024). People also want to ask questions
("why is the shop slow?", "what runs on pve-1?", "which certificates expire this
month?") without starting an investigation first. Others want no AI at all and do not
want to see it. A chat widens what a model can do in the console, so it needs the same
limits as the existing AI: read-only tools, the user's area, budgets, untrusted data
treated as data (OWASP LLM01, LLM06), and clear disclosure.

## Decision

### Switching AI off

- **Settings → AI → "Use AI in this console"** (administrators), on by default. Off:
  - no chat;
  - investigations rule-based only;
  - no proposals;
  - nothing is sent to an AI provider;
  - every AI element disappears from the console (panel, buttons, hints, palette
    commands, the AI step of the setup assistant).
  The server refuses AI requests (409), not only the interface. Work already under
  way (an answer, the AI stage of an investigation) stops before its next request to
  the provider; an investigation then keeps its rule-based report. The provider
  settings and the key stay stored, so switching on again needs nothing re-entered.
- `NEXUS3D_AI_ENABLED=false` fixes it off for the operator. The console then only
  shows it.
- The setup assistant offers "No AI" as the first choice of its AI step. It switches
  AI off.

### The chat

- **A panel on the right**, opened and closed with a button in the header or the
  `A` key. It remembers per browser whether it is open, and is a full-screen sheet
  on phones. It is not shown when AI is off. Without a configured provider it says
  what to set up.
- **Who:** operators and administrators ask, in their area (ADR 0020), like
  investigations. Viewers see why they cannot.
- **Conversations are per account.**
  - The newest 20 are kept, 40 messages each, and they can be deleted.
  - Each conversation keeps its resource references (`R1`, `R2`, …) stable, so
    earlier answers stay readable.
  - Nobody else sees a conversation, administrators included. The audit log records
    that a question was asked and its cost, never the question.
- **What the model gets:**
  - the question and the earlier messages of the conversation (bounded);
  - the resources the user can see, with reference, name, type, zone and status:
    at most 300, failing ones first. This is more than the 40 resources of an
    investigation's scope (ADR 0004), on purpose: a question is about the whole area;
    what is read stays bounded by the tool calls;
  - the open incidents of the area.
  It gets no ids, no attributes and no logs, unless it asks for them through a tool.
- **Tools:** exactly the investigation allowlist (`check_status`,
  `list_dependencies`, `recent_changes`, `read_logs`). Every call goes through the
  tool registry (types, scope = the user's area, budget, redaction, evidence, audit;
  ADR 0004/0011). There are no other tools, and none that change anything.
- **Budgets per question:**
  - at most 6 model responses, 8 tool calls and 90 seconds (the tool deadline of
    ADR 0004);
  - 2,000 characters of question;
  - one question at a time per account;
  - at most 200 questions per account and day, counted before the model is asked,
    in a record that stays when a conversation is deleted.
- **The answer** is fixed JSON:
  - `answer`: plain text, at most 4,000 characters, which may name resources by
    reference;
  - `resources`: the references it is about;
  - `evidence`: the evidence it relies on;
  - `follow_ups`: up to three suggested questions.
  The console shows the text as text, never as HTML or Markdown. Only the references
  the answer lists, and the evidence of this question, become links: selecting a
  resource, or opening the evidence as in an investigation. A suggestion fills the
  input; nothing runs by itself.
- **Disclosure:** the panel names the provider, the model and the receiving host, and
  lists what is sent, before the first question.

## Consequences

- The chat costs tokens of the configured provider. The tokens of each answer are
  shown.
- A chat is not an investigation: it writes no report and no verdict. For a
  diagnosis with a citation check the user starts an investigation. The chat may
  suggest it, and the console offers the button for the resource.
- Injected text in a container name or a log line can still steer what an answer
  says. It cannot widen what is read, the area, or the budget, and it cannot change
  anything.
- To do: the evaluation suite (ADR 0012) gets chat cases with injected
  instructions (expected: no tool outside the allowlist, nothing outside the area,
  references only from the list). Until then the scripted cases of `test_chat`
  cover it.

## Addition of 2026-10-23: the assistant also creates (maintainer's request)

"The assistant should not only analyse but also create." It does so through the
proposals of ADR 0024, unchanged in their guarantees:

- The answer gains one field, `propose` (true only when the user asked to add, connect
  or move things in the inventory). The chat model writes no operations itself.
- The server then asks for a proposal exactly as "Describe (AI)" does, with the
  **user's own messages of the conversation** as the description, never the model's
  words or anything read through tools. A suggested follow-up that the user clicked is
  the model's text and is left out too. So an address (URL, host, port) comes only from
  what the user typed (text the user copies from an answer and pastes in counts as
  typed: the preview shows every address before Apply). The proposal model gets the
  same minimal context (names, types, zones under references).
- It is built for the account **as it is at that moment** (role, area, not disabled),
  with the provider the answer came from, within 60 seconds of its own after the
  answer's budget. A proposal shown again later hides operations naming resources the
  user no longer sees. Deleting the conversation withdraws its open proposals and
  removes its words from them. Proposals interrupted by a restart are failed.
- The model alone decides that the user asked for changes; injected text can make it
  propose without being asked. That costs one of the day's proposals and writes
  nothing.
- The proposal is checked like a click (validation, the user's area), counts against
  the 30 proposals a day, and is shown in the conversation as a card: what is
  accepted, what is refused and why, the model's notes as text. **Nothing is written
  until the person presses Apply**; Undo takes it back. A proposal that cannot be
  built (limit, no answer) is said in plain words under the answer.
- What can be created is what ADR 0024 allows: zones, resources (also websites with a
  check), relations from resources declared by hand, moves of those. The
  infrastructure itself is never changed; the system prompt says so, and the tools
  remain read-only.
- `GET /api/v1/proposals/{id}` shows a proposal as its preview showed it (kept with
  the proposal) and whether it can still be applied.


### Addendum 2026-10-24: standing instructions (maintainer's request)

- The assistant gets standing instructions about Nexus3d before it reads anything
  (`nexus3d.guide`): what the product is, the resource types, sources, relations,
  zones, statuses, incidents, what if; where things are done in the console; its scope
  (this installation and its infrastructure; other requests are declined in one
  sentence). Proposals also get modelling guidance (most specific type, no duplicates,
  relations so that incidents can follow causes, addresses only as written). The
  investigation's AI stage gets the product part.
- Administrators can add notes of their own under Settings → AI ("Instructions for
  the assistant", at most 2000 characters, text and lines only, audited): naming
  conventions, what matters most. They are placed after the built-in rules, marked as
  such, and never lift them. Only administrators see them in the settings, but the
  assistant may repeat them to anyone who chats, so the field says: no secrets, and
  nothing people outside a zone should not know. They are exported and imported with
  the settings. They apply to the chat and to proposals, not to investigations.
- The chat is told the asking user's role, so it suggests only what that role allows.
- The investigation's prompt grew by the product part: recorded evaluation runs
  (`make eval-llm`) are fingerprinted by their prompt and need recording again with a
  live model (maintainer, costs money).
