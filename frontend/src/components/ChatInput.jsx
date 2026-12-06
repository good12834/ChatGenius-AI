
import { useRef, useState } from "react"
import {
  Paperclip,
  Send,
  X,
} from "lucide-react"

export default function ChatInput({
  onSend,
  disabled = false,
}) {
  const [message, setMessage] = useState("")
  const [file, setFile] = useState(null)
  const fileRef = useRef(null)

  const handleSubmit = (e) => {
    e.preventDefault()

    if ((!message.trim() && !file) || disabled) return

    onSend(message.trim(), file)

    setMessage("")
    setFile(null)

    if (fileRef.current) {
      fileRef.current.value = ""
    }
  }

  return (
    <form
      onSubmit={handleSubmit}
      className="rounded-2xl border border-white/10 bg-[#1b1b27] p-3 shadow-xl"
    >
      {file && (
        <div className="mb-2 flex items-center justify-between rounded-lg bg-white/5 p-2 text-xs">
          <span className="truncate">{file.name}</span>
          <button
            type="button"
            onClick={() => {
              setFile(null)
              fileRef.current.value = ""
            }}
            aria-label="Remove attachment"
          >
            <X size={16} />
          </button>
        </div>
      )}

      <textarea
        value={message}
        onChange={(e) => setMessage(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault()
            e.currentTarget.form.requestSubmit()
          }
        }}
        placeholder="Message ChatGenius AI..."
        rows={2}
        className="max-h-40 min-h-12 w-full resize-y bg-transparent px-2 py-2 text-sm text-white outline-none placeholder:text-gray-500"
        disabled={disabled}
      />

      <div className="flex items-center justify-between pt-2">
        <div>
          <input
            ref={fileRef}
            type="file"
            accept=".pdf,.txt,.docx,.png,.jpg,.jpeg"
            className="hidden"
            onChange={(e) => setFile(e.target.files?.[0] || null)}
          />

          <button
            type="button"
            onClick={() => fileRef.current?.click()}
            className="rounded-lg p-2 text-gray-400 hover:bg-white/10 hover:text-white"
            title="Attach a file"
          >
            <Paperclip size={19} />
          </button>
        </div>

        <button
          type="submit"
          disabled={disabled || (!message.trim() && !file)}
          className="rounded-xl bg-violet-600 p-3 text-white transition hover:bg-violet-500 disabled:cursor-not-allowed disabled:opacity-40"
          aria-label="Send message"
        >
          <Send size={18} />
        </button>
      </div>
    </form>
  )
}
