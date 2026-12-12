export type PageKey = 'workspace' | 'office' | 'team' | 'memory' | 'api' | 'system' | 'logs';
export type InferenceMode = 'Fast' | 'Deep';
export type RosterViewMode = 'card' | 'list';
export type MemoryTab = 'calendar' | 'tree' | 'hermes';
export type MemoryViewMode = 'preview' | 'edit';

export interface SessionRun {
  status: 'running' | 'completed' | 'failed' | 'interrupted';
  agent_id?: string;
  agent_handle?: string;
  last_status?: string;
  started_at?: string;
  finished_at?: string;
  updated_at?: string;
  error?: string;
}

export interface ChatSession {
  id: string;
  title: string;
  kind?: string;
  agentId?: string | null;
  run?: SessionRun;
}

export interface InlinePendingAction {
  actionId: string;
  kind: string;
  summary: string;
  details?: string;
  expiresAt: string;
  resolved?: 'approved' | 'rejected';
}

export interface ChatAttachment {
  filename: string;
  mimeType: string;
  size: number;
  isImage: boolean;
  url: string;
  path: string;
  textExcerpt?: string;
}

export interface ChatMessage {
  id?: string;
  sender: string;
  role: 'user' | 'agent' | 'system';
  text: string;
  kind?: 'text' | 'delegation' | 'pending_action' | 'error';
  pendingAction?: InlinePendingAction;
  attachments?: ChatAttachment[];
}

export interface ActivityLogEntry {
  time: string;
  text: string;
}

export interface EmployeeTools {
  terminal: boolean;
  read_file: boolean;
  playwright: boolean;
}

export interface McpPermission {
  name: string;
  mode: 'ro' | 'rw';
}

export interface Employee {
  id: string;
  isLead: boolean;
  shortName: string;
  name: string;
  handle: string;
  role: string;
  model: string;
  thinking: boolean;
  characterAsset: string;
  accentColor: string;
  soulPrompt: string;
  tools: EmployeeTools;
  allowedTools: string[];
  allowedMcps: McpPermission[];
  defaultSkills?: string[];
  routingKeywords: string[];
  invokedBy: string[];
  dmAllowed: boolean;
  status: string;
  room: string;
  currentActivity: string;
  avatarUrl: string;
}

export interface SkillItem {
  id: string;
  name: string;
  enabled: boolean;
}

export interface VaultNote {
  folder: string;
  name: string;
  date?: string;
  lastSynced: string;
  content: string;
  loaded?: boolean;
  etag?: string | null;
  isSyncConflict?: boolean;
  isBinary?: boolean;
  isImage?: boolean;
  size?: number;
}

export interface VaultGraphData {
  nodes: Array<{ id: string; title: string; tags: string[] }>;
  links: Array<{ source: string; target: string }>;
}

export interface RateLimitItem {
  id: string;
  label: string;
  metric: string;
  percent: number;
  noLimit: boolean;
  colorClass: string;
}

export interface TokenBurnRow {
  handle: string;
  percent: number;
  tokens: number;
  costUsd: number;
  calls: number;
  colorClass: string;
}

export interface EnvKeyItem {
  key: string;
  maskedValue: string;
  isSet: boolean;
}

export interface McpIntegration {
  id: string;
  name: string;
  transport: string;
  status: string;
  enabled: boolean;
  lazy: boolean;
  idleTimeoutSeconds: number;
  actionLabel: string;
}

export interface SystemService {
  id: string;
  name: string;
  status: string;
}

export interface VpsMetrics {
  hostname: string;
  ramUsed: number;
  ramTotal: number;
  swapUsed: number;
  swapTotal: number;
  diskUsed: number;
  diskTotal: number;
}

export interface ToastItem {
  id: number;
  message: string;
}

export interface AgentMotion {
  x: number;
  y: number;
  currentRoom: string;
  path: Array<{ x: number; y: number }>;
  walkPhase: number;
  isWalking: boolean;
}

export interface HermesState {
  currentPage: PageKey;
  mode: InferenceMode;
  headerTokens: number;
  vpsStatus: string;

  activeSessionId: string;
  activeChannel: string;
  chatSidebarOpen: boolean;
  selectedOfficeAgentId: string | null;

  sessions: ChatSession[];
  messagesBySession: Record<string, Record<string, ChatMessage[]>>;
  activityLog: ActivityLogEntry[];

  selectedEmployeeId: string | null;
  rosterViewMode: RosterViewMode;
  employees: Employee[];
  skills: SkillItem[];

  memoryTab: MemoryTab;
  memoryViewMode: MemoryViewMode;
  memorySearch: string;
  activeNotePath: string;
  expandedFolders: Record<string, boolean>;
  vaultFolders: string[];
  vaultNotes: Record<string, VaultNote>;
  vaultGraph: VaultGraphData;

  apiUsage: {
    date: string;
    rateLimits: RateLimitItem[];
    tokenBurn: TokenBurnRow[];
    usageEntries: Array<{
      ts: string;
      agentId: string;
      provider: string;
      model: string;
      tokens: number;
      apiCalls: number;
      costUsd: number;
    }>;
    providerTotals: Array<{
      provider: string;
      tokens: number;
      apiCalls: number;
      costUsd: number;
    }>;
    estimatedCostUsd: number;
    envKeys: EnvKeyItem[];
    liveModels: string[];
    liveModelsProvider: string;
    liveModelsError: string | null;
  };

  system: {
    mcpIntegrations: McpIntegration[];
    vps: VpsMetrics;
    services: SystemService[];
    soulManual: string;
    soulRoster: string;
    configYaml: string;
  };
}
