import { useEffect, useRef, useState } from "react";
import { Send, Square } from "lucide-react";
import VoiceInput from "./chat/VoiceInput";

export default function ChatInput({
  onSend,
  isLoading = false,
  sending = false,
  onStop,
  value,
  onChange,
}) {
  const [internalMessage, setInternalMessage] = useState("");
  const isControlled = typeof value === "string" && typeof onChange === "function";
  const message = isControlled ? value : internalMessage;
  const setMessage = isControlled ? onChange : setInternalMessage;
  const busy = Boolean(isLoading || sending);
  const messageRef = useRef(message);
  const setMessageRef = useRef(setMessage);

  useEffect(() => {
    messageRef.current = message;
    setMessageRef.current = setMessage;
  }, [message, setMessage]);

  const handleTranscript = (transcript) => {
    const trimmed = transcript?.trim();
    if (!trimmed) return;
    const current = messageRef.current;
    const next = current.trimEnd() ? `${current.trimEnd()} ${trimmed}` : trimmed;
    setMessageRef.current(next);
  };

  const handleSubmit = (e) => {
    e.preventDefault();

    const text = message.trim();
    if (!text || busy) return;

    onSend(text);
    setMessage("");
  };

  return (
    <div className="border-t border-slate-200 p-4 dark:border-slate-800">
      <form
        onSubmit={handleSubmit}
        className="mx-auto flex max-w-3xl items-end gap-3 rounded-2xl border border-slate-300 bg-slate-50 p-3 dark:border-slate-700 dark:bg-slate-900"
      >
        <textarea
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          placeholder="Message ChatGenius AI..."
          rows={1}
          disabled={busy}
          className="max-h-40 min-h-10 flex-1 resize-y bg-transparent p-2 text-slate-900 placeholder-slate-400 outline-none disabled:opacity-60 dark:text-white"
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              handleSubmit(e);
            }
          }}
        />

        <VoiceInput onTranscript={handleTranscript} disabled={busy} />

        {busy ? (
          <button
            type="button"
            onClick={onStop}
            className="rounded-xl bg-red-600 p-3 text-white transition hover:bg-red-700"
            title="Stop generating"
            aria-label="Stop generating"
          >
            <Square size={18} />
          </button>
        ) : (
          <button
            type="submit"
            disabled={!message.trim()}
            className="rounded-xl bg-blue-600 p-3 text-white transition hover:bg-blue-700 disabled:opacity-40"
            title="Send message"
            aria-label="Send message"
          >
            <Send size={18} />
          </button>
        )}
      </form>

      <p className="mt-2 text-center text-xs text-slate-500">
        ChatGenius AI can make mistakes. Check important information.
      </p>
    </div>
  );
}
