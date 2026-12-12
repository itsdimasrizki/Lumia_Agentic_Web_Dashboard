'use client';

import React, { useState, useEffect, useRef } from 'react';
import {
  Plus,
  LayoutGrid,
  List,
  MessageSquare,
  Upload,
  Download,
  Trash2,
  Save,
  X,
  FolderUp,
} from 'lucide-react';
import { useWorkspace, AGENT_ACCENTS } from '@/context/WorkspaceContext';
import { AgentAvatar, Switch } from '@/components/ui/Primitives';
import { apiRequest, ETagConflictError } from '@/lib/apiClient';
import { ConflictDialog } from '@/components/ConflictDialog';
import type { McpPermission } from '@/types/hermes';

const CHARACTER_ASSETS = [
  { id: 'stick-default', label: 'Stick Figure (Default Base)' },
  { id: 'pixel-lead', label: 'Pixel Art — Lead / Manager' },
  { id: 'pixel-dev-a', label: 'Pixel Art — Dev Style A' },
  { id: 'pixel-dev-b', label: 'Pixel Art — Dev Style B' },
  { id: 'pixel-ops', label: 'Pixel Art — Ops / SysAdmin' },
  { id: 'chibi-vector', label: 'Flat Vector — Chibi Avatar' },
  { id: 'custom-sprite', label: 'Custom Asset (Upload Later)' },
];

const CORE_TOOLS = new Set(['terminal', 'read_file', 'playwright']);

function parseMcpsInput(raw: string): McpPermission[] {
  return raw
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean)
    .map((item) => {
      const [namePart, modePart] = item.split(':').map((s) => s.trim());
      const mode: 'ro' | 'rw' = modePart === 'rw' ? 'rw' : 'ro';
      return { name: namePart, mode };
    })
    .filter((m) => m.name.length > 0);
}

function formatMcpsInput(mcps: McpPermission[]): string {
  return (mcps || []).map((m) => `${m.name}:${m.mode}`).join(', ');
}

