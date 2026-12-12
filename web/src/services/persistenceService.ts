import { z } from 'zod';
import { MaterialsDrawerState } from '../types/agent';

export const STORAGE_PREFIX = 'seamly_agent';
export const STORAGE_VERSION = 1;
const MEMORY_FALLBACK_KEY = '__seamly_memory_fallback__';

export type StorageKind = 'conversations' | 'context' | 'draft';

export interface PersistenceNotice {
  type: 'quota_exceeded' | 'corrupt_recovered' | 'storage_unavailable';
  message: string;
}

export interface FileBlobStorageContract {
  saveBlob(
    attachmentId: string,
    userId: string,
    blob: Blob,
    conversationId?: string
  ): Promise<boolean>;
  getBlob(attachmentId: string, userId?: string): Promise<Blob | null>;
  deleteBlob(attachmentId: string, userId?: string): Promise<void>;
  deleteBlobsForConversation(conversationId: string, userId?: string): Promise<void>;
  clearUserBlobs(userId: string): Promise<void>;
}

const MessageSchema = z
  .object({
    id: z.string(),
    sender: z.enum(['user', 'agent']),
    content: z.string(),
    timestamp: z.string(),
    status: z.enum(['sending', 'streaming', 'done', 'stopped', 'error']).optional(),
    errorCode: z
      .enum([
        'NETWORK_OFFLINE',
        'TIMEOUT',
        'RATE_LIMIT',
        'SERVER_ERROR',
        'INTERRUPTED',
        'VALIDATION_ERROR',
      ])
      .optional(),
    errorMessage: z.string().optional(),
    retryCount: z.number().optional(),
    feedback: z.enum(['up', 'down']).nullable().optional(),
  })
  .passthrough();

const ConversationSchema = z
  .object({
    id: z.string(),
    title: z.string(),
    role: z.enum(['brand', 'creator']).default('brand'),
    createdAt: z.string().default(() => new Date().toISOString()),
    updatedAt: z.string().default(() => new Date().toISOString()),
    messages: z.array(MessageSchema).default([]),
  })
  .passthrough();

const ConversationsArraySchema = z.array(ConversationSchema);

const MaterialsSchema = z
  .object({
    activeTab: z.enum(['files', 'look', 'items', 'schedule']).default('files'),
    activeCategory: z.enum(['files', 'look', 'items', 'schedule']).default('files'),
    lookPreferences: z
      .object({
        visualStyle: z.string().default(''),
        paletteNotes: z.string().default(''),
        references: z.array(z.string()).default([]),
      })
      .default({ visualStyle: '', paletteNotes: '', references: [] }),
    physicalItems: z
      .array(
        z
          .object({
            id: z.string(),
            name: z.string(),
            notes: z.string().optional(),
            quantity: z.number().optional(),
          })
          .passthrough()
      )
      .default([]),
    timeMarkers: z
      .array(
        z
          .object({
            id: z.string(),
            label: z.string(),
            datetime: z.string().optional(),
            notes: z.string().optional(),
          })
          .passthrough()
      )
      .default([]),
    publishingPreferences: z
      .object({
        channels: z.array(z.string()).default([]),
        cadence: z.string().optional(),
        notes: z.string().optional(),
      })
      .default({ channels: [] }),
    files: z
      .array(
        z
          .object({
            id: z.string(),
            attachmentId: z.string(),
            name: z.string(),
            mimeType: z.string(),
            size: z.number(),
            category: z.enum(['files', 'look', 'items', 'schedule']),
            order: z.number(),
            status: z.enum(['ready', 'uploading', 'missing_blob', 'error']),
            createdAt: z.string(),
          })
          .passthrough()
      )
      .default([]),
    completionPercent: z.number().min(0).max(100).default(0),
  })
  .passthrough();

export function createDefaultMaterialsState(): MaterialsDrawerState {
  return {
    activeTab: 'files',
    activeCategory: 'files',
    lookPreferences: {
      visualStyle: '',
      paletteNotes: '',
      references: [],
    },
    physicalItems: [],
    timeMarkers: [],
    publishingPreferences: {
      channels: [],
    },
    files: [],
    completionPercent: 0,
  };
}

export function computeMaterialsCompletion(state: MaterialsDrawerState): number {
  let score = 0;
  if (state.files.length > 0) score += 25;
  if (
    state.lookPreferences.visualStyle.trim().length > 0 ||
    state.lookPreferences.references.length > 0
  ) {
    score += 25;
  }
  if (state.physicalItems.length > 0) score += 25;
  if (state.timeMarkers.length > 0 || state.publishingPreferences.channels.length > 0) {
    score += 25;
  }
  return score;
}

