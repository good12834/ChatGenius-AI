const LINE_STYLES = (line) => {
  if (line.startsWith("+++") || line.startsWith("---")) {
    return "text-gray-400";
  }
  if (line.startsWith("@@")) {
    return "text-violet-300 bg-violet-500/10";
  }
  if (line.startsWith("+")) {
    return "text-emerald-300 bg-emerald-500/10";
  }
  if (line.startsWith("-")) {
    return "text-red-300 bg-red-500/10";
  }
  return "text-gray-400";
};

function splitBlocks(diff) {
  const blocks = [];
  let current = null;

  for (const line of (diff || "").split("\n")) {
    if (line.startsWith("--- ")) {
      current = { file: line.slice(4).replace(/^a\//, ""), lines: [] };
      blocks.push(current);
      continue;
    }
    if (line.startsWith("+++ ")) continue;
    if (current) current.lines.push(line);
  }

  return blocks;
}

export default function PatchDiffViewer({ diff = "" }) {
  const blocks = splitBlocks(diff);

  if (!blocks.length) {
    return (
      <pre className="max-h-96 overflow-auto rounded-xl bg-gray-950 p-3 text-xs text-gray-400">
        {diff || "No diff available."}
      </pre>
    );
  }

  return (
    <div className="space-y-3">
      {blocks.map((block) => {
        const added = block.lines.filter(
          (line) => line.startsWith("+")
        ).length;
        const removed = block.lines.filter(
          (line) => line.startsWith("-")
        ).length;

        return (
          <div
            key={block.file}
            className="overflow-hidden rounded-xl border border-gray-700"
          >
            <div className="flex items-center justify-between bg-gray-800 px-3 py-1.5 text-xs">
              <span className="font-mono text-gray-200">{block.file}</span>
              <span className="space-x-2">
                <span className="text-emerald-300">+{added}</span>
                <span className="text-red-300">−{removed}</span>
              </span>
            </div>

            <pre className="max-h-80 overflow-auto bg-gray-950 p-2 text-[11px] leading-5">
              {block.lines.map((line, index) => (
                <div
                  key={index}
                  className={`whitespace-pre-wrap px-1 ${LINE_STYLES(
                    line
                  )}`}
                >
                  {line || " "}
                </div>
              ))}
            </pre>
          </div>
        );
      })}
    </div>
  );
}
