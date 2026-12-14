export default function ConversationItem({
  conversation,
  active,
  onSelect,
  onDelete,
}) {
  return (
    <div
      className={`group flex items-center
        gap-2 rounded-lg p-2 ${
          active
            ? "bg-gray-800"
            : "hover:bg-gray-900"
        }`}
    >
      <button
        onClick={() => onSelect(conversation.id)}
        className="flex min-w-0 flex-1
          items-center gap-2 text-left"
      >
        <span className="shrink-0 text-gray-400">
          {conversation.title.slice(0, 1).toUpperCase()}
        </span>
        <span className="truncate text-sm">
          {conversation.title}
        </span>
      </button>

      <button
        onClick={(e) => {
          e.stopPropagation();
          onDelete(conversation.id);
        }}
        className="text-gray-500 hover:text-red-400"
        aria-label="Delete conversation"
      >
        ✕
      </button>
    </div>
  );
}