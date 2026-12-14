
import { Sparkles } from "lucide-react"
import MessageBubble from "./MessageBubble"
import PromptSuggestions from "./PromptSuggestions"
import ChatInput from "./ChatInput"

export default function ChatWindow({
  messages,
  onSend,
  onSuggestion,
  loading,
}) {
  return (
    <div className="flex min-h-0 flex-1 flex-col">

      {/* Messages area */}
      <div className="flex-1 overflow-y-auto px-4 py-8 md:px-10">

        {messages.length === 0 ? (
          <div className="mx-auto flex min-h-full max-w-3xl flex-col justify-center">
            <div className="mb-5 flex justify-center">
              <div className="rounded-2xl bg-violet-600/20 p-5">
                <Sparkles
                  size={42}
                  className="text-violet-400"
                />
              </div>
            </div>

            <h1 className="text-center text-3xl font-bold md:text-5xl">
              How can I help you
              <span className="block bg-gradient-to-r from-violet-400 to-blue-400 bg-clip-text text-transparent">
                today?
              </span>
            </h1>

            <p className="mb-10 mt-4 text-center text-sm text-gray-500">
              Ask questions, explore ideas, write code or learn something new.
            </p>

            <PromptSuggestions onSelect={onSuggestion} />
          </div>
        ) : (
          <div className="mx-auto max-w-3xl space-y-7">
            {messages.map((message) => (
              <MessageBubble
                key={message.id}
                message={message}
              />
            ))}

            {loading && (
              <div className="flex items-center gap-3 text-sm text-violet-400">
                <span className="h-2 w-2 animate-pulse rounded-full bg-violet-400" />
                ChatGenius AI is thinking...
              </div>
            )}
          </div>
        )}
      </div>

      {/* Input area */}
      <div className="border-t border-white/10 px-4 py-4 md:px-10">
        <div className="mx-auto max-w-3xl">
          <ChatInput
            onSend={onSend}
            disabled={loading}
          />

          <p className="mt-3 text-center text-xs text-gray-600">
            ChatGenius AI can make mistakes. Verify important information.
          </p>
        </div>
      </div>
    </div>
  )
}
