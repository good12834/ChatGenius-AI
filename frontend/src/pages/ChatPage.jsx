import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { toast } from "react-hot-toast";

import ChatLayout from "../components/layout/ChatLayout";
import ChatWindow from "../components/chat/ChatWindow";
import AgentTaskRecovery from "../components/chat/AgentTaskRecovery";
import { describeAgentEvent } from "../utils/agentEvents";

import { streamChatMessage } from "../services/chatStreamService";

import {
  getConversations,
  createConversation,
  getConversation,
  deleteConversation,
  updateConversation,
} from "../services/conversationService";

export default function ChatPage() {
  const [conversations, setConversations] = useState([]);
  const [activeId, setActiveId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [mode, setMode] = useState("auto");
  const [isLoading, setIsLoading] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [memoryEnabled, setMemoryEnabled] = useState(null);

  const location = useLocation();
  const navigate = useNavigate();
  const statePrompt =
    typeof location.state?.initialPrompt === "string" &&
    location.state.initialPrompt.trim()
      ? location.state.initialPrompt
      : null;
  const initialMessage = statePrompt
    ? null
    : new URLSearchParams(location.search).get("message");
  const [draft, setDraft] = useState(statePrompt ?? "");

  const abortRef = useRef(null);

  useEffect(() => {
    loadConversations();

    return () => {
      abortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (!statePrompt) return;

    navigate(location.pathname, {
      replace: true,
      state: null,
    });
  }, [statePrompt, location.pathname, navigate]);

  useEffect(() => {
    if (initialMessage && !statePrompt && !activeId && !isLoading) {
      ;(async () => {
        try {
          const created = await createConversation({
            title: initialMessage.slice(0, 50),
          });
          const conversation = created.conversation || created;
          setActiveId(conversation.id);
          await loadConversations();
        } catch (error) {
          console.error(
            "Failed to create conversation from initial message:",
            error
          );
        }
      })();
    }
  }, [initialMessage, statePrompt, activeId, isLoading]);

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
    setMemoryEnabled(true);
    setSidebarOpen(false);
  }

  const handleToggleMemory = async (enabled) => {
    if (!activeId) return;

    try {
      await updateConversation(activeId, { memory_enabled: enabled });
      setMemoryEnabled(enabled);
    } catch (error) {
      toast.error(
        error.response?.data?.message || "Could not change memory setting."
      );
    }
  };

  async function handleSelectConversation(id) {
    if (isLoading) return;

    try {
      const result = await getConversation(id);

      setActiveId(id);
      setMessages(result.messages || []);
      setMemoryEnabled(result.memory_enabled ?? true);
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
        setMemoryEnabled(null);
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
    let assistantId = null;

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

      assistantId = `assistant-${Date.now()}`;

      setMessages((previous) => [
        ...previous,
        userMessage,
        {
          id: assistantId,
          role: "assistant",
          content: "",
          sources: [],
          tool_calls: [],
          isStreaming: true,
        },
      ]);

      const controller = new AbortController();
      abortRef.current = controller;

      const updateAssistant = (updater) => {
        setMessages((previous) =>
          previous.map((item) =>
            item.id === assistantId ? updater(item) : item
          )
        );
      };

      const resultSummary = (execution) => {
        const raw = execution?.result;
        if (raw && typeof raw === "object") {
          if (raw.result !== undefined) return String(raw.result);
          if (raw.utc_time !== undefined) return String(raw.utc_time);
          if (raw.content !== undefined) return String(raw.content).slice(0, 120);
        }
        return execution?.error || undefined;
      };

      await streamChatMessage({
        message: text,
        mode,
        conversationId,
        signal: controller.signal,

        onEvent: (eventName, payload) => {
          if (eventName === "token" || eventName === "ping") return;

          if (eventName === "approval_required") {
            updateAssistant((item) => ({ ...item, approval: payload }));
          } else if (eventName === "approval_resolved") {
            updateAssistant((item) => ({ ...item, approval: null }));
          }

          const described = describeAgentEvent(eventName, payload);
          if (!described) return;

          updateAssistant((item) => ({
            ...item,
            agent_events: [
              ...(item.agent_events || []).slice(-59),
              {
                id: `${Date.now()}-${Math.random()
                  .toString(36)
                  .slice(2, 7)}`,
                type: eventName,
                at: Date.now(),
                ...described,
              },
            ],
          }));
        },

        onStart: () => {},

        onToken: (token) => {
          updateAssistant((item) => ({
            ...item,
            content: item.content + token,
          }));
        },

        onToolStart: (payload) => {
          updateAssistant((item) => ({
            ...item,
            tool_calls: [
              ...(item.tool_calls || []),
              {
                name: payload.tool_name,
                arguments: payload.arguments,
                template_arguments: payload.template_arguments,
                chain: payload.chain,
                status: "running",
                step_id: payload.step_id,
              },
            ],
          }));
        },

        onToolResult: (payload) => {
          updateAssistant((item) => {
            const calls = [...(item.tool_calls || [])];
            let index = calls.findIndex(
              (call) =>
                payload.step_id && call.step_id === payload.step_id
            );
            if (index === -1) {
              index = calls
                .map((call) => call.name)
                .lastIndexOf(payload.tool_name);
            }
            const updated = {
              name: payload.tool_name,
              arguments: payload.arguments,
              template_arguments: payload.template_arguments,
              chain: payload.chain,
              status:
                payload.status ||
                (payload.execution?.success ? "success" : "failed"),
              step_id: payload.step_id,
              execution_id: payload.execution?.execution_id,
              result_summary: resultSummary(payload.execution),
            };
            if (index === -1) {
              calls.push(updated);
            } else {
              calls[index] = { ...calls[index], ...updated };
            }
            return { ...item, tool_calls: calls };
          });
        },

        onToolError: (payload) => {
          updateAssistant((item) => {
            const calls = [...(item.tool_calls || [])];
            const index = calls.findIndex(
              (call) =>
                payload.tool_name &&
                call.name === payload.tool_name &&
                call.status === "running"
            );
            if (index !== -1) {
              calls[index] = {
                ...calls[index],
                status: "failed",
                result_summary: payload.message,
              };
            }
            return { ...item, tool_calls: calls };
          });
        },

        onDone: async (data) => {
          const saved = data.assistant_message || {};
          updateAssistant((item) => ({
            ...item,
            ...saved,
            id: assistantId,
            content: item.content || saved.content || "",
            sources:
              data.sources ?? saved.sources ?? item.sources ?? [],
            tool_calls:
              data.tool_calls ?? saved.tool_calls ?? item.tool_calls ?? [],
            isStreaming: false,
          }));

          await loadConversations();
        },

        onError: (error) => {
          console.error(error);
          toast.error("The AI response failed.");
        },
      });

    } catch (error) {
      const aborted = error.name === "AbortError";

      if (!aborted) {
        console.error(error);
        toast.error("Something went wrong.");
      }

      // Never leave the assistant bubble spinning forever: mark it finished
      // and keep the partial content that already arrived.
      setMessages((previous) =>
        previous.map((item) =>
          item.id === assistantId
            ? {
                ...item,
                isStreaming: false,
                error: aborted
                  ? undefined
                  : error.message || "The AI response failed.",
              }
            : item
        )
      );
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
        conversationId={activeId}
        memoryEnabled={memoryEnabled}
        onToggleMemory={handleToggleMemory}
        draft={draft}
        onDraftChange={setDraft}
        recoveryPanel={
          <AgentTaskRecovery
            key={activeId ?? "no-conversation"}
            conversationId={activeId}
            onRecovered={() => {
              if (activeId) handleSelectConversation(activeId);
            }}
          />
        }
      />
    </ChatLayout>
  );
}