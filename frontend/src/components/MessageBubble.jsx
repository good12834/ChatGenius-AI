
import { Bot, User, Copy, Check } from "lucide-react"
import { useState } from "react"

export default function MessageBubble({ message }) {
  const [copied, setCopied] = useState(false)

  const copyMessage = async () => {
    try {
      await navigator.clipboard.writeText(message.content)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      console.error("Could not copy message")
    }
  }

  const isUser = message.role === "user"

  return (
    <div className={`flex gap-3 ${isUser ? "flex-row-reverse" : ""}`}>
      <div className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl ${
        isUser
          ? "bg-blue-600"
          : "bg-violet-600"
      }`}>
        {isUser ? <User size={18} /> : <Bot size={18} />}
      </div>

      <div className={`max-w-[85%] rounded-2xl p-4 md:max-w-[75%] ${
        isUser
          ? "bg-violet-600 text-white"
          : "border border-white/10 bg-white/5 text-gray-200"
      }`}>
        <p className="whitespace-pre-wrap break-words text-sm leading-7">
          {message.content}
        </p>

        {!isUser && (
          <button
            onClick={copyMessage}
            className="mt-3 flex items-center gap-1 text-xs text-gray-500 hover:text-white"
          >
            {copied ? <Check size={14} /> : <Copy size={14} />}
            {copied ? "Copied" : "Copy"}
          </button>
        )}
      </div>
    </div>
  )
}
