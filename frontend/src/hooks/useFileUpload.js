import { useState } from "react";
import { uploadFile } from "../services/uploadApi";

export default function useFileUpload() {
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState(0);
  const [uploadError, setUploadError] = useState("");

  const upload = async (file, conversationId = null) => {
    if (!file) return null;

    setUploading(true);
    setProgress(0);
    setUploadError("");

    try {
      return await uploadFile(file, conversationId, setProgress);
    } catch (err) {
      setUploadError(
        err.response?.data?.message || "File upload failed"
      );
      return null;
    } finally {
      setUploading(false);
    }
  };

  return {
    uploading,
    progress,
    uploadError,
    upload,
    reportError: setUploadError,
    clearError: () => setUploadError(""),
  };
}
