import { useEffect, useState } from "react";
import { FileText, Image as ImageIcon } from "lucide-react";
import { fetchFilePreviewBlob } from "../../services/fileIntelligenceService";

const IMAGE_EXTENSIONS = new Set([".png", ".jpg", ".jpeg", ".webp"]);

export default function DocumentPreview({ file }) {
  const [imageUrl, setImageUrl] = useState(null);

  const isImage = IMAGE_EXTENSIONS.has(
    (file?.file_extension || "").toLowerCase()
  );

  useEffect(() => {
    if (!file || !isImage) {
      return;
    }

    let active = true;
    let objectUrl = null;

    fetchFilePreviewBlob(file.id)
      .then((blob) => {
        if (!active) return;
        objectUrl = URL.createObjectURL(blob);
        setImageUrl(objectUrl);
      })
      .catch(() => {
        if (active) setImageUrl(null);
      });

    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [file, isImage]);

  if (!file) return null;

  const displayImageUrl = isImage ? imageUrl : null;

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-700 dark:bg-slate-900">
      <div className="flex items-center gap-2">
        {isImage ? (
          <ImageIcon size={16} className="shrink-0 text-emerald-500" />
        ) : (
          <FileText size={16} className="shrink-0 text-blue-500" />
        )}
        <span className="truncate text-xs font-medium">
          {file.original_filename}
        </span>
        <span className="ml-auto rounded bg-slate-100 px-1.5 py-0.5 text-[10px] uppercase text-slate-600 dark:bg-slate-800 dark:text-slate-300">
          {file.status}
        </span>
      </div>

      {displayImageUrl && (
        <img
          src={displayImageUrl}
          alt={file.original_filename}
          className="mt-2 max-h-40 w-full rounded-lg object-contain bg-slate-100 dark:bg-slate-950"
        />
      )}
    </div>
  );
}
