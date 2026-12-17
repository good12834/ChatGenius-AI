export default function ToolResult({ result }) {
  if (!result) return null;

  const payload =
    result && typeof result === "object"
      ? result
      : { value: result };

  return (
    <div className="my-3 rounded-xl border border-gray-200 p-4 dark:border-gray-700 dark:bg-gray-900/50">
      <p className="mb-2 text-sm font-semibold text-gray-900 dark:text-gray-100">
        Tool result
      </p>
      <pre
        className="overflow-x-auto whitespace-pre-wrap break-words text-sm text-gray-700 dark:text-gray-300"
      >
        {JSON.stringify(payload, null, 2)}
      </pre>
    </div>
  );
}
