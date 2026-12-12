import React, { useCallback, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { AnimatePresence, motion } from 'framer-motion';
import { WifiOff, Undo2, AlertTriangle } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { AgentContext, StreamSimulationMode } from '../types/agent';
import { usePersistedConversation } from '../hooks/usePersistedConversation';
import { useAgentStream } from '../hooks/useAgentStream';
import { extractPlacementBrief } from '../services/briefService';
import { PageShell } from '../components/layout/PageShell';
import { ConversationHeader } from '../components/agent/ConversationHeader';
import { ConversationSidebar } from '../components/agent/ConversationSidebar';
import { ChatMessageList } from '../components/agent/ChatMessageList';
import { ChatComposer } from '../components/agent/ChatComposer';
import { MaterialsDrawer } from '../components/agent/MaterialsDrawer';
import { ResetConversationModal } from '../components/agent/ResetConversationModal';

export const AgentPage: React.FC = () => {
  const { session } = useAuth();
  const navigate = useNavigate();
  const userId = session?.user?.id || 'guest';
  const userName = session?.user?.name || '';
  const initialRole = session?.user?.role || 'brand';

  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [materialsOpen, setMaterialsOpen] = useState(false);
  const [resetModalOpen, setResetModalOpen] = useState(false);
  const [simulationMode, setSimulationMode] = useState<StreamSimulationMode>('normal');

  const materialsButtonRef = useRef<HTMLButtonElement | null>(null);
  const resetButtonRef = useRef<HTMLButtonElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  // Stable closers: the dialogs' focus-trap effects depend on them and must not re-run every render.
  const closeSidebar = useCallback(() => setSidebarOpen(false), []);
  const closeMaterials = useCallback(() => setMaterialsOpen(false), []);
  const cancelReset = useCallback(() => setResetModalOpen(false), []);

  const persisted = usePersistedConversation({
    userId,
    initialRole,
    isAuthenticated: Boolean(session),
  });
  const { activeConversation, activeMaterials } = persisted;

  const agentContext: AgentContext = {
    conversationId: activeConversation.id,
    role: activeConversation.role,
    materials: activeMaterials,
  };

  const stream = useAgentStream({
    messages: activeConversation.messages,
    context: agentContext,
    updateMessages: persisted.updateMessages,
    simulationMode,
  });

  const brief = useMemo(
    () => extractPlacementBrief(activeConversation.messages, activeMaterials),
    [activeConversation.messages, activeMaterials]
  );

  const send = (text: string) => {
    persisted.setDraftText('');
    void stream.sendMessage(text, simulationMode);
    textareaRef.current?.focus();
  };

  const contextCount =
    activeMaterials.files.length + activeMaterials.physicalItems.length + activeMaterials.timeMarkers.length;

  return (
    <PageShell footer={false}>
      {/* full-height app layout; top padding leaves room for the floating navbar */}
      <div className="flex h-[100dvh] gap-3 px-2 pb-2 pt-[88px] sm:px-3 sm:pb-3">
        <ConversationSidebar
          isOpen={sidebarOpen}
          conversations={persisted.conversations}
          activeId={activeConversation.id}
          onSelect={(id) => persisted.setActiveConversationId(id)}
          onNew={() => persisted.createNewConversation()}
          onDelete={(id) => persisted.deleteConversation(id)}
          onClose={closeSidebar}
        />

        <section
          aria-label="Agent Seamly"
          className="glass relative flex min-w-0 flex-1 flex-col overflow-hidden rounded-[var(--radius)]"
        >
          <ConversationHeader
            title={activeConversation.title}
            role={activeConversation.role}
            contextCount={contextCount}
            briefReady={brief.ready}
            materialsButtonRef={materialsButtonRef}
            resetButtonRef={resetButtonRef}
            onOpenSidebar={() => setSidebarOpen(true)}
            onOpenMaterials={() => setMaterialsOpen(true)}
            onToggleRole={() =>
              persisted.createNewConversation(activeConversation.role === 'brand' ? 'creator' : 'brand')
            }
            onRequestReset={() => setResetModalOpen(true)}
            onClearAllLocalData={() => void persisted.clearAllLocalData()}
          />

          {stream.isOffline && (
            <div
              role="status"
              className="flex shrink-0 items-center justify-center gap-2 border-b border-[var(--pink)]/30 bg-[var(--pink)]/10 px-4 py-2 text-xs"
            >
              <WifiOff className="h-4 w-4 text-[var(--pink)]" aria-hidden="true" />
              Ești offline — mesajele rămân în coadă și vor fi trimise la reconectare.
            </div>
          )}

          {(persisted.notice || persisted.isMemoryFallback) && (
            <div
              role="status"
              className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[var(--line)] bg-white/[0.03] px-4 py-2 text-xs text-white/85"
            >
              <span className="flex items-center gap-2">
                <AlertTriangle className="h-4 w-4 shrink-0 text-[var(--green)]" aria-hidden="true" />
                {persisted.notice?.message || 'Spațiul local este indisponibil; sesiunea rulează în memorie.'}
              </span>
              <span className="flex items-center gap-2">
                {persisted.notice?.type === 'quota_exceeded' && (
                  <button
                    type="button"
                    onClick={() => persisted.purgeOldConversations(3)}
                    className="chip min-h-[36px] !text-[var(--green)]"
                  >
                    Curăță conversațiile vechi
                  </button>
                )}
                {persisted.notice && (
                  <button type="button" onClick={persisted.dismissNotice} className="min-h-[36px] px-2 text-[var(--muted)] hover:text-white">
                    Închide
                  </button>
                )}
              </span>
            </div>
          )}

          <ChatMessageList
            role={activeConversation.role}
            userName={userName}
            messages={activeConversation.messages}
            streamingContent={stream.streamingContent}
            announcedSentence={stream.announcedSentence}
            onSelectPrompt={send}
            onRegenerate={(idx) => {
              const target = activeConversation.messages[idx];
              if (target) void stream.retryMessage(target.id);
            }}
            onRetryMessage={(id) => void stream.retryMessage(id)}
            onContinueMessage={(id) => void stream.continueMessage(id)}
            onFeedback={persisted.setFeedback}
            brief={brief}
            onSendToStudio={() => navigate('/studio', { state: { brief: brief.text } })}
          />

          <AnimatePresence>
            {persisted.pendingReset && (
              <motion.div
                role="status"
                initial={{ opacity: 0, y: 12 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: 12 }}
                style={{ x: '-50%' }}
                className="glass absolute bottom-24 left-1/2 z-30 flex items-center gap-3 rounded-full bg-[var(--bg-2)]/85 py-1.5 pl-4 pr-1.5 text-xs"
              >
                Conversația a fost resetată.
                <button
                  type="button"
                  onClick={persisted.undoResetConversation}
                  className="inline-flex min-h-[36px] items-center gap-1.5 rounded-full bg-[var(--green)]/15 px-3 font-bold text-[var(--green)] hover:bg-[var(--green)]/25"
                >
                  <Undo2 className="h-3.5 w-3.5" aria-hidden="true" />
                  Anulează
                </button>
              </motion.div>
            )}
          </AnimatePresence>

          <ChatComposer
            value={persisted.draftText}
            onChange={persisted.setDraftText}
            isStreaming={stream.isStreaming}
            contextCount={contextCount}
            simulationMode={simulationMode}
            onSimulationModeChange={setSimulationMode}
            onSend={send}
            onStop={stream.stop}
            onOpenMaterials={() => setMaterialsOpen(true)}
            textareaRef={textareaRef}
          />
        </section>
      </div>

      <MaterialsDrawer
        isOpen={materialsOpen}
        materials={activeMaterials}
        userId={userId}
        conversationId={activeConversation.id}
        triggerRef={materialsButtonRef}
        onTabChange={persisted.setActiveTab}
        onChange={persisted.updateMaterials}
        onClose={closeMaterials}
      />

      <ResetConversationModal
        isOpen={resetModalOpen}
        triggerRef={resetButtonRef}
        onCancel={cancelReset}
        onConfirm={(includeMaterials) => {
          setResetModalOpen(false);
          persisted.resetConversation({ includeMaterials, onBeforeReset: () => stream.stop() });
        }}
      />
    </PageShell>
  );
};
