import { useEffect, useRef } from "react";
import ChatMessage from "./ChatMessage";

export default function MessageList({
  messages,
  sending = false,
  isSending = false,
  isRegenerating = false,
  onRegenerate,
  onEdit,
  onEditAndResend,
  onSaveMemory,
}) {
  const bottomRef = useRef(null);
  const busySending = isSending || sending;

  useEffect(() => {
    bottomRef.current?.scrollIntoView({
      behavior: "smooth",
    });
  }, [messages]);

  const lastMessage = messages[messages.length - 1];
  const lastAssistantId =
    lastMessage?.role === "assistant" ? lastMessage.id : null;

  const editHandler = onEdit || onEditAndResend;

  return (
    <div className="mx-auto w-full max-w-4xl px-4">
      {messages.map((message) => (
        <ChatMessage
          key={message.id}
          message={message}
          isLastAssistant={message.id === lastAssistantId}
          isRegenerating={isRegenerating}
          isSending={busySending}
          isEditingAllowed={!busySending && !isRegenerating}
          canRegenerate={!busySending && !isRegenerating && messages.length >= 2}
          canEdit={!busySending}
          onRegenerate={onRegenerate}
          onEdit={editHandler}
          onSaveMemory={onSaveMemory}
        />
      ))}
      <div ref={bottomRef} />
    </div>
  );
}
