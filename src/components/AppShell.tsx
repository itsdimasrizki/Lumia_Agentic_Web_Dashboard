'use client';

import React, { useState, useEffect } from 'react';
import {
  Menu,
  X,
  Plus,
  LayoutGrid,
  Users,
  BookOpen,
  Coins,
  Cpu,
  ScrollText,
  MessageSquare,
  PanelRight,
  PanelLeftClose,
  PanelLeftOpen,
  Activity,
  Check,
  Pencil,
  Trash2,
  Sun,
  Moon,
} from 'lucide-react';
import { useWorkspace, formatTokenCount } from '@/context/WorkspaceContext';
import type { PageKey } from '@/types/hermes';
import { HermesLogoMark } from '@/components/ui/Primitives';
import { WorkspacePage } from '@/components/pages/WorkspacePage';
import { TeamPage } from '@/components/pages/TeamPage';
import { MemoryPage } from '@/components/pages/MemoryPage';
import { ApiPage } from '@/components/pages/ApiPage';
import { SystemPage } from '@/components/pages/SystemPage';
import { LogsPage } from '@/components/pages/LogsPage';
import { ConfirmModal } from '@/components/ConfirmModal';
import { Modal } from '@/components/ui/Primitives';

const NAV_ITEMS: Array<{
  key: PageKey;
  label: string;
  accent: string;
  Icon: React.ComponentType<{ size?: number; strokeWidth?: number }>;
}> = [
  { key: 'workspace', label: 'Workspace', accent: '#1d4ed8', Icon: LayoutGrid },
  { key: 'office', label: 'Office & Activity', accent: '#1d4ed8', Icon: Activity },
  { key: 'team', label: 'Team & Skills', accent: '#15803d', Icon: Users },
  { key: 'memory', label: 'Memory', accent: '#12b886', Icon: BookOpen },
  { key: 'api', label: 'API & Usage', accent: '#facc15', Icon: Coins },
  { key: 'system', label: 'System & MCP', accent: '#38bdf8', Icon: Cpu },
  { key: 'logs', label: 'Logs', accent: '#a78bfa', Icon: ScrollText },
];

