import { MaterialCategory, UploadedFileMeta } from '../types/agent';
import { sanitizeFileName } from '../utils/sanitize';
import { fileBlobStorage } from './persistenceService';

export const MAX_UPLOAD_BYTES = 25 * 1024 * 1024;

export async function attachFileToStorage(params: {
  file: File;
  userId: string;
  conversationId: string;
  category: MaterialCategory;
  order: number;
}): Promise<{ meta: UploadedFileMeta; previewUrl: string | null }> {
  const safeName = sanitizeFileName(params.file.name);
  const attachmentId = `att_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;

  const saved = await fileBlobStorage.saveBlob(
    attachmentId,
    params.userId,
    params.file,
    params.conversationId
  );

  const previewUrl =
    typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function'
      ? URL.createObjectURL(params.file)
      : null;

  const meta: UploadedFileMeta = {
    id: attachmentId,
    attachmentId,
    name: safeName,
    mimeType: params.file.type || 'application/octet-stream',
    size: params.file.size,
    category: params.category,
    order: params.order,
    status: saved ? 'ready' : 'error',
    createdAt: new Date().toISOString(),
  };

  return { meta, previewUrl };
}

export async function reattachMissingFile(params: {
  existingMeta: UploadedFileMeta;
  replacementFile: File;
  userId: string;
  conversationId: string;
}): Promise<{ meta: UploadedFileMeta; previewUrl: string | null }> {
  const saved = await fileBlobStorage.saveBlob(
    params.existingMeta.attachmentId,
    params.userId,
    params.replacementFile,
    params.conversationId
  );

  const previewUrl =
    typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function'
      ? URL.createObjectURL(params.replacementFile)
      : null;

  return {
    meta: {
      ...params.existingMeta,
      name: sanitizeFileName(params.replacementFile.name),
      mimeType: params.replacementFile.type || params.existingMeta.mimeType,
      size: params.replacementFile.size,
      status: saved ? 'ready' : 'error',
    },
    previewUrl,
  };
}