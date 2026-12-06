import { useState } from "react";
import { uploadFile } from "../services/uploadApi";

export default function useFileUpload() {
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState("");

  const upload = async (file, conversationId = null) => {
    if (!file) return null;

    setUploading(true);
    setUploadError("");

    try {
      return await uploadFile(file, conversationId);
    } catch (err) {
      setUploadError(
        err.response?.data?.message || "File upload failed"
      );
      return null;
    } finally {
      setUploading(false);
    }
  };

  return { uploading, uploadError, upload };
}
