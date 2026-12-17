import { useState, useCallback } from "react";
import { Eye, EyeOff, Loader2 } from "lucide-react";
import { toast } from "react-hot-toast";
import MemoryIndicator from "../memory/MemoryIndicator";
import { updateConversation } from "../../services/conversationService";

export default function ConversationMemoryToggle({
  conversationId,
  enabled = true,
  onChange,
}) {
  const [toggling, setToggling] = useState(false);

  const handleToggle = useCallback(async () => {
    if (!conversationId || toggling) return;

    const next = !enabled;
    setToggling(true);
    try {
      await updateConversation(conversationId, { memory_enabled: next });
      onChange?.(next);
      toast.success(next ? "Memory turned on." : "Memory turned off.");
    } catch (err) {
      toast.error(err.response?.data?.message || "Could not change memory setting.");
    } finally {
      setToggling(false);
    }
  }, [conversationId, enabled, toggling, onChange]);

  return (
    <div className="flex items-center gap-2">
      <MemoryIndicator enabled={enabled} label="Conversation memory" />
      <button
        type="button"
        onClick={handleToggle}
        disabled={toggling}
        title={
          enabled
            ? "Turn memory off for this conversation"
            : "Turn memory on for this conversation"
        }
        aria-label={
          enabled
            ? "Turn memory off for this conversation"
            : "Turn memory on for this conversation"
        }
        className={`rounded-lg p-1.5 transition-colors ${
          enabled
            ? "text-slate-500 hover:bg-red-500/10 hover:text-red-500"
            : "text-emerald-500 hover:bg-emerald-500/10 hover:text-emerald-600"
        }`}
      >
        {toggling ? (
          <Loader2 size={16} className="animate-spin" />
        ) : enabled ? (
          <EyeOff size={16} />
        ) : (
          <Eye size={16} />
        )}
      </button>
    </div>
  );
}