export function buildStorageKey(
  userId: string,
  kind: StorageKind,
  options?: { conversationId?: string }
): string {
  const safeUser = encodeURIComponent(userId || 'guest');
  if (kind === 'context' && options?.conversationId) {
    return `${STORAGE_PREFIX}:v${STORAGE_VERSION}:${safeUser}:context:${encodeURIComponent(
      options.conversationId
    )}`;
  }
  return `${STORAGE_PREFIX}:v${STORAGE_VERSION}:${safeUser}:${kind}`;
}

function getMemoryStore(): Map<string, string> {
  const g = globalThis as unknown as Record<string, unknown>;
  if (!g[MEMORY_FALLBACK_KEY]) {
    g[MEMORY_FALLBACK_KEY] = new Map<string, string>();
  }
  return g[MEMORY_FALLBACK_KEY] as Map<string, string>;
}

function canUseLocalStorage(): boolean {
  try {
    if (typeof window === 'undefined' || !window.localStorage) return false;
    const probeKey = `${STORAGE_PREFIX}__probe__`;
    window.localStorage.setItem(probeKey, '1');
    window.localStorage.removeItem(probeKey);
    return true;
  } catch {
    return false;
  }
}

function migratePayload(kind: StorageKind, rawObj: unknown): unknown {
  if (!rawObj || typeof rawObj !== 'object') return rawObj;
  const obj = rawObj as Record<string, unknown>;

  const version = typeof obj.version === 'number' ? obj.version : 0;
  const payload = 'data' in obj ? obj.data : obj;

  if (version < STORAGE_VERSION) {
    if (kind === 'conversations' && payload && typeof payload === 'object') {
      const pObj = payload as Record<string, unknown>;
      if (Array.isArray(pObj.items)) {
        return pObj.items;
      }
    }
  }
  return payload;
}

function validateByKind<T>(kind: StorageKind, data: unknown, fallback?: T): T | null {
  if (kind === 'conversations') {
    const parsed = ConversationsArraySchema.safeParse(data);
    if (parsed.success) return parsed.data as unknown as T;
    return fallback ?? null;
  }
  if (kind === 'context') {
    const parsed = MaterialsSchema.safeParse(data);
    if (parsed.success) return parsed.data as unknown as T;
    return fallback ?? null;
  }
  if (kind === 'draft') {
    if (typeof data === 'string') {
      return { default: data } as unknown as T;
    }
    if (data && typeof data === 'object' && !Array.isArray(data)) {
      const record: Record<string, string> = {};
      for (const [k, v] of Object.entries(data as Record<string, unknown>)) {
        if (typeof v === 'string') record[k] = v;
      }
      return record as unknown as T;
    }
    return fallback ?? null;
  }
  return fallback ?? null;
}

export interface PersistenceServiceContract {
  save<T>(
    userId: string,
    kind: StorageKind,
    data: T,
    options?: { conversationId?: string }
  ): boolean;
  load<T>(
    userId: string,
    kind: StorageKind,
    options?: { conversationId?: string; fallback?: T }
  ): T | null;
  clear(
    userId: string,
    scope: StorageKind | 'all',
    options?: { conversationId?: string }
  ): Promise<void>;
  subscribeNotices(listener: (notice: PersistenceNotice) => void): () => void;
  isMemoryFallback(): boolean;
}

