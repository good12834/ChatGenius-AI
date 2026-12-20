import { useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Prism as SyntaxHighlighter } from "react-syntax-highlighter";
import { oneDark } from "react-syntax-highlighter/dist/esm/styles/prism";
import { Bot, User, Copy, Check, ExternalLink, Globe } from "lucide-react";
import MessageActions from "./MessageActions";
import AgentApprovalCard from "./AgentApprovalCard";
import AgentProgress from "./AgentProgress";
import ToolCallBlock from "../tools/ToolCallBlock";

function CodeBlock({ language, code }) {
  const [copied, setCopied] = useState(false);

  const handleCopyCode = async () => {
    await navigator.clipboard?.writeText(code);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  return (
    <div className="my-3 overflow-hidden rounded-xl border border-slate-700 bg-[#282c34]">
      <div className="flex items-center justify-between border-b border-slate-700/80 bg-slate-900/80 px-3 py-1.5 text-xs text-slate-300">
        <span className="font-mono uppercase">{language || "code"}</span>
        <button
          type="button"
          onClick={handleCopyCode}
          className="flex items-center gap-1 rounded px-2 py-0.5 text-slate-300 hover:bg-slate-800 hover:text-white"
        >
          {copied ? <Check size={13} /> : <Copy size={13} />}
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <SyntaxHighlighter
        style={oneDark}
        language={language}
        PreTag="div"
        customStyle={{ margin: 0, borderRadius: 0 }}
      >
        {code}
      </SyntaxHighlighter>
    </div>
  );
}

export default function ChatMessage({
  message,
  isLastAssistant = false,
  isRegenerating = false,
  canRegenerate = false,
  canEdit = false,
  onCopy,
  onRegenerate,
  onEdit,
  onSaveMemory,
}) {
  const isUser = message.role === "user";
  const [isEditing, setIsEditing] = useState(false);
  const [editText, setEditText] = useState(message.content || "");

  const handleCopy = async () => {
    if (onCopy) {
      await onCopy(message.content || "");
      return;
    }
    await navigator.clipboard?.writeText(message.content || "");
  };

  const handleSaveEdit = async (e) => {
    e.preventDefault();
    const trimmed = editText.trim();
    if (!trimmed || !onEdit) return;
    setIsEditing(false);
    await onEdit(message, trimmed);
  };

  const sources = Array.isArray(message.sources) ? message.sources : [];
  const toolCalls = Array.isArray(message.tool_calls)
    ? message.tool_calls
    : message.tool_calls
    ? [message.tool_calls]
    : [];

  return (
    <div
      className={`group w-full px-4 py-5 ${
        isUser ? "" : "bg-slate-50/70 dark:bg-slate-900/40"
      }`}
    >
      <div className="mx-auto flex max-w-3xl gap-4">
        <div
          className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full ${
            isUser ? "bg-blue-600" : "bg-emerald-600"
          }`}
        >
          {isUser ? (
            <User size={19} className="text-white" />
          ) : (
            <Bot size={19} className="text-white" />
          )}
        </div>

        <div className="min-w-0 flex-1">
          <div className="mb-1.5 flex items-center gap-2">
            <span className="text-sm font-semibold text-slate-900 dark:text-white">
              {isUser ? "You" : "ChatGenius AI"}
            </span>
            {!isUser && message.model_name && (
              <span className="rounded-full bg-slate-200 px-2 py-0.5 text-[11px] font-medium text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                {message.model_name}
              </span>
            )}
          </div>

          {isEditing ? (
            <form onSubmit={handleSaveEdit} className="space-y-2">
              <textarea
                value={editText}
                onChange={(e) => setEditText(e.target.value)}
                rows={3}
                className="w-full rounded-xl border border-slate-300 bg-white p-3 text-sm text-slate-900 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
              />
              <div className="flex gap-2">
                <button
                  type="submit"
                  className="rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-700"
                >
                  Save &amp; Resend
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setEditText(message.content || "");
                    setIsEditing(false);
                  }}
                  className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                >
                  Cancel
                </button>
              </div>
            </form>
          ) : (
            <>
              {!isUser && toolCalls.length > 0 && (
                <div className="mb-2">
                  {toolCalls.map((call, index) => (
                    <ToolCallBlock
                      key={`${call.step_id || call.name || "tool"}-${index}`}
                      call={call}
                    />
                  ))}
                </div>
              )}

              {message.isStreaming && !message.content && toolCalls.length === 0 ? (
            <div className="flex items-center gap-2 py-1 text-sm text-slate-500 dark:text-slate-400">
              <span className="inline-flex gap-1">
                <span className="h-2 w-2 animate-bounce rounded-full bg-emerald-500 [animation-delay:-0.2s]" />
                <span className="h-2 w-2 animate-bounce rounded-full bg-emerald-500 [animation-delay:-0.1s]" />
                <span className="h-2 w-2 animate-bounce rounded-full bg-emerald-500" />
              </span>
              Thinking...
            </div>
          ) : (
            <div className="prose max-w-none break-words text-slate-800 prose-pre:p-0 dark:prose-invert dark:text-slate-100">
              <ReactMarkdown
                remarkPlugins={[remarkGfm]}
                components={{
                  code({ inline, className, children, ...props }) {
                    const match = /language-(\w+)/.exec(className || "");
                    const code = String(children).replace(/\n$/, "");

                    return !inline && match ? (
                      <CodeBlock language={match[1]} code={code} />
                    ) : (
                      <code
                        className="rounded bg-slate-200 px-1.5 py-0.5 text-sm dark:bg-slate-800"
                        {...props}
                      >
                        {children}
                      </code>
                    );
                  },
                }}
              >
                {message.content || ""}
              </ReactMarkdown>
              {message.isStreaming && (
                <span className="ml-1 inline-block h-4 w-1.5 animate-pulse bg-emerald-500 align-middle" />
              )}
            </div>
          )}
            </>
          )}

          {!isUser && message.approval && (
            <AgentApprovalCard approval={message.approval} />
          )}

          {!isUser && message.agent_events?.length > 0 && (
            <AgentProgress
              events={message.agent_events}
              streaming={Boolean(message.isStreaming)}
            />
          )}

          {!isUser && message.error && (
            <p
              role="alert"
              className="mt-3 rounded-lg border border-red-200 bg-red-50 p-2 text-xs text-red-700 dark:border-red-900 dark:bg-red-950 dark:text-red-300"
            >
              {message.error}
              {message.agent_events?.length
                ? " You can resume this run from the recovery panel."
                : ""}
            </p>
          )}

          {!isUser && sources.length > 0 && (
            <div className="mt-4 rounded-xl border border-slate-200 bg-white/80 p-3 dark:border-slate-800 dark:bg-slate-900/70">
              <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                <Globe size={13} />
                Sources ({sources.length})
              </div>
              <div className="flex flex-wrap gap-2">
                {sources.map((source, index) => (
                  <a
                    key={source.url || index}
                    href={source.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex max-w-xs items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs text-slate-700 transition hover:border-blue-400 hover:text-blue-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:border-blue-500 dark:hover:text-blue-400"
                  >
                    <span className="font-semibold text-blue-600 dark:text-blue-400">
                      [{index + 1}]
                    </span>
                    <span className="truncate">
                      {source.title || source.domain || source.url}
                    </span>
                    <ExternalLink size={11} className="shrink-0 opacity-70" />
                  </a>
                ))}
              </div>
            </div>
          )}

          {!isEditing && (
            <MessageActions
              message={message}
              isAssistant={!isUser}
              isLastAssistant={isLastAssistant}
              canRegenerate={canRegenerate}
              canEdit={canEdit}
              isRegenerating={isRegenerating}
              onCopy={handleCopy}
              onRegenerate={onRegenerate}
              onStartEdit={() => {
                setEditText(message.content || "");
                setIsEditing(true);
              }}
              onSaveMemory={onSaveMemory}
            />
          )}
        </div>
      </div>
    </div>
  );
}
