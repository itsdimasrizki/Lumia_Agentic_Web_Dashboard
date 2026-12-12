'use client';

import React, { createContext, useContext, useState, useCallback, useEffect, useRef } from 'react';
import type {
  HermesState,
  ToastItem,
  AgentMotion,
  PageKey,
  Employee,
  VaultNote,
  RateLimitItem,
  TokenBurnRow,
} from '@/types/hermes';
import { apiRequest, PendingActionInfo } from '@/lib/apiClient';

export const AGENT_ACCENTS = ['#0ea5e9', '#ff6b4a', '#12b886', '#eab308', '#8b5cf6', '#ec4899', '#06b6d4', '#ef4444'];

export const IS_SYNTHETIC_DEMO_DATA = false;

function defaultRoomForAgent(id: string, isLead: boolean, _state: 'working' | 'resting'): string {
  if (isLead || id.includes('lead') || id.includes('escalation')) return 'Command Room';
  if (id.includes('automasi') || id.includes('aslab') || id.includes('ops') || id.includes('server')) {
    return 'Ops & Server Room';
  }
  if (id.includes('dev') || id.includes('akademik') || id.includes('job') || id.includes('cms')) {
    return 'Dev Workspace';
  }
  return 'Lounge / Rest Area';
}

function mapApiAgentToEmployee(raw: any, index: number, prev?: Employee): Employee {
  const id = String(raw.id || `agent-${index}`);
  const isLead = Boolean(raw.is_lead);
  const handle = String(raw.handle || `@${String(raw.name || id).split(/\s+/)[0]}`);
  const shortName = handle.replace(/^@/, '') || String(raw.name || id).slice(0, 10);
  const allowedTools: string[] = Array.isArray(raw.allowed_tools) ? raw.allowed_tools : [];
  const status = prev?.status || 'Resting';
  const room = prev?.room || defaultRoomForAgent(id, isLead, status === 'Working' ? 'working' : 'resting');

  return {
    id,
    isLead,
    shortName,
    name: String(raw.name || id),
    handle,
    role: String(raw.role || 'Agent'),
    model: String(raw.model || 'default'),
    thinking: Boolean(raw.thinking_mode),
    characterAsset: prev?.characterAsset || 'stick-default',
    accentColor: String(raw.badge_color || AGENT_ACCENTS[index % AGENT_ACCENTS.length]),
    soulPrompt: String(raw.persona_prompt || ''),
    tools: {
      terminal: allowedTools.includes('terminal') || allowedTools.includes('cron_run') || allowedTools.includes('run_job'),
      read_file: allowedTools.includes('read_file') || allowedTools.includes('obsidian_read'),
      playwright: allowedTools.includes('playwright'),
    },
    allowedTools,
    allowedMcps: Array.isArray(raw.allowed_mcps) ? raw.allowed_mcps : [],
    defaultSkills: Array.isArray(raw.default_skills) ? raw.default_skills : [],
    routingKeywords: Array.isArray(raw.routing_keywords) ? raw.routing_keywords : [],
    invokedBy: Array.isArray(raw.invoked_by) ? raw.invoked_by : ['lead', 'user'],
    dmAllowed: raw.dm_allowed !== false,
    status,
    room,
    currentActivity: prev?.currentActivity || 'Siap menerima instruksi.',
    avatarUrl:
      raw.avatar_url && raw.avatar_url !== '/uploads/avatars/default.png'
        ? `/api/agents/${encodeURIComponent(id)}/avatar?v=${encodeURIComponent(String(raw.avatar_url))}`
        : '',
  };
}

