import { useEffect, useRef, useState } from "react";
import { toast } from "react-hot-toast";

import ChatLayout from "../components/layout/ChatLayout";
import ChatWindow from "../components/chat/ChatWindow";

import { streamChatMessage } from "../services/chatStreamService";

import {
  getConversations,
  createConversation,
  getConversation,
  deleteConversation,
} from "../services/conversationService";

export default function ChatPage() {
  const [conversations, setConversations] = useState([]);
  const [activeId, setActiveId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [mode, setMode] = useState("auto");
  const [isLoading, setIsLoading] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(false);

  const abortRef = useRef(null);

  useEffect(() => {
    loadConversations();

    return () => {
      abortRef.current?.abort();
    };
  }, []);

  async function loadConversations() {
    try {
      const result = await getConversations();
      setConversations(result.conversations || result);
    } catch (error) {
      console.error(error);
      toast.error("Could not load conversations.");
    }
  }

  async function handleNewChat() {
    if (isLoading) return;

    setActiveId(null);
    setMessages([]);
    setSidebarOpen(false);
  }

  async function handleSelectConversation(id) {
    if (isLoading) return;

    try {
      const result = await getConversation(id);

      setActiveId(id);
      setMessages(result.messages || []);
      setSidebarOpen(false);
    } catch (error) {
      console.error(error);
      toast.error("Could not open conversation.");
    }
  }

  async function handleDeleteConversation(id) {
    if (isLoading) return;

    try {
      await deleteConversation(id);

      setConversations((previous) =>
        previous.filter((item) => item.id !== id)
      );

      if (activeId === id) {
        setActiveId(null);
        setMessages([]);
      }

      toast.success("Conversation deleted.");
    } catch (error) {
      console.error(error);
      toast.error("Could not delete conversation.");
    }
  }

  async function handleSend(text) {
    if (isLoading || !text.trim()) return;

    let conversationId = activeId;

    try {
      setIsLoading(true);

      // Create a conversation when the user starts a new chat.
      if (!conversationId) {
        const created = await createConversation({
          title: text.slice(0, 50),
        });

        const conversation = created.conversation || created;

        conversationId = conversation.id;

        setActiveId(conversationId);
        await loadConversations();
      }

      const userMessage = {
        id: `user-${Date.now()}`,
        role: "user",
        content: text,
      };

      const assistantId = `assistant-${Date.now()}`;

      setMessages((previous) => [
        ...previous,
        userMessage,
        {
          id: assistantId,
          role: "assistant",
          content: "",
          sources: [],
        },
      ]);

      const controller = new AbortController();
      abortRef.current = controller;

      await streamChatMessage({
        message: text,
        mode,
        conversationId,
        signal: controller.signal,

        onStart: () => {},

        onToken: (token) => {
          setMessages((previous) =>
            previous.map((item) =>
              item.id === assistantId
                ? {
                    ...item,
                    content: item.content + token,
                  }
                : item
            )
          );
        },

        onDone: async (data) => {
          if (data.sources) {
            setMessages((previous) =>
              previous.map((item) =>
                item.id === assistantId
                  ? { ...item, sources: data.sources }
                  : item
              )
            );
          }

          await loadConversations();
        },

        onError: (error) => {
          console.error(error);
          toast.error("The AI response failed.");
        },
      });

    } catch (error) {
      if (error.name !== "AbortError") {
        console.error(error);
        toast.error("Something went wrong.");
      }
    } finally {
      setIsLoading(false);
      abortRef.current = null;
    }
  }

  function handleStop() {
    abortRef.current?.abort();
  }

  async function handleCopy(text) {
    try {
      await navigator.clipboard.writeText(text);
      toast.success("Copied to clipboard.");
    } catch {
      toast.error("Could not copy text.");
    }
  }

  return (
    <ChatLayout
      conversations={conversations}
      activeId={activeId}
      onNewChat={handleNewChat}
      onSelect={handleSelectConversation}
      onDelete={handleDeleteConversation}
      sidebarOpen={sidebarOpen}
      onCloseSidebar={() => setSidebarOpen(false)}
    >
      <ChatWindow
        messages={messages}
        isLoading={isLoading}
        onSend={handleSend}
        onStop={handleStop}
        onCopy={handleCopy}
        mode={mode}
        onModeChange={setMode}
        onOpenSidebar={() => setSidebarOpen(true)}
      />
    </ChatLayout>
  );
}