
import {
  Plus,
  Search,
  MessageSquare,
  PanelLeftClose,
  Settings,
  Sparkles,
  X,
} from "lucide-react"

export default function Sidebar({
  conversations,
  activeId,
  onNewChat,
  onSelectChat,
  onDeleteChat,
  onSettings,
  isOpen,
  onClose,
  searchValue,
  onSearch,
  user,
  onLogout,
}) {
  const filtered = conversations.filter(
    (chat) => chat.title.toLowerCase().includes(searchValue.toLowerCase())
  )

  return (
    <aside className={`fixed inset-y-0 left-0 z-50 flex w-72 flex-col border-r border-white/10 bg-[#111118] p-4 transition-transform duration-300 lg:static lg:translate-x-0 ${isOpen ? "translate-x-0" : "-translate-x-full"}`}>

      <div className="mb-8 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="rounded-xl bg-violet-600 p-2">
            <Sparkles size={22} />
          </div>
          <span className="text-lg font-bold">
            ChatGenius <span className="text-violet-400">AI</span>
          </span>
        </div>

        <button onClick={onClose} className="rounded-lg p-2 text-gray-400 hover:bg-white/10 lg:hidden" aria-label="Close sidebar">
          <X size={20} />
        </button>

        <button onClick={onClose} className="hidden rounded-lg p-2 text-gray-400 hover:bg-white/10 lg:block" aria-label="Close sidebar">
          <PanelLeftClose size={20} />
        </button>
      </div>

      <button onClick={onNewChat} className="flex items-center justify-center gap-2 rounded-xl bg-violet-600 px-4 py-3 font-semibold transition hover:bg-violet-500">
        <Plus size={19} />
        New Chat
      </button>

      <div className="mt-6 flex items-center gap-2 rounded-xl border border-white/10 bg-white/5 px-3 py-2">
        <Search size={17} className="text-gray-500" />
        <input
          value={searchValue}
          placeholder="Search conversations..."
          className="w-full bg-transparent text-sm outline-none placeholder:text-gray-500"
          onChange={(e) => onSearch(e.target.value)}
        />
      </div>

      <div className="mt-7 flex-1 overflow-y-auto">
        <p className="mb-3 text-xs font-semibold uppercase tracking-wider text-gray-500">Recent conversations</p>

        <div className="space-y-1">
          {filtered.map((chat) => (
            <div
              key={chat.id}
              className={`group flex items-center gap-2 rounded-lg px-3 py-3 text-sm ${activeId === chat.id ? "bg-violet-600/20 text-violet-300" : "text-gray-400 hover:bg-white/5 hover:text-white"}`}
            >
              <button onClick={() => onSelectChat(chat.id)} className="flex min-w-0 flex-1 items-center gap-2 text-left">
                <MessageSquare size={16} className="shrink-0" />
                <span className="truncate">{chat.title}</span>
              </button>

              <button onClick={() => onDeleteChat(chat.id)} className="hidden rounded p-1 text-gray-500 hover:bg-red-500/20 hover:text-red-400 group-hover:block" title="Delete conversation" aria-label={`Delete ${chat.title}`}>
                <X size={15} />
              </button>
            </div>
          ))}
        </div>
      </div>

      {filtered.length === 0 && (
        <p className="mt-4 text-sm text-gray-600">No conversations yet.</p>
      )}

      <button onClick={onSettings} className="flex items-center gap-3 rounded-xl border-t border-white/10 px-3 py-4 text-sm text-gray-400 hover:bg-white/5 hover:text-white">
        <Settings size={19} />
        Settings
      </button>

      <div className="flex items-center gap-3 rounded-xl bg-white/5 p-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-full bg-gradient-to-br from-violet-500 to-blue-500 font-bold">
          {user?.name?.charAt(0).toUpperCase() || "U"}
        </div>

        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold text-white">
            {user?.name || "My Account"}
          </p>
          <p className="truncate text-xs text-gray-500">
            {user?.email || ""}
          </p>
        </div>

        <button
          onClick={onLogout}
          title="Logout"
          className="rounded-lg p-2 text-gray-400 hover:bg-red-500/10 hover:text-red-400"
        >
          Logout
        </button>
      </div>
    </aside>
  )
}