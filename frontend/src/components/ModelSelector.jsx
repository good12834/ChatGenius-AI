
import { ChevronDown, Cpu, Check } from "lucide-react"
import { useState } from "react"
import { aiModels } from "../data/models"

export default function ModelSelector({ model, models = aiModels, onChange }) {
  const [open, setOpen] = useState(false)
  const availableModels = models.length > 0 ? models : aiModels
  const activeKey = model?.model_key || model?.id

  return (
    <div className="relative">
      <button
        onClick={() => setOpen(!open)}
        className="flex items-center gap-2 rounded-xl border border-white/10 bg-white/5 px-3 py-2 text-sm hover:bg-white/10"
      >
        <Cpu size={16} className="text-violet-400" />
        <span>{model?.name || "Select model"}</span>
        <ChevronDown size={15} />
      </button>

      {open && (
        <>
          <button
            className="fixed inset-0 z-20 cursor-default"
            aria-label="Close model selector"
            onClick={() => setOpen(false)}
          />

          <div className="absolute right-0 top-12 z-30 w-72 rounded-xl border border-white/10 bg-[#1b1b27] p-2 shadow-2xl">
            <p className="px-3 py-2 text-xs text-gray-500">
              SELECT AI MODEL
            </p>

            {availableModels.map((item) => {
              const itemKey = item.model_key || item.id
              return (
                <button
                  key={itemKey}
                  onClick={() => {
                    onChange(item)
                    setOpen(false)
                  }}
                  className="flex w-full items-center justify-between rounded-lg p-3 text-left hover:bg-white/10"
                >
                  <div>
                    <p className="text-sm font-semibold">{item.name}</p>
                    <p className="mt-1 text-xs text-gray-500">
                      {item.description}
                    </p>
                  </div>

                  {activeKey === itemKey && (
                    <Check size={17} className="text-violet-400" />
                  )}
                </button>
              )
            })}
          </div>
        </>
      )}
    </div>
  )
}
