import { useState } from "react";
import {
  Bot,
  Send,
  User,
  LoaderCircle,
  MessageSquare,
} from "lucide-react";

import { askKnowledgeBase } from "../../services/knowledgeQAApi";
import SourceReferences from "./SourceReferences";

export default function KnowledgeAssistant({ knowledgeBaseId }) {
  const [question, setQuestion] = useState("");
  const [sessionId, setSessionId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const handleAsk = async (event) => {
    event.preventDefault();

    const cleanQuestion = question.trim();

    if (!cleanQuestion || loading) return;

    setError("");
    setQuestion("");

    setMessages((previous) => [
      ...previous,
      {
        role: "user",
        content: cleanQuestion,
      },
    ]);

    setLoading(true);

    try {
      const result = await askKnowledgeBase(
        knowledgeBaseId,
        cleanQuestion,
        sessionId
      );

      setSessionId(result.session_id);

      setMessages((previous) => [
        ...previous,
        {
          role: "assistant",
          content: result.answer,
          sources: result.sources || [],
          hasEvidence: result.has_evidence,
        },
      ]);
    } catch (err) {
      setError(
        err.response?.data?.message ||
          "Something went wrong. Please try again."
      );
    } finally {
      setLoading(false);
    }
  };

  const startNewChat = () => {
    if (loading) return;

    setSessionId(null);
    setMessages([]);
    setError("");
    setQuestion("");
  };

  return (
    <section className="flex h-[650px] flex-col overflow-hidden rounded-2xl border border-slate-200 bg-slate-50 shadow-sm dark:border-slate-800 dark:bg-slate-900">
      <header className="flex items-center justify-between border-b border-slate-200 p-4 dark:border-slate-800">
        <div className="flex items-center gap-3">
          <div className="rounded-xl bg-blue-100 p-3 text-blue-700 dark:bg-blue-900/40 dark:text-blue-300">
            <Bot size={23} />
          </div>

          <div>
            <h2 className="font-bold">Knowledge Assistant</h2>
            <p className="text-xs text-slate-500">
              Ask questions about your documents
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={startNewChat}
          disabled={loading}
          className="flex items-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-sm hover:bg-white disabled:opacity-50 dark:border-slate-700 dark:hover:bg-slate-800"
        >
          <MessageSquare size={16} />
          New chat
        </button>
      </header>

      <div className="flex-1 space-y-5 overflow-y-auto p-4">
        {messages.length === 0 && (
          <div className="flex h-full flex-col items-center justify-center text-center">
            <Bot size={45} className="mb-3 text-blue-500" />

            <h3 className="text-lg font-semibold">
              Ask your documents anything
            </h3>

            <p className="mt-2 max-w-sm text-sm text-slate-500">
              ChatGenius AI searches your selected knowledge base and uses
              relevant document passages to answer.
            </p>
          </div>
        )}

        {messages.map((message, index) => (
          <div
            key={index}
            className={`flex gap-3 ${
              message.role === "user" ? "justify-end" : "justify-start"
            }`}
          >
            {message.role === "assistant" && (
              <div className="h-9 w-9 shrink-0 rounded-full bg-blue-100 p-2 text-blue-700 dark:bg-blue-900/40 dark:text-blue-300">
                <Bot size={20} />
              </div>
            )}

            <div
              className={`max-w-[85%] rounded-2xl p-4 ${
                message.role === "user"
                  ? "bg-blue-600 text-white"
                  : "bg-white text-slate-900 dark:bg-slate-950 dark:text-white"
              }`}
            >
              {message.role === "user" ? (
                <div className="flex items-start gap-2">
                  <User size={16} className="mt-1 shrink-0" />
                  <p className="whitespace-pre-wrap">{message.content}</p>
                </div>
              ) : (
                <>
                  <p className="whitespace-pre-wrap leading-7">
                    {message.content}
                  </p>

                  {message.hasEvidence === false && (
                    <p className="mt-3 rounded-lg bg-amber-50 p-2 text-xs text-amber-700 dark:bg-amber-950 dark:text-amber-300">
                      The knowledge base did not contain enough relevant
                      information for this answer.
                    </p>
                  )}

                  <SourceReferences sources={message.sources || []} />
                </>
              )}
            </div>
          </div>
        ))}

        {loading && (
          <div className="flex items-center gap-2 text-sm text-slate-500">
            <LoaderCircle size={18} className="animate-spin" />
            Searching documents and generating an answer...
          </div>
        )}

        {error && (
          <p
            role="alert"
            className="rounded-lg bg-red-50 p-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300"
          >
            {error}
          </p>
        )}
      </div>

      <form
        onSubmit={handleAsk}
        className="flex gap-3 border-t border-slate-200 p-4 dark:border-slate-800"
      >
        <textarea
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          onKeyDown={(event) => {
            if (
              event.key === "Enter" &&
              !event.shiftKey &&
              !event.nativeEvent.isComposing
            ) {
              event.preventDefault();
              event.currentTarget.form.requestSubmit();
            }
          }}
          placeholder="Ask a question about your documents..."
          rows={2}
          maxLength={5000}
          disabled={loading}
          className="min-w-0 flex-1 resize-none rounded-xl border border-slate-300 bg-white px-4 py-3 outline-none focus:border-blue-500 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-950"
        />

        <button
          type="submit"
          disabled={loading || !question.trim()}
          className="self-end rounded-xl bg-blue-600 p-3 text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
          aria-label="Send question"
        >
          <Send size={20} />
        </button>
      </form>
    </section>
  );
}
