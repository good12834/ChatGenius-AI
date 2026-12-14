import Sidebar from "../sidebar/Sidebar";

export default function ChatLayout({
  children,
  conversations,
  activeId,
  onNewChat,
  onSelect,
  onDelete,
  sidebarOpen,
  onCloseSidebar,
}) {
  return (
    <div className="flex h-screen overflow-hidden bg-gray-900">
      <Sidebar
        conversations={conversations}
        activeId={activeId}
        onNewChat={onNewChat}
        onSelect={onSelect}
        onDelete={onDelete}
        isOpen={sidebarOpen}
        onClose={onCloseSidebar}
      />

      {children}
    </div>
  );
}