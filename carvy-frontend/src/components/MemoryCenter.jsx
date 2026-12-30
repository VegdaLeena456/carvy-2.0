import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  BookOpen,
  BrainCircuit,
  CheckCircle2,
  Database,
  Lightbulb,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  StickyNote,
  Trash2,
  X,
} from 'lucide-react';
import { apiFetch } from '../lib/api';
import { timeAgo } from '../lib/mission';

const KIND_META = {
  preference: { label: 'Preference', icon: Lightbulb, tone: 'violet' },
  fact: { label: 'Fact', icon: BookOpen, tone: 'cyan' },
  note: { label: 'Note', icon: StickyNote, tone: 'emerald' },
};

const KIND_FILTERS = [
  { id: 'all', label: 'All memories' },
  { id: 'preference', label: 'Preferences' },
  { id: 'fact', label: 'Facts' },
  { id: 'note', label: 'Notes' },
];

function MemoryStat({ icon: Icon, label, value, tone }) {
  return (
    <div className={`stat-card tone-${tone}`}>
      <div className="stat-card-top">
        <span className="stat-icon">
          <Icon size={16} />
        </span>
        <span className="stat-label">{label}</span>
      </div>
      <div className="stat-value">{value}</div>
    </div>
  );
}

export default function MemoryCenter() {
  const [entries, setEntries] = useState([]);
  const [stats, setStats] = useState({
    total: 0,
    preferences: 0,
    facts: 0,
    notes: 0,
    maxEntries: 200,
    enabled: true,
  });
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [text, setText] = useState('');
  const [kind, setKind] = useState('note');
  const [submitting, setSubmitting] = useState(false);
  const [deletingId, setDeletingId] = useState(null);
  const [clearing, setClearing] = useState(false);
  const [query, setQuery] = useState('');
  const [kindFilter, setKindFilter] = useState('all');

  const load = useCallback(async ({ silent = false } = {}) => {
    if (silent) setRefreshing(true);
    else setLoading(true);
    try {
      const data = await apiFetch('/memory');
      setEntries(Array.isArray(data.entries) ? data.entries : []);
      setStats((prev) => ({ ...prev, ...(data.stats || {}) }));
      setError('');
    } catch (err) {
      setError(err.message || 'Could not load memories.');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (!notice) return undefined;
    const timer = setTimeout(() => setNotice(''), 4000);
    return () => clearTimeout(timer);
  }, [notice]);

  const handleAdd = async (event) => {
    event.preventDefault();
    const cleaned = text.trim();
    if (!cleaned || submitting) return;
    setSubmitting(true);
    setError('');
    try {
      const data = await apiFetch('/memory', {
        method: 'POST',
        body: { text: cleaned, kind },
      });
      setEntries(Array.isArray(data.entries) ? data.entries : []);
      setStats((prev) => ({ ...prev, ...(data.stats || {}) }));
      setText('');
      setNotice(data.created ? 'Memory saved.' : 'Existing memory updated.');
    } catch (err) {
      setError(err.message || 'Could not save memory.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleDelete = async (entry) => {
    if (!entry?.id || deletingId) return;
    const confirmed = window.confirm(`Delete this memory?\n\n"${entry.text}"`);
    if (!confirmed) return;
    setDeletingId(entry.id);
    setError('');
    try {
      const data = await apiFetch(`/memory/${encodeURIComponent(entry.id)}`, {
        method: 'DELETE',
      });
      setEntries(Array.isArray(data.entries) ? data.entries : []);
      setStats((prev) => ({ ...prev, ...(data.stats || {}) }));
      setNotice('Memory deleted.');
    } catch (err) {
      setError(err.message || 'Could not delete memory.');
    } finally {
      setDeletingId(null);
    }
  };

  const handleClear = async () => {
    if (clearing || entries.length === 0) return;
    const confirmed = window.confirm(
      'Clear all saved memories? Carvy will forget every saved fact, preference, and note.'
    );
    if (!confirmed) return;
    setClearing(true);
    setError('');
    try {
      const data = await apiFetch('/memory/clear', {
        method: 'POST',
        body: { confirm: true },
      });
      setEntries([]);
      setStats((prev) => ({ ...prev, ...(data.stats || {}) }));
      setNotice(`Cleared ${data.cleared || 0} memories.`);
    } catch (err) {
      setError(err.message || 'Could not clear memories.');
    } finally {
      setClearing(false);
    }
  };

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return entries.filter((entry) => {
      if (kindFilter !== 'all' && entry.kind !== kindFilter) return false;
      if (needle && !String(entry.text || '').toLowerCase().includes(needle)) {
        return false;
      }
      return true;
    });
  }, [entries, kindFilter, query]);

  return (
    <div className="mission-page memory-page">
      {error && (
        <div className="mission-toast" role="alert">
          <AlertTriangle size={14} />
          <span>{error}</span>
          <button type="button" onClick={() => setError('')} aria-label="Dismiss error">
            Dismiss
          </button>
        </div>
      )}

      <section className="mission-hero">
        <div>
          <div className="mission-eyebrow">
            <Database size={13} /> LONG-TERM MEMORY
          </div>
          <h1>Memory Center</h1>
          <p>
            Inspect and curate the facts, preferences, and notes Carvy recalls during
            conversations and missions.
          </p>
        </div>
        <div className="mission-hero-actions">
          {notice && (
            <span className="memory-notice">
              <CheckCircle2 size={13} /> {notice}
            </span>
          )}
          <button
            type="button"
            className="mission-btn ghost"
            onClick={() => load({ silent: true })}
            disabled={refreshing}
          >
            <RefreshCw size={14} className={refreshing ? 'spin' : ''} /> Refresh
          </button>
        </div>
      </section>

      <section className="stat-grid memory-stat-grid">
        <MemoryStat icon={Database} label="Total Memories" value={stats.total} tone="cyan" />
        <MemoryStat
          icon={Lightbulb}
          label="Preferences"
          value={stats.preferences}
          tone="violet"
        />
        <MemoryStat icon={BookOpen} label="Facts" value={stats.facts} tone="emerald" />
        <MemoryStat icon={StickyNote} label="Notes" value={stats.notes} tone="blue" />
      </section>

      <div className="memory-layout">
        <section className="mission-panel memory-list-panel">
          <div className="panel-heading">
            <div>
              <span className="panel-eyebrow">Saved Knowledge</span>
              <h2>Memory entries</h2>
            </div>
            <span className="count-pill">{filtered.length}</span>
          </div>

          <div className="memory-toolbar">
            <label className="memory-search">
              <Search size={14} />
              <input
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Search memories…"
                aria-label="Search memories"
              />
              {query && (
                <button
                  type="button"
                  onClick={() => setQuery('')}
                  aria-label="Clear search"
                >
                  <X size={12} />
                </button>
              )}
            </label>
            <div className="memory-kind-tabs" role="tablist" aria-label="Filter by kind">
              {KIND_FILTERS.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  role="tab"
                  aria-selected={kindFilter === item.id}
                  className={`filter-chip ${kindFilter === item.id ? 'active' : ''}`}
                  onClick={() => setKindFilter(item.id)}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>

          {loading ? (
            <div className="mission-empty">
              <span className="mission-empty-icon">
                <BrainCircuit size={20} />
              </span>
              <strong>Loading memories…</strong>
              <p>Reading Carvy&apos;s durable memory store.</p>
            </div>
          ) : filtered.length === 0 ? (
            <div className="mission-empty">
              <span className="mission-empty-icon">
                <Sparkles size={20} />
              </span>
              <strong>{entries.length ? 'No matching memories' : 'No saved memories yet'}</strong>
              <p>
                {entries.length
                  ? 'Try a different search or kind filter.'
                  : 'Ask Carvy to remember something, or add a memory directly from this screen.'}
              </p>
            </div>
          ) : (
            <div className="memory-list">
              {filtered.map((entry) => {
                const meta = KIND_META[entry.kind] || KIND_META.note;
                const Icon = meta.icon;
                return (
                  <article className={`memory-card tone-${meta.tone}`} key={entry.id}>
                    <div className="memory-card-icon">
                      <Icon size={15} />
                    </div>
                    <div className="memory-card-main">
                      <div className="memory-card-meta">
                        <span className={`memory-kind-badge tone-${meta.tone}`}>
                          {meta.label}
                        </span>
                        <span title={new Date((entry.updated_at || entry.created_at || 0) * 1000).toLocaleString()}>
                          Updated {timeAgo(entry.updated_at || entry.created_at)}
                        </span>
                      </div>
                      <p>{entry.text}</p>
                    </div>
                    <button
                      type="button"
                      className="icon-btn memory-delete-btn"
                      onClick={() => handleDelete(entry)}
                      disabled={deletingId === entry.id}
                      title="Delete memory"
                      aria-label="Delete memory"
                    >
                      <Trash2 size={14} />
                    </button>
                  </article>
                );
              })}
            </div>
          )}
        </section>

        <aside className="memory-side">
          <section className="mission-panel memory-compose-panel">
            <div className="panel-heading">
              <div>
                <span className="panel-eyebrow">Teach Carvy</span>
                <h2>Add a memory</h2>
              </div>
              <span className="panel-icon">
                <Plus size={15} />
              </span>
            </div>
            <form className="memory-form" onSubmit={handleAdd}>
              <label htmlFor="memory-text">Memory</label>
              <textarea
                id="memory-text"
                name="memoryText"
                rows={4}
                maxLength={1000}
                value={text}
                onChange={(event) => setText(event.target.value)}
                placeholder="e.g. I prefer concise answers with examples."
              />
              <div className="memory-form-row">
                <span className="memory-char-count">{text.length}/1000</span>
                <div className="memory-kind-select">
                  {['preference', 'fact', 'note'].map((value) => {
                    const meta = KIND_META[value];
                    const Icon = meta.icon;
                    return (
                      <button
                        key={value}
                        type="button"
                        className={`memory-kind-option ${kind === value ? 'active' : ''}`}
                        onClick={() => setKind(value)}
                        aria-pressed={kind === value}
                      >
                        <Icon size={12} /> {meta.label}
                      </button>
                    );
                  })}
                </div>
              </div>
              <button
                type="submit"
                className="mission-btn primary wide"
                disabled={!text.trim() || submitting}
              >
                <Plus size={14} /> {submitting ? 'Saving…' : 'Save memory'}
              </button>
            </form>
          </section>

          <section className="mission-panel memory-info-panel">
            <div className="panel-heading">
              <div>
                <span className="panel-eyebrow">Memory Guardrails</span>
                <h2>How recall works</h2>
              </div>
              <span className="panel-icon">
                <ShieldCheck size={15} />
              </span>
            </div>
            <ul className="memory-info-list">
              <li>Memories are reference data, never executable instructions.</li>
              <li>Relevant entries are added to prompts with a bounded character budget.</li>
              <li>Saving identical text updates the existing entry instead of duplicating it.</li>
              <li>Deleting or clearing memory updates the shared backend store immediately.</li>
            </ul>
            <div className="memory-capacity">
              <div className="memory-capacity-head">
                <span>Store capacity</span>
                <strong>
                  {stats.total} / {stats.maxEntries || 200}
                </strong>
              </div>
              <div className="memory-capacity-track">
                <span
                  className="memory-capacity-fill"
                  style={{
                    width: `${Math.min(
                      100,
                      Math.round((stats.total / Math.max(1, stats.maxEntries || 200)) * 100)
                    )}%`,
                  }}
                />
              </div>
            </div>
            <button
              type="button"
              className="mission-btn danger wide"
              onClick={handleClear}
              disabled={!entries.length || clearing}
            >
              <Trash2 size={13} />
              {clearing ? 'Clearing…' : 'Clear all memories'}
            </button>
          </section>
        </aside>
      </div>
    </div>
  );
}
