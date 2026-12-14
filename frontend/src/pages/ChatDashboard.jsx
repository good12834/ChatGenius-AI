import { useState } from "react";
import { Sparkles, X } from "lucide-react";
import useChat from "../hooks/useChat";
import ChatSidebar from "../components/chat/ChatSidebar";
import ChatHeader from "../components/chat/ChatHeader";
import ChatInput from "../components/chat/ChatInput";
import DocumentChat from "../components/chat/DocumentChat";
import HybridChatPanel from "../components/chat/HybridChatPanel";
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
  const [draft, setDraft] = useState("");
  const [composerResetKey, setComposerResetKey] = useState(0);
  const [selectedDocument, setSelectedDocument] = useState(null);
  const [hybridOpen, setHybridOpen] = useState(false);

  // Prefill the composer instead of sending immediately. A brand-new chat
  // must stay empty until the user explicitly presses Send.
  const handleSuggestion = (prompt) => {
    setDraft(prompt);
  };

  const handleSelectConversation = async (id) => {
    await chat.openConversation(id);
    setDraft("");
    setSelectedDocument(null);
    setComposerResetKey((key) => key + 1);
    if (window.innerWidth < 768) {
      setSidebarOpen(false);
    }
  };

  const handleNewChat = async () => {
    await chat.newConversation();
    setDraft("");
    setSelectedDocument(null);
    setComposerResetKey((key) => key + 1);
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
            className="mx-4 mt-3 flex items-center justify-between gap-3 rounded-lg bg-red-100 p-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-200"
          >
            <span>{chat.error}</span>
            {(() => {
              const lastUserMsg = [...chat.messages]
                .reverse()
                .find((item) => item.role === "user" && item.content);
              if (!lastUserMsg || chat.sending) return null;
              return (
                <button
                  type="button"
                  onClick={() => chat.sendMessage(lastUserMsg.content)}
                  className="shrink-0 rounded-md bg-red-600 px-3 py-1 text-xs font-medium text-white hover:bg-red-700"
                >
                  Retry
                </button>
              );
            })()}
          </div>
        )}

        {chat.messages.length === 0 ? (
          <EmptyChat onSuggestion={handleSuggestion} />
        ) : (
          <div className="flex-1 overflow-y-auto">
            <MessageList
              messages={chat.messages}
              isSending={chat.sending}
              isRegenerating={chat.isRegenerating}
              onRegenerate={chat.regenerateMessage}
              onEdit={chat.editMessageAndResend}
              onSaveMemory={chat.saveMessageAsMemory}
            />
          </div>
        )}

        {selectedDocument && chat.activeConversationId && (
          <DocumentChat
            key={selectedDocument.id}
            uploadedFile={selectedDocument}
            conversationId={chat.activeConversationId}
            model={chat.selectedModel}
            onClose={() => setSelectedDocument(null)}
            onProcessed={(file) => {
              if (file) setSelectedDocument(file);
            }}
          />
        )}

        <ChatInput
          key={composerResetKey}
          onSend={chat.sendMessage}
          onStop={chat.stopGeneration}
          sending={chat.sending}
          conversationId={chat.activeConversationId}
          value={draft}
          onChange={setDraft}
          onFileUploaded={setSelectedDocument}
        />
      </main>

      <button
        type="button"
        onClick={() => setHybridOpen(true)}
        className="fixed bottom-24 right-4 z-10 flex items-center gap-2 rounded-full bg-purple-600 px-4 py-3 text-sm font-medium text-white shadow-lg hover:bg-purple-700 md:right-6"
      >
        <Sparkles size={16} />
        ChatGenius Hybrid Tess AI
      </button>

      {hybridOpen && (
        <>
          <div
            className="fixed inset-0 z-20 bg-black/40"
            onClick={() => setHybridOpen(false)}
            aria-hidden="true"
          />
          <aside className="fixed inset-y-0 right-0 z-30 w-full max-w-md overflow-y-auto border-l border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-950">
            <div className="mb-4 flex items-center justify-between">
              <div>
                <h2 className="text-lg font-bold">
                  ChatGenius Hybrid Tess AI
                </h2>
                <p className="text-xs text-slate-500">
                  Gemini online · Ollama local
                </p>
              </div>

              <button
                type="button"
                onClick={() => setHybridOpen(false)}
                aria-label="Close ChatGenius Hybrid Tess AI panel"
                className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
              >
                <X size={18} />
              </button>
            </div>

            <HybridChatPanel />
          </aside>
        </>
      )}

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