export function createPersistenceService(
  blobStorage?: FileBlobStorageContract
): PersistenceServiceContract {
  const listeners = new Set<(notice: PersistenceNotice) => void>();
  let memoryFallbackActive = !canUseLocalStorage();

  const emitNotice = (notice: PersistenceNotice) => {
    listeners.forEach((fn) => fn(notice));
  };

  if (memoryFallbackActive) {
    emitNotice({
      type: 'storage_unavailable',
      message: 'Spațiul local este indisponibil; sesiunea rulează în memorie.',
    });
  }

  function save<T>(
    userId: string,
    kind: StorageKind,
    data: T,
    options?: { conversationId?: string }
  ): boolean {
    const key = buildStorageKey(userId, kind, options);
    const envelope = JSON.stringify({
      version: STORAGE_VERSION,
      savedAt: new Date().toISOString(),
      data,
    });

    if (!memoryFallbackActive && canUseLocalStorage()) {
      try {
        window.localStorage.setItem(key, envelope);
        return true;
      } catch (err) {
        const isQuota =
          (err instanceof DOMException &&
            (err.name === 'QuotaExceededError' || err.code === 22 || err.code === 1014)) ||
          (err instanceof Error && err.name === 'QuotaExceededError');

        if (isQuota) {
          emitNotice({
            type: 'quota_exceeded',
            message: 'Spațiul local este plin',
          });
          return false;
        }

        memoryFallbackActive = true;
        emitNotice({
          type: 'storage_unavailable',
          message: 'Spațiul local este indisponibil; sesiunea rulează în memorie.',
        });
      }
    }

    getMemoryStore().set(key, envelope);
    return true;
  }

  function load<T>(
    userId: string,
    kind: StorageKind,
    options?: { conversationId?: string; fallback?: T }
  ): T | null {
    const key = buildStorageKey(userId, kind, options);
    let raw: string | null = null;

    if (!memoryFallbackActive && canUseLocalStorage()) {
      try {
        raw = window.localStorage.getItem(key);
      } catch {
        memoryFallbackActive = true;
      }
    }

    if (raw === null) {
      raw = getMemoryStore().get(key) ?? null;
    }

    if (!raw) {
      return options?.fallback ?? null;
    }

    try {
      const parsedJson = JSON.parse(raw);
      const migrated = migratePayload(kind, parsedJson);
      const validated = validateByKind<T>(kind, migrated, options?.fallback);
      if (validated === null && options?.fallback === undefined) {
        emitNotice({
          type: 'corrupt_recovered',
          message: 'Unele date locale erau invalide și au fost resetate în siguranță.',
        });
      }
      return validated;
    } catch {
      if (!memoryFallbackActive && canUseLocalStorage()) {
        try {
          window.localStorage.removeItem(key);
        } catch {
          // ignoră erorile la ștergere
        }
      }
      getMemoryStore().delete(key);
      emitNotice({
        type: 'corrupt_recovered',
        message: 'Datele corupte au fost curățate automat fără a întrerupe sesiunea.',
      });
      return options?.fallback ?? null;
    }
  }

  async function clear(
    userId: string,
    scope: StorageKind | 'all',
    options?: { conversationId?: string }
  ): Promise<void> {
    const safeUserPrefix = `${STORAGE_PREFIX}:v${STORAGE_VERSION}:${encodeURIComponent(
      userId || 'guest'
    )}:`;

    const keysToRemove: string[] = [];

    if (canUseLocalStorage()) {
      for (let i = 0; i < window.localStorage.length; i += 1) {
        const k = window.localStorage.key(i);
        if (!k || !k.startsWith(safeUserPrefix)) continue;

        if (scope === 'all') {
          keysToRemove.push(k);
        } else if (scope === 'context' && options?.conversationId) {
          if (k === buildStorageKey(userId, 'context', { conversationId: options.conversationId })) {
            keysToRemove.push(k);
          }
        } else if (k.includes(`:${scope}`)) {
          keysToRemove.push(k);
        }
      }
      for (const k of keysToRemove) {
        try {
          window.localStorage.removeItem(k);
        } catch {
          // ignoră
        }
      }
    }

    for (const k of Array.from(getMemoryStore().keys())) {
      if (!k.startsWith(safeUserPrefix)) continue;
      if (scope === 'all' || k.includes(`:${scope}`)) {
        getMemoryStore().delete(k);
      }
    }

    if (blobStorage && scope === 'all') {
      await blobStorage.clearUserBlobs(userId);
    }
  }

  function subscribeNotices(listener: (notice: PersistenceNotice) => void): () => void {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  }

  return {
    save,
    load,
    clear,
    subscribeNotices,
    isMemoryFallback: () => memoryFallbackActive,
  };
}

interface BlobRecord {
  attachmentId: string;
  userId: string;
  conversationId?: string;
  blob: Blob;
  updatedAt: number;
}

const DB_NAME = 'seamly_agent_blobs_db';
const DB_VERSION = 1;
const STORE_NAME = 'blobs';

