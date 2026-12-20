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
  streamUnifiedChat,
  regenerateChatResponse,
  editAndResendMessage,
  stopGenerationJob,
} from "../services/chatApi";
import { saveMemory } from "../services/memoryService";

export default function useChat() {
  const [conversations, setConversations] = useState([]);
  const [archivedConversations, setArchivedConversations] = useState([]);
  const [activeConversationId, setActiveConversationId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [attachedFiles, setAttachedFiles] = useState([]);
  const [selectedModel, setSelectedModel] = useState("auto");
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [isRegenerating, setIsRegenerating] = useState(false);
  const [generationId, setGenerationId] = useState(null);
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
    // Ask the backend to stop the active generation before disconnecting,
    // then start with a truly blank page.
    if (activeJobIdRef.current) {
      stopGenerationJob(activeJobIdRef.current).catch(() => {});
    }

    if (controllerRef.current) {
      controllerRef.current.abort();
      controllerRef.current = null;
    }
    activeJobIdRef.current = null;

    setSending(false);
    setGenerationId(null);
    setError("");
    setActiveConversationId(null);
    setMessages([]);
    setAttachedFiles([]);
    return null;
  };

  const sendMessage = async (content, pendingFileIds = []) => {
    if (!content.trim() || sending) return;

    let conversationId = activeConversationId;

    if (!conversationId) {
      try {
        const conversation = await createConversation();
        conversationId = conversation.id;
        setActiveConversationId(conversation.id);
        setConversations((previous) => [conversation, ...previous]);
      } catch (err) {
        setError(
          err.response?.data?.message || "Could not create conversation"
        );
        return;
      }
    }

    const userText = content.trim();
    const temporaryId = `temp-${Date.now()}`;
    const abortController = new AbortController();

    setSending(true);
    setError("");
    controllerRef.current = abortController;
    activeJobIdRef.current = null;
    setGenerationId(null);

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
      const useUnified = ["auto", "gemini"].includes(selectedModel);
      const streamArgs = {
        conversationId,
        content: userText,
        message: userText,
        model: selectedModel,
        fileIds: pendingFileIds,
        signal: abortController.signal,
        onStart: (data) => {
          const id = data.generation_id || data.job_id;
          if (id) {
            activeJobIdRef.current = id;
            setGenerationId(id);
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
        onCancelled: (partialContent) => {
          setMessages((previous) =>
            previous.map((message) =>
              message.id === `${temporaryId}-assistant`
                ? {
                    ...message,
                    content: message.content || partialContent || "",
                    isStreaming: false,
                  }
                : message
            )
          );
        },
      };

      const result = useUnified
        ? await streamUnifiedChat(streamArgs)
        : await streamChat(streamArgs);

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
      // Ignore errors from a turn that was already superseded (the user
      // started a new chat or another request).
      if (controllerRef.current !== abortController) {
        return;
      }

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
      if (controllerRef.current === abortController) {
        setSending(false);
        setGenerationId(null);
        controllerRef.current = null;
        activeJobIdRef.current = null;
      }
    }
  };

  const _runRegenerateStream = async (conversationId, baseMessages) => {
    const temporaryAssistantId = `regen-${Date.now()}`;
    const abortController = new AbortController();

    setSending(true);
    setIsRegenerating(true);
    setError("");
    controllerRef.current = abortController;
    activeJobIdRef.current = null;
    setGenerationId(null);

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
      const result = await regenerateChatResponse({
        conversationId,
        model: selectedModel,
        signal: abortController.signal,
        onStart: (data) => {
          const id = data.generation_id || data.job_id;
          if (id) {
            activeJobIdRef.current = id;
            setGenerationId(id);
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
        onCancelled: (partialContent) => {
          setMessages((previous) =>
            previous.map((message) =>
              message.id === temporaryAssistantId
                ? {
                    ...message,
                    content: message.content || partialContent || "",
                    isStreaming: false,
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
            message.id === temporaryAssistantId
              ? result.assistant_message
              : message
          )
        );
      }

      await loadConversations();
    } catch (err) {
      if (controllerRef.current !== abortController) {
        return;
      }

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
      if (controllerRef.current === abortController) {
        setSending(false);
        setIsRegenerating(false);
        setGenerationId(null);
        controllerRef.current = null;
        activeJobIdRef.current = null;
      }
    }
  };

  const regenerateLastResponse = async () => {
    if (!activeConversationId || sending || isRegenerating || messages.length < 1)
      return;

    const lastMessage = messages[messages.length - 1];
    if (lastMessage.role === "assistant" && messages.length >= 2) {
      await _runRegenerateStream(activeConversationId, messages.slice(0, -1));
    } else if (lastMessage.role === "user") {
      await _runRegenerateStream(activeConversationId, messages);
    }
  };

  const editMessageAndResend = useCallback(async (messageId, content) => {
    if (!activeConversationId || sending || isRegenerating) {
      return false;
    }

    if (typeof messageId !== "number" || !content?.trim()) {
      return false;
    }

    setSending(true);
    setError("");

    try {
      const result = await editAndResendMessage({
        messageId,
        content: content.trim(),
        model: selectedModel,
      });

      if (
        !result.success ||
        !result.user_message ||
        !result.assistant_message
      ) {
        throw new Error(result.message || "Could not edit message");
      }

      // The backend has already removed later messages and saved the new
      // turn. Replace the stale history with the saved messages.
      setMessages((previousMessages) => {
        const editedIndex = previousMessages.findIndex(
          (item) => item.id === messageId
        );

        if (editedIndex === -1) {
          return previousMessages;
        }

        return [
          ...previousMessages.slice(0, editedIndex),
          result.user_message,
          result.assistant_message,
        ];
      });

      await loadConversations();

      return true;
    } catch (err) {
      console.error("Edit message failed:", err);

      setError(
        err.response?.data?.message ||
        err.message ||
        "Unable to edit message"
      );

      return false;
    } finally {
      setSending(false);
    }
  }, [
    activeConversationId,
    sending,
    isRegenerating,
    selectedModel,
    loadConversations,
  ]);

  const stopGeneration = async () => {
    const jobId = activeJobIdRef.current;
    const ctrl = controllerRef.current;

    // Ask the backend first: the stop request needs the SSE connection to
    // still be open for the server to record the cancellation.
    if (jobId) {
      try {
        await stopGenerationJob(jobId);
      } catch {
        // Fall back to aborting the browser stream below.
      }
    }

    if (ctrl) {
      // Give the server a moment to save the partial answer, then make sure
      // the browser stops reading the stream.
      setTimeout(() => ctrl.abort(), 150);
      return;
    }

    setSending(false);
    setIsRegenerating(false);
    setGenerationId(null);
    activeJobIdRef.current = null;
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
    isRegenerating,
    generationId,
    error,
    openConversation,
    newConversation,
    sendMessage,
    regenerateLastResponse,
    regenerateMessage: regenerateLastResponse,
    editMessageAndResend,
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
