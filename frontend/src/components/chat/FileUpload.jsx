import { useRef, useState } from "react";
import { Paperclip, Loader2 } from "lucide-react";
import { validateUploadFile } from "../../utils/fileValidation";

export default function FileUpload({
  onFileSelect,
  onError,
  uploading = false,
  disabled = false,
}) {
  const inputRef = useRef(null);
  const [dragging, setDragging] = useState(false);

  const handleFile = async (file) => {
    if (!file) return;

    const validationError = validateUploadFile(file);
    if (validationError) {
      onError?.(validationError);
      return;
    }

    await onFileSelect(file);
  };

  const handleChange = async (event) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    await handleFile(file);
  };

  const handleDrop = async (event) => {
    event.preventDefault();
    setDragging(false);
    if (disabled || uploading) return;
    await handleFile(event.dataTransfer.files?.[0]);
  };

  return (
    <>
      <input
        ref={inputRef}
        type="file"
        accept=".pdf,.docx,.txt,.csv,.png,.jpg,.jpeg,.webp"
        className="hidden"
        onChange={handleChange}
      />
      <button
        type="button"
        disabled={disabled || uploading}
        onClick={() => inputRef.current?.click()}
        onDragOver={(event) => {
          event.preventDefault();
          if (!disabled && !uploading) setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={handleDrop}
        title="Attach a PDF, DOCX, TXT, CSV or image file"
        aria-label="Attach document"
        className={`rounded-xl p-2.5 text-slate-500 hover:bg-slate-100 hover:text-slate-900 disabled:opacity-40 dark:hover:bg-slate-800 dark:hover:text-white ${
          dragging
            ? "bg-blue-50 text-blue-600 ring-2 ring-blue-400 dark:bg-blue-950"
            : ""
        }`}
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
