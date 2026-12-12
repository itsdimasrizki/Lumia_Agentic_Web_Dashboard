'use client';

import React, { useState, useRef, useEffect, useCallback } from 'react';
import { PanelLeft, Send, X, MessageSquare, Trash2, Paperclip, FileText, CornerUpLeft, Pencil, Square, Copy, Check, Eye, Download, ExternalLink, GitBranch } from 'lucide-react';
import { useWorkspace } from '@/context/WorkspaceContext';
import type { Employee, ChatMessage, ChatAttachment } from '@/types/hermes';
import { AgentAvatar, HermesLogoMark } from '@/components/ui/Primitives';
import { confirmAction, rejectAction } from '@/lib/apiClient';

const HALLWAY_HUB = { x: 320, y: 290 };

const ROOMS: Record<
  string,
  {
    door: { x: number; y: number };
    entry: { x: number; y: number };
    slots: Array<{ x: number; y: number }>;
  }
> = {
  'Command Room': {
    door: { x: 205, y: 290 },
    entry: { x: 205, y: 240 },
    slots: [
      { x: 90, y: 214 },
      { x: 220, y: 214 },
      { x: 64, y: 145 },
      { x: 248, y: 145 },
      { x: 155, y: 214 },
    ],
  },
  'Dev Workspace': {
    door: { x: 435, y: 290 },
    entry: { x: 435, y: 240 },
    slots: [
      { x: 402, y: 136 },
      { x: 490, y: 136 },
      { x: 578, y: 136 },
      { x: 402, y: 236 },
      { x: 490, y: 236 },
      { x: 578, y: 236 },
    ],
  },
  'Ops & Server Room': {
    door: { x: 205, y: 290 },
    entry: { x: 205, y: 356 },
    slots: [
      { x: 130, y: 446 },
      { x: 228, y: 446 },
      { x: 130, y: 526 },
      { x: 228, y: 526 },
    ],
  },
  'Lounge / Rest Area': {
    door: { x: 435, y: 290 },
    entry: { x: 435, y: 356 },
    slots: [
      { x: 405, y: 472 },
      { x: 485, y: 472 },
      { x: 565, y: 472 },
      { x: 405, y: 534 },
      { x: 485, y: 534 },
      { x: 565, y: 534 },
    ],
  },
};

const ROOM_NAMES = Object.keys(ROOMS);

function getSlotForEmployee(employees: Employee[], emp: Employee) {
  const roomKey = ROOMS[emp.room] ? emp.room : 'Lounge / Rest Area';
  const room = ROOMS[roomKey];
  const sameRoom = employees.filter(
    (e) => (ROOMS[e.room] ? e.room : 'Lounge / Rest Area') === roomKey
  );
  const localIdx = Math.max(0, sameRoom.findIndex((e) => e.id === emp.id));
  const slot = room.slots[localIdx % room.slots.length];
  const overflow = Math.floor(localIdx / room.slots.length);
  return { x: slot.x + overflow * 20, y: slot.y + overflow * 10 };
}

function StudioDesk({ x, y, screenColor = '#0ea5e9' }: { x: number; y: number; screenColor?: string }) {
  return (
    <g transform={`translate(${x}, ${y})`}>
      <rect x="2" y="21" width="64" height="5" rx="2.5" fill="rgba(24, 26, 31, 0.08)" />
      <rect x="0" y="0" width="68" height="20" rx="6" fill="#ffffff" stroke="rgba(24, 26, 31, 0.08)" strokeWidth="1" />
      <rect x="19" y="-6" width="30" height="10" rx="3" fill="#181a1f" />
      <rect x="21" y="-4" width="26" height="6" rx="2" fill={screenColor} fillOpacity="0.85" />
      <rect x="29" y="7" width="10" height="3" rx="1.5" fill="#dfe4ec" />
    </g>
  );
}


