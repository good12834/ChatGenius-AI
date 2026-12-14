import { useRef, useState } from "react";
import { Upload, FileText, LoaderCircle } from "lucide-react";

import { uploadFile } from "../../services/uploadApi";
import { processDocument } from "../../services/documentApi";
import { addDocumentToKnowledgeBase } from "../../services/knowledgeApi";
import { validateUploadFile } from "../../utils/fileValidation";

export default function KnowledgeUploader({ collectionId, onComplete }) {
  const inputRef = useRef(null);

  const [files, setFiles] = useState([]);
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);

  const handleFiles = (selectedFiles) => {
    const queued = [];

    for (const file of selectedFiles) {
      const validationError = validateUploadFile(file);

      if (validationError) {
        queued.push({
          file: null,
          name: file.name,
          status: "Failed",
          error: validationError,
        });
        continue;
      }

      queued.push({
        file,
        name: file.name,
        status: "Waiting",
        error: "",
      });
    }

    setFiles((previous) => [...previous, ...queued]);
  };

  const updateFile = (index, changes) => {
    setFiles((previous) =>
      previous.map((item, i) =>
        i === index ? { ...item, ...changes } : item
      )
    );
  };

  const processQueue = async () => {
    if (busy) return;

    setBusy(true);

    try {
      for (let index = 0; index < files.length; index++) {
        const item = files[index];

        if (!item.file || item.status !== "Waiting") continue;

        try {
          updateFile(index, { status: "Uploading", error: "" });

          const uploaded = await uploadFile(item.file, null);

          updateFile(index, { status: "Processing" });

          await processDocument(uploaded.id);

          await addDocumentToKnowledgeBase(collectionId, uploaded.id);

          updateFile(index, { status: "Ready" });
        } catch (error) {
          updateFile(index, {
            status: "Failed",
            error:
              error.response?.data?.message ||
              error.message ||
              "Upload failed.",
          });
        }
      }

      await onComplete?.();
    } finally {
      setBusy(false);
    }
  };

  const waitingCount = files.filter(
    (item) => item.status === "Waiting"
  ).length;

  return (
    <div className="space-y-4 rounded-2xl border border-slate-200 bg-slate-50 p-5 dark:border-slate-800 dark:bg-slate-900">
      <button
        type="button"
        onClick={() => inputRef.current?.click()}
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          handleFiles(event.dataTransfer.files);
        }}
        className={`flex w-full flex-col items-center justify-center rounded-xl border-2 border-dashed p-8 text-center transition ${
          dragging
            ? "border-blue-500 bg-blue-50 dark:bg-blue-950"
            : "border-slate-300 dark:border-slate-700"
        }`}
      >
        <Upload size={32} className="mb-3 text-blue-600" />

        <span className="font-semibold">Drag and drop documents here</span>

        <span className="mt-1 text-sm text-slate-500">
          Or click to select PDF, DOCX, TXT or CSV files
        </span>
      </button>

      <input
        ref={inputRef}
        type="file"
        multiple
        accept=".pdf,.docx,.txt,.csv"
        className="hidden"
        onChange={(event) => {
          handleFiles(event.target.files);
          event.target.value = "";
        }}
      />

      {files.map((item, index) => (
        <div
          key={`${item.name || item.error}-${index}`}
          className="flex items-center gap-3 rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-700 dark:bg-slate-950"
        >
          <FileText className="shrink-0 text-blue-600" />

          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-medium">
              {item.name || item.error}
            </p>

            <p className="text-xs text-slate-500">
              {item.status}
              {item.error ? ` — ${item.error}` : ""}
            </p>
          </div>

          {(item.status === "Uploading" ||
            item.status === "Processing") && (
            <LoaderCircle className="animate-spin" size={18} />
          )}
        </div>
      ))}

      <button
        type="button"
        onClick={processQueue}
        disabled={busy || waitingCount === 0}
        className="rounded-lg bg-blue-600 px-5 py-3 text-white hover:bg-blue-700 disabled:opacity-50"
      >
        {busy ? "Processing documents..." : "Upload and process all"}
      </button>
    </div>
  );
}
