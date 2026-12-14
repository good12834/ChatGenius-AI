import { useState } from "react";
import {
  Send,
  LoaderCircle,
  AlertCircle,
  Bot,
  User,
  Globe,
} from "lucide-react";

import IntelligenceModeSelector from "./IntelligenceModeSelector";
import ResearchResults from "./ResearchResults";
import { sendIntelligentMessage } from "../../services/intelligenceService";
import { performResearch } from "../../services/researchService";

export default function HybridChatPanel() {
  const [mode, setMode] = useState("auto");
  const [prompt, setPrompt] = useState("");
  const [messages, setMessages] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const handleSend = async (event) => {
    event.preventDefault();

    const cleanPrompt = prompt.trim();
    if (!cleanPrompt || loading) return;

    setMessages((previous) => [
      ...previous,
      { role: "user", content: cleanPrompt },
    ]);
    setPrompt("");
    setLoading(true);
    setError("");

    try {
      const result =
        mode === "research"
          ? await performResearch(cleanPrompt)
          : await sendIntelligentMessage({
              prompt: cleanPrompt,
              mode,
            });

      setMessages((previous) => [
        ...previous,
        {
          role: "assistant",
          content: result.answer,
          provider: result.provider,
          model: result.model,
          grounded: result.grounded,
          sources: result.sources || [],
          searchProvider: result.search_provider,
          classification: result.classification,
          researchResult: result.research_mode ? result : null,
        },
      ]);
    } catch (err) {
      setError(
        err.response?.data?.message ||
          "Unable to connect to the AI provider."
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-4">
      <IntelligenceModeSelector
        mode={mode}
        setMode={setMode}
        disabled={loading}
      />

      <div className="max-h-96 space-y-3 overflow-y-auto rounded-xl border border-slate-200 p-3 dark:border-slate-800">
        {messages.length === 0 && (
          <p className="text-sm text-slate-500">
            Pick a mode and ask a question. Automatic keeps ordinary prompts
            on local Ollama, sends current-information questions to Gemini
            with web search, and uses grounded research for complex prompts.
          </p>
        )}

        {messages.map((message, index) => (
          <div
            key={index}
            className={`rounded-xl p-3 text-sm ${
              message.role === "user"
                ? "bg-blue-50 dark:bg-blue-950"
                : "bg-slate-100 dark:bg-slate-800"
            }`}
          >
            <p className="mb-1 flex items-center gap-1.5 text-xs font-semibold uppercase text-slate-500">
              {message.role === "user" ? (
                <User size={12} />
              ) : (
                <Bot size={12} />
              )}
              {message.role}
            </p>

            {message.researchResult ? (
              <ResearchResults result={message.researchResult} />
            ) : (
              <p className="whitespace-pre-wrap text-slate-800 dark:text-slate-100">
                {message.content}
              </p>
            )}

            {message.role === "assistant" && (
              <>
                <div className="mt-2 flex flex-wrap gap-1.5 text-xs">
                  {message.provider && (
                    <span className="rounded-full bg-white px-2 py-0.5 text-slate-600 dark:bg-slate-900 dark:text-slate-300">
                      {message.provider}
                    </span>
                  )}
                  {message.model && (
                    <span className="rounded-full bg-white px-2 py-0.5 text-slate-600 dark:bg-slate-900 dark:text-slate-300">
                      {message.model}
                    </span>
                  )}
                  {message.grounded && (
                    <span className="flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300">
                      <Globe size={10} />
                      grounded
                      {message.searchProvider === "open-meteo"
                        ? " via Open-Meteo"
                        : message.searchProvider === "google_news"
                          ? " via Google News"
                          : ""}
                    </span>
                  )}
                </div>

                {message.classification && (
                  <p className="mt-2 text-xs text-slate-500">
                    Intent: {message.classification.intent}
                    {" · "}
                    Provider: {message.provider}
                    {" · "}
                    {message.classification.reason}
                  </p>
                )}

                {message.classification?.web_search && !message.grounded && (
                  <p className="mt-1 text-xs text-amber-600 dark:text-amber-400">
                    Web search was requested but no search results were
                    returned, so this answer may not reflect current
                    information.
                  </p>
                )}

                {message.sources?.length > 0 && !message.researchResult && (
                  <ul className="mt-2 space-y-1 border-t border-slate-200 pt-2 text-xs dark:border-slate-700">
                    {message.sources.map((source) => (
                      <li key={source.url}>
                        <a
                          href={source.url}
                          target="_blank"
                          rel="noreferrer"
                          className="text-blue-600 hover:underline"
                        >
                          {source.title}
                        </a>
                        {source.publication_date && (
                          <span className="text-slate-500">
                            {" · "}
                            {source.publication_date}
                          </span>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </>
            )}
          </div>
        ))}

        {loading && (
          <p className="flex items-center gap-2 text-sm text-slate-500">
            <LoaderCircle size={16} className="animate-spin" />
            Thinking...
          </p>
        )}
      </div>

      {error && (
        <p
          role="alert"
          className="flex gap-2 rounded-lg bg-red-50 p-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300"
        >
          <AlertCircle size={16} className="shrink-0" />
          {error}
        </p>
      )}

      <form onSubmit={handleSend} className="flex gap-2">
        <textarea
          value={prompt}
          onChange={(event) => setPrompt(event.target.value)}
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
          rows={2}
          maxLength={12000}
          disabled={loading}
          placeholder="Ask ChatGenius Hybrid Tess AI..."
          className="min-w-0 flex-1 resize-none rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-blue-500 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-950"
        />

        <button
          type="submit"
          disabled={loading || !prompt.trim()}
          aria-label="Send message to ChatGenius Hybrid Tess AI"
          className="self-end rounded-xl bg-blue-600 p-3 text-white hover:bg-blue-700 disabled:opacity-40"
        >
          <Send size={16} />
        </button>
      </form>
    </div>
  );
}