function renderInlineMarkdown(text: string): React.ReactNode[] {
  const tokenRe = /(`[^`]+`|\*\*[^*]+\*\*|\*[^*]+\*|\[[^\]]+\]\(https?:\/\/[^\s)]+\))/g;
  const parts: React.ReactNode[] = [];
  let last = 0;
  let match: RegExpExecArray | null;
  let k = 0;
  while ((match = tokenRe.exec(text)) !== null) {
    if (match.index > last) {
      parts.push(text.slice(last, match.index));
    }
    const tok = match[0];
    if (tok.startsWith('`') && tok.endsWith('`')) {
      parts.push(<code key={k++} className="chat-inline-code">{tok.slice(1, -1)}</code>);
    } else if (tok.startsWith('**') && tok.endsWith('**')) {
      parts.push(<strong key={k++}>{tok.slice(2, -2)}</strong>);
    } else if (tok.startsWith('*') && tok.endsWith('*')) {
      parts.push(<em key={k++}>{tok.slice(1, -1)}</em>);
    } else if (tok.startsWith('[')) {
      const mLink = /^\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)$/.exec(tok);
      if (mLink) {
        parts.push(
          <a key={k++} href={mLink[2]} target="_blank" rel="noopener noreferrer" className="chat-md-link">
            {mLink[1]}
          </a>
        );
      } else {
        parts.push(tok);
      }
    }
    last = tokenRe.lastIndex;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

function CodeBlock({ lang, code, onOpenPanel }: { lang: string; code: string; onOpenPanel?: (lang: string, code: string) => void }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="chat-code-block">
      <div className="chat-code-head">
        <span className="mono">{lang || 'code'}</span>
        <div className="flex-row" style={{ gap: 6 }}>
          {onOpenPanel && (
            <button
              type="button"
              className="chat-code-copy"
              onClick={() => onOpenPanel(lang, code)}
              title="Buka di panel samping (Preview / Edit / Export)"
            >
              <Eye size={12} />
              <span>Preview &amp; Export</span>
            </button>
          )}
          <button
            type="button"
            className="chat-code-copy"
          onClick={() => {
            if (typeof navigator !== 'undefined' && navigator.clipboard) {
              navigator.clipboard.writeText(code).catch(() => {});
              setCopied(true);
              setTimeout(() => setCopied(false), 1500);
            }
          }}
        >
          {copied ? <Check size={12} /> : <Copy size={12} />}
          <span>{copied ? 'Copied' : 'Copy'}</span>
        </button>
        </div>
      </div>
      <pre className="chat-code-pre"><code>{code}</code></pre>
    </div>
  );
}

function ChatMarkdown({ content, onOpenPanel }: { content: string; onOpenPanel?: (lang: string, code: string) => void }) {
  const segments = content.split(/(```[a-zA-Z0-9_-]*\n[\s\S]*?```)/g);
  return (
    <>
      {segments.map((seg, i) => {
        if (seg.startsWith('```') && seg.endsWith('```')) {
          const inner = seg.slice(3, -3);
          const nl = inner.indexOf('\n');
          const lang = nl >= 0 ? inner.slice(0, nl).trim() : '';
          const code = nl >= 0 ? inner.slice(nl + 1).replace(/\n$/, '') : inner;
          return <CodeBlock key={i} lang={lang} code={code} onOpenPanel={onOpenPanel} />;
        }
        return <React.Fragment key={i}>{renderInlineMarkdown(seg)}</React.Fragment>;
      })}
    </>
  );
}

export function WorkspacePage({ surface = 'chat' }: { surface?: 'chat' | 'office' }) {
  const { state, setState, addActivityLog, showToast, motionMapRef, readOnly, createNewSession, theme, authRequired, openLoginModal } = useWorkspace();
  const [streaming, setStreaming] = useState(false);
  const [streamingStatus, setStreamingStatus] = useState<string | null>(null);
  const [chatInput, setChatInput] = useState('');
  const [replyTo, setReplyTo] = useState<{ sender: string; text: string } | null>(null);
  const [chatDragOver, setChatDragOver] = useState(false);
  const [greeting] = useState(() => {
    const greetings = [
      'Begadang lagi?',
      'Halo, apa kabar?',
      'Mau bikin apa hari ini?',
      'Ada ide yang mau dikerjain sekarang?',
      'Mau mulai dari mana hari ini?',
      'Santai aja, mau bahas apa?',
      'Lagi kepikiran project apa sekarang?',
    ];
    return greetings[Math.floor(Math.random() * greetings.length)];
  });
  const [artifactPanel, setArtifactPanel] = useState<{
    title: string;
    lang: string;
    content: string;
    tab: 'preview' | 'edit';
    actionId?: string;
    msgId?: string;
    actionKind?: string;
    items?: Array<{ id: string; title: string; path?: string; content?: string; diff?: string; checked: boolean }>;
  } | null>(null);
  const [exportingDrive, setExportingDrive] = useState(false);
  const [ghOpen, setGhOpen] = useState(false);
  const [ghRepoPath, setGhRepoPath] = useState('/home/wortellemez/Hermes-AI');
  const [ghFilePath, setGhFilePath] = useState('output.txt');
  const [ghCommitMsg, setGhCommitMsg] = useState('chore: update from Hermes Artifact panel');
  const [pushingGh, setPushingGh] = useState(false);
  const [attachments, setAttachments] = useState<ChatAttachment[]>([]);
  const [uploadingFile, setUploadingFile] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const chatInputRef = useRef<HTMLTextAreaElement | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const svgRef = useRef<SVGSVGElement | null>(null);
  const chatMessagesRef = useRef<HTMLDivElement | null>(null);
  const rafRef = useRef<number | null>(null);
  const lastFrameRef = useRef<number>(0);

  const OFFICE_POS_KEY = 'hermes_office_motion_v1';

  state.employees.forEach((emp) => {
    if (!motionMapRef.current[emp.id]) {
      let saved: { x?: number; y?: number; currentRoom?: string } | null = null;
      if (typeof window !== 'undefined') {
        try {
          const raw = localStorage.getItem(OFFICE_POS_KEY);
          if (raw) saved = JSON.parse(raw)?.[emp.id] || null;
        } catch {
          // ignore
        }
      }
      const pos = getSlotForEmployee(state.employees, emp);
      motionMapRef.current[emp.id] = {
        x: typeof saved?.x === 'number' ? saved.x : pos.x,
        y: typeof saved?.y === 'number' ? saved.y : pos.y,
        currentRoom: saved?.currentRoom && ROOMS[saved.currentRoom]
          ? saved.currentRoom
          : (ROOMS[emp.room] ? emp.room : 'Lounge / Rest Area'),
        path: [],
        walkPhase: 0,
        isWalking: false,
      };
    }
  });

  const startWalkLoop = useCallback(() => {
    if (rafRef.current !== null) return;
    lastFrameRef.current = performance.now();

    const step = (now: number) => {
      const dt = Math.min(0.05, (now - lastFrameRef.current) / 1000);
      lastFrameRef.current = now;
      const svg = svgRef.current;

      if (!svg) {
        rafRef.current = null;
        return;
      }

      let anyMoving = false;
      const speed = 135;

      Object.entries(motionMapRef.current).forEach(([empId, motion]) => {
        if (!motion.isWalking || motion.path.length === 0) return;

        anyMoving = true;
        const target = motion.path[0];
        const dx = target.x - motion.x;
        const dy = target.y - motion.y;
        const dist = Math.hypot(dx, dy);

        if (dist <= speed * dt) {
          motion.x = target.x;
          motion.y = target.y;
          motion.path.shift();
          if (motion.path.length === 0) {
            motion.isWalking = false;
            motion.walkPhase = 0;
            try {
              const snapshot: Record<string, { x: number; y: number; currentRoom: string }> = {};
              Object.entries(motionMapRef.current).forEach(([id, val]) => {
                snapshot[id] = { x: Math.round(val.x), y: Math.round(val.y), currentRoom: val.currentRoom };
              });
              localStorage.setItem(OFFICE_POS_KEY, JSON.stringify(snapshot));
            } catch {
              // ignore
            }
          }
        } else {
          motion.x += (dx / dist) * speed * dt;
          motion.y += (dy / dist) * speed * dt;
          motion.walkPhase += dt * 13;
        }

        const group = svg.querySelector(`[data-agent-id="${CSS.escape(empId)}"]`);
        if (group) {
          const bob = motion.isWalking ? Math.abs(Math.sin(motion.walkPhase)) * -2.5 : 0;
          group.setAttribute(
            'transform',
            `translate(${motion.x.toFixed(1)}, ${(motion.y + bob).toFixed(1)})`
          );

          const swing = motion.isWalking ? Math.sin(motion.walkPhase) * 6 : 0;
          group.querySelector('.stick-leg-l')?.setAttribute('x2', (-5 + swing).toFixed(1));
          group.querySelector('.stick-leg-r')?.setAttribute('x2', (5 - swing).toFixed(1));
          group.querySelector('.stick-arm-l')?.setAttribute('x2', (-7 - swing * 0.7).toFixed(1));
          group.querySelector('.stick-arm-r')?.setAttribute('x2', (7 + swing * 0.7).toFixed(1));
        }
      });

      if (anyMoving) {
        rafRef.current = requestAnimationFrame(step);
      } else {
        rafRef.current = null;
      }
    };

    rafRef.current = requestAnimationFrame(step);
  }, [motionMapRef]);

  useEffect(() => {
    state.employees.forEach((emp) => {
      const m = motionMapRef.current[emp.id];
      const targetRoom = ROOMS[emp.room] ? emp.room : 'Lounge / Rest Area';
      if (!m) {
        const pos = getSlotForEmployee(state.employees, emp);
        motionMapRef.current[emp.id] = {
          x: pos.x,
          y: pos.y,
          currentRoom: targetRoom,
          path: [],
          walkPhase: 0,
          isWalking: false,
        };
      } else if (!m.isWalking && m.currentRoom !== targetRoom) {
        const pos = getSlotForEmployee(state.employees, emp);
        m.x = pos.x;
        m.y = pos.y;
        m.currentRoom = targetRoom;
      }
    });
  }, [state.employees, motionMapRef]);

  useEffect(() => {
    const timer = setInterval(() => {
      const idleEmps = state.employees.filter((emp) => {
        const m = motionMapRef.current[emp.id];
        return m && !m.isWalking && emp.status !== 'Working';
      });
      if (idleEmps.length === 0) return;

      const emp = idleEmps[Math.floor(Math.random() * idleEmps.length)];
      const m = motionMapRef.current[emp.id];
      if (!m) return;

      const curRoomKey = ROOMS[m.currentRoom] ? m.currentRoom : 'Lounge / Rest Area';
      const curRoom = ROOMS[curRoomKey];

      // 35% chance to stroll to another room (e.g. Lounge or back to own room), 65% within current room
      const changeRoom = Math.random() < 0.35;
      const targetRoomKey = changeRoom
        ? ROOM_NAMES[Math.floor(Math.random() * ROOM_NAMES.length)]
        : curRoomKey;
      const targetRoom = ROOMS[targetRoomKey];
      const slot = targetRoom.slots[Math.floor(Math.random() * targetRoom.slots.length)];
      const jitterX = Math.round((Math.random() - 0.5) * 14);
      const jitterY = Math.round((Math.random() - 0.5) * 10);
      const dest = { x: slot.x + jitterX, y: slot.y + jitterY };

      const waypoints: Array<{ x: number; y: number }> = [];
      if (targetRoomKey !== curRoomKey) {
        waypoints.push({ ...curRoom.entry });
        waypoints.push({ ...curRoom.door });
        if (curRoom.door.x !== targetRoom.door.x || curRoom.door.y !== targetRoom.door.y) {
          waypoints.push({ ...HALLWAY_HUB });
          waypoints.push({ ...targetRoom.door });
        }
        waypoints.push({ ...targetRoom.entry });
      }
      waypoints.push(dest);

      m.path = waypoints;
      m.currentRoom = targetRoomKey;
      m.isWalking = true;
      startWalkLoop();
    }, 2600);

    return () => clearInterval(timer);
  }, [state.employees, motionMapRef, startWalkLoop]);

  useEffect(() => {
    if (Object.values(motionMapRef.current).some((m) => m.isWalking)) {
      startWalkLoop();
    }
    return () => {
      if (rafRef.current !== null) {
        cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
    };
  }, [motionMapRef, startWalkLoop]);

  const messages: ChatMessage[] =
    state.messagesBySession[state.activeSessionId]?.[state.activeChannel] || [];

  useEffect(() => {
    const el = chatMessagesRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages.length, state.activeChannel, state.activeSessionId]);

  const commandAgentWalkToRoom = (emp: Employee, targetRoomName: string) => {
    if (!ROOMS[targetRoomName]) return;
    const motion = motionMapRef.current[emp.id];
    if (!motion) return;

    const fromRoom = ROOMS[motion.currentRoom] || ROOMS['Lounge / Rest Area'];
    const toRoom = ROOMS[targetRoomName];

    const updatedEmps = state.employees.map((e) =>
      e.id === emp.id ? { ...e, room: targetRoomName } : e
    );
    const updatedEmp = updatedEmps.find((e) => e.id === emp.id) || emp;
    const destSlot = getSlotForEmployee(updatedEmps, updatedEmp);

    const waypoints: Array<{ x: number; y: number }> = [];
    if (motion.currentRoom !== targetRoomName) {
      waypoints.push({ ...fromRoom.entry });
      waypoints.push({ ...fromRoom.door });
      if (fromRoom.door.x !== toRoom.door.x || fromRoom.door.y !== toRoom.door.y) {
        waypoints.push({ ...HALLWAY_HUB });
        waypoints.push({ ...toRoom.door });
      }
      waypoints.push({ ...toRoom.entry });
    }
    waypoints.push(destSlot);

    motion.path = waypoints;
    motion.currentRoom = targetRoomName;
    motion.isWalking = true;

    setState((prev) => ({
      ...prev,
      employees: prev.employees.map((e) =>
        e.id === emp.id
          ? {
              ...e,
              room: targetRoomName,
              status: targetRoomName === 'Lounge / Rest Area' ? 'Resting' : 'Working',
              currentActivity: `Berjalan menuju ${targetRoomName}...`,
            }
          : e
      ),
    }));

    startWalkLoop();
  };

  const selectedOfficeAgent = state.selectedOfficeAgentId
    ? state.employees.find((e) => e.id === state.selectedOfficeAgentId) || null
    : null;

  const activeSession = state.sessions.find((s) => s.id === state.activeSessionId);
  const activeRun = activeSession?.run;
  const runIsStale =
    activeRun?.status === 'running' && activeRun.updated_at
      ? Date.now() - new Date(activeRun.updated_at).getTime() > 120_000
      : false;
  const runDisplayStatus = runIsStale ? 'interrupted' : activeRun?.status;
  const activeChannelEmp = state.employees.find((e) => e.id === state.activeChannel);
  const channelTitle =
    state.activeChannel === 'group'
      ? activeSession && activeSession.id !== 'session-group-all'
        ? activeSession.title
        : 'Main Group'
      : activeChannelEmp
        ? activeChannelEmp.name
        : 'Direct Message';

  const channelSub =
    state.activeChannel === 'group'
      ? `${state.employees.length} agen aktif dalam sesi ${activeSession?.title || 'Group All Teams'}`
      : activeChannelEmp
        ? `${activeChannelEmp.handle} (${activeChannelEmp.role})`
        : '';

  const findEmployeeBySender = (sender: string) => {
    const clean = sender.trim().toLowerCase();
    return state.employees.find(
      (e) =>
        e.id.toLowerCase() === clean ||
        e.handle.toLowerCase() === clean ||
        e.shortName.toLowerCase() === clean ||
        e.name.toLowerCase() === clean
    );
  };

  const openCodeArtifact = (lang: string, code: string) => {
    const cleanLang = (lang || 'txt').toLowerCase();
    const ext = cleanLang === 'html' ? 'html' : cleanLang === 'csv' ? 'csv' : cleanLang === 'markdown' || cleanLang === 'md' ? 'md' : cleanLang;
    setGhFilePath(`artifact.${ext}`);
    setArtifactPanel({
      title: `Preview (${cleanLang})`,
      lang: cleanLang,
      content: code,
      tab: cleanLang === 'html' || cleanLang === 'svg' ? 'preview' : 'edit',
    });
  };

  const handleDownloadArtifact = () => {
    if (!artifactPanel) return;
    const ext = artifactPanel.lang === 'html' ? 'html' : artifactPanel.lang === 'csv' ? 'csv' : artifactPanel.lang === 'md' || artifactPanel.lang === 'markdown' ? 'md' : artifactPanel.lang || 'txt';
    const blob = new Blob([artifactPanel.content], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `hermes-export.${ext}`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleExportDrive = async (kind: 'doc' | 'sheet') => {
    if (!artifactPanel || exportingDrive) return;
    setExportingDrive(true);
    try {
      const res = await fetch('/api/actions/export-drive', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: artifactPanel.title || 'Hermes Export',
          content: artifactPanel.content,
          kind,
        }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body?.error?.message || 'Gagal export ke Google Drive');
      showToast(`Tersimpan di Google ${kind === 'sheet' ? 'Sheets' : 'Docs'}`);
      if (body.web_view_link && typeof window !== 'undefined') {
        window.open(body.web_view_link, '_blank', 'noopener,noreferrer');
      }
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Gagal export ke Google Drive');
    } finally {
      setExportingDrive(false);
    }
  };

  const handlePushGithub = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!artifactPanel || pushingGh) return;
    setPushingGh(true);
    try {
      const res = await fetch('/api/actions/push-github', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          repo_path: ghRepoPath,
          commit_message: ghCommitMsg,
          files: [{ path: ghFilePath, content: artifactPanel.content }],
        }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body?.error?.message || 'Gagal push ke GitHub');
      showToast(body.pushed ? 'Berhasil push ke GitHub' : body.message || 'Tidak ada perubahan');
      setGhOpen(false);
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Gagal push ke GitHub');
    } finally {
      setPushingGh(false);
    }
  };

  const handleResolveInlineAction = async (
    sessId: string,
    chan: string,
    msgId: string,
    actionId: string,
    decision: 'approve' | 'reject'
  ) => {
    try {
      if (actionId.startsWith('gw__')) {
        const runId = actionId.slice(4);
        const r = await fetch(`/api/chat/approval/${encodeURIComponent(runId)}`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ decision }),
        });
        if (!r.ok) {
          const b = await r.json().catch(() => ({}));
          throw new Error(b?.error?.message || `HTTP ${r.status}`);
        }
      } else {
        if (decision === 'approve') await confirmAction(actionId);
        else await rejectAction(actionId);
      }
      setState((prev) => {
        const bucket = prev.messagesBySession[sessId] || {};
        const list = bucket[chan] || [];
        return {
          ...prev,
          messagesBySession: {
            ...prev.messagesBySession,
            [sessId]: {
              ...bucket,
              [chan]: list.map((m) =>
                m.id === msgId && m.pendingAction
                  ? {
                      ...m,
                      pendingAction: {
                        ...m.pendingAction,
                        resolved: decision === 'approve' ? 'approved' : 'rejected',
                      },
                    }
                  : m
              ),
            },
          },
        };
      });
      showToast(decision === 'approve' ? 'Aksi disetujui' : 'Aksi ditolak');
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Gagal memproses konfirmasi');
    }
  };

  const handleAttachFiles = async (files: FileList | File[]) => {
    if (readOnly || uploadingFile) return;
    const list = Array.from(files);
    if (list.length === 0) return;
    setUploadingFile(true);
    try {
      const sid = state.activeSessionId || 'shared';
      const uploaded: ChatAttachment[] = [];
      for (const file of list) {
        const fd = new FormData();
        fd.append('file', file);
        fd.append('session_id', sid);
        const res = await fetch('/api/chat/attachments', { method: 'POST', body: fd });
        const body = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(body?.error?.message || `Gagal mengunggah ${file.name}`);
        }
        uploaded.push({
          filename: body.filename,
          mimeType: body.mime_type,
          size: body.size,
          isImage: Boolean(body.is_image),
          url: body.url,
          path: body.path,
          textExcerpt: body.text_excerpt || undefined,
        });
      }
      setAttachments((prev) => [...prev, ...uploaded]);
      showToast(`${uploaded.length} file dilampirkan`);
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Gagal mengunggah lampiran');
    } finally {
      setUploadingFile(false);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  const handleChatSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const text = chatInput.trim();
    if (authRequired) { openLoginModal(); return; }
    if ((!text && attachments.length === 0) || streaming || readOnly) return;
    const currentAttachments = [...attachments];

    const chan = state.activeChannel;
    if (chan !== 'group') {
      const targetEmp = state.employees.find((emp) => emp.id === chan);
      if (targetEmp && (!targetEmp.dmAllowed || !targetEmp.invokedBy.includes('user'))) {
        showToast(`Agent ${targetEmp.name} tidak menerima DM langsung`);
        return;
      }
    }

    let sid = state.activeSessionId;
    if (!sid) {
      const created = await createNewSession(
        chan === 'group' ? 'Main Group' : `DM ${channelTitle}`
      );
      if (!created) return;
      sid = created;
    }

    const finalMessage = replyTo
      ? `> Membalas ${replyTo.sender}: "${replyTo.text}"\n\n${text}`
      : text;

    setChatInput('');
    if (chatInputRef.current) chatInputRef.current.style.height = 'auto';
    setReplyTo(null);
    setAttachments([]);
    setStreaming(true);
    setStreamingStatus('Menghubungkan ke agen...');
    const controller = new AbortController();
    abortControllerRef.current = controller;

    const userMsgId = `u-${Date.now()}`;
    let currentAssistantMsgId = `a-${Date.now()}`;
    let currentAssistantAgentId = '';

    const appendMsg = (msg: ChatMessage) => {
      setState((prev) => {
        const bucket = prev.messagesBySession[sid] || {};
        const list = bucket[chan] || [];
        return {
          ...prev,
          messagesBySession: {
            ...prev.messagesBySession,
            [sid]: { ...bucket, [chan]: [...list, msg] },
          },
        };
      });
    };

    appendMsg({ id: userMsgId, sender: 'You', role: 'user', text: finalMessage || (currentAttachments.length ? `[${currentAttachments.length} lampiran]` : ''), attachments: currentAttachments });

    const endpoint =
      chan === 'group' ? '/api/chat/group' : `/api/chat/dm/${encodeURIComponent(chan)}`;

    try {
      const res = await fetch(endpoint, {
        method: 'POST',
        signal: controller.signal,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          session_id: sid,
          message: finalMessage,
          mode: state.mode.toLowerCase(),
          attachments: currentAttachments.map((a) => ({
            filename: a.filename,
            mime_type: a.mimeType,
            size: a.size,
            is_image: a.isImage,
            url: a.url,
            path: a.path,
            text_excerpt: a.textExcerpt || '',
          })),
        }),
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        appendMsg({
          id: `err-${Date.now()}`,
          sender: 'System',
          role: 'system',
          kind: 'error',
          text: errData?.error?.message || `HTTP ${res.status}`,
        });
        return;
      }

      const reader = res.body?.getReader();
      if (!reader) return;
      const decoder = new TextDecoder();
      let buffer = '';
      let currentEvent = 'message';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || '';

        for (const rawLine of lines) {
          const line = rawLine.trimEnd();
          if (line.startsWith('event:')) {
            currentEvent = line.slice(6).trim();
          } else if (line.startsWith('data:')) {
            const payloadStr = line.slice(5).trim();
            if (!payloadStr) continue;
            let data: any;
            try {
              data = JSON.parse(payloadStr);
            } catch {
              continue;
            }

            if (currentEvent === 'status') {
              if (data?.status) setStreamingStatus(String(data.status));
            } else if (currentEvent === 'delegation') {
              const target = state.employees.find((em) => em.id === data.to_agent_id);
              if (target && target.room === 'Lounge / Rest Area') {
                const workRoom = target.isLead
                  ? 'Command Room'
                  : target.id.includes('aslab') || target.id.includes('automasi')
                    ? 'Ops & Server Room'
                    : 'Dev Workspace';
                commandAgentWalkToRoom(target, workRoom);
              }
              appendMsg({
                id: `del-${Date.now()}`,
                sender: 'Router',
                role: 'system',
                kind: 'delegation',
                text: `Delegasi: ${data.from_agent_id} → ${target?.handle || data.to_agent_id}`,
              });
            } else if (currentEvent === 'message') {
              const msgAgentId = String(data.agent_id || 'agent-lead-01');
              if (currentAssistantAgentId && currentAssistantAgentId !== msgAgentId) {
                currentAssistantMsgId = `a-${Date.now()}-${msgAgentId}`;
              }
              currentAssistantAgentId = msgAgentId;
              const targetMsgId = currentAssistantMsgId;
              const emp = state.employees.find((em) => em.id === msgAgentId);
              const senderLabel = emp?.handle || data.agent_id || '@Lead';
              const delta = String(data.text_delta || '');
              setState((prev) => {
                const bucket = prev.messagesBySession[sid] || {};
                const list = bucket[chan] || [];
                const exists = list.some((m) => m.id === targetMsgId);
                const nextList = exists
                  ? list.map((m) =>
                      m.id === targetMsgId ? { ...m, text: m.text + delta } : m
                    )
                  : [...list, { id: targetMsgId, sender: senderLabel, role: 'agent' as const, text: delta }];
                return {
                  ...prev,
                  messagesBySession: {
                    ...prev.messagesBySession,
                    [sid]: { ...bucket, [chan]: nextList },
                  },
                };
              });
            } else if (currentEvent === 'pending_action') {
              appendMsg({
                id: `pa-${data.action_id}`,
                sender: 'Confirmation Gate',
                role: 'system',
                kind: 'pending_action',
                text: data.summary || 'Menunggu konfirmasi',
                pendingAction: {
                  actionId: data.action_id,
                  kind: data.kind,
                  summary: data.summary,
                  details: data.details,
                  expiresAt: data.expires_at,
                },
              });
            } else if (currentEvent === 'error') {
              appendMsg({
                id: `err-${Date.now()}`,
                sender: 'System',
                role: 'system',
                kind: 'error',
                text: data.message || 'Gateway error',
              });
            } else if (currentEvent === 'done') {
              setStreamingStatus(null);
              if (data.usage) {
              const added =
                Number(data.usage.input_tokens || 0) + Number(data.usage.output_tokens || 0);
              if (added > 0) {
                setState((prev) => ({ ...prev, headerTokens: prev.headerTokens + added }));
              }
              }
            }
          }
        }
      }
    } catch (err: unknown) {
      if (err instanceof Error && err.name === 'AbortError') {
        showToast('Respon dibatalkan');
      } else {
        appendMsg({
          id: `err-${Date.now()}`,
          sender: 'System',
          role: 'system',
          kind: 'error',
          text: err instanceof Error ? err.message : 'Stream gagal',
        });
      }
    } finally {
      abortControllerRef.current = null;
      setStreaming(false);
      setStreamingStatus(null);
    }
  };

  if (surface === 'office') {
    return (
      <div className="grid-2col grid-2col--office">
        <section className="fluid-sheet office-sheet">
          <div className="sheet-head">
            <h2 className="sheet-title">Virtual Office 2D</h2>
            <span className="tag tag--mint">{state.employees.length} agen aktif</span>
          </div>

          <div className="office-stage">
            <div className="office-svg-wrap">
              <svg
                ref={svgRef}
                className="office-svg"
                viewBox="0 0 640 580"
                preserveAspectRatio="xMidYMid meet"
                xmlns="http://www.w3.org/2000/svg"
                aria-label="Virtual Office 2.5D Floorplan"
              >
                {/* Soft Studio Floor */}
                <rect x="0" y="0" width="640" height="580" rx="14" fill="#faf9f6" />

                {/* 4 Airy Pastel Studio Zones */}
                <rect x="12" y="16" width="286" height="244" rx="16" fill="#f4f3ef" stroke="rgba(24,24,27,0.08)" strokeWidth="1" />
                <rect x="342" y="16" width="286" height="244" rx="16" fill="#f4f3ef" stroke="rgba(24,24,27,0.08)" strokeWidth="1" />
                <rect x="12" y="324" width="286" height="244" rx="16" fill="#f4f3ef" stroke="rgba(24,24,27,0.08)" strokeWidth="1" />
                <rect x="342" y="324" width="286" height="244" rx="16" fill="#f4f3ef" stroke="rgba(24,24,27,0.08)" strokeWidth="1" />

                {/* Cross Hallways */}
                <rect x="12" y="274" width="616" height="36" rx="10" fill="#ebe9e2" />
                <rect x="304" y="16" width="32" height="552" rx="10" fill="#ebe9e2" />
                <circle cx="320" cy="292" r="7" fill="#ffffff" stroke="rgba(24,26,31,0.1)" strokeWidth="1.5" />

                {/* Clean Pill Room Labels */}
                <g transform="translate(24, 28)">
                  <rect x="0" y="0" width="128" height="24" rx="12" fill="#ffffff" />
                  <circle cx="13" cy="12" r="4" fill="#0ea5e9" />
                  <text x="23" y="16" fontSize="11" fontWeight="700" fill="#181a1f">
                    Command Room
                  </text>
                </g>

                <g transform="translate(354, 28)">
                  <rect x="0" y="0" width="128" height="24" rx="12" fill="#ffffff" />
                  <circle cx="13" cy="12" r="4" fill="#ff6b4a" />
                  <text x="23" y="16" fontSize="11" fontWeight="700" fill="#181a1f">
                    Dev Workspace
                  </text>
                </g>

                <g transform="translate(24, 336)">
                  <rect x="0" y="0" width="120" height="24" rx="12" fill="#ffffff" />
                  <circle cx="13" cy="12" r="4" fill="#12b886" />
                  <text x="23" y="16" fontSize="11" fontWeight="700" fill="#181a1f">
                    Ops &amp; Server
                  </text>
                </g>

                <g transform="translate(494, 336)">
                  <rect x="0" y="0" width="122" height="24" rx="12" fill="#ffffff" />
                  <circle cx="13" cy="12" r="4" fill="#eab308" />
                  <text x="23" y="16" fontSize="11" fontWeight="700" fill="#181a1f">
                    Lounge Area
                  </text>
                </g>

                {/* ROOM 1: Command Strategy Table */}
                <rect x="80" y="138" width="150" height="6" rx="3" fill="rgba(24, 26, 31, 0.08)" />
                <rect x="76" y="96" width="158" height="44" rx="12" fill="#ffffff" stroke="rgba(24,26,31,0.08)" strokeWidth="1" />
                <rect x="116" y="108" width="78" height="20" rx="6" fill="#f4f3ef" stroke="rgba(24,24,27,0.08)" strokeWidth="1" />

                {/* ROOM 2: Dev Workspace Desks */}
                <StudioDesk x={368} y={66} screenColor="#ff6b4a" />
                <StudioDesk x={456} y={66} screenColor="#ff6b4a" />
                <StudioDesk x={544} y={66} screenColor="#ff6b4a" />
                <StudioDesk x={368} y={184} screenColor="#0ea5e9" />
                <StudioDesk x={456} y={184} screenColor="#0ea5e9" />
                <StudioDesk x={544} y={184} screenColor="#0ea5e9" />

                {/* ROOM 3: Ops & Server Racks + Desks */}
                <g transform="translate(22, 376)">
                  <rect x="0" y="0" width="36" height="78" rx="8" fill="#181a1f" />
                  <line x1="8" y1="16" x2="28" y2="16" stroke="#12b886" strokeWidth="2.5" strokeLinecap="round" />
                  <line x1="8" y1="28" x2="28" y2="28" stroke="#0ea5e9" strokeWidth="2.5" strokeLinecap="round" />
                  <line x1="8" y1="40" x2="28" y2="40" stroke="#12b886" strokeWidth="2.5" strokeLinecap="round" />
                  <line x1="8" y1="52" x2="28" y2="52" stroke="#facc15" strokeWidth="2.5" strokeLinecap="round" />
                </g>
                <g transform="translate(22, 468)">
                  <rect x="0" y="0" width="36" height="78" rx="8" fill="#181a1f" />
                  <line x1="8" y1="16" x2="28" y2="16" stroke="#12b886" strokeWidth="2.5" strokeLinecap="round" />
                  <line x1="8" y1="28" x2="28" y2="28" stroke="#ff6b4a" strokeWidth="2.5" strokeLinecap="round" />
                  <line x1="8" y1="40" x2="28" y2="40" stroke="#0ea5e9" strokeWidth="2.5" strokeLinecap="round" />
                </g>
                <StudioDesk x={96} y={376} screenColor="#12b886" />
                <StudioDesk x={196} y={376} screenColor="#12b886" />

                {/* ROOM 4: Lounge Sofa, Coffee Table & Plant */}
                <g transform="translate(364, 376)">
                  <rect x="2" y="34" width="136" height="6" rx="3" fill="rgba(24,26,31,0.08)" />
                  <rect x="0" y="0" width="140" height="36" rx="12" fill="#ffffff" stroke="rgba(24,26,31,0.08)" strokeWidth="1" />
                  <rect x="10" y="6" width="120" height="20" rx="8" fill="#ff6b4a" fillOpacity="0.18" />
                </g>
                <rect x="404" y="422" width="60" height="14" rx="7" fill="#ffffff" stroke="rgba(24,26,31,0.08)" strokeWidth="1" />
                <rect x="524" y="376" width="90" height="24" rx="8" fill="#ffffff" stroke="rgba(24,26,31,0.08)" strokeWidth="1" />
                <circle cx="546" cy="388" r="5" fill="#181a1f" />
                <rect x="576" y="383" width="22" height="10" rx="4" fill="#ff6b4a" />
                <circle cx="598" cy="524" r="14" fill="#12b886" fillOpacity="0.22" />
                <circle cx="598" cy="524" r="9" fill="#12b886" />

                {/* Stick-Figure Agents */}
                {state.employees.map((emp) => {
                  const m = motionMapRef.current[emp.id] || { x: 320, y: 290, currentRoom: emp.room, path: [], walkPhase: 0, isWalking: false };
                  const isSelected = state.selectedOfficeAgentId === emp.id;
                  const accent = emp.accentColor || '#0ea5e9';
                  return (
                    <g
                      key={emp.id}
                      className={`office-agent ${isSelected ? 'is-active' : ''}`}
                      data-agent-id={emp.id}
                      transform={`translate(${m.x.toFixed(1)}, ${m.y.toFixed(1)})`}
                      role="button"
                      tabIndex={0}
                      aria-label={`${emp.shortName} - ${emp.role}`}
                      onClick={() =>
                        setState((prev) => ({
                          ...prev,
                          selectedOfficeAgentId:
                            prev.selectedOfficeAgentId === emp.id ? null : emp.id,
                        }))
                      }
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault();
                          setState((prev) => ({
                            ...prev,
                            selectedOfficeAgentId:
                              prev.selectedOfficeAgentId === emp.id ? null : emp.id,
                          }));
                        }
                      }}
                    >
                      <rect className="agent-halo" x="-38" y="-44" width="76" height="72" rx="12" />
                      <ellipse cx="0" cy="21" rx="10" ry="3.5" fill="rgba(24, 26, 31, 0.14)" />
                      <rect
                        x="-36"
                        y="-42"
                        width="72"
                        height="26"
                        rx="9"
                        fill="#ffffff"
                        stroke="rgba(24, 26, 31, 0.1)"
                        strokeWidth="1"
                      />
                      <text x="0" y="-29" textAnchor="middle" fontSize="11.5" fontWeight="800" fill="#181a1f">
                        {emp.shortName}
                      </text>
                      <text x="0" y="-19" textAnchor="middle" fontSize="9.2" fontWeight="600" fill="#778092">
                        {emp.role}
                      </text>
                      <circle cx="0" cy="-6" r="5.5" fill="#ffffff" stroke={accent} strokeWidth="3" />
                      <line x1="0" y1="-0.5" x2="0" y2="11" stroke="#181a1f" strokeWidth="2.2" strokeLinecap="round" />
                      <line className="stick-arm-l" x1="0" y1="3" x2="-7" y2="7" stroke="#181a1f" strokeWidth="2" strokeLinecap="round" />
                      <line className="stick-arm-r" x1="0" y1="3" x2="7" y2="7" stroke="#181a1f" strokeWidth="2" strokeLinecap="round" />
                      <line className="stick-leg-l" x1="0" y1="11" x2="-5" y2="20" stroke="#181a1f" strokeWidth="2.2" strokeLinecap="round" />
                      <line className="stick-leg-r" x1="0" y1="11" x2="5" y2="20" stroke="#181a1f" strokeWidth="2.2" strokeLinecap="round" />
                    </g>
                  );
                })}
              </svg>
            </div>

            {/* Floating Frosted Pill Agent Dock */}
            <div className="office-dock">
              <div className="office-dock-agents">
                {state.employees.map((emp) => {
                  const active = state.selectedOfficeAgentId === emp.id;
                  return (
                    <button
                      key={emp.id}
                      type="button"
                      className={`office-dock-pill ${active ? 'is-active' : ''}`}
                      onClick={() =>
                        setState((prev) => ({
                          ...prev,
                          selectedOfficeAgentId:
                            prev.selectedOfficeAgentId === emp.id ? null : emp.id,
                        }))
                      }
                    >
                      <AgentAvatar employee={emp} size="sm" />
                      <span>{emp.shortName}</span>
                      <span className="dock-room-tag">{emp.room.split(' ')[0]}</span>
                    </button>
                  );
                })}
              </div>
              <span className="text-xs text-muted hide-mobile">Pilih agen</span>
            </div>

            {/* Soft Glass Popover */}
            {selectedOfficeAgent && (
              <div className="agent-popover" role="dialog" aria-label="Agent Status">
                <div className="flex-between">
                  <div className="flex-row">
                    <AgentAvatar employee={selectedOfficeAgent} size="sm" />
                    <div>
                      <div style={{ fontSize: '0.9rem', fontWeight: 700, lineHeight: 1.2 }}>
                        {selectedOfficeAgent.name}{' '}
                        <span className="text-xs text-muted">{selectedOfficeAgent.handle}</span>
                      </div>
                      <div className="text-xs text-muted">
                        {selectedOfficeAgent.room} ({selectedOfficeAgent.model})
                      </div>
                    </div>
                  </div>
                  <div className="flex-row">
                    <span className="tag tag--mint">
                      {selectedOfficeAgent.status || 'Active'}
                    </span>
                    <button
                      type="button"
                      className="circle-btn circle-btn--sm circle-btn--ghost"
                      aria-label="Close"
                      onClick={() =>
                        setState((prev) => ({ ...prev, selectedOfficeAgentId: null }))
                      }
                    >
                      <X size={15} strokeWidth={2} />
                    </button>
                  </div>
                </div>

                <div className="agent-popover-activity">
                  <span className="text-muted">Aktivitas:</span>{' '}
                  <strong>{selectedOfficeAgent.currentActivity}</strong>
                </div>

                <div className="flex-between" style={{ flexWrap: 'wrap', gap: 6 }}>
                  <div className="flex-row" style={{ flexWrap: 'wrap', gap: 4 }}>
                    <span className="text-xs text-muted">Pindah:</span>
                    {ROOM_NAMES.map((r) => (
                      <button
                        key={r}
                        type="button"
                        className={`soft-btn soft-btn--sm ${selectedOfficeAgent.room === r ? 'soft-btn--ink' : ''}`}
                        onClick={() => commandAgentWalkToRoom(selectedOfficeAgent, r)}
                      >
                        {r.split(' ')[0]}
                      </button>
                    ))}
                  </div>
                  <button
                    type="button"
                    className="soft-btn soft-btn--sm soft-btn--coral"
                    onClick={() =>
                      setState((prev) => ({
                        ...prev,
                        activeChannel: selectedOfficeAgent.id,
                        selectedOfficeAgentId: null,
                      }))
                    }
                  >
                    <MessageSquare size={13} strokeWidth={2.2} />
                    <span>Buka DM</span>
                  </button>
                </div>
              </div>
            )}
          </div>
        </section>

        {/* Live Activity Strip */}
        <section className="charcoal-strip">
          <div className="charcoal-head">
            <h2 className="charcoal-title">
              <span className="dot dot--mint" aria-hidden="true" />
              <span>Live Activity Log</span>
            </h2>
            <button
              type="button"
              className="soft-btn soft-btn--sm soft-btn--ticker"
              onClick={() => setState((prev) => ({ ...prev, activityLog: [] }))}
            >
              <Trash2 size={12} strokeWidth={2} />
              <span>Clear</span>
            </button>
          </div>
          <div className="activity-log">
            {state.activityLog.length === 0 ? (
              <div className="text-xs" style={{ color: 'var(--ticker-muted)' }}>
                Log aktivitas kosong.
              </div>
            ) : (
              state.activityLog.map((entry, idx) => (
                <div key={`${entry.time}-${idx}`} className="activity-log-entry">
                  <span className="activity-time">{entry.time}</span>
                  <span>{entry.text}</span>
                </div>
              ))
            )}
          </div>
        </section>
      </div>
    );
  }

  return (
    <div className={`workspace-chat-only ${artifactPanel ? 'has-artifact-panel' : ''}`}>
      <section className="fluid-sheet chat-sheet">
        <div className="sheet-head">
          <div className="flex-row">
            <button
              type="button"
              className="circle-btn circle-btn--sm"
              aria-label="Toggle Contacts & Groups"
              aria-expanded={state.chatSidebarOpen}
              title="Buka atau tutup daftar kontak dan grup"
              onClick={() =>
                setState((prev) => ({ ...prev, chatSidebarOpen: !prev.chatSidebarOpen }))
              }
            >
              <PanelLeft size={16} strokeWidth={2} />
            </button>
            <div>
              <h2 className="sheet-title" style={{ lineHeight: 1.15 }}>
                {channelTitle}
              </h2>
              <div className="sheet-sub">{channelSub}</div>
            </div>
          </div>

          <div className="flex-row" style={{ gap: 6, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
            {activeRun && runDisplayStatus && (
              <span
                className={`tag ${
                  runDisplayStatus === 'running'
                    ? 'tag--sky'
                    : runDisplayStatus === 'completed'
                      ? 'tag--mint'
                      : 'tag--coral'
                }`}
                title={activeRun.error || activeRun.last_status || ''}
              >
                <span
                  className={`dot ${
                    runDisplayStatus === 'running'
                      ? 'dot--sky'
                      : runDisplayStatus === 'completed'
                        ? 'dot--mint'
                        : 'dot--coral'
                  }`}
                />
                {runDisplayStatus === 'running'
                  ? `${activeRun.agent_handle || 'Agent'} · ${activeRun.last_status || 'Bekerja...'}`
                  : runDisplayStatus === 'completed'
                    ? 'Selesai'
                    : runDisplayStatus === 'interrupted'
                      ? 'Terhenti'
                      : 'Gagal'}
              </span>
            )}
            <span className="tag tag--sky">{state.mode} Mode</span>
          </div>
        </div>

        <div className={`chat-hub-layout ${state.chatSidebarOpen ? 'is-sidebar-open' : ''}`}>
          {/* Collapsible Contacts Rail */}
          <div className="chat-channels">
            <button
              type="button"
              className={`channel-btn ${state.activeChannel === 'group' ? 'is-active' : ''}`}
              onClick={() => setState((prev) => ({ ...prev, activeChannel: 'group' }))}
            >
              <AgentAvatar initials="GR" accentColor="#181a1f" size="sm" />
              <span className="channel-meta">
                <span className="channel-name">Main Group</span>
                <span className="channel-role">Semua Tim</span>
              </span>
            </button>

            {state.employees.map((emp) => {
              const canDm = emp.dmAllowed && emp.invokedBy.includes('user');
              return (
                <button
                  key={emp.id}
                  type="button"
                  disabled={!canDm}
                  title={canDm ? `DM ${emp.name}` : `${emp.name} tidak bisa di-DM langsung`}
                  className={`channel-btn ${state.activeChannel === emp.id ? 'is-active' : ''}`}
                  style={!canDm ? { opacity: 0.5, cursor: 'not-allowed' } : undefined}
                  onClick={() => canDm && setState((prev) => ({ ...prev, activeChannel: emp.id }))}
                >
                  <AgentAvatar employee={emp} size="sm" />
                  <span className="channel-meta">
                    <span className="channel-name">{emp.name}</span>
                    <span className="channel-role">
                      {emp.handle} · {canDm ? emp.role : 'No DM'}
                    </span>
                  </span>
                </button>
              );
            })}
          </div>

          {/* Fluid Chat Thread */}
          <div
            className="chat-thread"
            onDragOver={(e) => {
              if (readOnly || streaming) return;
              if (e.dataTransfer?.types?.includes('Files')) {
                e.preventDefault();
                setChatDragOver(true);
              }
            }}
            onDragLeave={(e) => {
              if (!e.currentTarget.contains(e.relatedTarget as Node)) {
                setChatDragOver(false);
              }
            }}
            onDrop={(e) => {
              e.preventDefault();
              setChatDragOver(false);
              if (readOnly || streaming) return;
              if (e.dataTransfer?.files?.length) {
                handleAttachFiles(e.dataTransfer.files);
              }
            }}
          >
            {chatDragOver && (
              <div className="chat-drop-overlay">Lepas file untuk melampirkan ke chat</div>
            )}
            <div className="chat-messages" ref={chatMessagesRef}>
              {messages.length === 0 ? (
                <div className="lumia-empty-greeting">
                  <div className="lumia-greeting-row">
                    <HermesLogoMark size={40} theme={theme} />
                    <h2 className="lumia-greeting-text">{greeting}</h2>
                  </div>
                  <p className="lumia-greeting-sub">One Companion. Endless Possibilities.</p>
                </div>
              ) : (
                messages.map((m, idx) => {
                  if (m.kind === 'delegation') {
                    return (
                      <div key={m.id || idx} style={{ display: 'flex', justifyContent: 'center' }}>
                        <span className="tag tag--sky">{m.text}</span>
                      </div>
                    );
                  }
                  if (m.kind === 'pending_action' && m.pendingAction) {
                    const pa = m.pendingAction;
                    return (
                      <div
                        key={m.id || idx}
                        className="soft-stat-card"
                        style={{ border: '1px solid var(--coral)', padding: 12 }}
                      >
                        <div className="flex-between" style={{ marginBottom: 4 }}>
                          <strong className="text-xs">Konfirmasi ({pa.kind})</strong>
                          {pa.resolved && (
                            <span className={`tag ${pa.resolved === 'approved' ? 'tag--mint' : 'tag--coral'}`}>
                              {pa.resolved}
                            </span>
                          )}
                        </div>
                        <div className="text-sm" style={{ marginBottom: 8 }}>{pa.summary}</div>
                        {!pa.resolved && (
                          <div className="flex-row" style={{ gap: 8 }}>
                            <button
                              type="button"
                              className="soft-btn soft-btn--sm soft-btn--ink"
                              onClick={() =>
                                handleResolveInlineAction(state.activeSessionId, state.activeChannel, m.id || String(idx), pa.actionId, 'approve')
                              }
                            >
                              Setujui
                            </button>
                            <button
                              type="button"
                              className="soft-btn soft-btn--sm"
                              onClick={() =>
                                setArtifactPanel({
                                  title: `Review: ${pa.kind}`,
                                  lang: 'txt',
                                  content: pa.details || pa.summary,
                                  tab: 'edit',
                                  actionId: pa.actionId,
                                  msgId: m.id || String(idx),
                                  actionKind: pa.kind,
                                })
                              }
                            >
                              <Eye size={12} />
                              <span>Review</span>
                            </button>
                            <button
                              type="button"
                              className="soft-btn soft-btn--sm soft-btn--coral"
                              onClick={() =>
                                handleResolveInlineAction(state.activeSessionId, state.activeChannel, m.id || String(idx), pa.actionId, 'reject')
                              }
                            >
                              Tolak
                            </button>
                          </div>
                        )}
                      </div>
                    );
                  }
                  const senderEmp = m.role === 'agent' ? findEmployeeBySender(m.sender) : null;
                  return (
                    <div
                      key={m.id || idx}
                      className={`chat-row chat-row--${m.role === 'user' ? 'user' : 'agent'}`}
                    >
                      {m.role === 'user' ? (
                        <AgentAvatar initials="ME" accentColor="#181a1f" size="sm" title="You" />
                      ) : (
                        <AgentAvatar
                          employee={senderEmp}
                          initials={m.sender.replace(/^@/, '').slice(0, 2).toUpperCase()}
                          accentColor={m.kind === 'error' ? '#ef4444' : senderEmp?.accentColor || '#0ea5e9'}
                          size="sm"
                          title={m.sender}
                        />
                      )}
                      <div
                        className={`chat-bubble chat-bubble--${m.role === 'user' ? 'user' : 'agent'}`}
                        style={m.kind === 'error' ? { borderColor: 'var(--coral)', color: 'var(--coral)' } : undefined}
                      >
                        <div className="chat-sender">{senderEmp ? senderEmp.handle : m.sender}</div>
                        {m.attachments && m.attachments.length > 0 && (
                          <div className="flex-row" style={{ flexWrap: 'wrap', gap: 6, marginBottom: m.text ? 6 : 0 }}>
                            {m.attachments.map((att, aIdx) =>
                              att.isImage ? (
                                <a key={aIdx} href={att.url} target="_blank" rel="noopener noreferrer" title={att.filename}>
                                  <img
                                    src={att.url}
                                    alt={att.filename}
                                    style={{ maxWidth: 160, maxHeight: 120, borderRadius: 8, objectFit: 'cover', border: '1px solid rgba(255,255,255,0.2)' }}
                                  />
                                </a>
                              ) : (
                                <a
                                  key={aIdx}
                                  href={att.url}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="tag tag--soft"
                                  style={{ textDecoration: 'none', gap: 4 }}
                                >
                                  <FileText size={12} />
                                  <span>{att.filename}</span>
                                </a>
                              )
                            )}
                          </div>
                        )}
                        <div className="chat-bubble-body"><ChatMarkdown content={m.text} onOpenPanel={openCodeArtifact} /></div>
                        <div className="chat-bubble-actions">
                          <button
                            type="button"
                            className="chat-action-btn"
                            title="Balas pesan atau teks yang diblok"
                            onClick={() => {
                              const sel = typeof window !== 'undefined' ? window.getSelection()?.toString().trim() : '';
                              const snippet = (sel || m.text || '').replace(/\s+/g, ' ').slice(0, 180);
                              if (!snippet) return;
                              setReplyTo({ sender: m.sender, text: snippet });
                              chatInputRef.current?.focus();
                            }}
                          >
                            <CornerUpLeft size={12} strokeWidth={2} />
                            <span>Reply</span>
                          </button>
                          {m.role === 'user' && !readOnly && !streaming && (
                            <button
                              type="button"
                              className="chat-action-btn"
                              title="Edit ulang pesan ini"
                              onClick={() => {
                                setChatInput(m.text);
                                chatInputRef.current?.focus();
                              }}
                            >
                              <Pencil size={12} strokeWidth={2} />
                              <span>Edit</span>
                            </button>
                          )}
                        </div>
                      </div>
                    </div>
                  );
                })
              )}
              {streaming && streamingStatus && (
                <div className="chat-status-indicator" aria-live="polite">
                  <span className="dot dot--sky" />
                  <span>{streamingStatus}</span>
                </div>
              )}
            </div>

            <form className="chat-composer-wrap" onSubmit={handleChatSubmit}>
              {replyTo && (
                <div className="chat-reply-bar">
                  <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    Membalas <strong>{replyTo.sender}</strong>: {replyTo.text}
                  </span>
                  <button
                    type="button"
                    aria-label="Batal balas"
                    onClick={() => setReplyTo(null)}
                    style={{ background: 'none', border: 'none', cursor: 'pointer', padding: 2, display: 'flex', color: 'inherit' }}
                  >
                    <X size={13} />
                  </button>
                </div>
              )}
              {attachments.length > 0 && (
                <div className="flex-row" style={{ flexWrap: 'wrap', gap: 6, marginBottom: 8 }}>
                  {attachments.map((att, idx) => (
                    <div
                      key={`${att.url}-${idx}`}
                      className="tag tag--soft"
                      style={{ gap: 6, padding: '4px 8px', alignItems: 'center' }}
                    >
                      {att.isImage ? (
                        <img
                          src={att.url}
                          alt={att.filename}
                          style={{ width: 22, height: 22, borderRadius: 4, objectFit: 'cover' }}
                        />
                      ) : (
                        <FileText size={13} />
                      )}
                      <span className="text-xs" style={{ maxWidth: 140, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {att.filename}
                      </span>
                      <button
                        type="button"
                        aria-label={`Hapus ${att.filename}`}
                        onClick={() => setAttachments((prev) => prev.filter((_, i) => i !== idx))}
                        style={{ background: 'none', border: 'none', cursor: 'pointer', padding: 0, display: 'flex', color: 'inherit' }}
                      >
                        <X size={12} />
                      </button>
                    </div>
                  ))}
                </div>
              )}
              <div className="chat-capsule">
                <input
                  ref={fileInputRef}
                  type="file"
                  multiple
                  hidden
                  disabled={readOnly || streaming || uploadingFile}
                  onChange={(e) => {
                    if (e.target.files) handleAttachFiles(e.target.files);
                  }}
                />
                <button
                  type="button"
                  className="soft-btn soft-btn--sm soft-btn--ghost"
                  style={{ padding: '6px 8px', borderRadius: 999 }}
                  disabled={readOnly || streaming || uploadingFile}
                  title="Tambah dokumen atau gambar"
                  aria-label="Tambah dokumen atau gambar"
                  onClick={() => fileInputRef.current?.click()}
                >
                  <Paperclip size={15} strokeWidth={2} />
                </button>
                <textarea
                  ref={chatInputRef}
                  rows={1}
                  className="chat-capsule-input"
                  disabled={readOnly || streaming}
                  placeholder={uploadingFile ? 'Mengunggah lampiran...' : readOnly ? 'Mode read-only (gateway/bridge down)' : `Kirim pesan ke ${channelTitle}... (Shift+Enter untuk baris baru)`}
                  value={chatInput}
                  onChange={(e) => {
                    setChatInput(e.target.value);
                    const el = e.currentTarget;
                    el.style.height = 'auto';
                    el.style.height = `${Math.min(el.scrollHeight, 140)}px`;
                  }}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                      e.preventDefault();
                      handleChatSubmit(e as unknown as React.FormEvent);
                    }
                  }}
                  onPaste={(e) => {
                    const files = e.clipboardData?.files;
                    if (files && files.length > 0) {
                      e.preventDefault();
                      handleAttachFiles(files);
                    }
                  }}
                />
                {streaming ? (
                  <button
                    type="button"
                    className="chat-capsule-send"
                    style={{ background: 'var(--danger)' }}
                    onClick={() => abortControllerRef.current?.abort()}
                  >
                    <span>Stop</span>
                    <Square size={13} strokeWidth={2.2} />
                  </button>
                ) : (
                  <button type="submit" className="chat-capsule-send" disabled={readOnly || uploadingFile}>
                    <span>Kirim</span>
                    <Send size={14} strokeWidth={2.2} />
                  </button>
                )}
              </div>
            </form>
          </div>
        </div>
      </section>

      {artifactPanel && (
        <aside className="artifact-panel" aria-label="Artifact Preview & Export">
          <div className="artifact-panel-head">
            <div style={{ minWidth: 0 }}>
              <strong style={{ fontSize: '0.9rem', display: 'block', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {artifactPanel.title}
              </strong>
            </div>
            <div className="flex-row" style={{ gap: 6 }}>
              <div className="segmented" role="tablist">
                <button
                  type="button"
                  role="tab"
                  aria-selected={artifactPanel.tab === 'preview'}
                  className={`segmented-item ${artifactPanel.tab === 'preview' ? 'is-active' : ''}`}
                  onClick={() => setArtifactPanel((p) => (p ? { ...p, tab: 'preview' } : null))}
                >
                  <span>Preview</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={artifactPanel.tab === 'edit'}
                  className={`segmented-item ${artifactPanel.tab === 'edit' ? 'is-active' : ''}`}
                  onClick={() => setArtifactPanel((p) => (p ? { ...p, tab: 'edit' } : null))}
                >
                  <span>Code / Edit</span>
                </button>
              </div>
              <button
                type="button"
                className="circle-btn circle-btn--sm circle-btn--ghost"
                aria-label="Tutup panel"
                onClick={() => setArtifactPanel(null)}
              >
                <X size={15} />
              </button>
            </div>
          </div>

          <div className="artifact-panel-toolbar">
            <button type="button" className="soft-btn soft-btn--sm" onClick={handleDownloadArtifact}>
              <Download size={13} />
              <span>Download</span>
            </button>
            <button
              type="button"
              className="soft-btn soft-btn--sm"
              disabled={exportingDrive}
              onClick={() => handleExportDrive(artifactPanel.lang === 'csv' ? 'sheet' : 'doc')}
            >
              <ExternalLink size={13} />
              <span>{artifactPanel.lang === 'csv' ? 'Buka di Sheets' : 'Buka di Docs'}</span>
            </button>
            <button
              type="button"
              className={`soft-btn soft-btn--sm ${ghOpen ? 'soft-btn--ink' : ''}`}
              onClick={() => setGhOpen((v) => !v)}
            >
              <GitBranch size={13} />
              <span>Push GitHub</span>
            </button>
            {artifactPanel.actionId && (
              <>
                <button
                  type="button"
                  className="soft-btn soft-btn--sm soft-btn--ink"
                  onClick={async () => {
                    await handleResolveInlineAction(
                      state.activeSessionId,
                      state.activeChannel,
                      artifactPanel.msgId || '',
                      artifactPanel.actionId!,
                      'approve'
                    );
                    setArtifactPanel(null);
                  }}
                >
                  <span>Setujui</span>
                </button>
                <button
                  type="button"
                  className="soft-btn soft-btn--sm soft-btn--coral"
                  onClick={async () => {
                    await handleResolveInlineAction(
                      state.activeSessionId,
                      state.activeChannel,
                      artifactPanel.msgId || '',
                      artifactPanel.actionId!,
                      'reject'
                    );
                    setArtifactPanel(null);
                  }}
                >
                  <span>Tolak</span>
                </button>
              </>
            )}
          </div>

          {ghOpen && (
            <form onSubmit={handlePushGithub} className="artifact-gh-form">
              <input
                type="text"
                className="input mono"
                placeholder="Repo path di VPS (mis. /home/wortellemez/Hermes-AI)"
                value={ghRepoPath}
                onChange={(e) => setGhRepoPath(e.target.value)}
              />
              <div className="flex-row" style={{ gap: 6 }}>
                <input
                  type="text"
                  className="input mono"
                  style={{ flex: 1 }}
                  placeholder="File path relatif (mis. src/app/page.tsx)"
                  value={ghFilePath}
                  onChange={(e) => setGhFilePath(e.target.value)}
                />
                <input
                  type="text"
                  className="input"
                  style={{ flex: 1 }}
                  placeholder="Pesan commit"
                  value={ghCommitMsg}
                  onChange={(e) => setGhCommitMsg(e.target.value)}
                />
                <button type="submit" className="soft-btn soft-btn--sm soft-btn--ink" disabled={pushingGh}>
                  <span>{pushingGh ? 'Pushing...' : 'Push'}</span>
                </button>
              </div>
            </form>
          )}

          <div className="artifact-panel-body">
            {artifactPanel.tab === 'preview' ? (
              artifactPanel.lang === 'html' || artifactPanel.lang === 'svg' ? (
                <iframe
                  title="Live HTML Preview"
                  sandbox="allow-scripts"
                  srcDoc={artifactPanel.content}
                  className="artifact-iframe"
                />
              ) : (
                <div className="artifact-preview-prose">
                  <ChatMarkdown content={artifactPanel.content} />
                </div>
              )
            ) : (
              <textarea
                className="textarea mono artifact-editor"
                value={artifactPanel.content}
                onChange={(e) =>
                  setArtifactPanel((p) => (p ? { ...p, content: e.target.value } : null))
                }
              />
            )}
          </div>
        </aside>
      )}
    </div>
  );
}
