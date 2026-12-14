import {
  Plus,
  MessageSquare,
  Trash2,
  X,
} from "lucide-react";

export default function Sidebar({
  conversations = [],
  activeId,
  onNewChat,
  onSelect,
  onDelete,
  isOpen,
  onClose,
}) {
  return (
    <>
      {isOpen && (
        <div
          className="fixed inset-0 z-40 bg-black/60 md:hidden"
          onClick={onClose}
        />
      )}

      <aside className={`
        fixed inset-y-0 left-0 z-50 flex w-72
        flex-col border-r border-gray-700
        bg-gray-950 p-4 text-white
        transition-transform md:static md:translate-x-0
        ${isOpen ? "translate-x-0" : "-translate-x-full"}
      `}>

        <div className="mb-6 flex items-center
          justify-between">
          <h2 className="text-xl font-bold">
            ChatGenius AI
          </h2>

          <button onClick={onClose} className="md:hidden">
            <X />
          </button>
        </div>

        <button
          onClick={onNewChat}
          className="mb-6 flex items-center gap-3
            rounded-xl border border-gray-700 p-3
            hover:bg-gray-800"
        >
          <Plus size={19} />
          New chat
        </button>

        <p className="mb-3 text-xs font-semibold
          uppercase text-gray-500">
          Recent conversations
        </p>

        <div className="flex-1 space-y-2 overflow-y-auto">
          {conversations.map((conversation) => (
            <div
              key={conversation.id}
              className={`group flex items-center
                gap-2 rounded-lg p-2 ${
                  activeId === conversation.id
                    ? "bg-gray-800"
                    : "hover:bg-gray-900"
                }`}
            >
              <button
                onClick={() => onSelect(conversation.id)}
                className="flex min-w-0 flex-1
                  items-center gap-2 text-left"
              >
                <MessageSquare
                  size={16}
                  className="shrink-0"
                />
                <span className="truncate text-sm">
                  {conversation.title}
                </span>
              </button>

              <button
                onClick={() => onDelete(conversation.id)}
                className="text-gray-500 hover:text-red-400"
                aria-label="Delete conversation"
              >
                <Trash2 size={15} />
              </button>
            </div>
          ))}
        </div>
      </aside>
    </>
  );
}