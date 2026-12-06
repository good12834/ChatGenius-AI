import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowLeft,
  FileText,
  Trash2,
  MessageSquareText,
  Loader2,
} from "lucide-react";
import FileUpload from "../components/chat/FileUpload";
import ConfirmDialog from "../components/common/ConfirmDialog";
import LoadingSpinner from "../components/common/LoadingSpinner";
import useFileUpload from "../hooks/useFileUpload";
import {
  getUploads,
  deleteUpload,
  askDocument,
} from "../services/uploadApi";

function formatSize(bytes) {
  if (!bytes && bytes !== 0) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function Documents() {
  const [files, setFiles] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const { uploading, uploadError, upload } = useFileUpload();

  const [askingFile, setAskingFile] = useState(null);
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState(null);
  const [asking, setAsking] = useState(false);
  const [askError, setAskError] = useState("");

  const [pendingDelete, setPendingDelete] = useState(null);

  useEffect(() => {
    let active = true;

    getUploads()
      .then((data) => {
        if (active) setFiles(data);
      })
      .catch((err) => {
        if (active) {
          setError(err.response?.data?.message || "Could not load documents");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  const handleUpload = async (file) => {
    const uploaded = await upload(file);
    if (uploaded) {
      setFiles((previous) => [uploaded, ...previous]);
    }
  };

  const confirmDelete = async () => {
    if (!pendingDelete) return;
    const fileId = pendingDelete.id;
    setPendingDelete(null);

    try {
      await deleteUpload(fileId);
      setFiles((previous) => previous.filter((file) => file.id !== fileId));
      if (askingFile?.id === fileId) {
        setAskingFile(null);
        setAnswer(null);
      }
    } catch (err) {
      setError(err.response?.data?.message || "Could not delete document");
    }
  };

  const openAsk = (file) => {
    setAskingFile(file);
    setQuestion("");
    setAnswer(null);
    setAskError("");
  };

  const submitQuestion = async (event) => {
    event.preventDefault();
    if (!askingFile || !question.trim() || asking) return;

    setAsking(true);
    setAskError("");
    setAnswer(null);

    try {
      setAnswer(await askDocument(askingFile.id, question.trim()));
    } catch (err) {
      setAskError(
        err.response?.data?.message || "Could not get an answer from this document"
      );
    } finally {
      setAsking(false);
    }
  };

  return (
    <div className="min-h-screen bg-white text-slate-900 dark:bg-slate-950 dark:text-white">
      <header className="flex items-center justify-between border-b border-slate-200 px-4 py-4 dark:border-slate-800">
        <div className="flex items-center gap-3">
          <Link
            to="/dashboard"
            className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
            title="Back to chat"
            aria-label="Back to chat"
          >
            <ArrowLeft size={19} />
          </Link>
          <h1 className="text-lg font-semibold">Documents</h1>
        </div>

        <FileUpload
          onFileSelect={handleUpload}
          uploading={uploading}
        />
      </header>

      <main className="mx-auto w-full max-w-4xl px-4 py-6">
        <p className="mb-4 text-sm text-slate-500">
          Upload PDF, TXT, MD, CSV, DOCX or image files, then ask questions
          about their content. Documents attached to a chat are also used as
          context automatically.
        </p>

        {(error || uploadError) && (
          <div
            role="alert"
            className="mb-4 rounded-lg bg-red-100 p-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-200"
          >
            {error || uploadError}
          </div>
        )}

        {loading ? (
          <LoadingSpinner label="Loading documents..." />
        ) : files.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-slate-300 p-10 text-center text-sm text-slate-500 dark:border-slate-700">
            No documents uploaded yet. Use the paperclip button above.
          </div>
        ) : (
          <ul className="space-y-2">
            {files.map((file) => (
              <li
                key={file.id}
                className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-900"
              >
                <FileText size={18} className="shrink-0 text-blue-500" />

                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium">
                    {file.original_filename}
                  </p>
                  <p className="text-xs text-slate-500">
                    {formatSize(file.size_bytes)} · {file.status} ·{" "}
                    {file.chunk_count} chunk
                    {file.chunk_count === 1 ? "" : "s"}
                  </p>
                </div>

                <button
                  type="button"
                  onClick={() => openAsk(file)}
                  className="flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-700"
                >
                  <MessageSquareText size={14} />
                  Ask
                </button>

                <button
                  type="button"
                  onClick={() => setPendingDelete(file)}
                  title="Delete document"
                  aria-label={`Delete ${file.original_filename}`}
                  className="rounded-lg p-1.5 text-slate-500 hover:bg-red-500/10 hover:text-red-500"
                >
                  <Trash2 size={15} />
                </button>
              </li>
            ))}
          </ul>
        )}

        {askingFile && (
          <section className="mt-6 rounded-2xl border border-slate-200 p-4 dark:border-slate-800">
            <div className="mb-3 flex items-center justify-between gap-3">
              <h2 className="truncate text-sm font-semibold">
                Ask about “{askingFile.original_filename}”
              </h2>
              <button
                type="button"
                onClick={() => setAskingFile(null)}
                className="text-xs text-slate-500 hover:text-slate-800 dark:hover:text-slate-200"
              >
                Close
              </button>
            </div>

            <form onSubmit={submitQuestion} className="flex gap-2">
              <input
                value={question}
                onChange={(event) => setQuestion(event.target.value)}
                placeholder="e.g. Summarize the key points"
                disabled={asking}
                className="flex-1 rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-900"
              />
              <button
                type="submit"
                disabled={!question.trim() || asking}
                className="flex items-center gap-1.5 rounded-xl bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-40"
              >
                {asking && <Loader2 size={15} className="animate-spin" />}
                Ask
              </button>
            </form>

            {askError && (
              <p role="alert" className="mt-3 text-sm text-red-500">
                {askError}
              </p>
            )}

            {answer && (
              <div className="mt-4 rounded-xl bg-slate-50 p-4 text-sm dark:bg-slate-900">
                <p className="mb-2 whitespace-pre-wrap">{answer.answer}</p>
                <p className="text-xs text-slate-500">
                  Based on {answer.sources?.length || 0} excerpt
                  {answer.sources?.length === 1 ? "" : "s"} · {answer.model}
                </p>
              </div>
            )}
          </section>
        )}
      </main>

      <ConfirmDialog
        open={Boolean(pendingDelete)}
        title="Delete document"
        message={`Permanently delete "${pendingDelete?.original_filename || "this document"}" and its extracted text?`}
        confirmLabel="Delete"
        danger
        onConfirm={confirmDelete}
        onCancel={() => setPendingDelete(null)}
      />
    </div>
  );
}
