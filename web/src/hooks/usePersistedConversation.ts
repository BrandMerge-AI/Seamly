import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AgentMessage,
  Conversation,
  MaterialCategory,
  MaterialsDrawerState,
  UserRole,
} from '../types/agent';
import {
  buildStorageKey,
  computeMaterialsCompletion,
  createDefaultMaterialsState,
  fileBlobStorage,
  PersistenceNotice,
  persistenceService,
  STORAGE_PREFIX,
  STORAGE_VERSION,
} from '../services/persistenceService';

const DEBOUNCE_MS = 400;
const UNDO_TIMEOUT_MS = 8000;

export interface ResetSnapshot {
  conversation: Conversation;
  materials: MaterialsDrawerState;
  includeMaterials: boolean;
}

export function usePersistedConversation(params: {
  userId: string;
  initialRole: UserRole;
  isAuthenticated?: boolean;
}) {
  const { userId, initialRole, isAuthenticated = true } = params;
  const activeUserId = isAuthenticated && userId ? userId : 'guest';

  const makeInitialConversation = useCallback(
    (role: UserRole): Conversation => {
      const now = new Date().toISOString();
      return {
        id: `conv_${Date.now()}`,
        title: role === 'brand' ? 'Campanie nouă' : 'Sesiune conținut',
        role,
        createdAt: now,
        updatedAt: now,
        messages: [],
      };
    },
    []
  );

  const [conversations, setConversations] = useState<Conversation[]>(() => {
    const loaded = persistenceService.load<Conversation[]>(activeUserId, 'conversations');
    if (loaded && loaded.length > 0) return loaded;
    return [makeInitialConversation(initialRole)];
  });

  const [activeConversationId, setActiveConversationId] = useState<string>(() => {
    const loaded = persistenceService.load<Conversation[]>(activeUserId, 'conversations');
    return loaded && loaded.length > 0 ? loaded[0].id : conversations[0].id;
  });

  const activeConversation =
    conversations.find((c) => c.id === activeConversationId) ?? conversations[0];

  const [materialsByConv, setMaterialsByConv] = useState<Record<string, MaterialsDrawerState>>(
    () => {
      const map: Record<string, MaterialsDrawerState> = {};
      for (const conv of conversations) {
        const loadedMat = persistenceService.load<MaterialsDrawerState>(activeUserId, 'context', {
          conversationId: conv.id,
          fallback: createDefaultMaterialsState(),
        });
        const base = loadedMat ?? createDefaultMaterialsState();
        map[conv.id] = {
          ...base,
          completionPercent: computeMaterialsCompletion(base),
        };
      }
      return map;
    }
  );

  const activeMaterials: MaterialsDrawerState =
    materialsByConv[activeConversation.id] ?? createDefaultMaterialsState();

  const [draftsByConv, setDraftsByConv] = useState<Record<string, string>>(() => {
    return (
      persistenceService.load<Record<string, string>>(activeUserId, 'draft', {
        fallback: {},
      }) ?? {}
    );
  });

  const draftText = draftsByConv[activeConversation.id] ?? '';

  const [notice, setNotice] = useState<PersistenceNotice | null>(null);
  const [pendingReset, setPendingReset] = useState<ResetSnapshot | null>(null);

  const undoTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const debounceTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const isApplyingStorageEventRef = useRef(false);
  const prevUserIdRef = useRef(activeUserId);

  useEffect(() => {
    const prevUser = prevUserIdRef.current;
    if (prevUser === activeUserId) return;

    if (!isAuthenticated || activeUserId === 'guest') {
      void persistenceService.clear(prevUser, 'all');
    }

    prevUserIdRef.current = activeUserId;
    const loadedConvs = persistenceService.load<Conversation[]>(activeUserId, 'conversations');
    const nextConvs =
      loadedConvs && loadedConvs.length > 0
        ? loadedConvs
        : [makeInitialConversation(initialRole)];

    setConversations(nextConvs);
    setActiveConversationId(nextConvs[0].id);

    const nextMaterials: Record<string, MaterialsDrawerState> = {};
    for (const c of nextConvs) {
      const m =
        persistenceService.load<MaterialsDrawerState>(activeUserId, 'context', {
          conversationId: c.id,
          fallback: createDefaultMaterialsState(),
        }) ?? createDefaultMaterialsState();
      nextMaterials[c.id] = { ...m, completionPercent: computeMaterialsCompletion(m) };
    }
    setMaterialsByConv(nextMaterials);

    const nextDrafts =
      persistenceService.load<Record<string, string>>(activeUserId, 'draft', { fallback: {} }) ??
      {};
    setDraftsByConv(nextDrafts);
  }, [activeUserId, isAuthenticated, initialRole, makeInitialConversation]);

  useEffect(() => {
    return persistenceService.subscribeNotices((n: PersistenceNotice) => setNotice(n));
  }, []);

  const flushNow = useCallback(() => {
    if (debounceTimerRef.current) {
      clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = null;
    }
    persistenceService.save(activeUserId, 'conversations', conversations);
    persistenceService.save(activeUserId, 'draft', draftsByConv);
    for (const [convId, mat] of Object.entries(materialsByConv)) {
      persistenceService.save(activeUserId, 'context', mat, { conversationId: convId });
    }
  }, [activeUserId, conversations, draftsByConv, materialsByConv]);

  useEffect(() => {
    if (isApplyingStorageEventRef.current) {
      isApplyingStorageEventRef.current = false;
      return;
    }

    if (debounceTimerRef.current) {
      clearTimeout(debounceTimerRef.current);
    }

    debounceTimerRef.current = setTimeout(() => {
      persistenceService.save(activeUserId, 'conversations', conversations);
      persistenceService.save(activeUserId, 'draft', draftsByConv);
      for (const [convId, mat] of Object.entries(materialsByConv)) {
        persistenceService.save(activeUserId, 'context', mat, { conversationId: convId });
      }
    }, DEBOUNCE_MS);

    return () => {
      if (debounceTimerRef.current) clearTimeout(debounceTimerRef.current);
    };
  }, [activeUserId, conversations, draftsByConv, materialsByConv]);

  useEffect(() => {
    const handleFlush = () => flushNow();
    const handleVisibility = () => {
      if (document.visibilityState === 'hidden') flushNow();
    };
    window.addEventListener('beforeunload', handleFlush);
    document.addEventListener('visibilitychange', handleVisibility);
    return () => {
      window.removeEventListener('beforeunload', handleFlush);
      document.removeEventListener('visibilitychange', handleVisibility);
    };
  }, [flushNow]);

  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (!e.key) return;
      const expectedPrefix = `${STORAGE_PREFIX}:v${STORAGE_VERSION}:${encodeURIComponent(
        activeUserId
      )}:`;
      if (!e.key.startsWith(expectedPrefix)) return;

      isApplyingStorageEventRef.current = true;
      const convKey = buildStorageKey(activeUserId, 'conversations');
      const draftKey = buildStorageKey(activeUserId, 'draft');

      if (e.key === convKey) {
        const updated = persistenceService.load<Conversation[]>(activeUserId, 'conversations');
        if (updated && updated.length > 0) {
          setConversations(updated);
        }
      } else if (e.key === draftKey) {
        const updatedDrafts = persistenceService.load<Record<string, string>>(
          activeUserId,
          'draft'
        );
        if (updatedDrafts) setDraftsByConv(updatedDrafts);
      } else if (e.key.includes(':context:')) {
        const parts = e.key.split(':context:');
        const convId = decodeURIComponent(parts[1] || '');
        if (convId) {
          const updatedMat = persistenceService.load<MaterialsDrawerState>(
            activeUserId,
            'context',
            { conversationId: convId }
          );
          if (updatedMat) {
            setMaterialsByConv((prev) => ({
              ...prev,
              [convId]: {
                ...updatedMat,
                completionPercent: computeMaterialsCompletion(updatedMat),
              },
            }));
          }
        }
      }
    };

    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, [activeUserId]);

  const setDraftText = useCallback(
    (value: string) => {
      setDraftsByConv((prev) => ({
        ...prev,
        [activeConversation.id]: value,
      }));
    },
    [activeConversation.id]
  );

  const updateMessages = useCallback(
    (updater: (prev: AgentMessage[]) => AgentMessage[]) => {
      setConversations((prev) =>
        prev.map((c) => {
          if (c.id !== activeConversation.id) return c;
          const nextMsgs = updater(c.messages);
          const firstUser = nextMsgs.find((m) => m.sender === 'user')?.content.trim();
          const title =
            c.title === 'Campanie nouă' || c.title === 'Sesiune conținut'
              ? firstUser
                ? firstUser.slice(0, 42)
                : c.title
              : c.title;
          return {
            ...c,
            title,
            updatedAt: new Date().toISOString(),
            messages: nextMsgs,
          };
        })
      );
    },
    [activeConversation.id]
  );

  const setFeedback = useCallback(
    (messageId: string, feedback: 'up' | 'down') => {
      updateMessages((msgs) =>
        msgs.map((m) =>
          m.id === messageId ? { ...m, feedback: m.feedback === feedback ? null : feedback } : m
        )
      );
    },
    [updateMessages]
  );

  const updateMaterials = useCallback(
    (updater: (prev: MaterialsDrawerState) => MaterialsDrawerState) => {
      setMaterialsByConv((prev) => {
        const current = prev[activeConversation.id] ?? createDefaultMaterialsState();
        const next = updater(current);
        return {
          ...prev,
          [activeConversation.id]: {
            ...next,
            completionPercent: computeMaterialsCompletion(next),
          },
        };
      });
    },
    [activeConversation.id]
  );

  const setActiveTab = useCallback(
    (tab: MaterialCategory) => {
      updateMaterials((prev) => ({
        ...prev,
        activeTab: tab,
        activeCategory: tab,
      }));
    },
    [updateMaterials]
  );

  const createNewConversation = useCallback(
    (role?: UserRole) => {
      const nextConv = makeInitialConversation(role ?? activeConversation.role);
      setConversations((prev) => [nextConv, ...prev]);
      setActiveConversationId(nextConv.id);
      setMaterialsByConv((prev) => ({
        ...prev,
        [nextConv.id]: createDefaultMaterialsState(),
      }));
    },
    [activeConversation.role, makeInitialConversation]
  );

  const deleteConversation = useCallback(
    (convId: string) => {
      void persistenceService.clear(activeUserId, 'context', { conversationId: convId });
      setConversations((prev) => {
        const remaining = prev.filter((c) => c.id !== convId);
        if (remaining.length === 0) {
          const fresh = makeInitialConversation(activeConversation.role);
          setActiveConversationId(fresh.id);
          return [fresh];
        }
        if (activeConversationId === convId) {
          setActiveConversationId(remaining[0].id);
        }
        return remaining;
      });
    },
    [activeConversation.role, activeConversationId, activeUserId, makeInitialConversation]
  );

  const resetConversation = useCallback(
    (options?: { includeMaterials?: boolean; onBeforeReset?: () => void }) => {
      options?.onBeforeReset?.();
      const includeMaterials = Boolean(options?.includeMaterials);

      const snapshot: ResetSnapshot = {
        conversation: activeConversation,
        materials: activeMaterials,
        includeMaterials,
      };

      setPendingReset(snapshot);

      const resetConv: Conversation = {
        ...activeConversation,
        title: activeConversation.role === 'brand' ? 'Campanie nouă' : 'Sesiune conținut',
        updatedAt: new Date().toISOString(),
        messages: [],
      };

      setConversations((prev) => prev.map((c) => (c.id === activeConversation.id ? resetConv : c)));
      setDraftsByConv((prev) => ({ ...prev, [activeConversation.id]: '' }));

      if (includeMaterials) {
        setMaterialsByConv((prev) => ({
          ...prev,
          [activeConversation.id]: createDefaultMaterialsState(),
        }));
      }

      if (undoTimerRef.current) clearTimeout(undoTimerRef.current);
      undoTimerRef.current = setTimeout(() => {
        persistenceService.save(
          activeUserId,
          'conversations',
          conversations.map((c) => (c.id === resetConv.id ? resetConv : c))
        );
        persistenceService.save(activeUserId, 'draft', {
          ...draftsByConv,
          [activeConversation.id]: '',
        });
        if (includeMaterials) {
          persistenceService.save(
            activeUserId,
            'context',
            createDefaultMaterialsState(),
            { conversationId: activeConversation.id }
          );
          void fileBlobStorage.deleteBlobsForConversation(activeConversation.id);
        }
        setPendingReset(null);
      }, UNDO_TIMEOUT_MS);
    },
    [activeConversation, activeMaterials, activeUserId, conversations, draftsByConv]
  );

  const undoResetConversation = useCallback(() => {
    if (!pendingReset) return;
    if (undoTimerRef.current) {
      clearTimeout(undoTimerRef.current);
      undoTimerRef.current = null;
    }

    setConversations((prev) =>
      prev.map((c) => (c.id === pendingReset.conversation.id ? pendingReset.conversation : c))
    );
    if (pendingReset.includeMaterials) {
      setMaterialsByConv((prev) => ({
        ...prev,
        [pendingReset.conversation.id]: pendingReset.materials,
      }));
    }
    setPendingReset(null);
  }, [pendingReset]);

  const clearAllLocalData = useCallback(async () => {
    if (undoTimerRef.current) clearTimeout(undoTimerRef.current);
    setPendingReset(null);
    await persistenceService.clear(activeUserId, 'all');
    const fresh = makeInitialConversation(initialRole);
    setConversations([fresh]);
    setActiveConversationId(fresh.id);
    setMaterialsByConv({ [fresh.id]: createDefaultMaterialsState() });
    setDraftsByConv({});
  }, [activeUserId, initialRole, makeInitialConversation]);

  const purgeOldConversations = useCallback(
    (keepCount = 3) => {
      setConversations((prev) => {
        if (prev.length <= keepCount) return prev;
        const sorted = [...prev].sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));
        const kept = sorted.slice(0, keepCount);
        const removed = sorted.slice(keepCount);
        for (const r of removed) {
          void persistenceService.clear(activeUserId, 'context', { conversationId: r.id });
        }
        return kept;
      });
    },
    [activeUserId]
  );

  return {
    conversations,
    activeConversation,
    activeConversationId,
    setActiveConversationId,
    activeMaterials,
    draftText,
    setDraftText,
    updateMessages,
    setFeedback,
    updateMaterials,
    setActiveTab,
    createNewConversation,
    deleteConversation,
    resetConversation,
    undoResetConversation,
    pendingReset,
    clearAllLocalData,
    purgeOldConversations,
    notice,
    dismissNotice: () => setNotice(null),
    isMemoryFallback: persistenceService.isMemoryFallback(),
    flushNow,
  };
}