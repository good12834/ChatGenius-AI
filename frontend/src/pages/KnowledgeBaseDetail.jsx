import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  ArrowLeft,
  FileText,
  Send,
  Square,
  LoaderCircle,
  Trash2,
  RefreshCw,
  Plus,
  MessageSquare,
  Sparkles,
} from "lucide-react";

import ConfirmDialog from "../components/common/ConfirmDialog";
import KnowledgeUploader from "../components/knowledge/KnowledgeUploader";
import DocumentSummary from "../components/intelligence/DocumentSummary";
import ExtractedInformation from "../components/intelligence/ExtractedInformation";
import DocumentComparison from "../components/intelligence/DocumentComparison";
import ReportGenerator from "../components/intelligence/ReportGenerator";
import KnowledgeAssistant from "../components/intelligence/KnowledgeAssistant";
import KnowledgeGraphPage from "./KnowledgeGraphPage";
import GraphSearchPanel from "../components/knowledge/GraphSearchPanel";
import GraphReasoningPanel from "../components/knowledge/GraphReasoningPanel";
import useKnowledgeChat from "../hooks/useKnowledgeChat";

import {
  getKnowledgeBase,
  addDocumentToKnowledgeBase,
  removeDocumentFromKnowledgeBase,
  getKnowledgeAnalytics,
} from "../services/knowledgeApi";
import { getUploadedFiles } from "../services/uploadApi";
import { processDocument } from "../services/documentApi";

