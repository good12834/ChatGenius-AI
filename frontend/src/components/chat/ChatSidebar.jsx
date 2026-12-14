import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  Plus,
  Search,
  PanelLeftClose,
  MessageSquare,
  Archive,
  LogOut,
  FileText,
  Brain,
  Database,
} from "lucide-react";
import ConversationItem from "./ConversationItem";

export default function ChatSidebar({
  conversations,
  archivedConversations = [],
  activeConversationId,
  onNewChat,
  onSelect,
  onRename,
  onArchive,
  onRestore,
  onRequestDelete,
  onClose,
  user,
  onLogout,
}) {
  const [search, setSearch] = useState("");
  const [showArchived, setShowArchived] = useState(false);
  const navigate = useNavigate();

  const visibleList = showArchived ? archivedConversations : conversations;

  const filteredConversations = useMemo(() => {
    const query = search.trim().toLowerCase();
    if (!query) return visibleList;

    return visibleList.filter((conversation) =>
      conversation.title.toLowerCase().includes(query)
    );
  }, [visibleList, search]);

  return (
    <aside className="flex h-full w-72 shrink-0 flex-col border-r border-slate-200 bg-slate-50 dark:border-slate-800 dark:bg-slate-950">
      <div className="flex items-center justify-between p-4">
        <div className="flex items-center gap-2 font-bold">
          <MessageSquare className="text-blue-600" />
          <span>ChatGenius AI</span>
        </div>

        <button
          type="button"
          onClick={onClose}
          title="Close sidebar"
          aria-label="Close sidebar"
          className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-200 dark:hover:bg-slate-800"
        >
          <PanelLeftClose size={19} />
        </button>
      </div>

      <div className="px-3">
        <button
          type="button"
          onClick={onNewChat}
          className="flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 p-3 text-sm font-medium text-white hover:bg-blue-700"
        >
          <Plus size={18} />
          New Chat
        </button>
      </div>

      <div className="mt-2 space-y-1 px-3">
        <button
          type="button"
          onClick={() => navigate("/documents")}
          className="flex w-full items-center gap-2 rounded-xl px-3 py-2 text-sm text-slate-600 hover:bg-slate-200/60 dark:text-slate-300 dark:hover:bg-slate-800"
        >
          <FileText size={16} />
          Documents
        </button>
        <button
          type="button"
          onClick={() => navigate("/knowledge-bases")}
          className="flex w-full items-center gap-2 rounded-xl px-3 py-2 text-sm text-slate-600 hover:bg-slate-200/60 dark:text-slate-300 dark:hover:bg-slate-800"
        >
          <Database size={16} />
          Knowledge Base
        </button>
        <button
          type="button"
          onClick={() => navigate("/memory")}
          className="flex w-full items-center gap-2 rounded-xl px-3 py-2 text-sm text-slate-600 hover:bg-slate-200/60 dark:text-slate-300 dark:hover:bg-slate-800"
        >
          <Brain size={16} />
          AI Memory
        </button>
      </div>

      <div className="relative mx-3 my-4">
        <Search size={16} className="absolute left-3 top-3 text-slate-400" />
        <input
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="Search conversations..."
          className="w-full rounded-xl border border-slate-200 bg-white py-2 pl-9 pr-3 text-sm text-slate-900 outline-none dark:border-slate-800 dark:bg-slate-900 dark:text-white"
        />
      </div>

      <div className="mx-3 mb-3 flex gap-1 rounded-xl bg-slate-200/70 p-1 text-xs font-medium dark:bg-slate-900">
        <button
          type="button"
          onClick={() => setShowArchived(false)}
          className={`flex-1 rounded-lg py-1.5 transition ${
            !showArchived
              ? "bg-white text-slate-900 shadow-sm dark:bg-slate-800 dark:text-white"
              : "text-slate-500 hover:text-slate-800 dark:hover:text-slate-200"
          }`}
        >
          Active ({conversations.length})
        </button>
        <button
          type="button"
          onClick={() => setShowArchived(true)}
          className={`flex flex-1 items-center justify-center gap-1 rounded-lg py-1.5 transition ${
            showArchived
              ? "bg-white text-slate-900 shadow-sm dark:bg-slate-800 dark:text-white"
              : "text-slate-500 hover:text-slate-800 dark:hover:text-slate-200"
          }`}
        >
          <Archive size={12} />
          Archived ({archivedConversations.length})
        </button>
      </div>

      <div className="flex-1 space-y-1 overflow-y-auto px-3 pb-4">
        <p className="mb-2 px-2 text-xs font-semibold uppercase tracking-wide text-slate-400">
          {showArchived ? "Archived conversations" : "Recent conversations"}
        </p>

        {filteredConversations.length === 0 && (
          <p className="px-2 py-4 text-sm text-slate-500">
            {showArchived
              ? "No archived conversations."
              : "No conversations found."}
          </p>
        )}

        {filteredConversations.map((conversation) => (
          <ConversationItem
            key={conversation.id}
            conversation={conversation}
            active={activeConversationId === conversation.id}
            isArchived={showArchived}
            onSelect={onSelect}
            onRename={onRename}
            onArchive={onArchive}
            onRestore={onRestore}
            onRequestDelete={onRequestDelete}
          />
        ))}
      </div>

      {user && (
        <div className="border-t border-slate-200 p-3 dark:border-slate-800">
          <div className="flex items-center gap-3 rounded-xl bg-white p-2.5 dark:bg-slate-900">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-blue-600 text-sm font-bold text-white">
              {user.name?.charAt(0).toUpperCase() || "U"}
            </div>
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-semibold">{user.name}</p>
              <p className="truncate text-xs text-slate-500">{user.email}</p>
            </div>
            {onLogout && (
              <button
                type="button"
                onClick={onLogout}
                title="Logout"
                aria-label="Logout"
                className="rounded-lg p-2 text-slate-500 hover:bg-red-500/10 hover:text-red-500"
              >
                <LogOut size={16} />
              </button>
            )}
          </div>
        </div>
      )}
    </aside>
  );
}
