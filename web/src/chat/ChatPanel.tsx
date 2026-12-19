import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";

import { api, ApiError, type AssistantInfo, type Chat, type ChatMessage, type Evidence } from "../api/client";
import { useAssistant } from "../api/queries";
import { useCan } from "../auth/session";
import { EvidenceDialog } from "../console/EvidenceDialog";
import { errorText } from "../settings/save";
import { recall, remember } from "../ui/remember";
import { failureText, providerProblem } from "./failures";
import { ProposalCard } from "./ProposalCard";
import { segments } from "./segments";

const MAX_QUESTION = 2000;

const SENDS =
  "your question and this conversation; the names, types, zones and status of the resources you can see; the open incidents; and what its read-only checks return (status, dependencies, changes, logs after redaction)";

const small = "mono-label rounded-md border border-line px-2 py-1 text-muted hover:border-line-strong hover:text-fg disabled:opacity-40";


function Answer({
  message,
  onSelectResource,
  onEvidence,
  onFollowUp,
}: {
  message: ChatMessage;
  onSelectResource: (id: string) => void;
  onEvidence: (id: string) => void;
  onFollowUp: (text: string) => void;
}) {
  if (message.state === "thinking") {
    return (
      <p role="status" className="flex items-center gap-2 text-sm text-muted">
        <span aria-hidden className="inline-block h-2 w-2 animate-pulse rounded-full bg-ember" />
        Thinking… it may read status, dependencies, changes and logs.
      </p>
    );
  }
  if (message.state === "failed") {
    return (
      <p className="text-sm text-down">
        No answer: {failureText(message.failure)}.
        {providerProblem(message.failure) ? " An administrator sees the provider's reason with Settings → AI → Test the connection." : null}
      </p>
    );
  }
  const tokens = message.input_tokens + message.output_tokens;
  return (
    <div className="space-y-2">
      {/* Model output from untrusted data: text only, links only for listed references. */}
      <p className="whitespace-pre-wrap break-words text-sm leading-relaxed text-fg">
        {segments(message).map((s, i) =>
          "ref" in s ? (
            <button
              key={i}
              type="button"
              title={`Select ${s.name}`}
              onClick={() => {
                onSelectResource(s.id);
              }}
              className="rounded bg-ember/10 px-1 text-ember hover:underline"
            >
              {s.name}
            </button>
          ) : (
            <span key={i}>{s.text}</span>
          ),
        )}
      </p>
      {message.proposal_id ? <ProposalCard proposalId={message.proposal_id} /> : null}
      {message.evidence.length ? (
        <p className="flex flex-wrap items-center gap-1.5 text-xs text-faint">
          <span className="mono-label">Evidence</span>
          {message.evidence.map((e) => (
            <button
              key={e.id}
              type="button"
              onClick={() => {
                onEvidence(e.id);
              }}
              className="rounded border border-line px-1.5 py-0.5 font-mono text-muted hover:border-line-strong hover:text-fg"
            >
              {e.tool} · {e.resource_name ?? e.ref}
            </button>
          ))}
        </p>
      ) : null}
      {message.follow_ups.length ? (
        <ul aria-label="Suggested questions" className="flex flex-wrap gap-1.5">
          {message.follow_ups.map((f) => (
            <li key={f}>
              <button
                type="button"
                onClick={() => {
                  onFollowUp(f);
                }}
                className="rounded-full border border-line px-2.5 py-0.5 text-left text-xs text-muted hover:border-ember hover:text-fg"
              >
                {f}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      <p className="mono-label text-faint">
        {message.model || "model"} · {tokens.toLocaleString()} tokens · {message.tool_calls}{" "}
        {message.tool_calls === 1 ? "check" : "checks"}
      </p>
    </div>
  );
}

function Intro({ info, onAsk }: { info: AssistantInfo; onAsk: (text: string) => void }) {
  return (
    <div className="space-y-3 text-sm text-muted">
      <p>
        Ask about your infrastructure: what is down, what depends on what, what changed. The assistant reads with
        the same read-only checks as investigations. Ask it to add or connect things, and it proposes the changes
        to the inventory for you to review and apply; it never changes your infrastructure.
      </p>
      <p className="text-xs text-faint">
        Sends to <span className="font-mono text-muted">{info.endpoint}</span> ({info.provider} · {info.model})
        {info.zero_retention ? ", routed only to providers without data retention" : ""}: {SENDS}.
      </p>
      <ul aria-label="Example questions" className="flex flex-wrap gap-1.5">
        {["What is down right now, and why?", "What changed in the last hour?", "Which certificates expire soon?"].map(
          (q) => (
            <li key={q}>
              <button
                type="button"
                onClick={() => {
                  onAsk(q);
                }}
                className="rounded-full border border-line px-2.5 py-0.5 text-xs text-muted hover:border-ember hover:text-fg"
              >
                {q}
              </button>
            </li>
          ),
        )}
      </ul>
    </div>
  );
}

/** The assistant chat on the right (ADR 0026); not rendered when AI is switched off. */
export function ChatPanel({
  onClose,
  onSelectResource,
  onSetup,
}: {
  onClose: () => void;
  onSelectResource: (id: string) => void;
  /** Settings → AI, for administrators. */
  onSetup: (() => void) | null;
}) {
  const client = useQueryClient();
  const can = useCan();
  const assistant = useAssistant().data;
  const inputId = useId();
  const [wanted, setWanted] = useState<string | null>(() => recall("chat"));
  const [draft, setDraft] = useState("");
  const [evidence, setEvidence] = useState<Evidence | null>(null);
  const [opening, setOpening] = useState<unknown>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const scroller = useRef<HTMLDivElement>(null);

  const open = (id: string | null) => {
    setWanted(id);
    remember("chat", id);
  };
  const list = useQuery({ queryKey: ["chats"], queryFn: ({ signal }) => api.chats(signal), enabled: can.change });
  const chat = useQuery({
    queryKey: ["chat", wanted],
    queryFn: async ({ signal }) => {
      try {
        return await api.chat(wanted ?? "", signal);
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) remember("chat", null);
        throw error;
      }
    },
    enabled: wanted !== null && can.change,
    refetchInterval: (q) => (q.state.data?.thinking ? 1000 : false),
    retry: (count, error) => !(error instanceof ApiError && error.status === 404) && count < 2,
  });
  // A conversation that is gone (deleted, or kept no longer): start afresh.
  const gone = chat.error instanceof ApiError && chat.error.status === 404;
  const chatId = gone ? null : wanted;
  const thinking = chat.data?.thinking === true;
  const messages = chat.data?.messages ?? [];
  const wasThinking = useRef(false);
  useEffect(() => {
    if (wasThinking.current && !thinking) void client.invalidateQueries({ queryKey: ["chats"] });
    wasThinking.current = thinking;
  }, [thinking, client]);
  useEffect(() => {
    const box = scroller.current;
    if (box) box.scrollTop = box.scrollHeight; // the newest message in view
  }, [messages.length, thinking]);

  const ask = useMutation({
    mutationFn: (question: string) => api.ask(chatId, question),
    onSuccess: (next: Chat) => {
      client.setQueryData(["chat", next.id], next);
      open(next.id);
      setDraft("");
      void client.invalidateQueries({ queryKey: ["chats"] });
    },
  });
  const stop = useMutation({
    mutationFn: (id: string) => api.stopAnswer(id),
    onSuccess: (next: Chat) => {
      client.setQueryData(["chat", next.id], next);
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.deleteChat(id),
    onSuccess: () => {
      open(null);
      void client.invalidateQueries({ queryKey: ["chats"] });
    },
  });
  const send = (text: string) => {
    const question = text.trim();
    if (!question || ask.isPending || thinking) return;
    ask.mutate(question);
  };
  const showEvidence = (id: string) => {
    if (!chatId) return;
    setOpening(null);
    api.chatEvidence(chatId, id).then(setEvidence, setOpening);
  };
  const followUp = (text: string) => {
    setDraft(text);
    input.current?.focus();
  };

  const configured = assistant?.enabled === true;
  const conversations = list.data ?? [];

  return (
    <aside
      aria-label="Assistant"
      className="fixed inset-0 z-40 flex flex-col bg-bg md:inset-auto md:bottom-0 md:right-0 md:top-12 md:w-[380px] md:border-l md:border-line md:shadow-[-20px_0_60px_-20px_rgb(0_0_0/0.6)] lg:static lg:z-auto lg:shrink-0 lg:shadow-none"
    >
      <div className="flex h-11 shrink-0 items-center gap-2 border-b border-line px-3">
        <h2 className="text-sm font-medium text-fg">Assistant</h2>
        {can.change && conversations.length ? (
          <select
            aria-label="Conversation"
            value={chatId ?? ""}
            onChange={(e) => {
              open(e.target.value || null);
            }}
            className="min-w-0 flex-1 truncate rounded-md border border-line-control bg-bg px-2 py-1 text-xs text-muted"
          >
            <option value="">New conversation</option>
            {conversations.map((c) => (
              <option key={c.id} value={c.id}>
                {c.title}
              </option>
            ))}
          </select>
        ) : (
          <span className="flex-1" />
        )}
        {chatId ? (
          <>
            <button
              type="button"
              onClick={() => {
                open(null);
                input.current?.focus();
              }}
              className={small}
            >
              New
            </button>
            <button
              type="button"
              disabled={remove.isPending || thinking}
              onClick={() => {
                remove.mutate(chatId);
              }}
              aria-label="Delete this conversation"
              className={small}
            >
              Delete
            </button>
          </>
        ) : null}
        <button
          type="button"
          onClick={onClose}
          aria-label="Close the assistant"
          aria-keyshortcuts="A"
          className="rounded-md px-2 py-1 text-muted hover:text-fg"
        >
          ✕
        </button>
      </div>

      <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
        {!assistant ? (
          <p className="text-sm text-muted">Loading…</p>
        ) : !can.change ? (
          <p className="text-sm text-muted">
            Questions to the assistant are asked by operators and administrators, like investigations.
          </p>
        ) : !configured ? (
          <div className="space-y-3 text-sm text-muted">
            <p>No AI provider is set up yet. Everything else works without one.</p>
            {onSetup ? (
              <button type="button" onClick={onSetup} className="rounded-md bg-ember px-3 py-1.5 text-sm font-medium text-bg">
                Set up an AI provider
              </button>
            ) : (
              <p className="text-faint">An administrator can set one up under Settings → AI.</p>
            )}
          </div>
        ) : messages.length === 0 ? (
          <Intro info={assistant} onAsk={send} />
        ) : (
          <ol aria-label="Messages" aria-live="polite" className="space-y-4">
            {messages.map((m) => (
              <li key={m.id}>
                {m.role === "user" ? (
                  <p className="ml-10 whitespace-pre-wrap break-words rounded-lg bg-elev px-3 py-2 text-sm text-fg">
                    {m.text}
                  </p>
                ) : (
                  <Answer message={m} onSelectResource={onSelectResource} onEvidence={showEvidence} onFollowUp={followUp} />
                )}
              </li>
            ))}
          </ol>
        )}
        {opening ? (
          <p role="alert" className="mt-3 text-sm text-down">
            {errorText(opening)}
          </p>
        ) : null}
      </div>

      {can.change && configured ? (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            send(draft);
          }}
          className="shrink-0 border-t border-line p-3"
        >
          <label htmlFor={inputId} className="sr-only">
            Question
          </label>
          <textarea
            id={inputId}
            ref={input}
            rows={2}
            maxLength={MAX_QUESTION}
            value={draft}
            placeholder={thinking ? "Waiting for the answer…" : "Ask about your infrastructure"}
            onChange={(e) => {
              setDraft(e.target.value);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                send(draft);
              }
            }}
            className="w-full resize-none rounded-md border border-line-control bg-bg px-3 py-2 text-sm focus:border-ember focus:outline-none focus:ring-1 focus:ring-ember"
          />
          <div className="mt-2 flex items-center justify-between gap-2">
            <span className="mono-label text-faint">Read-only · Enter to ask, Shift+Enter for a new line</span>
            {thinking && chatId ? (
              <button
                type="button"
                disabled={stop.isPending}
                onClick={() => {
                  stop.mutate(chatId);
                }}
                className="rounded-md border border-line px-3 py-1 text-sm text-muted hover:border-line-strong hover:text-fg disabled:opacity-50"
              >
                Stop
              </button>
            ) : (
              <button
                type="submit"
                disabled={!draft.trim() || ask.isPending || thinking}
                className="rounded-md bg-ember px-3 py-1 text-sm font-medium text-bg disabled:opacity-50"
              >
                Ask
              </button>
            )}
          </div>
          {ask.error ? (
            <p role="alert" className="mt-2 text-sm text-down">
              {errorText(ask.error)}
            </p>
          ) : null}
          {stop.error ? (
            <p role="alert" className="mt-2 text-sm text-down">
              Could not stop it: {errorText(stop.error)}
            </p>
          ) : null}
        </form>
      ) : null}
      {evidence ? (
        <EvidenceDialog
          evidence={evidence}
          onClose={() => {
            setEvidence(null);
          }}
        />
      ) : null}
    </aside>
  );
}