const INITIAL_STATE: HermesState = {
  currentPage: 'workspace',
  mode: 'Fast',
  headerTokens: 0,
  vpsStatus: 'Connecting',

  activeSessionId: '',
  activeChannel: 'group',
  chatSidebarOpen: false,
  selectedOfficeAgentId: null,

  sessions: [],
  messagesBySession: {},
  activityLog: [],

  selectedEmployeeId: null,
  rosterViewMode: 'card',
  employees: [],
  skills: [],

  memoryTab: 'tree',
  memoryViewMode: 'preview',
  memorySearch: '',
  activeNotePath: '',
  expandedFolders: {
    '00-Inbox': true,
    '01-Daily': true,
    '02-Projects': true,
    '03-Knowledge': true,
  },
  vaultFolders: [],
  vaultNotes: {},
  vaultGraph: { nodes: [], links: [] },

  apiUsage: {
    date: '',
    rateLimits: [],
    tokenBurn: [],
    usageEntries: [],
    providerTotals: [],
    estimatedCostUsd: 0,
    envKeys: [],
    liveModels: [],
    liveModelsProvider: '',
    liveModelsError: null,
  },

  system: {
    mcpIntegrations: [],
    vps: {
      hostname: 'vm-hermes',
      ramUsed: 0,
      ramTotal: 836,
      swapUsed: 0,
      swapTotal: 4096,
      diskUsed: 0,
      diskTotal: 61,
    },
    services: [
      { id: 'hermes-gateway', name: 'hermes-gateway.service', status: 'Checking' },
      { id: 'hermes-bridge', name: 'hermes-bridge.service', status: 'Checking' },
      { id: '9router', name: '9router.service', status: 'Checking' },
      { id: 'moodle-bot', name: 'moodle-bot.service', status: 'Checking' },
      { id: 'syncthing', name: 'syncthing@wortellemez.service', status: 'Checking' },
      { id: 'tailscaled', name: 'tailscaled.service', status: 'Checking' },
    ],
    soulManual: '',
    soulRoster: '',
    configYaml: '',
  },
};

export function formatTokenCount(count: number): string {
  if (count >= 1000) return `${(count / 1000).toFixed(1)}k`;
  return String(count);
}

export function maskSecret(value: string): string {
  if (!value) return '(kosong)';
  if (value.includes('...') || value.includes('*')) return value;
  if (value.length <= 8) return '********';
  return `${value.slice(0, 4)}****${value.slice(-4)}`;
}

function extractFolderPaths(items: any[]): string[] {
  const folders: string[] = [];
  const walk = (nodes: any[]) => {
    for (const n of nodes || []) {
      if (n.type === 'dir') {
        folders.push(n.path);
        walk(n.children || []);
      }
    }
  };
  walk(items);
  return folders;
}

function flattenTreeToNotes(items: any[], prevNotes: Record<string, VaultNote>): Record<string, VaultNote> {
  const out: Record<string, VaultNote> = {};
  const walk = (nodes: any[]) => {
    for (const n of nodes || []) {
      if (n.type === 'dir') {
        walk(n.children || []);
      } else if (n.type === 'file') {
        const rel = String(n.path);
        const parts = rel.split('/');
        const folder = parts.length > 1 ? parts[0] : '00-Inbox';
        const prev = prevNotes[rel];
        const dateMatch = n.name.match(/^(\d{4}-\d{2}-\d{2})/);
        out[rel] = {
          folder,
          name: n.name,
          date: dateMatch ? dateMatch[1] : undefined,
          lastSynced: n.mtime ? new Date(n.mtime * 1000).toLocaleString('id-ID') : 'synced',
          content: prev?.loaded ? prev.content : '',
          loaded: prev?.loaded || false,
          etag: prev?.etag ?? null,
          isSyncConflict: Boolean(n.is_sync_conflict),
        };
      }
    }
  };
  walk(items);
  return out;
}

interface WorkspaceContextValue {
  state: HermesState;
  setState: React.Dispatch<React.SetStateAction<HermesState>>;
  toasts: ToastItem[];
  showToast: (message: string) => void;
  addActivityLog: (text: string) => void;
  theme: 'light' | 'dark';
  authUser: string | null;
  authRequired: boolean;
  loginModalOpen: boolean;
  openLoginModal: () => void;
  closeLoginModal: () => void;
  logout: () => Promise<void>;
  toggleTheme: () => void;
  navigateTo: (page: PageKey) => void;
  motionMapRef: React.MutableRefObject<Record<string, AgentMotion>>;

  // Live telemetry & read-only flags (D-05)
  bridgeReachable: boolean;
  gatewayUp: boolean;
  syncthingUp: boolean;
  readOnly: boolean;
  vaultReadOnly: boolean;

  // ETags
  etags: {
    agents: string | null;
    env: string | null;
    mcp: string | null;
    soul: string | null;
    config: string | null;
  };

