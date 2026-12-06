import { useCallback, useEffect, useRef, useState } from "react";
import {
  getConversations,
  getArchivedConversations,
  getConversation,
  createConversation,
  renameConversation,
  archiveConversation,
  restoreConversation,
  deleteConversation,
} from "../services/conversationApi";
import {
  streamChat,
  regenerateChat,
  editChatMessage,
  stopGenerationJob,
} from "../services/chatApi";
import { saveMemory } from "../services/memoryApi";

export default function useChat() {
  const [conversations, setConversations] = useState([]);
  const [archivedConversations, setArchivedConversations] = useState([]);
  const [activeConversationId, setActiveConversationId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [attachedFiles, setAttachedFiles] = useState([]);
  const [selectedModel, setSelectedModel] = useState("llama3.2");
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const controllerRef = useRef(null);
  const activeJobIdRef = useRef(null);

  const loadConversations = useCallback(async (search = "") => {
    try {
      const data = await getConversations(search);
      setConversations(data);
    } catch (err) {
      setError(
        err.response?.data?.message || "Could not load conversations"
      );
    }
  }, []);

  const loadArchivedConversations = useCallback(async () => {
    try {
      const data = await getArchivedConversations();
      setArchivedConversations(data);
    } catch (err) {
      setError(
        err.response?.data?.message || "Could not load archived conversations"
      );
    }
  }, []);

  useEffect(() => {
    async function initialize() {
      setLoading(true);
      await Promise.all([loadConversations(), loadArchivedConversations()]);
      setLoading(false);
    }
    initialize();
  }, [loadConversations, loadArchivedConversations]);

  const openConversation = async (id) => {
    if (sending) return;
    try {
      setError("");
      const conversation = await getConversation(id);
      setActiveConversationId(conversation.id);
      setMessages(conversation.messages || []);
      setAttachedFiles(conversation.files || []);
    } catch (err) {
      setError(
        err.response?.data?.message || "Could not open conversation"
      );
    }
  };

  const newConversation = async () => {
    if (sending) return null;
    try {
      setError("");
      const conversation = await createConversation();
      setConversations((previous) => [conversation, ...previous]);
      setActiveConversationId(conversation.id);
      setMessages([]);
      setAttachedFiles([]);
      return conversation;
    } catch (err) {
      setError(
        err.response?.data?.message || "Could not create conversation"
      );
      return null;
    }
  };

  const sendMessage = async (content, pendingFileIds = []) => {
    if (!content.trim() || sending) return;

    let conversationId = activeConversationId;

    if (!conversationId) {
      const conversation = await newConversation();
      if (!conversation) return;
      conversationId = conversation.id;
    }

    const userText = content.trim();
    const temporaryId = `temp-${Date.now()}`;
    const abortController = new AbortController();

    setSending(true);
    setError("");
    controllerRef.current = abortController;
    activeJobIdRef.current = null;

    setMessages((previous) => [
      ...previous,
      {
        id: temporaryId,
        role: "user",
        content: userText,
      },
      {
        id: `${temporaryId}-assistant`,
        role: "assistant",
        content: "",
        isStreaming: true,
      },
    ]);

    try {
      const result = await streamChat({
        conversationId,
        content: userText,
        model: selectedModel,
        fileIds: pendingFileIds,
        signal: abortController.signal,
        onStart: (data) => {
          if (data.job_id) {
            activeJobIdRef.current = data.job_id;
          }
          if (data.user_message) {
            setMessages((previous) =>
              previous.map((message) =>
                message.id === temporaryId ? data.user_message : message
              )
            );
          }
        },
        onToken: (token) => {
          setMessages((previous) =>
            previous.map((message) =>
              message.id === `${temporaryId}-assistant`
                ? {
                    ...message,
                    content: message.content + token,
                  }
                : message
            )
          );
        },
      });

      if (result?.stopped) {
        setMessages((previous) =>
          previous.map((message) =>
            message.id === `${temporaryId}-assistant`
              ? { ...message, isStreaming: false }
              : message
          )
        );
      } else {
        setMessages((previous) =>
          previous.map((message) =>
            message.id === `${temporaryId}-assistant` ? result : message
          )
        );
      }

      await loadConversations();
    } catch (err) {
      if (err.name !== "AbortError") {
        setError(err.message || "Unable to generate AI response");
        setMessages((previous) =>
          previous.filter(
            (message) => message.id !== `${temporaryId}-assistant`
          )
        );
      } else {
        setMessages((previous) =>
          previous.map((message) =>
            message.id === `${temporaryId}-assistant`
              ? { ...message, isStreaming: false }
              : message
          )
        );
      }
    } finally {
      setSending(false);
      controllerRef.current = null;
      activeJobIdRef.current = null;
    }
  };

  const _runRegenerateStream = async (conversationId, baseMessages) => {
    const temporaryAssistantId = `regen-${Date.now()}`;
    const abortController = new AbortController();

    setSending(true);
    setError("");
    controllerRef.current = abortController;
    activeJobIdRef.current = null;

    setMessages([
      ...baseMessages,
      {
        id: temporaryAssistantId,
        role: "assistant",
        content: "",
        isStreaming: true,
      },
    ]);

    try {
      const result = await regenerateChat({
        conversationId,
        model: selectedModel,
        signal: abortController.signal,
        onStart: (data) => {
          if (data.job_id) {
            activeJobIdRef.current = data.job_id;
          }
        },
        onToken: (token) => {
          setMessages((previous) =>
            previous.map((message) =>
              message.id === temporaryAssistantId
                ? {
                    ...message,
                    content: message.content + token,
                  }
                : message
            )
          );
        },
      });

      if (result?.stopped) {
        setMessages((previous) =>
          previous.map((message) =>
            message.id === temporaryAssistantId
              ? { ...message, isStreaming: false }
              : message
          )
        );
      } else {
        setMessages((previous) =>
          previous.map((message) =>
            message.id === temporaryAssistantId ? result : message
          )
        );
      }

      await loadConversations();
    } catch (err) {
      if (err.name !== "AbortError") {
        setError(err.message || "Unable to regenerate AI response");
        setMessages(baseMessages);
      } else {
        setMessages((previous) =>
          previous.map((message) =>
            message.id === temporaryAssistantId
              ? { ...message, isStreaming: false }
              : message
          )
        );
      }
    } finally {
      setSending(false);
      controllerRef.current = null;
      activeJobIdRef.current = null;
    }
  };

  const regenerateLastResponse = async () => {
    if (!activeConversationId || sending || messages.length < 1) return;

    const lastMessage = messages[messages.length - 1];
    if (lastMessage.role === "assistant" && messages.length >= 2) {
      await _runRegenerateStream(activeConversationId, messages.slice(0, -1));
    } else if (lastMessage.role === "user") {
      await _runRegenerateStream(activeConversationId, messages);
    }
  };

  const editAndResendMessage = async (messageId, newContent) => {
    if (!activeConversationId || sending || !newContent.trim()) return;
    if (typeof messageId !== "number") return;

    try {
      setError("");
      const data = await editChatMessage(messageId, newContent.trim());
      await _runRegenerateStream(activeConversationId, data.messages || []);
    } catch (err) {
      setError(err.response?.data?.message || "Failed to edit message");
    }
  };

  const stopGeneration = async () => {
    const jobId = activeJobIdRef.current;
    const ctrl = controllerRef.current;

    if (jobId) {
      try {
        await stopGenerationJob(jobId);
      } catch {
        // Fallback to browser abort below.
      }
    }

    setTimeout(() => {
      ctrl?.abort();
    }, 150);
  };

  const saveMessageAsMemory = async (content) => {
    if (!content?.trim()) return;

    try {
      await saveMemory({
        content: content.trim(),
        sourceConversationId: activeConversationId,
      });
    } catch (err) {
      setError(err.response?.data?.message || "Failed to save memory");
    }
  };

  const addAttachedFile = (file) => {
    setAttachedFiles((prev) => {
      if (prev.some((f) => f.id === file.id)) return prev;
      return [file, ...prev];
    });
  };

  const removeAttachedFile = (fileId) => {
    setAttachedFiles((prev) => prev.filter((f) => f.id !== fileId));
  };

  const renameChat = async (id, title) => {
    try {
      const updated = await renameConversation(id, title);
      setConversations((previous) =>
        previous.map((item) => (item.id === id ? updated : item))
      );
      setArchivedConversations((previous) =>
        previous.map((item) => (item.id === id ? updated : item))
      );
    } catch (err) {
      setError(err.response?.data?.message || "Rename failed");
    }
  };

  const archiveChat = async (id) => {
    try {
      const archived = await archiveConversation(id, true);
      setConversations((previous) =>
        previous.filter((item) => item.id !== id)
      );
      setArchivedConversations((previous) => [archived, ...previous]);

      if (activeConversationId === id) {
        setActiveConversationId(null);
        setMessages([]);
        setAttachedFiles([]);
      }
    } catch (err) {
      setError(err.response?.data?.message || "Archive failed");
    }
  };

  const restoreChat = async (id) => {
    try {
      const restored = await restoreConversation(id);
      setArchivedConversations((previous) =>
        previous.filter((item) => item.id !== id)
      );
      setConversations((previous) => [restored, ...previous]);
    } catch (err) {
      setError(err.response?.data?.message || "Restore failed");
    }
  };

  const deleteChat = async (id) => {
    try {
      await deleteConversation(id);
      setConversations((previous) =>
        previous.filter((item) => item.id !== id)
      );
      setArchivedConversations((previous) =>
        previous.filter((item) => item.id !== id)
      );

      if (activeConversationId === id) {
        setActiveConversationId(null);
        setMessages([]);
        setAttachedFiles([]);
      }
    } catch (err) {
      setError(err.response?.data?.message || "Delete failed");
    }
  };

  return {
    conversations,
    archivedConversations,
    activeConversationId,
    messages,
    attachedFiles,
    addAttachedFile,
    removeAttachedFile,
    selectedModel,
    setSelectedModel,
    loading,
    sending,
    error,
    openConversation,
    newConversation,
    sendMessage,
    regenerateLastResponse,
    editAndResendMessage,
    stopGeneration,
    saveMessageAsMemory,
    renameChat,
    archiveChat,
    restoreChat,
    deleteChat,
    loadConversations,
    loadArchivedConversations,
  };
}
