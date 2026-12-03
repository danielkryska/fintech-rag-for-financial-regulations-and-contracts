export const MAX_UPLOAD_BYTES = 50 * 1024 * 1024;

export function validatePdf(file: File): string | null {
  const name = file.name.toLowerCase();
  if (!name.endsWith(".pdf")) {
    return "Only PDF files are accepted.";
  }
  if (file.type !== "" && file.type !== "application/pdf") {
    return "Only PDF files are accepted.";
  }
  if (file.size <= 0) {
    return "The selected file is empty.";
  }
  if (file.size > MAX_UPLOAD_BYTES) {
    return "The file is larger than 50 MB.";
  }
  return null;
}