export function TeamPage() {
  const {
    state,
    setState,
    showToast,
    addActivityLog,
    readOnly,
    etags,
    refreshAgents,
    refreshSkills,
    refreshConfigFiles,
  } = useWorkspace();

  const ppInputRef = useRef<HTMLInputElement | null>(null);
  const skillInputRef = useRef<HTMLInputElement | null>(null);
  const benchRef = useRef<HTMLFormElement | null>(null);
  const [creatingNew, setCreatingNew] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const [saving, setSaving] = useState(false);
  const [uploadingSkill, setUploadingSkill] = useState(false);
  const [ppDragOver, setPpDragOver] = useState(false);
  const [skillSource, setSkillSource] = useState('');
  const [installingSource, setInstallingSource] = useState(false);

  const selected = state.selectedEmployeeId
    ? state.employees.find((e) => e.id === state.selectedEmployeeId) || null
    : null;

  const [name, setName] = useState('');
  const [handle, setHandle] = useState('');
  const [role, setRole] = useState('');
  const [model, setModel] = useState('');
  const [teamModelMode, setTeamModelMode] = useState<'dropdown' | 'manual'>('dropdown');
  const [thinking, setThinking] = useState(false);
  const [characterAsset, setCharacterAsset] = useState('stick-default');
  const [soulPrompt, setSoulPrompt] = useState('');
  const [tools, setTools] = useState({ terminal: false, read_file: false, playwright: false });
  const [extraToolsText, setExtraToolsText] = useState('');
  const [routingKeywordsText, setRoutingKeywordsText] = useState('');
  const [allowedMcpsText, setAllowedMcpsText] = useState('');
  const [defaultSkillsText, setDefaultSkillsText] = useState('');
  const [defaultSkillSearch, setDefaultSkillSearch] = useState('');
  const [invokedBy, setInvokedBy] = useState<string[]>(['lead', 'user']);
  const [dmAllowed, setDmAllowed] = useState(true);

  const [conflict, setConflict] = useState<{
    action: 'save' | 'delete';
    localJson: string;
    latestJson: string;
    latestEtag: string | null;
  } | null>(null);

  useEffect(() => {
    if (selected) {
      setCreatingNew(false);
      setName(selected.name);
      setHandle(selected.handle);
      setRole(selected.role);
      setModel(selected.model);
      setThinking(selected.thinking);
      setCharacterAsset(selected.characterAsset || 'stick-default');
      setSoulPrompt(selected.soulPrompt);
      setTools({ ...selected.tools });
      const extras = (selected.allowedTools || []).filter((t) => !CORE_TOOLS.has(t));
      setExtraToolsText(extras.join(', '));
      setRoutingKeywordsText((selected.routingKeywords || []).join(', '));
      setAllowedMcpsText(formatMcpsInput(selected.allowedMcps || []));
      setDefaultSkillsText((selected.defaultSkills || []).join(', '));
      setInvokedBy(selected.invokedBy?.length ? [...selected.invokedBy] : ['lead', 'user']);
      setDmAllowed(Boolean(selected.dmAllowed));
    } else if (!creatingNew) {
      setName('');
      setHandle('');
      setRole('');
      setModel('default');
      setThinking(false);
      setCharacterAsset('stick-default');
      setSoulPrompt('');
      setTools({ terminal: false, read_file: false, playwright: false });
      setExtraToolsText('');
      setRoutingKeywordsText('');
      setAllowedMcpsText('');
      setDefaultSkillsText('');
      setInvokedBy(['lead', 'user']);
      setDmAllowed(true);
    }
  }, [selected, creatingNew]);

  const buildUpdatePayload = () => {
    if (!selected) return null;
    const rawHandle = handle.trim();
    const formattedHandle = rawHandle.startsWith('@')
      ? rawHandle
      : `@${rawHandle || selected.shortName}`;

    const mergedTools: string[] = [];
    if (tools.terminal) mergedTools.push('terminal');
    if (tools.read_file) mergedTools.push('read_file');
    if (tools.playwright) mergedTools.push('playwright');
    extraToolsText
      .split(',')
      .map((s) => s.trim())
      .filter((s) => s && !mergedTools.includes(s))
      .forEach((s) => mergedTools.push(s));

    const routing_keywords = routingKeywordsText
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);

    const allowed_mcps = parseMcpsInput(allowedMcpsText);
    const cleanInvoked = invokedBy.length > 0 ? invokedBy : ['lead'];

    return {
      name: name.trim() || selected.name,
      handle: formattedHandle,
      role: role.trim() || selected.role,
      model: model.trim() || 'default',
      thinking_mode: thinking,
      persona_prompt: soulPrompt,
      allowed_tools: mergedTools,
      allowed_mcps,
      default_skills: defaultSkillsText
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean),
      routing_keywords,
      invoked_by: cleanInvoked,
      dm_allowed: dmAllowed,
      badge_color: selected.accentColor,
    };
  };

  const handleAddEmployee = () => {
    if (readOnly || saving) return;
    const idx = state.employees.length + 1;
    setState((prev) => ({ ...prev, selectedEmployeeId: null }));
    setCreatingNew(true);
    setName(`Agent ${idx}`);
    setHandle(`@Agent${idx}`);
    setRole('Custom Specialist');
    setModel('default');
    setThinking(false);
    setCharacterAsset('stick-default');
    setSoulPrompt('Bantu menyelesaikan tugas workspace secara ringkas dan akurat.');
    setTools({ terminal: false, read_file: true, playwright: false });
    setExtraToolsText('');
    setRoutingKeywordsText('');
    setAllowedMcpsText('');
    setInvokedBy(['lead', 'user']);
    setDmAllowed(true);
    setTimeout(() => benchRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }), 50);
  };

  const createNewEmployee = async () => {
    if (readOnly || saving) return;
    if (!name.trim()) {
      showToast('Nama agent wajib diisi');
      return;
    }
    setSaving(true);
    try {
      const rawHandle = handle.trim();
      const formattedHandle = rawHandle
        ? (rawHandle.startsWith('@') ? rawHandle : `@${rawHandle}`)
        : `@${name.trim().replace(/\s+/g, '')}`;
      const mergedTools: string[] = [];
      if (tools.terminal) mergedTools.push('terminal');
      if (tools.read_file) mergedTools.push('read_file');
      if (tools.playwright) mergedTools.push('playwright');
      extraToolsText
        .split(',')
        .map((s) => s.trim())
        .filter((s) => s && !mergedTools.includes(s))
        .forEach((s) => mergedTools.push(s));
      const suffix = String(Date.now()).slice(-4);
      const slug = name.trim().toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'custom';
      const accentColor = AGENT_ACCENTS[state.employees.length % AGENT_ACCENTS.length];
      const payload = {
        id: `agent-${slug}-${suffix}`,
        name: name.trim(),
        handle: formattedHandle,
        role: role.trim() || 'Custom Specialist',
        model: model.trim() || 'default',
        thinking_mode: thinking,
        badge_color: accentColor,
        persona_prompt: soulPrompt,
        allowed_tools: mergedTools,
        allowed_mcps: parseMcpsInput(allowedMcpsText),
        default_skills: defaultSkillsText
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean),
        routing_keywords: routingKeywordsText.split(',').map((s) => s.trim()).filter(Boolean),
        invoked_by: invokedBy.length > 0 ? invokedBy : ['lead'],
        dm_allowed: dmAllowed,
      };
      const res = await apiRequest<{ id: string; handle: string }>('/api/agents', {
        method: 'POST',
        body: payload,
      });
      setCreatingNew(false);
      const chosenSkills = defaultSkillsText.split(',').map((s) => s.trim()).filter(Boolean);
      await enableDefaultSkillsIfNeeded(chosenSkills);
      await Promise.all([refreshAgents(), refreshConfigFiles()]);
      setState((prev) => ({ ...prev, selectedEmployeeId: res.data.id }));
      addActivityLog(`[Team] Added employee ${res.data.handle}`);
      showToast(`Agent ditambahkan & SOUL.md disinkronkan: ${res.data.handle}`);
    } catch (err: any) {
      showToast(err?.message || 'Gagal menambah agent');
    } finally {
      setSaving(false);
    }
  };

  const handleUploadPp = async (file: File) => {
    if (!selected || readOnly) return;
    try {
      const fd = new FormData();
      fd.append('file', file);
      const res = await fetch(`/api/agents/${encodeURIComponent(selected.id)}/avatar`, {
        method: 'POST',
        body: fd,
      });
      if (!res.ok) {
        const errBody = await res.json().catch(() => ({}));
        throw new Error(errBody?.message || `Upload gagal (${res.status})`);
      }

      // Immediate local preview
      const reader = new FileReader();
      reader.onload = () => {
        const dataUrl = String(reader.result || '');
        setState((prev) => ({
          ...prev,
          employees: prev.employees.map((e) =>
            e.id === selected.id ? { ...e, avatarUrl: dataUrl } : e
          ),
        }));
      };
      reader.readAsDataURL(file);

      await refreshAgents();
      const freshUrl = `/api/agents/${encodeURIComponent(selected.id)}/avatar?t=${Date.now()}`;
      setState((prev) => ({
        ...prev,
        employees: prev.employees.map((e) =>
          e.id === selected.id ? { ...e, avatarUrl: freshUrl } : e
        ),
      }));
      addActivityLog(`[Team] Uploaded avatar for ${selected.handle}`);
      showToast('Avatar berhasil diunggah ke server');
    } catch (err: any) {
      showToast(err?.message || 'Gagal mengunggah avatar');
    }
  };

  const saveProfileWithEtag = async (overrideEtag?: string | null) => {
    if (!selected || readOnly) return;
    const payload = buildUpdatePayload();
    if (!payload) return;

    setSaving(true);
    try {
      const ifMatch = overrideEtag ?? etags.agents;
      const headers: Record<string, string> = {};
      if (ifMatch) headers['If-Match'] = ifMatch;

      await apiRequest(`/api/agents/${encodeURIComponent(selected.id)}`, {
        method: 'PUT',
        headers,
        body: payload,
      });

      // Preserve characterAsset preference in client state
      setState((prev) => ({
        ...prev,
        employees: prev.employees.map((e) =>
          e.id === selected.id ? { ...e, characterAsset } : e
        ),
      }));

      const chosenSkills = defaultSkillsText.split(',').map((s) => s.trim()).filter(Boolean);
      await enableDefaultSkillsIfNeeded(chosenSkills);
      await Promise.all([refreshAgents(), refreshConfigFiles()]);
      setConflict(null);
      addActivityLog(`[Team] Saved & synced SOUL.md for ${payload.handle}`);
      showToast(`Agent & SOUL.md tersimpan (${payload.handle})`);
    } catch (err: any) {
      if (err instanceof ETagConflictError) {
        try {
          const latest = await apiRequest<{ agents: any[] }>('/api/agents');
          const latestAgent = (latest.data.agents || []).find((a) => a.id === selected.id);
          setConflict({
            action: 'save',
            localJson: JSON.stringify(payload, null, 2),
            latestJson: JSON.stringify(latestAgent || latest.data.agents, null, 2),
            latestEtag: latest.etag,
          });
        } catch {
          setConflict({
            action: 'save',
            localJson: JSON.stringify(payload, null, 2),
            latestJson: '',
            latestEtag: null,
          });
        }
      } else {
        showToast(err?.message || 'Gagal menyimpan profil agent');
      }
    } finally {
      setSaving(false);
    }
  };

  const handleSaveProfile = (e: React.FormEvent) => {
    e.preventDefault();
    if (creatingNew) {
      createNewEmployee();
    } else {
      saveProfileWithEtag();
    }
  };

  const deleteEmployeeWithEtag = async (overrideEtag?: string | null) => {
    if (!selected || readOnly) return;
    if (selected.isLead) {
      showToast('Agent Lead tidak dapat dihapus.');
      return;
    }
    setSaving(true);
    try {
      const ifMatch = overrideEtag ?? etags.agents;
      const headers: Record<string, string> = {};
      if (ifMatch) headers['If-Match'] = ifMatch;

      await apiRequest(`/api/agents/${encodeURIComponent(selected.id)}`, {
        method: 'DELETE',
        headers,
      });

      const removed = selected.handle;
      setState((prev) => ({ ...prev, selectedEmployeeId: null }));
      await Promise.all([refreshAgents(), refreshConfigFiles()]);
      setConflict(null);
      addActivityLog(`[Team] Deleted employee ${removed}`);
      showToast(`Dihapus & SOUL.md disinkronkan: ${removed}`);
    } catch (err: any) {
      if (err instanceof ETagConflictError) {
        try {
          const latest = await apiRequest<{ agents: any[] }>('/api/agents');
          setConflict({
            action: 'delete',
            localJson: `DELETE ${selected.id} (${selected.handle})`,
            latestJson: JSON.stringify(latest.data.agents, null, 2),
            latestEtag: latest.etag,
          });
        } catch {
          setConflict({
            action: 'delete',
            localJson: `DELETE ${selected.id}`,
            latestJson: '',
            latestEtag: null,
          });
        }
      } else {
        showToast(err?.message || 'Gagal menghapus agent');
      }
    } finally {
      setSaving(false);
    }
  };

  const installSkillFile = async (file: File) => {
    if (readOnly || uploadingSkill) return;
    if (!file.name.toLowerCase().endsWith('.zip')) {
      showToast('Import skill memerlukan arsip .zip yang berisi SKILL.md');
      return;
    }
    setUploadingSkill(true);
    try {
      const fd = new FormData();
      fd.append('file', file);
      const res = await fetch('/api/skills/import', {
        method: 'POST',
        body: fd,
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(body?.message || `Import gagal (${res.status})`);
      }
      await refreshSkills();
      addActivityLog(`[Skills] Imported "${body.slug}" (default OFF)`);
      showToast(`Skill terpasang (default OFF): ${body.slug}. Aktifkan lewat toggle bila siap.`);
    } catch (err: any) {
      showToast(err?.message || 'Gagal mengimpor skill');
    } finally {
      setUploadingSkill(false);
      if (skillInputRef.current) skillInputRef.current.value = '';
    }
  };

  const installSkillFromSource = async (e: React.FormEvent) => {
    e.preventDefault();
    const clean = skillSource.trim();
    if (!clean || readOnly || installingSource) return;
    setInstallingSource(true);
    try {
      const res = await apiRequest<{ installed: Array<{ slug: string }> }>('/api/skills/install', {
        method: 'POST',
        body: { source: clean },
      });
      const names = (res.data.installed || []).map((x) => x.slug).join(', ');
      setSkillSource('');
      await refreshSkills();
      addActivityLog(`[Skills] Installed from source: ${names}`);
      showToast(`Skill terpasang (default OFF): ${names}`);
    } catch (err: any) {
      showToast(err?.message || 'Gagal menginstall skill dari link/perintah');
    } finally {
      setInstallingSource(false);
    }
  };

  const enableDefaultSkillsIfNeeded = async (slugs: string[]) => {
    const offTargets = slugs.filter((slug) => {
      const sk = state.skills.find((x) => x.id === slug);
      return sk && !sk.enabled;
    });
    if (offTargets.length === 0) return;
    await Promise.all(
      offTargets.map((slug) =>
        apiRequest(`/api/skills/${encodeURIComponent(slug)}/toggle`, {
          method: 'POST',
          body: { enabled: true },
        }).catch(() => null)
      )
    );
    await refreshSkills();
  };

  const handleDeleteSkill = async (slug: string) => {
    if (readOnly) return;
    if (typeof window !== 'undefined' && !window.confirm(`Hapus skill "${slug}" secara permanen?`)) {
      return;
    }
    try {
      await apiRequest(`/api/skills/${encodeURIComponent(slug)}`, { method: 'DELETE' });
      await refreshSkills();
      addActivityLog(`[Skills] Deleted ${slug}`);
      showToast(`Skill ${slug} dihapus`);
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Gagal menghapus skill');
    }
  };

  const handleToggleSkill = async (slug: string, next: boolean) => {
    if (readOnly) return;
    try {
      await apiRequest(`/api/skills/${encodeURIComponent(slug)}/toggle`, {
        method: 'POST',
        body: { enabled: next },
      });
      await refreshSkills();
      addActivityLog(`[Skills] ${slug} -> ${next ? 'ON' : 'OFF'}`);
    } catch (err: any) {
      showToast(err?.message || 'Gagal toggle skill');
    }
  };

  const toggleInvokedBy = (source: string) => {
    setInvokedBy((prev) =>
      prev.includes(source) ? prev.filter((x) => x !== source) : [...prev, source]
    );
  };

  return (
    <div className="grid-2col grid-2col--team">
      {/* Left Column: Employee Studio & Edit Profile */}
      <section className="fluid-sheet">
        <div className="sheet-head">
          <div className="flex-row">
            <h2 className="sheet-title">Employee Studio</h2>
            <span className="tag tag--soft tabular">{state.employees.length}</span>
          </div>

          <div className="flex-row">
            <div className="segmented" role="group" aria-label="Roster View Mode">
              <button
                type="button"
                className={`segmented-item ${state.rosterViewMode === 'card' ? 'is-active' : ''}`}
                onClick={() => setState((prev) => ({ ...prev, rosterViewMode: 'card' }))}
              >
                <LayoutGrid size={14} strokeWidth={1.9} />
                <span>Card</span>
              </button>
              <button
                type="button"
                className={`segmented-item ${state.rosterViewMode === 'list' ? 'is-active' : ''}`}
                onClick={() => setState((prev) => ({ ...prev, rosterViewMode: 'list' }))}
              >
                <List size={14} strokeWidth={1.9} />
                <span>List</span>
              </button>
            </div>

            <button
              type="button"
              className="soft-btn soft-btn--coral soft-btn--sm"
              disabled={readOnly || saving}
              onClick={handleAddEmployee}
            >
              <Plus size={14} strokeWidth={2.2} />
              <span>Add Employee</span>
            </button>
          </div>
        </div>

        {/* Roster Body (Card or List View) */}
        <div className="sheet-body">
          {state.employees.length === 0 ? (
            <p className="text-sm text-muted">Memuat daftar agent dari server...</p>
          ) : state.rosterViewMode === 'list' ? (
            <div className="roster-list">
              {state.employees.map((emp) => {
                const isSelected = selected?.id === emp.id;
                const canDm = emp.dmAllowed && emp.invokedBy.includes('user');
                return (
                  <div
                    key={emp.id}
                    className={`roster-list-row ${isSelected ? 'is-selected' : ''}`}
                    onClick={() =>
                      setState((prev) => ({
                        ...prev,
                        selectedEmployeeId: prev.selectedEmployeeId === emp.id ? null : emp.id,
                      }))
                    }
                  >
                    <AgentAvatar employee={emp} size="sm" />
                    <div style={{ minWidth: 0 }}>
                      <div style={{ fontWeight: 700, fontSize: '0.88rem' }}>
                        {emp.name}{' '}
                        <span className="text-xs text-muted" style={{ fontWeight: 500 }}>
                          {emp.handle}
                        </span>
                        {emp.isLead && (
                          <span className="tag tag--coral" style={{ marginLeft: 6, fontSize: '0.65rem' }}>
                            LEAD
                          </span>
                        )}
                      </div>
                      <div className="text-xs text-muted">{emp.role}</div>
                    </div>
                    <span className="mono text-xs text-muted">{emp.model}</span>
                    <span className="tag tag--sky">
                      {emp.characterAsset || 'stick-default'}
                    </span>
                    <button
                      type="button"
                      className="soft-btn soft-btn--sm soft-btn--ghost"
                      disabled={!canDm}
                      title={canDm ? `Chat DM dengan ${emp.handle}` : 'DM tidak diizinkan untuk agent ini'}
                      onClick={(e) => {
                        e.stopPropagation();
                        if (!canDm) return;
                        setState((prev) => ({
                          ...prev,
                          activeChannel: emp.id,
                          currentPage: 'workspace',
                        }));
                      }}
                    >
                      <MessageSquare size={13} strokeWidth={1.9} />
                      <span>{canDm ? 'DM' : 'No DM'}</span>
                    </button>
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="roster-grid">
              {state.employees.map((emp) => {
                const isSelected = selected?.id === emp.id;
                const canDm = emp.dmAllowed && emp.invokedBy.includes('user');
                return (
                  <div
                    key={emp.id}
                    className={`roster-tile ${isSelected ? 'is-selected' : ''}`}
                    onClick={() =>
                      setState((prev) => ({
                        ...prev,
                        selectedEmployeeId: prev.selectedEmployeeId === emp.id ? null : emp.id,
                      }))
                    }
                  >
                    <AgentAvatar employee={emp} size="lg" />
                    <div
                      style={{
                        fontFamily: 'var(--font-head)',
                        fontWeight: 700,
                        fontSize: '0.96rem',
                        marginTop: 2,
                      }}
                    >
                      {emp.shortName}
                    </div>
                    <div className="text-xs text-muted">
                      {emp.handle} ({emp.role})
                    </div>
                    <button
                      type="button"
                      className="soft-btn soft-btn--sm"
                      style={{ marginTop: 4, background: 'var(--sheet)' }}
                      disabled={!canDm}
                      title={canDm ? `Chat DM dengan ${emp.handle}` : 'DM tidak diizinkan untuk agent ini'}
                      onClick={(e) => {
                        e.stopPropagation();
                        if (!canDm) return;
                        setState((prev) => ({
                          ...prev,
                          activeChannel: emp.id,
                          currentPage: 'workspace',
                        }));
                      }}
                    >
                      <MessageSquare size={13} strokeWidth={1.9} />
                      <span>{canDm ? 'Chat DM' : 'No DM'}</span>
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Always-Visible Edit Profile Bench (muted when no agent selected) */}
        <form
          ref={benchRef}
          className={`profile-bench ${selected || creatingNew ? '' : 'is-disabled'}`}
          onSubmit={handleSaveProfile}
        >
          <div className="flex-between">
            <h3 className="sheet-title" style={{ fontSize: '0.95rem' }}>
              {creatingNew ? (
                <>
                  <span>Add New Employee</span>
                  <span className="tag tag--mint">Baru</span>
                </>
              ) : selected ? (
                <>
                  <span>Edit Profile</span>
                  <span className="tag tag--coral">{selected.handle}</span>
                  {selected.isLead && <span className="tag tag--mint">Lead</span>}
                </>
              ) : (
                <>
                  <span>Edit Profile</span>
                  <span className="sheet-sub">Pilih agen di atas atau klik Add Employee</span>
                </>
              )}
            </h3>
            {(selected || creatingNew) && (
              <button
                type="button"
                className="circle-btn circle-btn--sm circle-btn--ghost"
                aria-label="Close Form"
                onClick={() => {
                  setCreatingNew(false);
                  setState((prev) => ({ ...prev, selectedEmployeeId: null }));
                }}
              >
                <X size={15} strokeWidth={2} />
              </button>
            )}
          </div>

          <div className="profile-editor-grid">
            <div
              className="profile-avatar-col"
              tabIndex={0}
              style={{
                outline: ppDragOver ? '2px dashed var(--sky)' : undefined,
                borderRadius: 10,
                padding: 8,
                background: ppDragOver ? 'var(--sky-tint)' : undefined,
              }}
              onDragOver={(e) => {
                if (!selected || readOnly) return;
                if (e.dataTransfer?.types?.includes('Files')) {
                  e.preventDefault();
                  setPpDragOver(true);
                }
              }}
              onDragLeave={() => setPpDragOver(false)}
              onDrop={(e) => {
                e.preventDefault();
                setPpDragOver(false);
                if (!selected || readOnly) return;
                const file = Array.from(e.dataTransfer?.files || []).find((f) => f.type.startsWith('image/'));
                if (file) handleUploadPp(file);
              }}
              onPaste={(e) => {
                if (!selected || readOnly) return;
                const items = Array.from(e.clipboardData?.items || []);
                const imgItem = items.find((it) => it.type.startsWith('image/'));
                const file = imgItem?.getAsFile();
                if (file) {
                  e.preventDefault();
                  handleUploadPp(file);
                }
              }}
            >
              <AgentAvatar employee={selected} size="lg" />
              <input
                ref={ppInputRef}
                type="file"
                accept="image/png,image/jpeg,image/webp"
                hidden
                disabled={!(selected || creatingNew) || readOnly}
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file) handleUploadPp(file);
                }}
              />
              <button
                type="button"
                className="soft-btn soft-btn--sm"
                style={{ background: selected ? 'var(--sheet)' : undefined }}
                disabled={!(selected || creatingNew) || readOnly}
                onClick={() => ppInputRef.current?.click()}
              >
                <Upload size={13} strokeWidth={1.9} />
                <span>Upload PP</span>
              </button>
              <span className="text-xs text-muted" style={{ textAlign: 'center', fontSize: '0.68rem' }}>
                Drop atau Ctrl+V gambar
              </span>
            </div>

            <div className="profile-fields-grid">
              <label className="field-group">
                <span className="field-label">Name</span>
                <input
                  type="text"
                  className="input"
                  placeholder="Pilih agen..."
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  disabled={!(selected || creatingNew) || readOnly}
                />
              </label>

              <label className="field-group">
                <span className="field-label">Handle</span>
                <input
                  type="text"
                  className="input"
                  placeholder="@Agent"
                  value={handle}
                  onChange={(e) => setHandle(e.target.value)}
                  disabled={!(selected || creatingNew) || readOnly}
                />
              </label>

              <label className="field-group">
                <span className="field-label">Role</span>
                <input
                  type="text"
                  className="input"
                  placeholder="Specialist"
                  value={role}
                  onChange={(e) => setRole(e.target.value)}
                  disabled={!(selected || creatingNew) || readOnly}
                />
              </label>

              <label className="field-group">
                <div className="flex-between" style={{ gap: 6 }}>
                  <span className="field-label">Model</span>
                  <button
                    type="button"
                    className="text-xs"
                    style={{ background: 'none', border: 'none', color: 'var(--sky-ink)', cursor: 'pointer', padding: 0, fontWeight: 600 }}
                    disabled={!(selected || creatingNew) || readOnly}
                    onClick={() => setTeamModelMode((m) => (m === 'dropdown' ? 'manual' : 'dropdown'))}
                  >
                    {teamModelMode === 'dropdown' ? 'Ketik Manual' : 'Pakai Dropdown'}
                  </button>
                </div>
                {teamModelMode === 'dropdown' ? (
                  <select
                    className="select mono"
                    value={model}
                    onChange={(e) => {
                      if (e.target.value === '__manual__') {
                        setTeamModelMode('manual');
                      } else {
                        setModel(e.target.value);
                      }
                    }}
                    disabled={!(selected || creatingNew) || readOnly}
                  >
                    <option value="default">default (ikut Model Default .env)</option>
                    <option value="escalation">escalation (ikut Model Escalation .env)</option>
                    {state.apiUsage.liveModels.map((m) => (
                      <option key={m} value={m}>{m}</option>
                    ))}
                    {model && model !== 'default' && model !== 'escalation' && !state.apiUsage.liveModels.includes(model) && (
                      <option value={model}>{model} (saat ini)</option>
                    )}
                    <option value="__manual__">Ketik manual...</option>
                  </select>
                ) : (
                  <input
                    type="text"
                    className="input mono"
                    placeholder="default"
                    value={model}
                    onChange={(e) => setModel(e.target.value)}
                    disabled={!(selected || creatingNew) || readOnly}
                  />
                )}
              </label>

              <div className="field-group">
                <span className="field-label">Thinking Mode</span>
                <div className="flex-row" style={{ height: 36 }}>
                  <Switch
                    checked={thinking}
                    onChange={setThinking}
                    disabled={!(selected || creatingNew) || readOnly}
                    label="Toggle Thinking Mode"
                  />
                  <span className="text-xs text-muted">{thinking ? 'Aktif' : 'Nonaktif'}</span>
                </div>
              </div>

              <div className="field-group">
                <span className="field-label">DM Allowed</span>
                <div className="flex-row" style={{ height: 36 }}>
                  <Switch
                    checked={dmAllowed}
                    onChange={setDmAllowed}
                    disabled={!(selected || creatingNew) || readOnly}
                    label="Toggle DM Allowed"
                  />
                  <span className="text-xs text-muted">{dmAllowed ? 'Ya' : 'Tidak'}</span>
                </div>
              </div>

              <label className="field-group" style={{ gridColumn: '1 / -1' }}>
                <span className="field-label">Routing Keywords (pisahkan koma)</span>
                <input
                  type="text"
                  className="input"
                  placeholder="kuliah, moodle, tugas, deadline"
                  value={routingKeywordsText}
                  onChange={(e) => setRoutingKeywordsText(e.target.value)}
                  disabled={!(selected || creatingNew) || readOnly}
                />
              </label>

              <label className="field-group" style={{ gridColumn: '1 / -1' }}>
                <span className="field-label">Allowed MCPs (format: nama:ro, nama:rw)</span>
                <input
                  type="text"
                  className="input mono"
                  placeholder="sanity:rw, google-calendar:ro"
                  value={allowedMcpsText}
                  onChange={(e) => setAllowedMcpsText(e.target.value)}
                  disabled={!(selected || creatingNew) || readOnly}
                />
              </label>

              <div className="field-group" style={{ gridColumn: '1 / -1' }}>
                <div className="flex-between" style={{ marginBottom: 4 }}>
                  <span className="field-label" style={{ margin: 0 }}>
                    Default Skills ({defaultSkillsText.split(',').map((s) => s.trim()).filter(Boolean).length} dipilih · otomatis diaktifkan saat simpan)
                  </span>
                  <input
                    type="search"
                    className="input"
                    placeholder="Cari skill..."
                    value={defaultSkillSearch}
                    onChange={(e) => setDefaultSkillSearch(e.target.value)}
                    disabled={!(selected || creatingNew) || readOnly}
                    style={{ width: 160, padding: '3px 8px', fontSize: '0.76rem' }}
                  />
                </div>
                <div
                  style={{
                    maxHeight: 160,
                    overflowY: 'auto',
                    border: '1px solid var(--hairline)',
                    borderRadius: 8,
                    padding: 8,
                    display: 'grid',
                    gridTemplateColumns: 'repeat(auto-fill, minmax(175px, 1fr))',
                    gap: 6,
                    background: 'var(--sheet-soft)',
                  }}
                >
                  {state.skills.length === 0 ? (
                    <span className="text-xs text-muted">Belum ada skill terpasang.</span>
                  ) : (
                    state.skills
                      .filter((sk) =>
                        !defaultSkillSearch.trim() ||
                        sk.name.toLowerCase().includes(defaultSkillSearch.trim().toLowerCase())
                      )
                      .map((sk) => {
                        const current = defaultSkillsText.split(',').map((s) => s.trim()).filter(Boolean);
                        const checked = current.includes(sk.id);
                        return (
                          <label
                            key={sk.id}
                            style={{
                              display: 'flex',
                              alignItems: 'center',
                              gap: 7,
                              padding: '5px 8px',
                              borderRadius: 6,
                              background: checked ? 'var(--sky-tint)' : 'var(--sheet)',
                              border: `1px solid ${checked ? 'var(--sky)' : 'var(--hairline)'}`,
                              cursor: !(selected || creatingNew) || readOnly ? 'not-allowed' : 'pointer',
                              fontSize: '0.78rem',
                            }}
                          >
                            <input
                              type="checkbox"
                              checked={checked}
                              disabled={!(selected || creatingNew) || readOnly}
                              onChange={() => {
                                const next = checked
                                  ? current.filter((x) => x !== sk.id)
                                  : [...current, sk.id];
                                setDefaultSkillsText(next.join(', '));
                              }}
                            />
                            <span
                              style={{
                                flex: 1,
                                overflow: 'hidden',
                                textOverflow: 'ellipsis',
                                whiteSpace: 'nowrap',
                                fontWeight: checked ? 600 : 500,
                              }}
                              title={sk.name}
                            >
                              {sk.name}
                            </span>
                            <span
                              className={`dot ${sk.enabled ? 'dot--mint' : 'dot--danger'}`}
                              title={sk.enabled ? 'Skill aktif' : 'Akan otomatis diaktifkan saat simpan'}
                            />
                          </label>
                        );
                      })
                  )}
                </div>
              </div>

              <label className="field-group" style={{ gridColumn: '1 / -1' }}>
                <span className="field-label">Character Asset (Virtual Office 2D)</span>
                <select
                  className="select"
                  value={characterAsset}
                  onChange={(e) => setCharacterAsset(e.target.value)}
                  disabled={!(selected || creatingNew) || readOnly}
                >
                  {CHARACTER_ASSETS.map((asset) => (
                    <option key={asset.id} value={asset.id}>
                      {asset.label}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          </div>

          <div className="field-group">
            <label className="field-label" htmlFor="soul-prompt">
              Persona / SOUL Prompt
            </label>
            <textarea
              id="soul-prompt"
              className="textarea"
              placeholder="Pilih agen di atas untuk mengedit Persona / SOUL Prompt..."
              value={soulPrompt}
              onChange={(e) => setSoulPrompt(e.target.value)}
              disabled={!(selected || creatingNew) || readOnly}
            />
          </div>

          <div className="field-group">
            <span className="field-label">Invoked By</span>
            <div className="flex-row" style={{ flexWrap: 'wrap', gap: 16 }}>
              {(['user', 'lead', 'scheduler'] as const).map((src) => (
                <label key={src} className="checkbox-label">
                  <input
                    type="checkbox"
                    checked={invokedBy.includes(src)}
                    onChange={() => toggleInvokedBy(src)}
                    disabled={!(selected || creatingNew) || readOnly}
                  />
                  <span className="mono text-xs">{src}</span>
                </label>
              ))}
            </div>
          </div>

          <div className="field-group">
            <span className="field-label">Allowed Tools</span>
            <div className="flex-row" style={{ flexWrap: 'wrap', gap: 16 }}>
              <label className="checkbox-label">
                <input
                  type="checkbox"
                  checked={tools.terminal}
                  onChange={(e) => setTools((t) => ({ ...t, terminal: e.target.checked }))}
                  disabled={!(selected || creatingNew) || readOnly}
                />
                <span className="mono text-xs">terminal</span>
              </label>
              <label className="checkbox-label">
                <input
                  type="checkbox"
                  checked={tools.read_file}
                  onChange={(e) => setTools((t) => ({ ...t, read_file: e.target.checked }))}
                  disabled={!(selected || creatingNew) || readOnly}
                />
                <span className="mono text-xs">read_file</span>
              </label>
              <label className="checkbox-label">
                <input
                  type="checkbox"
                  checked={tools.playwright}
                  onChange={(e) => setTools((t) => ({ ...t, playwright: e.target.checked }))}
                  disabled={!(selected || creatingNew) || readOnly}
                />
                <span className="mono text-xs">playwright</span>
              </label>
            </div>
            <input
              type="text"
              className="input mono"
              style={{ marginTop: 6 }}
              placeholder="Tool tambahan lain (koma): write_file, web_search"
              value={extraToolsText}
              onChange={(e) => setExtraToolsText(e.target.value)}
              disabled={!(selected || creatingNew) || readOnly}
            />
          </div>

          <div className="flex-between" style={{ paddingTop: 4 }}>
            <button
              type="button"
              className="soft-btn soft-btn--danger soft-btn--sm"
              disabled={!selected || selected.isLead || readOnly || saving}
              title={selected?.isLead ? 'Agent Lead tidak bisa dihapus' : 'Hapus agent'}
              onClick={() => deleteEmployeeWithEtag()}
            >
              <Trash2 size={14} strokeWidth={1.9} />
              <span>{selected?.isLead ? 'Lead (Protected)' : 'Delete'}</span>
            </button>
            <button
              type="submit"
              className="soft-btn soft-btn--ink"
              disabled={!(selected || creatingNew) || readOnly || saving}
            >
              <Save size={15} strokeWidth={2} />
              <span>{saving ? 'Saving...' : creatingNew ? 'Create Agent & Sync SOUL.md' : 'Save & Sync SOUL.md'}</span>
            </button>
          </div>
        </form>
      </section>

      {/* Right Column: Skill Manager */}
      <section className="fluid-sheet">
        <div className="sheet-head">
          <h2 className="sheet-title">Skill Manager</h2>
          <a
            href="/api/skills/export-all"
            download="hermes-skills.zip"
            className="soft-btn soft-btn--sm"
            style={{ textDecoration: 'none' }}
          >
            <Download size={13} strokeWidth={2} />
            <span>Export All</span>
          </a>
        </div>

        <div className="sheet-body">
          <div
            className={`dropzone ${dragOver ? 'is-dragover' : ''}`}
            onDragOver={(e) => {
              e.preventDefault();
              if (!readOnly) setDragOver(true);
            }}
            onDragLeave={() => setDragOver(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragOver(false);
              if (readOnly) return;
              const file = e.dataTransfer?.files?.[0];
              if (file) installSkillFile(file);
            }}
          >
            <FolderUp size={22} strokeWidth={1.8} color="var(--sky)" />
            <p className="text-sm" style={{ fontWeight: 600 }}>
              Tarik dan lepas arsip <span className="mono">.zip</span> berisi{' '}
              <span className="mono">SKILL.md</span>
            </p>
            <span className="text-xs text-muted">Skill baru otomatis berstatus OFF demi keamanan</span>
            <input
              ref={skillInputRef}
              type="file"
              accept=".zip"
              hidden
              disabled={readOnly || uploadingSkill}
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) installSkillFile(file);
              }}
            />
            <button
              type="button"
              className="soft-btn soft-btn--ink soft-btn--sm"
              disabled={readOnly || uploadingSkill}
              onClick={() => skillInputRef.current?.click()}
            >
              {uploadingSkill ? 'Mengimpor...' : 'Browse .zip'}
            </button>
          </div>

          <form onSubmit={installSkillFromSource} className="col-stack" style={{ gap: 6 }}>
            <span className="field-label">Atau tempel link GitHub / perintah npx</span>
            <div className="flex-row" style={{ gap: 8 }}>
              <input
                type="text"
                className="input mono"
                style={{ flex: 1 }}
                disabled={readOnly || installingSource}
                placeholder="https://github.com/user/repo atau npx skills add user/repo"
                value={skillSource}
                onChange={(e) => setSkillSource(e.target.value)}
              />
              <button
                type="submit"
                className="soft-btn soft-btn--ink soft-btn--sm"
                disabled={readOnly || installingSource || !skillSource.trim()}
              >
                {installingSource ? 'Menginstall...' : 'Install'}
              </button>
            </div>
          </form>

          <div>
            <div className="flex-between" style={{ marginBottom: 8 }}>
              <h3 className="sheet-title" style={{ fontSize: '0.92rem' }}>
                Installed Skills
              </h3>
              <span className="text-xs text-muted tabular">
                {state.skills.filter((s) => s.enabled).length}/{state.skills.length} aktif
              </span>
            </div>

            <div className="skill-list">
              {state.skills.length === 0 ? (
                <p className="text-xs text-muted">Belum ada skill terpasang.</p>
              ) : (
                state.skills.map((skill) => (
                  <div key={skill.id} className="skill-row">
                    <div className="flex-row">
                      <span
                        className={`dot ${skill.enabled ? 'dot--mint' : 'dot--danger'}`}
                        aria-hidden="true"
                      />
                      <span style={{ fontWeight: 600, fontSize: '0.88rem' }}>{skill.name}</span>
                    </div>
                    <div className="flex-row">
                      <a
                        href={`/api/skills/${encodeURIComponent(skill.id)}/export`}
                        download={`${skill.name}.zip`}
                        className="soft-btn soft-btn--sm"
                        style={{ background: 'var(--sheet)', textDecoration: 'none' }}
                        title={`Export ${skill.name}.zip`}
                      >
                        <Download size={13} strokeWidth={1.9} />
                        <span>.zip</span>
                      </a>
                      <button
                        type="button"
                        className="soft-btn soft-btn--sm soft-btn--danger"
                        disabled={readOnly}
                        title={`Hapus skill ${skill.name}`}
                        onClick={() => handleDeleteSkill(skill.id)}
                      >
                        <Trash2 size={13} strokeWidth={1.9} />
                      </button>
                      <Switch
                        checked={skill.enabled}
                        disabled={readOnly}
                        label={`Toggle skill ${skill.name}`}
                        onChange={(next) => handleToggleSkill(skill.id, next)}
                      />
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      </section>

      <ConflictDialog
        open={Boolean(conflict)}
        fileName="ui-teams.json"
        localContent={conflict?.localJson || ''}
        latestContent={conflict?.latestJson || ''}
        onClose={() => setConflict(null)}
        onReloadLatest={async () => {
          await refreshAgents();
          setConflict(null);
          showToast('Daftar agent terbaru dari server dimuat ulang.');
        }}
        onForceOverwrite={async () => {
          if (!conflict) return;
          if (conflict.action === 'save') {
            await saveProfileWithEtag(conflict.latestEtag);
          } else {
            await deleteEmployeeWithEtag(conflict.latestEtag);
          }
        }}
      />
    </div>
  );
}
