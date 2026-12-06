import { useEffect, useRef } from "react";
import ChatMessage from "./ChatMessage";

export default function MessageList({
  messages,
  sending = false,
  onRegenerate,
  onEditAndResend,
  onSaveMemory,
}) {
  const bottomRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({
      behavior: "smooth",
    });
  }, [messages]);

  const lastMessage = messages[messages.length - 1];
  const lastAssistantId =
    lastMessage?.role === "assistant" ? lastMessage.id : null;

  return (
    <div className="mx-auto w-full max-w-4xl px-4">
      {messages.map((message) => (
        <ChatMessage
          key={message.id}
          message={message}
          isLastAssistant={message.id === lastAssistantId}
          canRegenerate={!sending && messages.length >= 2}
          canEdit={!sending}
          onRegenerate={onRegenerate}
          onEditAndResend={onEditAndResend}
          onSaveMemory={onSaveMemory}
        />
      ))}
      <div ref={bottomRef} />
    </div>
  );
}