  // Global confirmation modal (D-03)
  pendingAction: PendingActionInfo | null;
  openConfirmModal: (action: PendingActionInfo, onDone?: () => void) => void;
  closeConfirmModal: () => void;
  onConfirmResolved: (res: { decision: 'approved' | 'rejected' }) => void;

  // Live API loaders
  refreshHealth: () => Promise<void>;
  refreshAgents: () => Promise<void>;
  refreshSessions: () => Promise<void>;
  loadSessionHistory: (sessionId: string, channel?: string) => Promise<void>;
  createNewSession: (title?: string) => Promise<string | null>;
  renameSession: (sessionId: string, title: string) => Promise<boolean>;
  deleteSession: (sessionId: string) => Promise<boolean>;
  refreshSkills: () => Promise<void>;
  refreshMemory: () => Promise<void>;
  openVaultFile: (relPath: string) => Promise<VaultNote | null>;
  refreshUsage: (refresh?: number) => Promise<void>;
  refreshModels: (refresh?: number) => Promise<void>;
  refreshMcp: () => Promise<void>;
  refreshConfigFiles: () => Promise<void>;
}

const WorkspaceContext = createContext<WorkspaceContextValue | null>(null);

export function WorkspaceProvider({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<HermesState>(INITIAL_STATE);
  const [theme, setTheme] = useState<'light' | 'dark'>('light');
  const [authUser, setAuthUser] = useState<string | null>(null);
  const [authRequired, setAuthRequired] = useState(false);
  const [loginModalOpen, setLoginModalOpen] = useState(false);

  const openLoginModal = useCallback(() => setLoginModalOpen(true), []);
  const closeLoginModal = useCallback(() => setLoginModalOpen(false), []);
  const logout = useCallback(async () => {
    await fetch('/api/auth/logout', { method: 'POST' }).catch(() => {});
    setAuthUser(null);
    setAuthRequired(true);
  }, []);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    fetch('/api/auth/me')
      .then((r) => r.json())
      .then((d) => {
        if (d.githubConfigured && !d.authenticated) {
          setAuthRequired(true);
          setAuthUser(null);
        } else {
          setAuthRequired(false);
          setAuthUser(d.username || null);
        }
      })
      .catch(() => {});
    const onAuthReq = () => setLoginModalOpen(true);
    window.addEventListener('lumia:auth-required', onAuthReq);
    return () => window.removeEventListener('lumia:auth-required', onAuthReq);
  }, []);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const saved = localStorage.getItem('lumia_theme');
    const initial: 'light' | 'dark' = saved === 'dark' ? 'dark' : 'light';
    setTheme(initial);
    document.documentElement.dataset.theme = initial;

    const params = new URLSearchParams(window.location.search);
    const p = params.get('page') as PageKey | null;
    const validPages: PageKey[] = ['workspace', 'office', 'team', 'memory', 'api', 'system', 'logs'];
    if (p && validPages.includes(p)) {
      setState((prev) => ({ ...prev, currentPage: p }));
    }
  }, []);

  const toggleTheme = useCallback(() => {
    setTheme((prev) => {
      const next = prev === 'light' ? 'dark' : 'light';
      if (typeof window !== 'undefined') {
        localStorage.setItem('lumia_theme', next);
        document.documentElement.dataset.theme = next;
      }
      return next;
    });
  }, []);
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const toastIdRef = useRef(1);
  const motionMapRef = useRef<Record<string, AgentMotion>>({});

  const [bridgeReachable, setBridgeReachable] = useState(true);
  const [gatewayUp, setGatewayUp] = useState(true);
  const [syncthingUp, setSyncthingUp] = useState(true);

  const [etags, setEtags] = useState({
    agents: null as string | null,
    env: null as string | null,
    mcp: null as string | null,
    soul: null as string | null,
    config: null as string | null,
  });

  const [pendingAction, setPendingAction] = useState<PendingActionInfo | null>(null);
  const onConfirmDoneRef = useRef<(() => void) | null>(null);

  const readOnly = !bridgeReachable || !gatewayUp;
  const vaultReadOnly = readOnly || !syncthingUp;

  const showToast = useCallback((message: string) => {
    const id = toastIdRef.current++;
    setToasts((prev) => [...prev, { id, message }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 3000);
  }, []);

  const addActivityLog = useCallback((text: string) => {
    const time = new Date().toTimeString().slice(0, 8);
    setState((prev) => ({
      ...prev,
      activityLog: [{ time, text }, ...prev.activityLog].slice(0, 50),
    }));
  }, []);

  const navigateTo = useCallback((page: PageKey) => {
    setState((prev) => ({ ...prev, currentPage: page }));
    if (typeof window !== 'undefined') {
      const url = new URL(window.location.href);
      if (page === 'workspace') url.searchParams.delete('page');
      else url.searchParams.set('page', page);
      window.history.replaceState({}, '', url.toString());
    }
  }, []);

  const openConfirmModal = useCallback((action: PendingActionInfo, onDone?: () => void) => {
    onConfirmDoneRef.current = onDone || null;
    setPendingAction(action);
  }, []);

  const closeConfirmModal = useCallback(() => {
    setPendingAction(null);
    onConfirmDoneRef.current = null;
  }, []);

  const refreshHealth = useCallback(async () => {
    try {
      const res = await apiRequest<any>('/api/system/health');
      const d = res.data;
      const gwOk = d.gateway_link === 'ok';
      const stOk = d.services?.syncthing === 'ok';
      setBridgeReachable(true);
      setGatewayUp(gwOk);
      setSyncthingUp(stOk);

      const svcMap: Array<{ id: string; name: string }> = [
        { id: 'hermes-gateway', name: 'hermes-gateway.service' },
        { id: 'hermes-bridge', name: 'hermes-bridge.service' },
        { id: '9router', name: '9router.service' },
        { id: 'moodle-bot', name: 'moodle-bot.service' },
        { id: 'syncthing', name: 'syncthing@wortellemez.service' },
        { id: 'tailscaled', name: 'tailscaled.service' },
      ];

      setState((prev) => ({
        ...prev,
        vpsStatus: gwOk ? 'OK' : 'Degraded',
        system: {
          ...prev.system,
          vps: {
            hostname: 'vm-hermes',
            ramUsed: Number(d.ram?.used_mb || 0),
            ramTotal: Number(d.ram?.total_mb || 836),
            swapUsed: Number(d.swap?.used_mb || 0),
            swapTotal: Number(d.swap?.total_mb || 4096),
            diskUsed: Number(d.disk?.used_gb || 0),
            diskTotal: Number(d.disk?.total_gb || 61),
          },
          services: svcMap.map((s) => ({
            id: s.id,
            name: s.name,
            status: d.services?.[s.id] === 'ok' ? 'Active' : 'Down',
          })),
        },
      }));
    } catch {
      setBridgeReachable(false);
      setGatewayUp(false);
      setState((prev) => ({ ...prev, vpsStatus: 'Offline' }));
    }
  }, []);

  const refreshAgents = useCallback(async () => {
    try {
      const res = await apiRequest<{ agents: any[] }>('/api/agents');
      setEtags((e) => ({ ...e, agents: res.etag }));
      setState((prev) => {
        const prevMap = new Map(prev.employees.map((em) => [em.id, em]));
        const employees = (res.data.agents || []).map((a, idx) =>
          mapApiAgentToEmployee(a, idx, prevMap.get(a.id))
        );
        return { ...prev, employees };
      });
    } catch {
      // ignore if offline
    }
  }, []);

  const loadSessionHistory = useCallback(async (sessionId: string, channel = 'group') => {
    if (!sessionId) return;
    try {
      const res = await apiRequest<{ messages: Array<{ role: string; agent_id?: string; content: string }> }>(
        `/api/sessions/${encodeURIComponent(sessionId)}`
      );
      const mapped = (res.data.messages || []).map((m, idx) => ({
        id: `hist-${idx}`,
        sender: m.role === 'user' ? 'You' : m.agent_id || '@Lead',
        role: (m.role === 'user' ? 'user' : 'agent') as 'user' | 'agent',
        text: m.content,
      }));
      setState((prev) => ({
        ...prev,
        messagesBySession: {
          ...prev.messagesBySession,
          [sessionId]: {
            ...(prev.messagesBySession[sessionId] || {}),
            [channel]: mapped,
          },
        },
      }));
    } catch {
      // ignore
    }
  }, []);

  const refreshSessions = useCallback(async () => {
    try {
      const res = await apiRequest<{ sessions: any[] }>('/api/sessions');
      const list = (res.data.sessions || []).map((s) => ({
        id: String(s.session_id),
        title: String(s.title || s.session_id),
        kind: s.kind,
        agentId: s.agent_id,
        run: s.run,
      }));
      let targetSid = '';
      if (typeof window !== 'undefined') {
        const url = new URL(window.location.href);
        const qSid = url.searchParams.get('session');
        if (qSid && list.some((s) => s.id === qSid)) {
          targetSid = qSid;
        } else if (qSid) {
          url.searchParams.delete('session');
          window.history.replaceState({}, '', url.toString());
        }
      }
      setState((prev) => ({
        ...prev,
        sessions: list,
        activeSessionId: prev.activeSessionId || targetSid,
      }));
      if (targetSid) {
        loadSessionHistory(targetSid, 'group');
      }
    } catch {
      // ignore
    }
  }, [loadSessionHistory]);

  const createNewSession = useCallback(
    async (title = 'New Session'): Promise<string | null> => {
      if (readOnly) {
        showToast('Mode read-only: tidak bisa membuat sesi baru');
        return null;
      }
      try {
        const res = await apiRequest<{ session_id: string; title: string }>('/api/sessions', {
          method: 'POST',
          body: { title, kind: 'group' },
        });
        const sid = res.data.session_id;
        setState((prev) => ({
          ...prev,
          sessions: [{ id: sid, title: res.data.title, kind: 'group' }, ...prev.sessions],
          activeSessionId: sid,
          activeChannel: 'group',
          messagesBySession: { ...prev.messagesBySession, [sid]: { group: [] } },
        }));
        if (typeof window !== 'undefined') {
          const url = new URL(window.location.href);
          url.searchParams.set('session', sid);
          window.history.replaceState({}, '', url.toString());
        }
        return sid;
      } catch (err: unknown) {
        showToast(err instanceof Error ? err.message : 'Gagal membuat sesi');
        return null;
      }
    },
    [readOnly, showToast]
  );

  const renameSession = useCallback(
    async (sessionId: string, title: string): Promise<boolean> => {
      const clean = title.trim();
      if (!clean) return false;
      if (readOnly) {
        showToast('Mode read-only: tidak bisa mengubah nama sesi');
        return false;
      }
      try {
        const res = await apiRequest<{ session_id: string; title: string }>(
          `/api/sessions/${encodeURIComponent(sessionId)}`,
          { method: 'PATCH', body: { title: clean } }
        );
        const updatedTitle = res.data.title || clean;
        setState((prev) => ({
          ...prev,
          sessions: prev.sessions.map((s) =>
            s.id === sessionId ? { ...s, title: updatedTitle } : s
          ),
        }));
        return true;
      } catch (err: unknown) {
        showToast(err instanceof Error ? err.message : 'Gagal mengubah nama sesi');
        return false;
      }
    },
    [readOnly, showToast]
  );

  const deleteSession = useCallback(
    async (sessionId: string): Promise<boolean> => {
      if (readOnly) {
        showToast('Mode read-only: tidak bisa menghapus sesi');
        return false;
      }
      try {
        await apiRequest(`/api/sessions/${encodeURIComponent(sessionId)}`, { method: 'DELETE' });
        setState((prev) => {
          const nextSessions = prev.sessions.filter((s) => s.id !== sessionId);
          const nextActive =
            prev.activeSessionId === sessionId ? nextSessions[0]?.id || '' : prev.activeSessionId;
          const nextMsgs = { ...prev.messagesBySession };
          delete nextMsgs[sessionId];
          return {
            ...prev,
            sessions: nextSessions,
            activeSessionId: nextActive,
            messagesBySession: nextMsgs,
          };
        });
        return true;
      } catch (err: unknown) {
        showToast(err instanceof Error ? err.message : 'Gagal menghapus sesi');
        return false;
      }
    },
    [readOnly, showToast]
  );

  const refreshSkills = useCallback(async () => {
    try {
      const res = await apiRequest<{ skills: Array<{ slug: string; enabled: boolean }> }>('/api/skills');
      setState((prev) => ({
        ...prev,
        skills: (res.data.skills || []).map((s) => ({
          id: s.slug,
          name: s.slug,
          enabled: Boolean(s.enabled),
        })),
      }));
    } catch {
      // ignore
    }
  }, []);

  const openVaultFile = useCallback(async (relPath: string): Promise<VaultNote | null> => {
    if (!relPath) return null;
    try {
      const res = await apiRequest<{ path: string; content: string; is_binary?: boolean; is_image?: boolean; size?: number }>(
        `/api/memory/file?path=${encodeURIComponent(relPath)}`
      );
      const parts = res.data.path.split('/');
      const folder = parts.length > 1 ? parts[0] : '00-Inbox';
      const name = parts[parts.length - 1];
      const note: VaultNote = {
        folder,
        name,
        lastSynced: 'live',
        content: res.data.content,
        loaded: true,
        etag: res.etag,
        isSyncConflict: name.includes('.sync-conflict-'),
        isBinary: Boolean(res.data.is_binary),
        isImage: Boolean(res.data.is_image),
        size: res.data.size,
      };
      setState((prev) => ({
        ...prev,
        activeNotePath: res.data.path,
        vaultNotes: {
          ...prev.vaultNotes,
          [res.data.path]: { ...(prev.vaultNotes[res.data.path] || {}), ...note },
        },
      }));
      return note;
    } catch {
      return null;
    }
  }, []);

  const refreshMemory = useCallback(async () => {
    try {
      const [treeRes, graphRes] = await Promise.all([
        apiRequest<{ items: any[] }>('/api/memory?mode=tree'),
        apiRequest<{ nodes: any[]; links: any[] }>('/api/memory?mode=graph'),
      ]);
      let firstPath = '';
      setState((prev) => {
        const folders = extractFolderPaths(treeRes.data.items || []);
        const notes = flattenTreeToNotes(treeRes.data.items || [], prev.vaultNotes);
        const paths = Object.keys(notes);
        const active = prev.activeNotePath && notes[prev.activeNotePath] ? prev.activeNotePath : paths[0] || '';
        firstPath = active;
        return {
          ...prev,
          vaultFolders: folders,
          vaultNotes: notes,
          activeNotePath: active,
          vaultGraph: {
            nodes: graphRes.data.nodes || [],
            links: graphRes.data.links || [],
          },
        };
      });
      if (firstPath) {
        await openVaultFile(firstPath);
      }
    } catch {
      // ignore
    }
  }, [openVaultFile]);

  const refreshModels = useCallback(async (refresh = 0) => {
    try {
      const res = await apiRequest<{ provider: string; models: string[]; error?: string }>(
        `/api/usage/models?refresh=${refresh}`
      );
      setState((prev) => ({
        ...prev,
        apiUsage: {
          ...prev.apiUsage,
          liveModels: res.data.models || [],
          liveModelsProvider: res.data.provider || '',
          liveModelsError: res.data.error || null,
        },
      }));
    } catch {
      // ignore if offline
    }
  }, []);

  const refreshUsage = useCallback(async (refresh = 0) => {
    try {
      const [sumRes, envRes] = await Promise.all([
        apiRequest<any>(`/api/usage/summary?refresh=${refresh}`),
        apiRequest<{ keys: Array<{ key: string; masked_value: string; is_set: boolean }> }>('/api/usage/env'),
      ]);
      setEtags((e) => ({ ...e, env: envRes.etag }));

      const totalsObj = sumRes.data.totals_by_agent || {};
      const burnEntries = Object.entries(totalsObj) as Array<[string, any]>;
      const maxTokens = Math.max(
        1,
        ...burnEntries.map(([, v]) => Number(v.input_tokens || 0) + Number(v.output_tokens || 0))
      );
      const colors = ['progress-fill--orange', 'progress-fill--striped-blue', 'progress-fill--pink'];
      let totalCost = 0;
      const tokenBurn: TokenBurnRow[] = burnEntries.map(([aid, v], idx) => {
        const tok = Number(v.input_tokens || 0) + Number(v.output_tokens || 0);
        const cost = Number(v.estimated_cost_usd || 0);
        totalCost += cost;
        return {
          handle: aid,
          tokens: tok,
          costUsd: cost,
          calls: Number(v.api_calls || 0),
          percent: Math.round((tok / maxTokens) * 100),
          colorClass: colors[idx % colors.length],
        };
      });

      const rlObj = sumRes.data.rate_limit_snapshot || {};
      const rateLimits: RateLimitItem[] = Object.entries(rlObj).map(([k, v], idx) => {
        const metricStr = typeof v === 'object' ? JSON.stringify(v) : String(v);
        const pctMatch = metricStr.match(/(\d+(?:\.\d+)?)\s*%/);
        const pct = pctMatch ? Math.min(100, Math.max(0, Math.round(Number(pctMatch[1])))) : 0;
        return {
          id: k,
          label: k,
          metric: metricStr,
          percent: pct,
          noLimit: !pctMatch,
          colorClass: colors[idx % colors.length],
        };
      });

      const usageEntries = (sumRes.data.entries || []).map((ent: any) => ({
        ts: String(ent.ts || ''),
        agentId: String(ent.agent_id || 'agent-lead-01'),
        provider: String(ent.provider || 'default'),
        model: String(ent.model || 'default'),
        tokens: Number(ent.input_tokens || 0) + Number(ent.output_tokens || 0),
        apiCalls: Number(ent.api_calls || 0),
        costUsd: Number(ent.estimated_cost_usd || 0),
      }));

      const provObj = sumRes.data.totals_by_provider || {};
      const providerTotals = Object.entries(provObj).map(([provider, v]: [string, any]) => ({
        provider,
        tokens: Number(v.input_tokens || 0) + Number(v.output_tokens || 0),
        apiCalls: Number(v.api_calls || 0),
        costUsd: Number(v.estimated_cost_usd || 0),
      }));

      const totalTokensToday = tokenBurn.reduce((acc, r) => acc + r.tokens, 0);
      setState((prev) => ({
        ...prev,
        headerTokens: Math.max(prev.headerTokens, totalTokensToday),
        apiUsage: {
          ...prev.apiUsage,
          date: sumRes.data.date || '',
          rateLimits,
          tokenBurn,
          usageEntries,
          providerTotals,
          estimatedCostUsd: totalCost,
          envKeys: (envRes.data.keys || []).map((k) => ({
            key: k.key,
            maskedValue: k.masked_value,
            isSet: Boolean(k.is_set),
          })),
        },
      }));
    } catch {
      // ignore
    }
  }, []);

  const refreshMcp = useCallback(async () => {
    try {
      const res = await apiRequest<{ servers: any[] }>('/api/mcp');
      setEtags((e) => ({ ...e, mcp: res.etag }));
      setState((prev) => ({
        ...prev,
        system: {
          ...prev.system,
          mcpIntegrations: (res.data.servers || []).map((m) => ({
            id: m.name,
            name: m.name,
            transport:
              m.transport === 'http'
                ? 'Remote HTTP'
                : m.transport === 'cli'
                  ? 'CLI / Agent Hook'
                  : `Stdio - lazy: ${m.lazy}`,
            status:
              m.transport === 'cli'
                ? 'Connected (CLI)'
                : m.enabled
                  ? m.lazy
                    ? `Lazy (idle ${m.idle_timeout_seconds}s)`
                    : 'Connected'
                  : 'Disabled',
            enabled: Boolean(m.enabled),
            lazy: Boolean(m.lazy),
            idleTimeoutSeconds: Number(m.idle_timeout_seconds || 300),
            actionLabel: m.transport === 'http' ? 'Re-Auth' : m.transport === 'cli' ? 'CLI' : 'Config',
          })),
        },
      }));
    } catch {
      // ignore
    }
  }, []);

  const refreshConfigFiles = useCallback(async () => {
    try {
      const [sRes, cRes] = await Promise.all([
        apiRequest<{ manual: string; roster: string }>('/api/files/soul').catch(() => null),
        apiRequest<{ content: string }>('/api/files/config').catch(() => null),
      ]);
      setEtags((e) => ({
        ...e,
        soul: sRes?.etag ?? e.soul,
        config: cRes?.etag ?? e.config,
      }));
      setState((prev) => ({
        ...prev,
        system: {
          ...prev.system,
          soulManual: sRes ? sRes.data.manual : prev.system.soulManual,
          soulRoster: sRes ? sRes.data.roster : prev.system.soulRoster,
          configYaml: cRes ? cRes.data.content : prev.system.configYaml,
        },
      }));
    } catch {
      // ignore
    }
  }, []);

  const onConfirmResolved = useCallback(
    ({ decision }: { decision: 'approved' | 'rejected' }) => {
      showToast(decision === 'approved' ? 'Aksi disetujui & dijalankan' : 'Aksi ditolak');
      const cb = onConfirmDoneRef.current;
      onConfirmDoneRef.current = null;
      if (cb) cb();
      refreshHealth();
      refreshMcp();
      refreshUsage(0);
      refreshConfigFiles();
    },
    [showToast, refreshHealth, refreshMcp, refreshUsage, refreshConfigFiles]
  );

  // Initial hydration + 5s health polling
  useEffect(() => {
    refreshHealth();
    refreshAgents();
    refreshSessions();
    refreshSkills();
    refreshMemory();
    refreshUsage(0);
    refreshModels(0);
    refreshMcp();
    refreshConfigFiles();

    const timer = setInterval(refreshHealth, 5000);
    const sessionTimer = setInterval(refreshSessions, 5000);
    return () => {
      clearInterval(timer);
      clearInterval(sessionTimer);
    };
  }, [
    refreshHealth,
    refreshAgents,
    refreshSessions,
    refreshSkills,
    refreshMemory,
    refreshUsage,
    refreshModels,
    refreshMcp,
    refreshConfigFiles,
  ]);

  // Live SSE Office Stream (/api/office/stream)
  useEffect(() => {
    const es = new EventSource('/api/office/stream');

    es.addEventListener('status', (ev) => {
      try {
        const data = JSON.parse((ev as MessageEvent).data);
        const isWorking = data.state === 'working';
        setState((prev) => ({
          ...prev,
          employees: prev.employees.map((emp) =>
            emp.id === data.agent_id
              ? {
                  ...emp,
                  status: isWorking ? 'Working' : 'Resting',
                  room: defaultRoomForAgent(emp.id, emp.isLead, isWorking ? 'working' : 'resting'),
                  currentActivity: data.bubble_text || (isWorking ? 'Memproses...' : 'Siap menerima instruksi.'),
                }
              : emp
          ),
        }));
      } catch {
        // ignore
      }
    });

    es.addEventListener('log', (ev) => {
      try {
        const data = JSON.parse((ev as MessageEvent).data);
        if (data.line) {
          addActivityLog(`[${data.agent_id || 'system'}] ${data.line}`);
        }
      } catch {
        // ignore
      }
    });

    es.addEventListener('service', (ev) => {
      try {
        const data = JSON.parse((ev as MessageEvent).data);
        if (data.name === 'hermes-gateway') setGatewayUp(data.state === 'ok');
        if (data.name === 'syncthing') setSyncthingUp(data.state === 'ok');
        setState((prev) => ({
          ...prev,
          system: {
            ...prev.system,
            services: prev.system.services.map((s) =>
              s.id === data.name ? { ...s, status: data.state === 'ok' ? 'Active' : 'Down' } : s
            ),
          },
        }));
      } catch {
        // ignore
      }
    });

    return () => es.close();
  }, [addActivityLog]);

  return (
    <WorkspaceContext.Provider
      value={{
        state,
        setState,
        toasts,
        showToast,
        addActivityLog,
        theme,
        authUser,
        authRequired,
        loginModalOpen,
        openLoginModal,
        closeLoginModal,
        logout,
        toggleTheme,
        navigateTo,
        motionMapRef,
        bridgeReachable,
        gatewayUp,
        syncthingUp,
        readOnly,
        vaultReadOnly,
        etags,
        pendingAction,
        openConfirmModal,
        closeConfirmModal,
        onConfirmResolved,
        refreshHealth,
        refreshAgents,
        refreshSessions,
        loadSessionHistory,
        createNewSession,
        renameSession,
        deleteSession,
        refreshSkills,
        refreshMemory,
        openVaultFile,
        refreshUsage,
        refreshModels,
        refreshMcp,
        refreshConfigFiles,
      }}
    >
      {children}
    </WorkspaceContext.Provider>
  );
}

export function useWorkspace() {
  const ctx = useContext(WorkspaceContext);
  if (!ctx) throw new Error('useWorkspace must be used inside WorkspaceProvider');
  return ctx;
}
