
import { Menu, Sun, Moon } from "lucide-react"
import ModelSelector from "./ModelSelector"

export default function Header({
  model,
  models,
  onModelChange,
  theme,
  onToggleTheme,
  onOpenSidebar,
}) {
  return (
    <header className="flex h-16 items-center justify-between border-b border-white/10 px-4 md:px-6">
      <div className="flex items-center gap-3">
        <button
          onClick={onOpenSidebar}
          className="rounded-lg p-2 text-gray-400 hover:bg-white/10 lg:hidden"
          aria-label="Open sidebar"
        >
          <Menu size={21} />
        </button>

        <h2 className="font-semibold">AI Workspace</h2>
      </div>

      <div className="flex items-center gap-2">
        <ModelSelector
          model={model}
          models={models}
          onChange={onModelChange}
        />

        <button
          onClick={onToggleTheme}
          className="rounded-xl border border-white/10 p-2 text-gray-400 hover:bg-white/10"
          aria-label="Toggle theme"
          title="Toggle theme"
        >
          {theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
        </button>
      </div>
    </header>
  )
}
