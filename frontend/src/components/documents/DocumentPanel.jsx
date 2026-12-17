import { useMemo, useState } from "react";
import { Layers } from "lucide-react";
import DocumentPreview from "./DocumentPreview";
import DocumentQuestion from "./DocumentQuestion";

const IMAGE_EXTENSIONS = new Set([".png", ".jpg", ".jpeg", ".webp"]);

export default function DocumentPanel({ files = [], conversationId = null }) {
  const [selectedIds, setSelectedIds] = useState([]);

  const queryableFiles = useMemo(
    () =>
      files.filter((file) => {
        const ext = (file.file_extension || "").toLowerCase();
        return IMAGE_EXTENSIONS.has(ext) || file.status === "ready";
      }),
    [files]
  );

  const selectedFiles = useMemo(
    () => queryableFiles.filter((file) => selectedIds.includes(file.id)),
    [queryableFiles, selectedIds]
  );

  const toggleFile = (fileId) => {
    setSelectedIds((prev) =>
      prev.includes(fileId)
        ? prev.filter((id) => id !== fileId)
        : [...prev, fileId]
    );
  };

  if (!queryableFiles.length) return null;

  return (
    <section className="mt-8 rounded-2xl border border-slate-200 bg-slate-50 p-5 dark:border-slate-800 dark:bg-slate-900/60">
      <div className="mb-3 flex items-center gap-2">
        <Layers size={18} className="text-blue-500" />
        <h2 className="text-base font-semibold">
          Multi-Document &amp; Image Intelligence
        </h2>
      </div>
      <p className="mb-4 text-xs text-slate-500">
        Select one or more processed documents or uploaded images to compare,
        extract insights, or ask multimodal questions with page citations.
      </p>

      <div className="mb-4 flex flex-wrap gap-2">
        {queryableFiles.map((file) => {
          const checked = selectedIds.includes(file.id);
          return (
            <label
              key={file.id}
              className={`inline-flex cursor-pointer items-center gap-2 rounded-xl border px-3 py-1.5 text-xs font-medium transition ${
                checked
                  ? "border-blue-500 bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-200"
                  : "border-slate-200 bg-white text-slate-700 hover:border-slate-300 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300"
              }`}
            >
              <input
                type="checkbox"
                checked={checked}
                onChange={() => toggleFile(file.id)}
                className="accent-blue-600"
              />
              <span className="max-w-[180px] truncate">
                {file.original_filename}
              </span>
            </label>
          );
        })}
      </div>

      {selectedFiles.length > 0 && (
        <div className="mb-4 grid grid-cols-1 gap-2 sm:grid-cols-2">
          {selectedFiles.map((file) => (
            <DocumentPreview key={file.id} file={file} />
          ))}
        </div>
      )}

      <DocumentQuestion
        conversationId={conversationId}
        attachmentIds={selectedIds}
      />
    </section>
  );
}