function openBlobDatabase(): Promise<IDBDatabase | null> {
  return new Promise((resolve) => {
    if (typeof indexedDB === 'undefined') {
      resolve(null);
      return;
    }
    try {
      const req = indexedDB.open(DB_NAME, DB_VERSION);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains(STORE_NAME)) {
          const store = db.createObjectStore(STORE_NAME, { keyPath: 'attachmentId' });
          store.createIndex('userId', 'userId', { unique: false });
          store.createIndex('conversationId', 'conversationId', { unique: false });
        }
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
}

export function createFileBlobStorage(): FileBlobStorageContract {
  const memBlobs = new Map<string, BlobRecord>();

  async function saveBlob(
    attachmentId: string,
    userId: string,
    blob: Blob,
    conversationId?: string
  ): Promise<boolean> {
    const record: BlobRecord = {
      attachmentId,
      userId,
      conversationId,
      blob,
      updatedAt: Date.now(),
    };
    memBlobs.set(attachmentId, record);

    const db = await openBlobDatabase();
    if (!db) return true;

    return new Promise((resolve) => {
      try {
        const tx = db.transaction(STORE_NAME, 'readwrite');
        const store = tx.objectStore(STORE_NAME);
        store.put(record);
        tx.oncomplete = () => resolve(true);
        tx.onerror = () => resolve(true);
      } catch {
        resolve(true);
      }
    });
  }

  async function getBlob(attachmentId: string, userId?: string): Promise<Blob | null> {
    const db = await openBlobDatabase();
    if (db) {
      const fromIdb = await new Promise<Blob | null>((resolve) => {
        try {
          const tx = db.transaction(STORE_NAME, 'readonly');
          const store = tx.objectStore(STORE_NAME);
          const req = store.get(attachmentId);
          req.onsuccess = () => {
            const res = req.result as BlobRecord | undefined;
            if (!res) {
              resolve(null);
              return;
            }
            if (userId && res.userId !== userId) {
              resolve(null);
              return;
            }
            resolve(res.blob);
          };
          req.onerror = () => resolve(null);
        } catch {
          resolve(null);
        }
      });
      if (fromIdb) return fromIdb;
    }

    const mem = memBlobs.get(attachmentId);
    if (!mem) return null;
    if (userId && mem.userId !== userId) return null;
    return mem.blob;
  }

  async function deleteBlob(attachmentId: string, userId?: string): Promise<void> {
    const existingMem = memBlobs.get(attachmentId);
    if (!existingMem || !userId || existingMem.userId === userId) {
      memBlobs.delete(attachmentId);
    }

    const db = await openBlobDatabase();
    if (!db) return;

    await new Promise<void>((resolve) => {
      try {
        const tx = db.transaction(STORE_NAME, 'readwrite');
        const store = tx.objectStore(STORE_NAME);
        if (!userId) {
          store.delete(attachmentId);
          tx.oncomplete = () => resolve();
          tx.onerror = () => resolve();
          return;
        }
        const getReq = store.get(attachmentId);
        getReq.onsuccess = () => {
          const rec = getReq.result as BlobRecord | undefined;
          if (rec && rec.userId === userId) {
            store.delete(attachmentId);
          }
        };
        tx.oncomplete = () => resolve();
        tx.onerror = () => resolve();
      } catch {
        resolve();
      }
    });
  }

  async function deleteBlobsForConversation(
    conversationId: string,
    userId?: string
  ): Promise<void> {
    for (const [id, rec] of Array.from(memBlobs.entries())) {
      if (rec.conversationId === conversationId && (!userId || rec.userId === userId)) {
        memBlobs.delete(id);
      }
    }

    const db = await openBlobDatabase();
    if (!db) return;

    await new Promise<void>((resolve) => {
      try {
        const tx = db.transaction(STORE_NAME, 'readwrite');
        const store = tx.objectStore(STORE_NAME);
        const index = store.index('conversationId');
        const req = index.openCursor(IDBKeyRange.only(conversationId));
        req.onsuccess = () => {
          const cursor = req.result;
          if (cursor) {
            const val = cursor.value as BlobRecord;
            if (!userId || val.userId === userId) {
              cursor.delete();
            }
            cursor.continue();
          }
        };
        tx.oncomplete = () => resolve();
        tx.onerror = () => resolve();
      } catch {
        resolve();
      }
    });
  }

  async function clearUserBlobs(userId: string): Promise<void> {
    for (const [id, rec] of Array.from(memBlobs.entries())) {
      if (rec.userId === userId) {
        memBlobs.delete(id);
      }
    }

    const db = await openBlobDatabase();
    if (!db) return;

    await new Promise<void>((resolve) => {
      try {
        const tx = db.transaction(STORE_NAME, 'readwrite');
        const store = tx.objectStore(STORE_NAME);
        const index = store.index('userId');
        const req = index.openCursor(IDBKeyRange.only(userId));
        req.onsuccess = () => {
          const cursor = req.result;
          if (cursor) {
            cursor.delete();
            cursor.continue();
          }
        };
        tx.oncomplete = () => resolve();
        tx.onerror = () => resolve();
      } catch {
        resolve();
      }
    });
  }

  return {
    saveBlob,
    getBlob,
    deleteBlob,
    deleteBlobsForConversation,
    clearUserBlobs,
  };
}

export const fileBlobStorage = createFileBlobStorage();
export const persistenceService = createPersistenceService(fileBlobStorage);