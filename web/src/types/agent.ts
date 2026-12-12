export type UserRole = 'brand' | 'creator';

export type MessageStatus = 'sending' | 'streaming' | 'done' | 'stopped' | 'error';

export type AgentErrorCode =
  | 'NETWORK_OFFLINE'
  | 'TIMEOUT'
  | 'RATE_LIMIT'
  | 'SERVER_ERROR'
  | 'INTERRUPTED'
  | 'VALIDATION_ERROR';

export interface InlineCard {
  id: string;
  type: 'creator' | 'campaign';
  title: string;
  subtitle: string;
  metric: string;
  tags: string[];
}

export interface AgentMessage {
  id: string;
  sender: 'user' | 'agent';
  content: string;
  timestamp: string;
  status?: MessageStatus;
  errorCode?: AgentErrorCode;
  errorMessage?: string;
  retryCount?: number;
  feedback?: 'up' | 'down' | null;
  inlineCards?: InlineCard[];
}

export type AttachmentStatus = 'ready' | 'uploading' | 'missing_blob' | 'error';
export type MaterialCategory = 'files' | 'look' | 'items' | 'schedule';

export interface UploadedFileMeta {
  id: string;
  attachmentId: string;
  name: string;
  mimeType: string;
  size: number;
  category: MaterialCategory;
  order: number;
  status: AttachmentStatus;
  createdAt: string;
}

export interface PhysicalItem {
  id: string;
  name: string;
  notes?: string;
  quantity?: number;
}

export interface ScheduleSlot {
  id: string;
  label: string;
  datetime?: string;
  notes?: string;
}

export interface MaterialsDrawerState {
  activeTab: MaterialCategory;
  activeCategory: MaterialCategory;
  lookPreferences: {
    visualStyle: string;
    paletteNotes: string;
    references: string[];
  };
  physicalItems: PhysicalItem[];
  timeMarkers: ScheduleSlot[];
  publishingPreferences: {
    channels: string[];
    cadence?: string;
    notes?: string;
  };
  files: UploadedFileMeta[];
  completionPercent: number;
}

export interface AgentContext {
  conversationId: string;
  role: UserRole;
  materials: MaterialsDrawerState;
}

export interface Conversation {
  id: string;
  title: string;
  role: UserRole;
  createdAt: string;
  updatedAt: string;
  messages: AgentMessage[];
}

export type StreamSimulationMode =
  | 'normal'
  | 'mid_stream_interrupt'
  | 'timeout'
  | 'rate_limit_429'
  | 'server_500'
  | 'offline';

export interface StreamOptions {
  signal: AbortSignal;
  onToken: (chunk: string, fullText: string) => void;
  onSentence?: (sentence: string) => void;
  onDone: (finalText: string) => void;
  onError: (error: { code: AgentErrorCode; message: string; transient: boolean }) => void;
  simulationMode?: StreamSimulationMode;
  initialPrefix?: string;
}