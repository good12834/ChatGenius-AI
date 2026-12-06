
import {
  Code,
  BookOpen,
  Lightbulb,
  FileText,
} from "lucide-react"

const suggestions = [
  {
    icon: Code,
    title: "Write code",
    prompt: "Help me build a modern React application.",
  },
  {
    icon: BookOpen,
    title: "Learn something",
    prompt: "Teach me Python programming step by step.",
  },
  {
    icon: Lightbulb,
    title: "Generate ideas",
    prompt: "Give me five innovative AI project ideas.",
  },
  {
    icon: FileText,
    title: "Write content",
    prompt: "Help me write a professional project README.",
  },
]

export default function PromptSuggestions({ onSelect }) {
  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
      {suggestions.map((item) => {
        const Icon = item.icon

        return (
          <button
            key={item.title}
            onClick={() => onSelect(item.prompt)}
            className="rounded-xl border border-white/10 bg-white/5 p-4 text-left transition hover:border-violet-500/50 hover:bg-violet-500/10"
          >
            <Icon size={20} className="mb-3 text-violet-400" />

            <p className="text-sm font-semibold">
              {item.title}
            </p>

            <p className="mt-1 text-xs leading-5 text-gray-500">
              {item.prompt}
            </p>
          </button>
        )
      })}
    </div>
  )
}
