import { useState } from "react";
import useChat from "../hooks/useChat";
import ChatSidebar from "../components/chat/ChatSidebar";
import ChatHeader from "../components/chat/ChatHeader";
import ChatInput from "../components/chat/ChatInput";
import MessageList from "../components/chat/MessageList";
import EmptyChat from "../components/chat/EmptyChat";
import ConfirmDialog from "../components/common/ConfirmDialog";
import LoadingSpinner from "../components/common/LoadingSpinner";

export default function ChatDashboard({ user, onLogout }) {
  const chat = useChat();
  const [sidebarOpen, setSidebarOpen] = useState(
    () => typeof window === "undefined" || window.innerWidth >= 768
  );
  const [pendingDelete, setPendingDelete] = useState(null);

  const handleSuggestion = (prompt) => {
    chat.sendMessage(prompt);
  };

  const handleSelectConversation = async (id) => {
    await chat.openConversation(id);
    if (window.innerWidth < 768) {
      setSidebarOpen(false);
    }
  };

  const handleNewChat = async () => {
    await chat.newConversation();
    if (window.innerWidth < 768) {
      setSidebarOpen(false);
    }
  };

  const confirmDelete = async () => {
    if (!pendingDelete) return;
    const id = pendingDelete.id;
    setPendingDelete(null);
    await chat.deleteChat(id);
  };

  if (chat.loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-950 text-white">
        <LoadingSpinner label="Loading ChatGenius AI..." />
      </div>
    );
  }

  return (
    <div className="flex h-screen overflow-hidden bg-white text-slate-900 dark:bg-slate-950 dark:text-white">
      {sidebarOpen && (
        <>
          <div
            className="fixed inset-0 z-20 bg-black/50 md:hidden"
            onClick={() => setSidebarOpen(false)}
            aria-hidden="true"
          />
          <div className="fixed inset-y-0 left-0 z-30 md:relative">
            <ChatSidebar
              conversations={chat.conversations}
              archivedConversations={chat.archivedConversations}
              activeConversationId={chat.activeConversationId}
              onNewChat={handleNewChat}
              onSelect={handleSelectConversation}
              onRename={chat.renameChat}
              onArchive={chat.archiveChat}
              onRestore={chat.restoreChat}
              onRequestDelete={setPendingDelete}
              onClose={() => setSidebarOpen(false)}
              user={user}
              onLogout={onLogout}
            />
          </div>
        </>
      )}

      <main className="flex min-w-0 flex-1 flex-col">
        <ChatHeader
          selectedModel={chat.selectedModel}
          onModelChange={chat.setSelectedModel}
          onOpenSidebar={() => setSidebarOpen(true)}
          showSidebarButton={!sidebarOpen}
        />

        {chat.error && (
          <div
            role="alert"
            className="mx-4 mt-3 rounded-lg bg-red-100 p-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-200"
          >
            {chat.error}
          </div>
        )}

        {chat.messages.length === 0 ? (
          <EmptyChat onSuggestion={handleSuggestion} />
        ) : (
          <div className="flex-1 overflow-y-auto">
            <MessageList
              messages={chat.messages}
              sending={chat.sending}
              onRegenerate={chat.regenerateLastResponse}
              onEditAndResend={chat.editAndResendMessage}
              onSaveMemory={chat.saveMessageAsMemory}
            />
          </div>
        )}

        <ChatInput
          onSend={chat.sendMessage}
          onStop={chat.stopGeneration}
          sending={chat.sending}
          conversationId={chat.activeConversationId}
        />
      </main>

      <ConfirmDialog
        open={Boolean(pendingDelete)}
        title="Delete conversation"
        message={`Permanently delete "${pendingDelete?.title || "this conversation"}"? This cannot be undone.`}
        confirmLabel="Delete"
        danger
        onConfirm={confirmDelete}
        onCancel={() => setPendingDelete(null)}
      />
    </div>
  );
}
