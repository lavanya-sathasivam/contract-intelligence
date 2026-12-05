export function validateDocumentFile(file: File): string | null {
  if (!file.name.trim()) {
    return "Choose a file with a valid filename.";
  }
  if (file.size === 0) {
    return "This file is empty. Choose a non-empty PDF or DOCX document.";
  }
  const extension = file.name.toLowerCase().split(".").pop();
  if (extension !== "pdf" && extension !== "docx") {
    return "Choose a PDF or DOCX file.";
  }
  return null;
}

export function formatFileSize(size: number): string {
  if (size < 1024) return `${size} bytes`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}
