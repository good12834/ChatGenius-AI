import { useRef } from "react";
import { Paperclip, Loader2 } from "lucide-react";

export default function FileUpload({ onFileSelect, uploading = false, disabled = false }) {
  const inputRef = useRef(null);

  const handleChange = async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    await onFileSelect(file);
    event.target.value = "";
  };

  return (
    <>
      <input
        ref={inputRef}
        type="file"
        accept=".pdf,.txt,.md,.csv,.docx,.png,.jpg,.jpeg,.webp"
        className="hidden"
        onChange={handleChange}
      />
      <button
        type="button"
        disabled={disabled || uploading}
        onClick={() => inputRef.current?.click()}
        title="Attach document or image"
        aria-label="Attach document or image"
        className="rounded-xl p-2.5 text-slate-500 hover:bg-slate-100 hover:text-slate-900 disabled:opacity-40 dark:hover:bg-slate-800 dark:hover:text-white"
      >
        {uploading ? (
          <Loader2 size={18} className="animate-spin text-blue-500" />
        ) : (
          <Paperclip size={18} />
        )}
      </button>
    </>
  );
}