export default function KnowledgeBaseDetail() {
  const { id } = useParams();

  const [collection, setCollection] = useState(null);
  const [documents, setDocuments] = useState([]);
  const [availableFiles, setAvailableFiles] = useState([]);
  const [selectedFileId, setSelectedFileId] = useState("");
  const [model, setModel] = useState("llama3.2");
  const [loading, setLoading] = useState(true);
  const [processingId, setProcessingId] = useState(null);
  const [error, setError] = useState("");
  const [analytics, setAnalytics] = useState(null);
  const [chatQuestion, setChatQuestion] = useState("");
  const [pendingDeleteSession, setPendingDeleteSession] = useState(null);
  const [selectedDocument, setSelectedDocument] = useState(null);

  const chat = useKnowledgeChat(id);

  useEffect(() => {
    let active = true;

    Promise.all([
      getKnowledgeBase(id),
      getUploadedFiles(),
      getKnowledgeAnalytics(id),
    ])
      .then(([result, uploads, stats]) => {
        if (!active) return;

        const collectionDocuments = result.documents || [];
        setCollection(result.knowledge_base);
        setDocuments(collectionDocuments);
        setAnalytics(stats);

        const existingIds = new Set(
          collectionDocuments.map((file) => file.id)
        );

        setAvailableFiles(
          (uploads || []).filter(
            (file) =>
              file.status === "ready" &&
              !existingIds.has(file.id) &&
              !file.knowledge_base_id
          )
        );
      })
      .catch((err) => {
        if (active) {
          setError(
            err.response?.data?.message ||
              "Could not load this knowledge base."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [id]);

  const loadData = async () => {
    try {
      const [result, uploads, stats] = await Promise.all([
        getKnowledgeBase(id),
        getUploadedFiles(),
        getKnowledgeAnalytics(id),
      ]);

      setError("");

      const collectionDocuments = result.documents || [];
      setCollection(result.knowledge_base);
      setDocuments(collectionDocuments);
      setAnalytics(stats);

      const existingIds = new Set(
        collectionDocuments.map((file) => file.id)
      );

      setAvailableFiles(
        (uploads || []).filter(
          (file) =>
            file.status === "ready" &&
            !existingIds.has(file.id) &&
            !file.knowledge_base_id
        )
      );
    } catch (err) {
      setError(
        err.response?.data?.message || "Could not load this knowledge base."
      );
    }
  };

  const handleAddDocument = async () => {
    if (!selectedFileId) return;

    try {
      setError("");

      await addDocumentToKnowledgeBase(id, Number(selectedFileId));

      setSelectedFileId("");
      await loadData();
    } catch (err) {
      setError(err.response?.data?.message || "Could not add document.");
    }
  };

  const handleRemoveDocument = async (fileId) => {
    try {
      setError("");
      await removeDocumentFromKnowledgeBase(id, fileId);
      if (selectedDocument?.id === fileId) {
        setSelectedDocument(null);
      }
      await loadData();
    } catch (err) {
      setError(err.response?.data?.message || "Could not remove document.");
    }
  };

  const handleProcess = async (file) => {
    try {
      setError("");
      setProcessingId(file.id);
      await processDocument(file.id);
      await loadData();
    } catch (err) {
      setError(
        err.response?.data?.message || "Document processing failed."
      );
    } finally {
      setProcessingId(null);
    }
  };

  const handleSendChat = async (event) => {
    event.preventDefault();

    if (!chatQuestion.trim() || chat.sending) return;

    const question = chatQuestion.trim();
    setChatQuestion("");

    await chat.sendMessage(question, model);

    getKnowledgeAnalytics(id).then(setAnalytics).catch(() => {});
  };

  const confirmDeleteSession = async () => {
    if (!pendingDeleteSession) return;
    const sessionId = pendingDeleteSession.id;
    setPendingDeleteSession(null);
    await chat.deleteSession(sessionId);
  };

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <LoaderCircle className="animate-spin" />
      </div>
    );
  }

  if (!collection) {
    return (
      <div className="p-8">
        <p className="mb-4">Knowledge base not found.</p>
        <Link to="/knowledge-bases" className="text-blue-600 hover:underline">
          Back to knowledge bases
        </Link>
      </div>
    );
  }

  return (
    <main className="min-h-screen bg-white p-4 text-slate-900 dark:bg-slate-950 dark:text-white md:p-8">
      <div className="mx-auto max-w-6xl space-y-6">
        <Link
          to="/knowledge-bases"
          className="inline-flex items-center gap-2 text-sm text-blue-600 hover:underline"
        >
          <ArrowLeft size={17} />
          Back to knowledge bases
        </Link>

        <header>
          <h1 className="text-2xl font-bold">{collection.name}</h1>
          <p className="mt-1 text-sm text-slate-500">
            {collection.description || "No description"}
          </p>
        </header>

        {analytics && (
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            {[
              ["Documents", analytics.document_count],
              ["Ready", analytics.ready_documents],
              ["Chunks", analytics.chunk_count],
              ["Questions", analytics.question_count],
            ].map(([label, value]) => (
              <div
                key={label}
                className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900"
              >
                <p className="text-sm text-slate-500">{label}</p>
                <p className="mt-2 text-2xl font-bold">{value}</p>
              </div>
            ))}
          </div>
        )}

        <section className="rounded-2xl border border-slate-200 bg-slate-50 p-5 dark:border-slate-800 dark:bg-slate-900">
          <h2 className="mb-4 font-semibold">Documents</h2>

          <div className="mb-4 flex flex-col gap-2 sm:flex-row">
            <select
              value={selectedFileId}
              onChange={(event) => setSelectedFileId(event.target.value)}
              className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-white px-3 py-3 dark:border-slate-700 dark:bg-slate-950"
            >
              <option value="">Choose an uploaded document</option>

              {availableFiles.map((file) => (
                <option key={file.id} value={file.id}>
                  {file.original_filename}
                </option>
              ))}
            </select>

            <button
              type="button"
              onClick={handleAddDocument}
              disabled={!selectedFileId}
              className="rounded-lg bg-blue-600 px-4 py-3 text-white disabled:opacity-50"
            >
              Add document
            </button>
          </div>

          <div className="space-y-3">
            {documents.map((file) => (
              <div
                key={file.id}
                className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-700 dark:bg-slate-950"
              >
                <div className="flex min-w-0 items-center gap-3">
                  <FileText className="shrink-0 text-blue-600" />

                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium">
                      {file.original_filename}
                    </p>
                    <p className="text-xs text-slate-500">
                      {file.status} · {file.chunk_count} chunk
                      {file.chunk_count === 1 ? "" : "s"}
                    </p>
                  </div>
                </div>

                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    onClick={() => setSelectedDocument(file)}
                    aria-label={`Analyze ${file.original_filename}`}
                    title="Analyze document"
                    className={`rounded-lg p-2 hover:bg-purple-50 hover:text-purple-600 dark:hover:bg-purple-950 ${
                      selectedDocument?.id === file.id
                        ? "bg-purple-100 text-purple-700 dark:bg-purple-950 dark:text-purple-300"
                        : "text-slate-500"
                    }`}
                  >
                    <Sparkles size={18} />
                  </button>

                  {file.status !== "processing" && (
                    <button
                      type="button"
                      onClick={() => handleProcess(file)}
                      disabled={processingId === file.id}
                      aria-label={`Reprocess ${file.original_filename}`}
                      title="Process / reprocess document"
                      className="rounded-lg p-2 text-slate-500 hover:bg-blue-50 hover:text-blue-600 disabled:opacity-40 dark:hover:bg-blue-950"
                    >
                      {processingId === file.id ? (
                        <LoaderCircle size={18} className="animate-spin" />
                      ) : (
                        <RefreshCw size={18} />
                      )}
                    </button>
                  )}

                  <button
                    type="button"
                    onClick={() => handleRemoveDocument(file.id)}
                    aria-label={`Remove ${file.original_filename}`}
                    title="Remove from collection"
                    className="rounded-lg p-2 text-slate-500 hover:bg-red-50 hover:text-red-600 dark:hover:bg-red-950"
                  >
                    <Trash2 size={18} />
                  </button>
                </div>
              </div>
            ))}

            {documents.length === 0 && (
              <p className="text-sm text-slate-500">
                No documents have been added yet.
              </p>
            )}
          </div>

          <div className="mt-4">
            <KnowledgeUploader
              collectionId={Number(id)}
              onComplete={() => {
                loadData();
                chat.loadSessions().catch(() => {});
              }}
            />
          </div>
        </section>

        <DocumentComparison documents={documents} />

        <ReportGenerator />

        <KnowledgeGraphPage
          knowledgeBaseId={Number(id)}
          documents={documents}
        />

        <section className="space-y-4 rounded-2xl border border-slate-200 bg-slate-50 p-5 dark:border-slate-800 dark:bg-slate-900">
          <div>
            <h2 className="text-xl font-bold">Intelligent Graph Search</h2>
            <p className="text-sm text-slate-500">
              Search entities and explore their document relationships.
            </p>
          </div>

          <GraphSearchPanel knowledgeBaseId={Number(id)} />
        </section>

        <section className="space-y-4 rounded-2xl border border-slate-200 bg-slate-50 p-5 dark:border-slate-800 dark:bg-slate-900">
          <div>
            <h2 className="text-xl font-bold">
              Multi-Document AI Reasoning
            </h2>
            <p className="text-sm text-slate-500">
              Ask questions that require connecting information across
              multiple documents.
            </p>
          </div>

          <GraphReasoningPanel knowledgeBaseId={Number(id)} />
        </section>

        <KnowledgeAssistant knowledgeBaseId={Number(id)} />

        {selectedDocument && (
          <section className="space-y-6">
            <div>
              <h2 className="text-2xl font-bold">
                {selectedDocument.original_filename}
              </h2>
              <p className="text-sm text-slate-500">
                Document Intelligence
              </p>
            </div>

            <DocumentSummary
              key={`summary-${selectedDocument.id}`}
              documentId={selectedDocument.id}
              onClose={() => setSelectedDocument(null)}
            />

            <ExtractedInformation
              key={`extraction-${selectedDocument.id}`}
              documentId={selectedDocument.id}
            />
          </section>
        )}

        <section className="rounded-2xl border border-slate-200 bg-slate-50 p-5 dark:border-slate-800 dark:bg-slate-900">
          <h2 className="mb-2 font-semibold">Chat with your documents</h2>

          <p className="mb-4 text-sm text-slate-500">
            Ask questions across every processed document in this collection.
            Answers stream in and are saved to this session.
          </p>

          <label
            htmlFor="knowledge-model"
            className="mb-2 block text-sm font-medium"
          >
            Ollama model
          </label>

          <input
            id="knowledge-model"
            value={model}
            onChange={(event) => setModel(event.target.value)}
            className="mb-4 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-950"
          />

          <div className="grid gap-5 lg:grid-cols-[250px_1fr]">
            <aside className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-950">
              <button
                type="button"
                onClick={() => chat.createSession()}
                className="mb-4 flex w-full items-center justify-center gap-2 rounded-lg bg-blue-600 px-3 py-2 text-white hover:bg-blue-700"
              >
                <Plus size={16} />
                New chat
              </button>

              {chat.sessions.length === 0 && (
                <p className="text-sm text-slate-500">
                  No chat sessions yet.
                </p>
              )}

              {chat.sessions.map((session) => (
                <div
                  key={session.id}
                  className={`mb-2 flex items-center gap-1 rounded-lg ${
                    chat.activeSessionId === session.id
                      ? "bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-200"
                      : "hover:bg-slate-100 dark:hover:bg-slate-800"
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => chat.openSession(session.id)}
                    className="min-w-0 flex-1 truncate p-3 text-left text-sm"
                    title={session.title}
                  >
                    {session.title}
                  </button>

                  <button
                    type="button"
                    onClick={() => setPendingDeleteSession(session)}
                    aria-label={`Delete session ${session.title}`}
                    title="Delete chat session"
                    className="mr-1 rounded p-1.5 text-slate-500 hover:bg-red-100 hover:text-red-600 dark:hover:bg-red-950"
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              ))}
            </aside>

            <div className="flex min-h-96 flex-col rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-950">
              <div className="mb-4 max-h-[450px] flex-1 space-y-4 overflow-y-auto">
                {chat.messages.length === 0 && (
                  <p className="flex items-center gap-2 text-sm text-slate-500">
                    <MessageSquare size={16} />
                    Ask your first question to start a conversation.
                  </p>
                )}

                {chat.messages.map((message) => (
                  <div
                    key={message.id}
                    className={`rounded-xl p-3 ${
                      message.role === "user"
                        ? "bg-blue-50 dark:bg-blue-950"
                        : "bg-slate-100 dark:bg-slate-800"
                    }`}
                  >
                    <p className="mb-1 text-xs font-semibold uppercase text-slate-500">
                      {message.role}
                    </p>

                    <p className="whitespace-pre-wrap text-sm">
                      {message.content}
                      {message.temporary && (
                        <span className="ml-1 animate-pulse">▍</span>
                      )}
                    </p>

                    {message.sources?.length > 0 && (
                      <div className="mt-3 border-t border-slate-300 pt-2 dark:border-slate-700">
                        <p className="mb-1 text-xs font-semibold">Sources</p>

                        {message.sources.map((source, index) => (
                          <details
                            key={`${source.file_id}-${source.chunk_index}-${index}`}
                            className="text-xs text-slate-500"
                          >
                            <summary className="cursor-pointer">
                              {source.filename}
                              {source.page_number
                                ? ` — Page ${source.page_number}`
                                : ""}
                              {typeof source.relevance === "number"
                                ? ` · relevance ${source.relevance.toFixed(2)}`
                                : ""}
                            </summary>

                            {source.excerpt && (
                              <p className="mt-1 whitespace-pre-wrap rounded bg-white p-2 dark:bg-slate-900">
                                {source.excerpt}
                              </p>
                            )}
                          </details>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>

              <form onSubmit={handleSendChat} className="flex gap-2">
                <input
                  value={chatQuestion}
                  onChange={(event) => setChatQuestion(event.target.value)}
                  placeholder="Ask your knowledge base..."
                  className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-transparent px-3 py-3 dark:border-slate-700"
                />

                <button
                  type="submit"
                  disabled={chat.sending || !chatQuestion.trim()}
                  aria-label="Send knowledge question"
                  className="rounded-lg bg-blue-600 px-4 text-white disabled:opacity-50"
                >
                  {chat.sending ? (
                    <LoaderCircle className="animate-spin" />
                  ) : (
                    <Send />
                  )}
                </button>

                {chat.sending && (
                  <button
                    type="button"
                    onClick={chat.stopGeneration}
                    aria-label="Stop knowledge answer"
                    className="rounded-lg bg-red-600 px-3 text-white"
                  >
                    <Square size={16} />
                  </button>
                )}
              </form>

              {chat.error && (
                <p role="alert" className="mt-3 text-sm text-red-600">
                  {chat.error}
                </p>
              )}
            </div>
          </div>
        </section>

        {error && (
          <p
            role="alert"
            className="rounded-lg bg-red-50 p-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300"
          >
            {error}
          </p>
        )}
      </div>

      <ConfirmDialog
        open={Boolean(pendingDeleteSession)}
        title="Delete chat session"
        message={`Delete "${pendingDeleteSession?.title || "this chat"}" and all of its messages?`}
        confirmLabel="Delete"
        danger
        onConfirm={confirmDeleteSession}
        onCancel={() => setPendingDeleteSession(null)}
      />
    </main>
  );
}
