import { useCallback, useEffect, useRef, useState } from "react";

import api from "../services/api";
import { streamKnowledgeChat } from "../services/knowledgeChatApi";

export default function useKnowledgeChat(collectionId) {
  const [sessions, setSessions] = useState([]);
  const [activeSessionId, setActiveSessionId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [loading, setLoading] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");

  const controllerRef = useRef(null);

  const loadSessions = useCallback(async () => {
    const response = await api.get(
      `/knowledge-bases/${collectionId}/sessions`
    );

    setSessions(response.data.sessions || []);
    return response.data.sessions || [];
  }, [collectionId]);

  const createSession = useCallback(async () => {
    const response = await api.post(
      `/knowledge-bases/${collectionId}/sessions`,
      { title: "New chat" }
    );

    const session = response.data.session;

    setSessions((previous) => [session, ...previous]);
    setActiveSessionId(session.id);
    setMessages([]);

    return session;
  }, [collectionId]);

  const openSession = useCallback(
    async (sessionId) => {
      try {
        setLoading(true);
        setError("");

        const response = await api.get(
          `/knowledge-bases/${collectionId}/sessions/${sessionId}`
        );

        setActiveSessionId(sessionId);
        setMessages(response.data.messages || []);
      } catch (err) {
        setError(
          err.response?.data?.message || "Could not load chat history."
        );
      } finally {
        setLoading(false);
      }
    },
    [collectionId]
  );

  const deleteSession = useCallback(
    async (sessionId) => {
      try {
        setError("");
        await api.delete(
          `/knowledge-bases/${collectionId}/sessions/${sessionId}`
        );

        setSessions((previous) =>
          previous.filter((session) => session.id !== sessionId)
        );

        if (activeSessionId === sessionId) {
          setActiveSessionId(null);
          setMessages([]);
        }
      } catch (err) {
        setError(
          err.response?.data?.message || "Could not delete chat session."
        );
      }
    },
    [activeSessionId, collectionId]
  );

  const sendMessage = useCallback(
    async (question, model) => {
      if (!question.trim() || sending) return;

      try {
        setError("");
        setSending(true);

        let sessionId = activeSessionId;

        if (!sessionId) {
          const session = await createSession();
          sessionId = session.id;
        }

        const stamp = Date.now();
        const userMessage = {
          id: `user-${stamp}`,
          role: "user",
          content: question,
          sources: [],
        };

        const temporaryAssistant = {
          id: `assistant-${stamp}`,
          role: "assistant",
          content: "",
          sources: [],
          temporary: true,
        };

        setMessages((previous) => [
          ...previous,
          userMessage,
          temporaryAssistant,
        ]);

        controllerRef.current = new AbortController();

        let answer = "";

        await streamKnowledgeChat({
          collectionId,
          sessionId,
          question,
          model,
          signal: controllerRef.current.signal,

          onToken: (token) => {
            answer += token;

            setMessages((previous) =>
              previous.map((message) =>
                message.id === temporaryAssistant.id
                  ? { ...message, content: answer }
                  : message
              )
            );
          },

          onDone: (result) => {
            setMessages((previous) =>
              previous.map((message) =>
                message.id === temporaryAssistant.id
                  ? result.message
                  : message
              )
            );
          },

          onError: (message) => {
            setError(message || "Generation failed.");
          },
        });

        await loadSessions();
      } catch (err) {
        if (err.name !== "AbortError") {
          setError(err.message || "Could not send message.");
        }
      } finally {
        controllerRef.current = null;
        setSending(false);

        // Drop an empty placeholder left behind by an aborted or failed
        // stream, and stop the streaming cursor on partial answers.
        setMessages((previous) =>
          previous
            .filter((message) => !(message.temporary && !message.content))
            .map((message) =>
              message.temporary
                ? { ...message, temporary: false }
                : message
            )
        );
      }
    },
    [
      activeSessionId,
      collectionId,
      createSession,
      loadSessions,
      sending,
    ]
  );

  const stopGeneration = useCallback(() => {
    controllerRef.current?.abort();
    controllerRef.current = null;
    setSending(false);
  }, []);

  useEffect(() => {
    let active = true;

    api
      .get(`/knowledge-bases/${collectionId}/sessions`)
      .then((response) => {
        if (active) setSessions(response.data.sessions || []);
      })
      .catch(() => {
        if (active) setError("Could not load knowledge chat sessions.");
      });

    return () => {
      active = false;
      controllerRef.current?.abort();
    };
  }, [collectionId]);

  return {
    sessions,
    activeSessionId,
    messages,
    loading,
    sending,
    error,
    createSession,
    openSession,
    deleteSession,
    sendMessage,
    stopGeneration,
    loadSessions,
  };
}