export function AppShell() {
  const {
    state,
    setState,
    toasts,
    showToast,
    addActivityLog,
    theme,
    toggleTheme,
    authUser,
    authRequired,
    loginModalOpen,
    openLoginModal,
    closeLoginModal,
    logout,
    navigateTo,
    bridgeReachable,
    gatewayUp,
    syncthingUp,
    readOnly,
    pendingAction,
    closeConfirmModal,
    onConfirmResolved,
    createNewSession,
    renameSession,
    deleteSession,
    loadSessionHistory,
  } = useWorkspace();
  const [openDrawer, setOpenDrawer] = useState<'none' | 'nav' | 'sessions'>('none');
  const [railCollapsed, setRailCollapsed] = useState(false);
  const [newSessionTitle, setNewSessionTitle] = useState('');
  const [editingSessionId, setEditingSessionId] = useState<string | null>(null);
  const [editingSessionTitle, setEditingSessionTitle] = useState('');

  const currentMeta = NAV_ITEMS.find((n) => n.key === state.currentPage) || NAV_ITEMS[0];

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpenDrawer('none');
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  useEffect(() => {
    if (typeof document === 'undefined') return;
    const activeSess = state.sessions.find((s) => s.id === state.activeSessionId);
    if (state.currentPage === 'workspace') {
      document.title = activeSess?.title ? `Lumia - ${activeSess.title}` : 'Lumia';
    } else {
      document.title = `Lumia - ${currentMeta.label}`;
    }
  }, [state.currentPage, state.activeSessionId, state.sessions, currentMeta.label]);

  const handleNavClick = (key: PageKey) => {
    navigateTo(key);
    setOpenDrawer('none');
  };

  const handleSetMode = (mode: 'Fast' | 'Deep') => {
    if (state.mode === mode) return;
    setState((prev) => ({ ...prev, mode }));
    addActivityLog(`[Mode] Switched inference mode to ${mode}`);
    showToast(`Mode aktif: ${mode}`);
  };

  const handleSelectSession = (sessionId: string) => {
    const sess = state.sessions.find((s) => s.id === sessionId);
    setState((prev) => ({
      ...prev,
      activeSessionId: sessionId,
      currentPage: 'workspace',
    }));
    if (typeof window !== 'undefined') {
      const url = new URL(window.location.href);
      url.searchParams.delete('page');
      url.searchParams.set('session', sessionId);
      window.history.replaceState({}, '', url.toString());
    }
    loadSessionHistory(sessionId, state.activeChannel || 'group');
    showToast(`Sesi aktif: ${sess?.title || sessionId}`);
    setOpenDrawer('none');
  };

  const handleCreateSession = async () => {
    const num = state.sessions.length + 1;
    const title = newSessionTitle.trim() || `New Session #${num}`;
    const id = await createNewSession(title);
    if (id) {
      setNewSessionTitle('');
      setState((prev) => ({ ...prev, currentPage: 'workspace' }));
      showToast(`Dibuat: ${title}`);
      setOpenDrawer('none');
    }
  };

  const handleRenameSession = async (sessionId: string) => {
    const clean = editingSessionTitle.trim();
    if (!clean) {
      setEditingSessionId(null);
      return;
    }
    const ok = await renameSession(sessionId, clean);
    if (ok) {
      showToast(`Nama sesi diubah: ${clean}`);
    }
    setEditingSessionId(null);
  };

  return (
    <div className="app-shell" data-mode={state.mode} data-theme={theme}>
      {/* Floating Pill Command Bar */}
      <header className="app-header">
        <div className="header-left">
          <button
            type="button"
            className="circle-btn mobile-nav-trigger"
            aria-label="Open Navigation Menu"
            aria-expanded={openDrawer === 'nav'}
            onClick={() => setOpenDrawer((d) => (d === 'nav' ? 'none' : 'nav'))}
          >
            <Menu size={17} strokeWidth={2} />
          </button>

          <div className="brand-breadcrumb">
            <button
              type="button"
              className="brand-btn"
              onClick={() => handleNavClick('workspace')}
            >
              <HermesLogoMark size={26} theme={theme} />
              <span>Lumia</span>
            </button>

            {state.currentPage !== 'workspace' && (
              <>
                <span className="breadcrumb-slash" aria-hidden="true">
                  /
                </span>
                <span className="breadcrumb-current">{currentMeta.label}</span>
              </>
            )}

            <span
              className={`tag ${!readOnly ? 'tag--mint' : 'tag--coral'} hide-mobile`}
              title="Status koneksi realtime ke vm-hermes bridge"
            >
              {!bridgeReachable ? 'Offline' : !gatewayUp ? 'Degraded' : 'Live'}
            </span>
          </div>
        </div>

        <div className="header-right">
          {authRequired ? (
            <button
              type="button"
              className="soft-btn soft-btn--ink soft-btn--sm"
              onClick={openLoginModal}
            >
              <span>Login</span>
            </button>
          ) : authUser ? (
            <button
              type="button"
              className="top-pill"
              onClick={logout}
              title={`Login sebagai @${authUser} — klik untuk logout`}
            >
              <span>@{authUser}</span>
            </button>
          ) : null}

          <button
            type="button"
            className="circle-btn"
            onClick={toggleTheme}
            aria-label={theme === 'dark' ? 'Beralih ke Light Mode' : 'Beralih ke Dark Mode'}
            title={theme === 'dark' ? 'Light Mode' : 'Dark Mode'}
          >
            {theme === 'dark' ? <Sun size={15} strokeWidth={2} /> : <Moon size={15} strokeWidth={2} />}
          </button>
          <div className="mode-pill-switch" role="group" aria-label="Inference mode">
            <button
              type="button"
              className={`mode-pill-btn ${state.mode === 'Fast' ? 'is-active' : ''}`}
              onClick={() => handleSetMode('Fast')}
            >
              Fast
            </button>
            <button
              type="button"
              className={`mode-pill-btn ${state.mode === 'Deep' ? 'is-active' : ''}`}
              onClick={() => handleSetMode('Deep')}
            >
              Deep
            </button>
          </div>

          <button
            type="button"
            className="top-pill hide-mobile mono"
            onClick={() => handleNavClick('api')}
            title="Lihat API & Usage"
          >
            <span className="dot dot--coral" aria-hidden="true" />
            <span>{formatTokenCount(state.headerTokens)} tok</span>
          </button>

          <button
            type="button"
            className="top-pill hide-mobile"
            onClick={() => handleNavClick('system')}
            title="Lihat VPS Health"
          >
            <span className="dot dot--mint" aria-hidden="true" />
            <span>VPS {state.vpsStatus}</span>
          </button>

          <button
            type="button"
            className={`top-pill top-pill--sesi ${openDrawer === 'sessions' ? 'is-active' : ''}`}
            aria-label="Open Sessions & New Chat"
            aria-expanded={openDrawer === 'sessions'}
            onClick={() => setOpenDrawer((d) => (d === 'sessions' ? 'none' : 'sessions'))}
          >
            <PanelRight size={14} strokeWidth={2} />
            <span>Sesi</span>
          </button>
        </div>
      </header>

      {/* StatusBanner (D-05) */}
      {!bridgeReachable && (
        <div
          role="alert"
          style={{
            background: '#fee2e2',
            color: '#991b1b',
            padding: '8px 18px',
            fontSize: '0.84rem',
            fontWeight: 600,
            textAlign: 'center',
            borderBottom: '1px solid rgba(153,27,27,0.18)',
          }}
        >
          Bridge tidak terjangkau — semua tombol tulis dinonaktifkan (mode read-only).
        </div>
      )}
      {bridgeReachable && !gatewayUp && (
        <div
          role="alert"
          style={{
            background: '#fef3c7',
            color: '#92400e',
            padding: '8px 18px',
            fontSize: '0.84rem',
            fontWeight: 600,
            textAlign: 'center',
            borderBottom: '1px solid rgba(146,64,14,0.18)',
          }}
        >
          Gateway down — chat dan tombol tulis dinonaktifkan; halaman baca tetap berjalan.
        </div>
      )}
      {bridgeReachable && gatewayUp && !syncthingUp && state.currentPage === 'memory' && (
        <div
          role="alert"
          style={{
            background: '#fef3c7',
            color: '#92400e',
            padding: '8px 18px',
            fontSize: '0.84rem',
            fontWeight: 600,
            textAlign: 'center',
            borderBottom: '1px solid rgba(146,64,14,0.18)',
          }}
        >
          Syncthing down — editor vault dalam mode read-only.
        </div>
      )}

      {/* Main Viewport */}
      <div className={`app-viewport ${railCollapsed ? 'is-rail-collapsed' : ''}`}>
        {/* Persistent Desktop Left Rail */}
        <aside className={`left-rail ${railCollapsed ? 'is-collapsed' : ''}`} aria-label="Primary Navigation">
          <nav className="rail-nav">
            <ul className="nav-list">
              {NAV_ITEMS.map((item) => {
                const active = state.currentPage === item.key;
                const Icon = item.Icon;
                return (
                  <li key={item.key}>
                    <button
                      type="button"
                      className={`nav-item ${active ? 'is-active' : ''}`}
                      title={item.label}
                      onClick={() => handleNavClick(item.key)}
                    >
                      <Icon size={17} strokeWidth={1.9} />
                      {!railCollapsed && <span className="nav-label">{item.label}</span>}
                    </button>
                  </li>
                );
              })}
            </ul>
          </nav>
          <div className="rail-footer">
            <button
              type="button"
              className="nav-item"
              title={railCollapsed ? 'Lebarkan menu' : 'Perkecil menu'}
              onClick={() => setRailCollapsed((c) => !c)}
            >
              {railCollapsed ? <PanelLeftOpen size={17} strokeWidth={1.9} /> : <PanelLeftClose size={17} strokeWidth={1.9} />}
              {!railCollapsed && <span className="nav-label">Ringkas</span>}
            </button>
          </div>
        </aside>
        {openDrawer !== 'none' && (
          <div className="overlay-backdrop" onClick={() => setOpenDrawer('none')} />
        )}

        {/* Left Overlay: Navigation Menu */}
        {openDrawer === 'nav' && (
          <aside className="drawer drawer--left" aria-label="Navigation Menu">
            <div className="drawer-header">
              <span className="drawer-title">Workspace</span>
              <button
                type="button"
                className="circle-btn circle-btn--sm circle-btn--ghost"
                aria-label="Close Navigation Menu"
                onClick={() => setOpenDrawer('none')}
              >
                <X size={16} strokeWidth={2} />
              </button>
            </div>
            <nav className="drawer-body">
              <ul className="nav-list">
                {NAV_ITEMS.map((item) => {
                  const active = state.currentPage === item.key;
                  const Icon = item.Icon;
                  return (
                    <li key={item.key}>
                      <button
                        type="button"
                        className={`nav-item ${active ? 'is-active' : ''}`}
                        onClick={() => handleNavClick(item.key)}
                      >
                        <Icon size={17} strokeWidth={1.9} />
                        <span>{item.label}</span>
                        <span
                          className="nav-active-pill"
                          style={{
                            background: active ? item.accent : 'transparent',
                          }}
                          aria-hidden="true"
                        />
                      </button>
                    </li>
                  );
                })}
              </ul>
            </nav>
          </aside>
        )}

        {/* Right Overlay: Sessions & New Chat */}
        {openDrawer === 'sessions' && (
          <aside className="drawer drawer--right" aria-label="Sessions and New Chat">
            <div className="drawer-header">
              <span className="drawer-title">Sessions</span>
              <button
                type="button"
                className="circle-btn circle-btn--sm circle-btn--ghost"
                aria-label="Close Sessions"
                onClick={() => setOpenDrawer('none')}
              >
                <X size={16} strokeWidth={2} />
              </button>
            </div>
            <div className="drawer-body">
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  handleCreateSession();
                }}
                style={{ display: 'flex', flexDirection: 'column', gap: 6, marginBottom: 8 }}
              >
                <input
                  type="text"
                  className="input"
                  disabled={readOnly}
                  placeholder="Nama sesi baru (opsional)..."
                  value={newSessionTitle}
                  onChange={(e) => setNewSessionTitle(e.target.value)}
                />
                <button
                  type="submit"
                  className="soft-btn soft-btn--ink soft-btn--block"
                  disabled={readOnly}
                >
                  <Plus size={15} strokeWidth={2.2} />
                  <span>New Session</span>
                </button>
              </form>

              <div className="drawer-section-label">Recent Threads</div>
              <ul className="session-list">
                {state.sessions.map((s) => {
                  const active = s.id === state.activeSessionId;
                  const isEditing = editingSessionId === s.id;
                  return (
                    <li key={s.id} style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                      {isEditing ? (
                        <form
                          onSubmit={(e) => {
                            e.preventDefault();
                            handleRenameSession(s.id);
                          }}
                          style={{ display: 'flex', alignItems: 'center', gap: 4, flex: 1 }}
                        >
                          <input
                            type="text"
                            className="input"
                            autoFocus
                            value={editingSessionTitle}
                            onChange={(e) => setEditingSessionTitle(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === 'Escape') setEditingSessionId(null);
                            }}
                            style={{ flex: 1, padding: '4px 8px', fontSize: '0.82rem' }}
                          />
                          <button
                            type="submit"
                            className="circle-btn circle-btn--sm"
                            aria-label="Simpan nama sesi"
                          >
                            <Check size={13} strokeWidth={2.2} />
                          </button>
                        </form>
                      ) : (
                        <>
                          <button
                            type="button"
                            className={`session-item ${active ? 'is-active' : ''}`}
                            style={{ flex: 1 }}
                            onClick={() => handleSelectSession(s.id)}
                          >
                            <MessageSquare size={15} strokeWidth={1.8} />
                            <span style={{ flex: 1 }}>{s.title}</span>
                            {active && <Check size={14} strokeWidth={2.2} />}
                          </button>
                          {!readOnly && (
                            <button
                              type="button"
                              className="circle-btn circle-btn--sm circle-btn--ghost"
                              aria-label={`Ubah nama ${s.title}`}
                              title="Ubah nama sesi"
                              onClick={(e) => {
                                e.stopPropagation();
                                setEditingSessionId(s.id);
                                setEditingSessionTitle(s.title);
                              }}
                            >
                              <Pencil size={13} strokeWidth={1.9} />
                            </button>
                          )}
                          {!readOnly && (
                            <button
                              type="button"
                              className="circle-btn circle-btn--sm circle-btn--ghost"
                              aria-label={`Hapus ${s.title}`}
                              title="Hapus sesi"
                              onClick={async (e) => {
                                e.stopPropagation();
                                if (typeof window !== 'undefined' && !window.confirm(`Hapus sesi "${s.title}"?`)) {
                                  return;
                                }
                                const ok = await deleteSession(s.id);
                                if (ok) showToast(`Sesi dihapus: ${s.title}`);
                              }}
                            >
                              <Trash2 size={13} strokeWidth={1.9} />
                            </button>
                          )}
                        </>
                      )}
                    </li>
                  );
                })}
              </ul>
            </div>
          </aside>
        )}

        {/* Active Page Container */}
        <main className="page-container" tabIndex={-1}>
          {state.currentPage === 'workspace' && <WorkspacePage surface="chat" />}
          {state.currentPage === 'office' && <WorkspacePage surface="office" />}
          {state.currentPage === 'team' && <TeamPage />}
          {state.currentPage === 'memory' && <MemoryPage />}
          {state.currentPage === 'api' && <ApiPage />}
          {state.currentPage === 'system' && <SystemPage />}
          {state.currentPage === 'logs' && <LogsPage />}
        </main>
      </div>

      <ConfirmModal
        action={pendingAction}
        onClose={closeConfirmModal}
        onResolved={onConfirmResolved}
      />

      <Modal
        open={loginModalOpen}
        title="Login dengan GitHub"
        onClose={closeLoginModal}
        footer={
          <>
            <button type="button" className="soft-btn" onClick={closeLoginModal}>
              Batal
            </button>
            <a
              href="/api/auth/login"
              className="soft-btn soft-btn--ink"
              style={{ textDecoration: 'none' }}
            >
              <span>Sign in with GitHub</span>
            </a>
          </>
        }
      >
        <p className="text-sm" style={{ margin: 0, lineHeight: 1.55 }}>
          Mode tamu hanya dapat melihat halaman. Untuk mengirim pesan, mengubah pengaturan, atau menjalankan aksi, silakan login dengan akun GitHub pemilik.
        </p>
      </Modal>

      {/* Toast Notifications */}
      <div className="toast-container" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className="toast">
            <span className="dot dot--mint" aria-hidden="true" />
            <span>{t.message}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
