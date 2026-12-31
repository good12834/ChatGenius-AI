import { useState } from "react";
import { ArrowUp, Sparkles } from "lucide-react";

const MAX_PROMPT_LENGTH = 50000;
const COUNTER_THRESHOLD = 45000;

export default function AICommandCenter({ onSubmit }) {
  const [prompt, setPrompt] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);

  const trimmedPrompt = prompt.trim();
  const isOverLimit = prompt.length > MAX_PROMPT_LENGTH;
  const isDisabled =
    !trimmedPrompt || isOverLimit || isSubmitting;

  async function submitPrompt() {
    if (isDisabled) return;

    setIsSubmitting(true);
    try {
      await onSubmit(trimmedPrompt);
      setPrompt("");
    } finally {
      setIsSubmitting(false);
    }
  }

  function handleKeyDown(event) {
    if (
      event.key === "Enter" &&
      !event.shiftKey
    ) {
      if (event.nativeEvent?.isComposing || event.keyCode === 229) return;
      event.preventDefault();
      void submitPrompt();
    }
  }

  return (
    <section aria-labelledby="ai-command-center-heading">
      <div className="rounded-dash-card bg-gradient-to-br from-dash-accent/50 via-dash-border to-dash-blue/40 p-px shadow-dash-card">
        <div className="rounded-[calc(1rem-1px)] bg-dash-card p-5 sm:p-6">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.16em] text-dash-accent">
            <Sparkles size={15} aria-hidden="true" />
            AI Workspace
          </div>

          <h2
            id="ai-command-center-heading"
            className="mt-3 text-xl font-semibold tracking-tight text-dash-text sm:text-2xl"
          >
            What would you like to accomplish?
          </h2>

          <form
            className="mt-5"
            onSubmit={(event) => {
              event.preventDefault();
              void submitPrompt();
            }}
          >
            <label htmlFor="dashboard-ai-prompt" className="sr-only">
              Ask ChatGenius AI a question or describe a task
            </label>
            <textarea
              id="dashboard-ai-prompt"
              value={prompt}
              onChange={(event) => setPrompt(event.target.value)}
              onKeyDown={handleKeyDown}
              rows={4}
              maxLength={MAX_PROMPT_LENGTH}
              placeholder="Ask anything, upload a document, or describe a task…"
              className="min-h-28 w-full resize-y rounded-xl border border-dash-border bg-dash-elevated p-4 text-sm text-dash-text placeholder:text-dash-muted focus:border-dash-accent/60 focus:outline-none focus:ring-2 focus:ring-dash-accent/40"
            />

            <div className="mt-3 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0">
                <p className="text-xs text-dash-muted">
                  Enter to send · Shift+Enter for a new line.
                </p>
                {prompt.length > COUNTER_THRESHOLD && (
                  <p
                    className={`mt-1 text-xs tabular-nums ${
                      isOverLimit ? "text-dash-danger" : "text-dash-muted"
                    }`}
                  >
                    {prompt.length.toLocaleString()} / 50,000 characters
                  </p>
                )}
              </div>

              <button
                type="submit"
                disabled={isDisabled}
                aria-label="Send prompt"
                className="inline-flex shrink-0 items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-[#7C3AED] to-[#2563EB] px-4 py-2.5 text-sm font-medium text-white transition-opacity duration-150 hover:opacity-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-dash-accent focus-visible:ring-offset-2 focus-visible:ring-offset-dash-card disabled:cursor-not-allowed disabled:opacity-40 motion-reduce:transition-none"
              >
                Send
                <ArrowUp size={16} aria-hidden="true" />
              </button>
            </div>
          </form>
        </div>
      </div>
    </section>
  );
}
