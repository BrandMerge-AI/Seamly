export const ALLOWED_MIME_TYPES = [
  'image/png',
  'image/jpeg',
  'image/webp',
  'image/svg+xml',
  'application/pdf',
  'video/mp4',
  'video/quicktime',
];

export const MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024; // 50 MB / fișier
export const MAX_TOTAL_SIZE_BYTES = 200 * 1024 * 1024; // 200 MB / conversație

export function validateFileUpload(
  file: Pick<File, 'name' | 'size' | 'type'>,
  existing: Array<{ size: number }>
): { valid: boolean; error?: string } {
  if (!ALLOWED_MIME_TYPES.includes(file.type)) {
    return {
      valid: false,
      error: `Format neacceptat (${file.type || 'necunoscut'}). Folosește PNG, JPG, WEBP, SVG, PDF, MP4 sau MOV.`,
    };
  }
  if (file.size > MAX_FILE_SIZE_BYTES) {
    return { valid: false, error: 'Fișierul depășește limita de 50 MB.' };
  }
  const currentTotal = existing.reduce((acc, item) => acc + item.size, 0);
  if (currentTotal + file.size > MAX_TOTAL_SIZE_BYTES) {
    return { valid: false, error: 'Limita totală de 200 MB per conversație ar fi depășită.' };
  }
  return { valid: true };
}

export function parseMmSsToSeconds(value: string): number | null {
  const match = /^(\d{1,2}):([0-5]\d)$/.exec(value.trim());
  if (!match) return null;
  return Number(match[1]) * 60 + Number(match[2]);
}

/** Validates an "mm:ss" → "mm:ss" interval for the Momente tab. */
export function validateInterval(start: string, end: string): string | null {
  const s = parseMmSsToSeconds(start);
  const e = parseMmSsToSeconds(end);
  if (s === null || e === null) return 'Folosește formatul mm:ss (ex. 00:12).';
  if (e <= s) return 'Sfârșitul trebuie să fie după început.';
  return null;
}
