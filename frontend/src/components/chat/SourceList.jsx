export default function SourceList({ sources = [] }) {
  if (!sources.length) return null;

  return (
    <div className="mt-4 border-t border-gray-700 pt-3">
      <h4 className="mb-2 text-sm font-semibold">
        Sources
      </h4>

      <div className="space-y-2">
        {sources.map((source, index) => (
          <a
            key={source.url || index}
            href={source.url}
            target="_blank"
            rel="noopener noreferrer"
            className="block rounded-lg bg-gray-800 p-3
              text-sm hover:bg-gray-700"
          >
            <span className="font-medium text-blue-400">
              {source.title || `Source ${index + 1}`}
            </span>

            {source.url && (
              <p className="mt-1 break-all text-xs
                text-gray-400">
                {source.url}
              </p>
            )}
          </a>
        ))}
      </div>
    </div>
  );
}