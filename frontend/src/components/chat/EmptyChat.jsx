import { Sparkles, Code, Lightbulb, BookOpen } from "lucide-react";

const suggestions = [
  {
    icon: <Code size={19} />,
    title: "Write code",
    prompt: "Help me write a Python program.",
  },
  {
    icon: <Lightbulb size={19} />,
    title: "Explain something",
    prompt: "Explain artificial intelligence in simple terms.",
  },
  {
    icon: <BookOpen size={19} />,
    title: "Learn a topic",
    prompt: "Create a beginner roadmap for learning React.",
  },
];

export default function EmptyChat({ onSuggestion }) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center px-5 py-12 text-center">
      <div className="mb-5 flex h-16 w-16 items-center justify-center rounded-2xl bg-blue-100 text-blue-600 dark:bg-blue-950">
        <Sparkles size={30} />
      </div>

      <h1 className="text-3xl font-bold">What can I help you with?</h1>

      <p className="mt-3 max-w-md text-sm text-slate-500">
        Ask questions, write code, learn new things, and explore ideas with
        ChatGenius AI.
      </p>

      <div className="mt-8 grid w-full max-w-2xl gap-3 sm:grid-cols-3">
        {suggestions.map((item) => (
          <button
            type="button"
            key={item.title}
            onClick={() => onSuggestion(item.prompt)}
            className="rounded-xl border border-slate-200 p-4 text-left hover:border-blue-500 hover:bg-blue-50 dark:border-slate-800 dark:hover:bg-slate-900"
          >
            <div className="mb-3 text-blue-600">{item.icon}</div>
            <div className="text-sm font-semibold">{item.title}</div>
            <p className="mt-2 text-xs text-slate-500">{item.prompt}</p>
          </button>
        ))}
      </div>
    </div>
  );
}
