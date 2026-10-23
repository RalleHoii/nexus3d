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
