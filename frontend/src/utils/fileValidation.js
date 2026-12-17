export const MAX_UPLOAD_SIZE = 10 * 1024 * 1024;

export const ALLOWED_UPLOAD_EXTENSIONS = [
  ".pdf",
  ".docx",
  ".txt",
  ".csv",
  ".png",
  ".jpg",
  ".jpeg",
  ".webp",
];

export function validateUploadFile(file) {
  if (!file) return "No file was selected";

  const name = file.name || "";
  const dot = name.lastIndexOf(".");
  const extension = dot === -1 ? "" : name.slice(dot).toLowerCase();

  if (!ALLOWED_UPLOAD_EXTENSIONS.includes(extension)) {
    return "Only PDF, DOCX, TXT, CSV, PNG, JPG, JPEG and WEBP files are allowed.";
  }

  if (file.size > MAX_UPLOAD_SIZE) {
    return "Maximum file size is 10 MB.";
  }

  if (file.size === 0) {
    return "This file is empty.";
  }

  return "";
}
