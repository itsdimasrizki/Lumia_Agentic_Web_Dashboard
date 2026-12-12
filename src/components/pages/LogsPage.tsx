'use client';

import React, { useCallback, useEffect, useState } from 'react';
import { RefreshCw, Search, ScrollText } from 'lucide-react';
import { apiRequest } from '@/lib/apiClient';
import { useWorkspace } from '@/context/WorkspaceContext';

type LogCategory = 'all' | 'vps' | 'agents' | 'error' | 'audit';

const TABS: Array<{ key: LogCategory; label: string }> = [
  { key: 'all', label: 'Logs All' },
  { key: 'vps', label: 'VPS' },
  { key: 'agents', label: 'Agents' },
  { key: 'error', label: 'Error' },
  { key: 'audit', label: 'Command Audit' },
];

export function LogsPage() {
  const { showToast } = useWorkspace();
  const [category, setCategory] = useState<LogCategory>('all');
  const [entries, setEntries] = useState<Array<{ source: string; line: string }>>([]);
  const [loading, setLoading] = useState(false);
  const [query, setQuery] = useState('');
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [hideHealth, setHideHealth] = useState(true);

  const loadLogs = useCallback(
    async (cat: LogCategory) => {
      setLoading(true);
      try {
        const res = await apiRequest<{ category: string; entries: Array<{ source: string; line: string }> }>(
          `/api/system/logs?category=${encodeURIComponent(cat)}&limit=150`
        );
        setEntries(res.data.entries || []);
      } catch (err: unknown) {
        showToast(err instanceof Error ? err.message : 'Gagal memuat logs');
      } finally {
        setLoading(false);
      }
    },
    [showToast]
  );

  useEffect(() => {
    loadLogs(category);
    if (!autoRefresh) return;
    const timer = setInterval(() => {
      loadLogs(category);
    }, 5000);
    return () => clearInterval(timer);
  }, [category, autoRefresh, loadLogs]);

  const q = query.trim().toLowerCase();
  const filtered = entries.filter((e) => {
    if (hideHealth && e.line.includes('/api/system/health') && e.line.includes('200 OK')) {
      return false;
    }
    if (!q) return true;
    return e.line.toLowerCase().includes(q) || e.source.toLowerCase().includes(q);
  });

  return (
    <section className="fluid-sheet" style={{ height: '100%' }}>
      <div className="sheet-head" style={{ flexWrap: 'wrap', gap: 10 }}>
        <div className="flex-row" style={{ gap: 8 }}>
          <ScrollText size={16} strokeWidth={2} color="var(--sky)" />
          <h2 className="sheet-title">System &amp; Agent Logs</h2>
          <span className="tag tag--soft tabular">{filtered.length} baris</span>
        </div>

        <div className="flex-row" style={{ gap: 8, flexWrap: 'wrap' }}>
          <div className="segmented" role="tablist" aria-label="Kategori Log">
            {TABS.map((t) => (
              <button
                key={t.key}
                type="button"
                role="tab"
                aria-selected={category === t.key}
                className={`segmented-item ${category === t.key ? 'is-active' : ''}`}
                onClick={() => setCategory(t.key)}
              >
                <span>{t.label}</span>
              </button>
            ))}
          </div>

          <button
            type="button"
            className={`soft-btn soft-btn--sm ${hideHealth ? 'soft-btn--ink' : ''}`}
            onClick={() => setHideHealth((v) => !v)}
            title="Sembunyikan polling /api/system/health 200 OK"
          >
            <span>{hideHealth ? 'Hide Healthcheck' : 'Show Healthcheck'}</span>
          </button>

          <button
            type="button"
            className={`soft-btn soft-btn--sm ${autoRefresh ? 'soft-btn--ink' : ''}`}
            onClick={() => setAutoRefresh((v) => !v)}
            title="Auto-refresh tiap 5 detik"
          >
            <span>{autoRefresh ? 'Live 5s' : 'Paused'}</span>
          </button>

          <button
            type="button"
            className="soft-btn soft-btn--sm"
            disabled={loading}
            onClick={() => loadLogs(category)}
          >
            <RefreshCw size={13} strokeWidth={2} className={loading ? 'spin' : undefined} />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      <div className="sheet-body" style={{ flex: 1, minHeight: 0, gap: 10 }}>
        <div className="input-with-icon">
          <Search size={15} strokeWidth={1.9} />
          <input
            type="search"
            className="input mono"
            placeholder="Filter log (mis. error, moodle, deepseek, command)..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>

        <div
          className="mono text-xs"
          style={{
            flex: 1,
            minHeight: 340,
            maxHeight: '64vh',
            overflow: 'auto',
            background: '#13161b',
            color: '#e5e7eb',
            borderRadius: 12,
            padding: 12,
            lineHeight: 1.55,
          }}
        >
          {loading && entries.length === 0 ? (
            <div style={{ color: '#9ca3af' }}>Memuat log...</div>
          ) : filtered.length === 0 ? (
            <div style={{ color: '#9ca3af' }}>Tidak ada entri log untuk kategori ini.</div>
          ) : (
            filtered.map((item, idx) => (
              <div key={idx} style={{ display: 'flex', gap: 8, borderBottom: '1px solid rgba(255,255,255,0.05)', padding: '3px 0' }}>
                <span
                  style={{
                    flexShrink: 0,
                    minWidth: 54,
                    fontWeight: 700,
                    color:
                      item.source === 'error'
                        ? '#f87171'
                        : item.source === 'audit'
                          ? '#facc15'
                          : item.source === 'vps'
                            ? '#38bdf8'
                            : '#34d399',
                  }}
                >
                  [{item.source}]
                </span>
                <span style={{ wordBreak: 'break-word', whiteSpace: 'pre-wrap' }}>{item.line}</span>
              </div>
            ))
          )}
        </div>
      </div>
    </section>
  );
}
