import { useState } from "react";
import { Send, Square, X, FileText } from "lucide-react";
import FileUpload from "./FileUpload";
import VoiceInput from "./VoiceInput";
import useFileUpload from "../../hooks/useFileUpload";

export default function ChatInput({
  onSend,
  onStop,
  sending,
  conversationId = null,
}) {
  const [value, setValue] = useState("");
  const [pendingFiles, setPendingFiles] = useState([]);
  const { uploading, uploadError, upload } = useFileUpload();

  const submit = (event) => {
    event.preventDefault();
    if (!value.trim() || sending || uploading) return;

    onSend(
      value,
      pendingFiles.map((file) => file.id)
    );
    setValue("");
    setPendingFiles([]);
  };

  const handleKeyDown = (event) => {
    if (
      event.key === "Enter" &&
      !event.shiftKey &&
      !event.nativeEvent.isComposing
    ) {
      event.preventDefault();
      submit(event);
    }
  };

  const handleFileSelect = async (file) => {
    const uploaded = await upload(file, conversationId);
    if (!uploaded) return;

    setPendingFiles((previous) => {
      if (previous.some((item) => item.id === uploaded.id)) return previous;
      return [uploaded, ...previous];
    });
  };

  const removePendingFile = (fileId) => {
    setPendingFiles((previous) =>
      previous.filter((file) => file.id !== fileId)
    );
  };

  const handleTranscript = (transcript) => {
    if (!transcript) return;
    setValue((previous) =>
      previous ? `${previous} ${transcript}` : transcript
    );
  };

  return (
    <form onSubmit={submit} className="mx-auto w-full max-w-4xl px-4 pb-5">
      {(pendingFiles.length > 0 || uploadError) && (
        <div className="mb-2 flex flex-wrap items-center gap-2">
          {pendingFiles.map((file) => (
            <span
              key={file.id}
              className="flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-xs text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
            >
              <FileText size={13} />
              <span className="max-w-48 truncate">{file.original_filename}</span>
              <button
                type="button"
                onClick={() => removePendingFile(file.id)}
                title="Remove attachment"
                aria-label={`Remove ${file.original_filename}`}
                className="rounded p-0.5 hover:bg-slate-200 dark:hover:bg-slate-700"
              >
                <X size={12} />
              </button>
            </span>
          ))}

          {uploadError && (
            <span role="alert" className="text-xs text-red-500">
              {uploadError}
            </span>
          )}
        </div>
      )}

      <div className="flex items-end gap-2 rounded-2xl border border-slate-300 bg-white p-2.5 shadow-sm dark:border-slate-700 dark:bg-slate-900">
        <div className="flex items-center gap-1">
          <FileUpload
            onFileSelect={handleFileSelect}
            uploading={uploading}
            disabled={sending}
          />
          <VoiceInput
            onTranscript={handleTranscript}
            disabled={sending}
          />
        </div>

        <textarea
          value={value}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="Message ChatGenius AI..."
          rows={1}
          disabled={sending}
          className="max-h-40 min-h-10 flex-1 resize-y bg-transparent px-2 py-2 text-sm text-slate-900 outline-none placeholder:text-slate-400 dark:text-white"
        />

        {sending ? (
          <button
            type="button"
            onClick={onStop}
            title="Stop generating"
            aria-label="Stop generating"
            className="rounded-xl bg-red-500 p-3 text-white hover:bg-red-600"
          >
            <Square size={17} />
          </button>
        ) : (
          <button
            type="submit"
            disabled={!value.trim() || uploading}
            title="Send message"
            aria-label="Send message"
            className="rounded-xl bg-blue-600 p-3 text-white hover:bg-blue-700 disabled:opacity-40"
          >
            <Send size={17} />
          </button>
        )}
      </div>

      <p className="mt-2 text-center text-xs text-slate-500">
        ChatGenius AI can make mistakes. Verify important information.
      </p>
    </form>
  );
}
