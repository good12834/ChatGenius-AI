import { useEffect, useRef } from "react";
import { Menu, Sparkles } from "lucide-react";
import ChatMessage from "./ChatMessage";
import ChatInput from "./ChatInput";
import SourceList from "./SourceList";
import TypingIndicator from "./TypingIndicator";
import ConversationMemoryToggle from "./ConversationMemoryToggle";

export default function ChatWindow({
  messages,
  isLoading,
  onSend,
  onStop,
  onCopy,
  mode,
  onModeChange,
  onOpenSidebar,
  conversationId,
  memoryEnabled,
  onToggleMemory,
  recoveryPanel = null,
  draft,
  onDraftChange,
}) {
  const bottomRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({
      behavior: "smooth",
    });
  }, [messages]);

  return (
    <main className="flex min-w-0 flex-1 flex-col bg-gray-900 text-white">

      <header className="flex items-center justify-between
        border-b border-gray-700 p-4">

        <div className="flex items-center gap-3">
          <button
            onClick={onOpenSidebar}
            className="rounded-lg p-2 hover:bg-gray-800 md:hidden"
            aria-label="Open sidebar"
          >
            <Menu />
          </button>

          <Sparkles className="text-blue-400" />

          <h1 className="font-semibold">
            ChatGenius AI
          </h1>
        </div>

        <select
          value={mode}
          onChange={(e) => onModeChange(e.target.value)}
          disabled={isLoading}
          className="max-w-40 rounded-lg border border-gray-700
            bg-gray-800 p-2 text-sm text-white"
          aria-label="AI mode"
        >
          <option value="auto">Auto</option>
          <option value="local">Local AI</option>
          <option value="cloud">Cloud AI</option>
          <option value="web">Web Search</option>
          <option value="research">Deep Research</option>
          <option value="agent">Agent (Tools)</option>
        </select>

        {conversationId && memoryEnabled !== null && (
          <ConversationMemoryToggle
            conversationId={conversationId}
            enabled={memoryEnabled}
            onChange={onToggleMemory}
          />
        )}
      </header>

      {recoveryPanel}

      <section className="flex-1 overflow-y-auto">
        {messages.length === 0 ? (
          <div className="flex h-full min-h-80 flex-col
            items-center justify-center px-6 text-center">
            <Sparkles size={42} className="mb-4 text-blue-400" />
            <h2 className="text-2xl font-bold">
              How can I help you today?
            </h2>
            <p className="mt-2 max-w-md text-sm text-gray-400">
              Ask questions, write code, learn something new,
              or research a topic.
            </p>
          </div>
        ) : (
          messages.map((message) => (
            <div key={message.id}>
              <ChatMessage
                message={message}
                onCopy={onCopy}
              />

              {message.role === "assistant" && (
                <div className="mx-auto max-w-3xl px-4">
                  <SourceList sources={message.sources || []} />
                </div>
              )}
            </div>
          ))
        )}

        {isLoading && (
          <TypingIndicator />
        )}

        <div ref={bottomRef} />
      </section>

      <ChatInput
        onSend={onSend}
        isLoading={isLoading}
        onStop={onStop}
        value={draft}
        onChange={onDraftChange}
      />
    </main>
  );
}