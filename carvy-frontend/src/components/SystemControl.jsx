import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  AppWindow,
  BellRing,
  BrainCircuit,
  CheckCircle2,
  Clock,
  Code2,
  Cpu,
  Database,
  FolderOpen,
  FolderPlus,
  Globe,
  Lock,
  Monitor,
  Plug,
  Plus,
  Power,
  RefreshCw,
  Save,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Terminal,
  Trash2,
  Volume2,
  X,
  XCircle,
} from 'lucide-react';
import { apiFetch } from '../lib/api';
import { formatDuration } from '../lib/mission';
import {
  SLEEP_TIMEOUT_OPTIONS,
  getSleepTimeoutMinutes,
  saveSleepTimeoutMinutes,
} from '../lib/sleepSettings';
import {
  WAKE_WORD_EVENT,
  getWakeWordEnabled,
  saveWakeWordEnabled,
} from '../lib/wakeSettings';

const EMPTY_PERMISSIONS = {
  contextEnabled: false,
  readVisibleText: false,
  browserControl: false,
  computerControl: false,
  systemControls: true,
  appControls: true,
  powerControls: true,
  reminders: true,
  fileAccess: true,
  allowedRoots: [],
  apps: { vscode: false, browser: false, terminal: false },
  customApps: [],
};

const COMMUNICATION_OPTIONS = {
  default_tone: ['friendly', 'warm', 'professional', 'calm', 'casual'],
  formality: ['casual', 'balanced', 'formal'],
  humor: ['none', 'light', 'moderate'],
  verbosity: ['concise', 'balanced', 'adaptive', 'detailed'],
};

const EDGE_VOICE_GROUPS = [
  {
    label: 'British English',
    voices: [
      { value: 'en-GB-SoniaNeural', label: 'Sonia (female)' },
      { value: 'en-GB-RyanNeural', label: 'Ryan (male)' },
      { value: 'en-GB-LibbyNeural', label: 'Libby (female)' },
      { value: 'en-GB-MaisieNeural', label: 'Maisie (female)' },
      { value: 'en-GB-ThomasNeural', label: 'Thomas (male)' },
      { value: 'en-GB-HollieNeural', label: 'Hollie (female)' },
      { value: 'en-GB-OliverNeural', label: 'Oliver (male)' },
    ],
  },
  {
    label: 'American English',
    voices: [
      { value: 'en-US-AriaNeural', label: 'Aria (female)' },
      { value: 'en-US-GuyNeural', label: 'Guy (male)' },
      { value: 'en-US-JennyNeural', label: 'Jenny (female)' },
      { value: 'en-US-AvaNeural', label: 'Ava (female)' },
      { value: 'en-US-AndrewNeural', label: 'Andrew (male)' },
      { value: 'en-US-EmmaNeural', label: 'Emma (female)' },
      { value: 'en-US-BrianNeural', label: 'Brian (male)' },
      { value: 'en-US-ChristopherNeural', label: 'Christopher (male)' },
      { value: 'en-US-EricNeural', label: 'Eric (male)' },
      { value: 'en-US-MichelleNeural', label: 'Michelle (female)' },
      { value: 'en-US-RogerNeural', label: 'Roger (male)' },
      { value: 'en-US-SteffanNeural', label: 'Steffan (male)' },
    ],
  },
  {
    label: 'Australian English',
    voices: [
      { value: 'en-AU-NatashaNeural', label: 'Natasha (female)' },
      { value: 'en-AU-WilliamMultilingualNeural', label: 'William (male)' },
    ],
  },
  {
    label: 'Indian English',
    voices: [
      { value: 'en-IN-NeerjaNeural', label: 'Neerja (female)' },
      { value: 'en-IN-NeerjaExpressiveNeural', label: 'Neerja expressive (female)' },
      { value: 'en-IN-PrabhatNeural', label: 'Prabhat (male)' },
    ],
  },
  {
    label: 'Canadian English',
    voices: [
      { value: 'en-CA-ClaraNeural', label: 'Clara (female)' },
      { value: 'en-CA-LiamNeural', label: 'Liam (male)' },
    ],
  },
  {
    label: 'Irish English',
    voices: [
      { value: 'en-IE-EmilyNeural', label: 'Emily (female)' },
      { value: 'en-IE-ConnorNeural', label: 'Connor (male)' },
    ],
  },
  {
    label: 'New Zealand English',
    voices: [
      { value: 'en-NZ-MollyNeural', label: 'Molly (female)' },
      { value: 'en-NZ-MitchellNeural', label: 'Mitchell (male)' },
    ],
  },
  {
    label: 'South African English',
    voices: [
      { value: 'en-ZA-LeahNeural', label: 'Leah (female)' },
      { value: 'en-ZA-LukeNeural', label: 'Luke (male)' },
    ],
  },
  {
    label: 'Singapore English',
    voices: [
      { value: 'en-SG-LunaNeural', label: 'Luna (female)' },
      { value: 'en-SG-WayneNeural', label: 'Wayne (male)' },
    ],
  },
];

const BEHAVIOR_FIELDS = [
  { key: 'greetings', label: 'Greetings' },
  { key: 'errors', label: 'Error handling' },
  { key: 'success', label: 'Success reports' },
  { key: 'technical_help', label: 'Technical help' },
  { key: 'serious_topics', label: 'Serious topics' },
];

function formatUptime(seconds) {
  const value = Math.max(0, Number(seconds) || 0);
  if (value < 60) return `${Math.round(value)}s`;
  const minutes = Math.floor(value / 60);
  if (minutes < 60) return `${minutes}m ${Math.round(value % 60)}s`;
  const hours = Math.floor(minutes / 60);
  return `${hours}h ${minutes % 60}m`;
}

function formatLogTime(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

function auditSummary(entry) {
  return Object.entries(entry || {})
    .filter(([key]) => !['timestamp', 'event'].includes(key))
    .map(([key, value]) => {
      if (Array.isArray(value)) return `${key}: ${value.join(', ') || 'none'}`;
      if (value && typeof value === 'object') return `${key}: ${JSON.stringify(value)}`;
      return `${key}: ${String(value)}`;
    })
    .join(' · ');
}

function ToggleRow({ title, description, checked, onChange, disabled, icon: Icon }) {
  return (
    <div className="setting-row">
      <div className="setting-app-info">
        {Icon && <Icon size={15} />}
        <div>
          <div className="setting-label">{title}</div>
          {description && <div className="setting-desc">{description}</div>}
        </div>
      </div>
      <button
        type="button"
        className={`toggle-switch ${checked ? 'on' : ''}`}
        onClick={onChange}
        disabled={disabled}
        aria-pressed={checked}
        aria-label={`Toggle ${title}`}
      >
        <span className="toggle-knob" />
      </button>
    </div>
  );
}

function OverviewStat({ icon: Icon, label, value, hint, tone }) {
  return (
    <div className={`stat-card tone-${tone}`}>
      <div className="stat-card-top">
        <span className="stat-icon">
          <Icon size={16} />
        </span>
        <span className="stat-label">{label}</span>
      </div>
      <div className="stat-value">{value}</div>
      {hint && <div className="stat-hint">{hint}</div>}
    </div>
  );
}

export default function SystemControl() {
  const [overview, setOverview] = useState(null);
  const [permissions, setPermissions] = useState(EMPTY_PERMISSIONS);
  const [audit, setAudit] = useState([]);
  const [draft, setDraft] = useState(null);
  const [customApp, setCustomApp] = useState('');
  const [rootInput, setRootInput] = useState('');
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [savingPermissions, setSavingPermissions] = useState(false);
  const [savingPersonality, setSavingPersonality] = useState(false);
  const [sleepMinutes, setSleepMinutes] = useState(getSleepTimeoutMinutes);
  const [wakeWordEnabled, setWakeWordEnabled] = useState(getWakeWordEnabled);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const load = useCallback(async ({ silent = false } = {}) => {
    if (silent) setRefreshing(true);
    else setLoading(true);
    try {
      const [overviewData, permissionsData, auditData] = await Promise.all([
        apiFetch('/system/overview'),
        apiFetch('/system/permissions'),
        apiFetch('/system/audit?limit=40'),
      ]);
      setOverview(overviewData);
      setPermissions({ ...EMPTY_PERMISSIONS, ...(permissionsData.permissions || {}) });
      setAudit(Array.isArray(auditData.entries) ? auditData.entries : []);
      if (overviewData.personality) setDraft(overviewData.personality);
      setError('');
    } catch (err) {
      setError(err.message || 'Could not load system status.');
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
    const timer = setTimeout(() => setNotice(''), 3500);
    return () => clearTimeout(timer);
  }, [notice]);

  useEffect(() => {
    const sync = (event) => {
      setWakeWordEnabled(
        typeof event?.detail === 'boolean' ? event.detail : getWakeWordEnabled()
      );
    };
    window.addEventListener(WAKE_WORD_EVENT, sync);
    window.addEventListener('storage', sync);
    return () => {
      window.removeEventListener(WAKE_WORD_EVENT, sync);
      window.removeEventListener('storage', sync);
    };
  }, []);

  const applyPermissions = async (next) => {
    if (savingPermissions) return false;
    setSavingPermissions(true);
    setError('');
    try {
      const data = await apiFetch('/system/permissions', {
        method: 'PUT',
        body: { permissions: next },
      });
      setPermissions({ ...EMPTY_PERMISSIONS, ...(data.permissions || {}) });
      window.dispatchEvent(
        new CustomEvent('carvy:permissions-updated', {
          detail: { permissions: data.permissions || {} },
        })
      );
      setNotice('Permissions updated.');
      return true;
    } catch (err) {
      setError(err.message || 'Could not update permissions.');
      return false;
    } finally {
      setSavingPermissions(false);
    }
  };

  const toggleRoot = (key) => {
    applyPermissions({ ...permissions, [key]: !permissions[key] });
  };

  const addAllowedRoot = async (event) => {
    event.preventDefault();
    const value = rootInput.trim();
    if (!value) return;
    const existing = permissions.allowedRoots || [];
    if (existing.some((root) => root.toLowerCase() === value.toLowerCase())) {
      setNotice('That folder is already approved.');
      setRootInput('');
      return;
    }
    const saved = await applyPermissions({
      ...permissions,
      allowedRoots: [...existing, value],
    });
    if (saved) setRootInput('');
  };

  const removeAllowedRoot = (root) => {
    applyPermissions({
      ...permissions,
      allowedRoots: (permissions.allowedRoots || []).filter((item) => item !== root),
    });
  };

  const toggleApp = (appKey) => {
    applyPermissions({
      ...permissions,
      apps: { ...(permissions.apps || {}), [appKey]: !permissions.apps?.[appKey] },
    });
  };

  const addCustomApp = (event) => {
    event.preventDefault();
    const value = customApp.trim().toLowerCase();
    if (!value) return;
    const existing = permissions.customApps || [];
    if (!existing.includes(value)) {
      applyPermissions({ ...permissions, customApps: [...existing, value] });
    }
    setCustomApp('');
  };

  const removeCustomApp = (item) => {
    applyPermissions({
      ...permissions,
      customApps: (permissions.customApps || []).filter((app) => app !== item),
    });
  };

  const updateDraft = (section, key, value) => {
    setDraft((prev) => ({
      ...(prev || {}),
      [section]: { ...(prev?.[section] || {}), [key]: value },
    }));
  };

  const updateSleepMinutes = (event) => {
    const next = saveSleepTimeoutMinutes(Number(event.target.value));
    setSleepMinutes(next);
    setNotice(`Carvy will sleep after ${next} minutes of inactivity.`);
  };

  const updateWakeWord = (event) => {
    const next = saveWakeWordEnabled(event.target.value === 'on');
    setWakeWordEnabled(next);
    setNotice(next ? '"Hey Carvy" wake word is on.' : 'Wake word is off.');
  };

  const savePersonality = async (event) => {
    event.preventDefault();
    if (!draft || savingPersonality) return;
    setSavingPersonality(true);
    setError('');
    try {
      const payload = {
        identity: draft.identity,
        communication: draft.communication,
        behavior: draft.behavior,
        voice: {
          ...draft.voice,
          min_chars: Number(draft.voice?.min_chars) || 60,
        },
      };
      const data = await apiFetch('/system/personality', {
        method: 'PATCH',
        body: payload,
      });
      setDraft(data.personality);
      setOverview((prev) =>
        prev ? { ...prev, personality: data.personality } : prev
      );
      setNotice('Personality & voice updated.');
    } catch (err) {
      setError(err.message || 'Could not update personality settings.');
    } finally {
      setSavingPersonality(false);
    }
  };

  const configuredIntegrations = useMemo(
    () => (overview?.integrations || []).filter((item) => item.configured).length,
    [overview]
  );

  const settings = overview?.settings;

  return (
    <div className="mission-page system-page">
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
            <ShieldCheck size={13} /> SYSTEM CONTROL
          </div>
          <h1>System Control</h1>
          <p>
            Manage Carvy&apos;s permissions, integrations, personality, voice profile,
            and security activity from one place.
          </p>
        </div>
        <div className="mission-hero-actions">
          {notice && (
            <span className="memory-notice">
              <CheckCircle2 size={13} /> {notice}
            </span>
          )}
          <span className="mission-live-pill connected">
            <Activity size={13} /> {overview?.service || 'carvy-backend'}
          </span>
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

      {loading && !overview ? (
        <section className="mission-panel">
          <div className="mission-empty">
            <span className="mission-empty-icon">
              <Cpu size={20} />
            </span>
            <strong>Loading system status…</strong>
            <p>Reading runtime configuration, permissions, and audit activity.</p>
          </div>
        </section>
      ) : (
        <>
          <section className="stat-grid">
            <OverviewStat
              icon={Clock}
              label="Backend Uptime"
              value={formatUptime(overview?.uptimeSeconds)}
              hint="Current backend process"
              tone="cyan"
            />
            <OverviewStat
              icon={Plug}
              label="Integrations"
              value={`${configuredIntegrations}/${overview?.integrations?.length || 0}`}
              hint="Configured connections"
              tone="emerald"
            />
            <OverviewStat
              icon={Activity}
              label="Active Missions"
              value={overview?.mission?.activeTasks ?? 0}
              hint={`${overview?.mission?.pausedTasks || 0} paused · ${overview?.mission?.pendingApprovals || 0} approvals`}
              tone="violet"
            />
            <OverviewStat
              icon={Database}
              label="Saved Memories"
              value={overview?.memory?.total ?? 0}
              hint={`${overview?.memory?.preferences || 0} preferences`}
              tone="amber"
            />
            <OverviewStat
              icon={Lock}
              label="Auth Mode"
              value={settings?.authRequired ? 'Token' : 'Loopback'}
              hint={settings?.authRequired ? 'Bearer token required' : 'Local clients only'}
              tone="blue"
            />
          </section>

          {overview?.warnings?.length > 0 && (
            <div className="system-warning">
              <AlertTriangle size={14} />
              <div>
                <strong>Configuration notices</strong>
                <ul>
                  {overview.warnings.map((warning) => (
                    <li key={warning}>{warning}</li>
                  ))}
                </ul>
              </div>
            </div>
          )}

          <div className="system-grid">
            <section className="mission-panel system-panel system-integrations">
              <div className="panel-heading">
                <div>
                  <span className="panel-eyebrow">Connections</span>
                  <h2>Tools &amp; integrations</h2>
                </div>
                <span className="count-pill emerald">
                  {configuredIntegrations} ready
                </span>
              </div>
              <div className="integration-grid">
                {(overview?.integrations || []).map((integration) => (
                  <div
                    className={`integration-card ${integration.configured ? 'configured' : ''}`}
                    key={integration.id}
                  >
                    <span className="integration-icon">
                      {integration.configured ? (
                        <CheckCircle2 size={16} />
                      ) : (
                        <XCircle size={16} />
                      )}
                    </span>
                    <div>
                      <strong>{integration.name}</strong>
                      <p>{integration.detail}</p>
                    </div>
                    <span
                      className={`agent-state ${integration.configured ? 'active' : 'idle'}`}
                    >
                      {integration.configured ? 'ready' : 'off'}
                    </span>
                  </div>
                ))}
              </div>
              <p className="system-hint">
                Secret values are never sent to the interface. Configure tokens and endpoints
                through backend environment variables.
              </p>
            </section>

            <section className="mission-panel system-panel system-runtime">
              <div className="panel-heading">
                <div>
                  <span className="panel-eyebrow">Runtime</span>
                  <h2>Sanitized configuration</h2>
                </div>
                <span className="panel-icon">
                  <Cpu size={15} />
                </span>
              </div>
              {settings ? (
                <dl className="runtime-list">
                  <div>
                    <dt>Provider order</dt>
                    <dd>
                      {(settings.llm.providerOrder || ['ollama']).join(' → ')}
                    </dd>
                  </div>
                  <div>
                    <dt>OpenRouter</dt>
                    <dd>
                      {settings.llm.openrouterConfigured
                        ? `${settings.llm.openrouterModels?.length || 0} models configured`
                        : 'Not configured'}
                    </dd>
                  </div>
                  {settings.llm.openrouterConfigured ? (
                    <div>
                      <dt>OpenRouter models</dt>
                      <dd>
                        {(settings.llm.openrouterModels || []).join(', ')}
                      </dd>
                    </div>
                  ) : null}
                  <div>
                    <dt>Ollama model</dt>
                    <dd>{settings.llm.model}</dd>
                  </div>
                  <div>
                    <dt>Ollama host</dt>
                    <dd>{settings.llm.host}</dd>
                  </div>
                  <div>
                    <dt>Context window</dt>
                    <dd>{settings.llm.numCtx.toLocaleString()} tokens</dd>
                  </div>
                  <div>
                    <dt>LLM timeout</dt>
                    <dd>{formatDuration(settings.llm.timeoutSeconds * 1000)}</dd>
                  </div>
                  <div>
                    <dt>Approval timeout</dt>
                    <dd>{settings.approvalTimeoutSeconds}s</dd>
                  </div>
                  <div>
                    <dt>Tool retries</dt>
                    <dd>{settings.toolRetries}</dd>
                  </div>
                  <div>
                    <dt>Memory store</dt>
                    <dd>
                      {settings.memory.enabled ? 'Enabled' : 'Disabled'} · max{' '}
                      {settings.memory.maxEntries}
                    </dd>
                  </div>
                  <div>
                    <dt>Allowed origins</dt>
                    <dd>{settings.allowedOrigins?.length || 0} configured</dd>
                  </div>
                </dl>
              ) : (
                <p className="system-hint">Runtime settings unavailable.</p>
              )}
            </section>

            <section className="mission-panel system-panel system-permissions">
              <div className="panel-heading">
                <div>
                  <span className="panel-eyebrow">Security Center</span>
                  <h2>Context &amp; app permissions</h2>
                </div>
                <span className={`count-pill ${savingPermissions ? 'amber' : 'cyan'}`}>
                  {savingPermissions ? 'Saving…' : 'Live'}
                </span>
              </div>

              <div className="setting-card">
                <ToggleRow
                  icon={Globe}
                  title="Desktop Context Access"
                  description="Allow Carvy to read your active permitted app when asked."
                  checked={Boolean(permissions.contextEnabled)}
                  disabled={savingPermissions}
                  onChange={() => toggleRoot('contextEnabled')}
                />
                <ToggleRow
                  icon={Code2}
                  title="Read Visible Window Text"
                  description="Extract visible editor/browser text via Windows UI Automation."
                  checked={Boolean(permissions.readVisibleText)}
                  disabled={savingPermissions || !permissions.contextEnabled}
                  onChange={() => toggleRoot('readVisibleText')}
                />
                <ToggleRow
                  icon={Globe}
                  title="Browser Control & Automation"
                  description="Open sites, click, type, and read pages through the browser extension."
                  checked={permissions.browserControl === true}
                  disabled={savingPermissions}
                  onChange={() => toggleRoot('browserControl')}
                />
                <ToggleRow
                  icon={Monitor}
                  title="Computer Control & Automation"
                  description="Allow approved desktop actions: windows, apps, mouse, keyboard, clipboard, and screenshots."
                  checked={permissions.computerControl === true}
                  disabled={savingPermissions}
                  onChange={() => toggleRoot('computerControl')}
                />
                <ToggleRow
                  icon={SlidersHorizontal}
                  title="Volume, Media, Display & Dark Mode"
                  description="System volume, mute, media keys, brightness, Night Light, and dark mode."
                  checked={permissions.systemControls === true}
                  disabled={savingPermissions || !permissions.computerControl}
                  onChange={() => toggleRoot('systemControls')}
                />
                <ToggleRow
                  icon={AppWindow}
                  title="Open & Close Desktop Apps"
                  description="Launch allowlisted applications and close their running windows/processes."
                  checked={permissions.appControls === true}
                  disabled={savingPermissions || !permissions.computerControl}
                  onChange={() => toggleRoot('appControls')}
                />
                <ToggleRow
                  icon={Power}
                  title="Lock & Power Actions"
                  description="Lock the workstation, sleep, restart, or shut down. Power actions always need confirmation."
                  checked={permissions.powerControls === true}
                  disabled={savingPermissions || !permissions.computerControl}
                  onChange={() => toggleRoot('powerControls')}
                />
                <ToggleRow
                  icon={BellRing}
                  title="Reminders, Alarms & Routines"
                  description="Save reminders and alarms, and run ordered desktop routines."
                  checked={permissions.reminders === true}
                  disabled={savingPermissions || !permissions.computerControl}
                  onChange={() => toggleRoot('reminders')}
                />
                <ToggleRow
                  icon={FolderOpen}
                  title="Scoped File Operations"
                  description="Read, write, copy, move, or delete files only inside the approved roots below."
                  checked={permissions.fileAccess === true}
                  disabled={savingPermissions || !permissions.computerControl}
                  onChange={() => toggleRoot('fileAccess')}
                />
              </div>

              <div className="setting-section-title">Permitted Applications</div>
              <div className="setting-card">
                <ToggleRow
                  icon={Code2}
                  title="VS Code & Code Editors"
                  description="VS Code, Cursor, Antigravity, Windsurf"
                  checked={Boolean(permissions.apps?.vscode)}
                  disabled={savingPermissions || !permissions.contextEnabled}
                  onChange={() => toggleApp('vscode')}
                />
                <ToggleRow
                  icon={Globe}
                  title="Web Browsers"
                  description="Chrome, Edge, Firefox, Brave, Opera, Arc"
                  checked={Boolean(permissions.apps?.browser)}
                  disabled={savingPermissions || !permissions.contextEnabled}
                  onChange={() => toggleApp('browser')}
                />
                <ToggleRow
                  icon={Terminal}
                  title="Terminal & PowerShell"
                  description="Windows Terminal, PowerShell, CMD"
                  checked={Boolean(permissions.apps?.terminal)}
                  disabled={savingPermissions || !permissions.contextEnabled}
                  onChange={() => toggleApp('terminal')}
                />
              </div>

              <div className="setting-section-title">Custom Permitted Apps</div>
              <div className="setting-card">
                <form className="custom-app-form" onSubmit={addCustomApp}>
                  <input
                    type="text"
                    className="custom-app-input"
                    placeholder="App name or keyword (e.g. notepad, excel)"
                    value={customApp}
                    onChange={(event) => setCustomApp(event.target.value)}
                    disabled={!permissions.contextEnabled || savingPermissions}
                    aria-label="Custom app name"
                  />
                  <button
                    type="submit"
                    className="custom-add-btn"
                    disabled={
                      !permissions.contextEnabled ||
                      savingPermissions ||
                      !customApp.trim()
                    }
                  >
                    <Plus size={14} /> Add
                  </button>
                </form>
                {(permissions.customApps || []).length > 0 && (
                  <div className="custom-chips">
                    {permissions.customApps.map((app) => (
                      <span className="custom-chip" key={app}>
                        {app}
                        <button
                          type="button"
                          className="custom-chip-del"
                          onClick={() => removeCustomApp(app)}
                          disabled={savingPermissions}
                          aria-label={`Remove ${app}`}
                        >
                          <X size={11} />
                        </button>
                      </span>
                    ))}
                  </div>
                )}
              </div>

              <div className="setting-section-title">Allowed File Roots</div>
              <div className="setting-card">
                <form className="custom-app-form" onSubmit={addAllowedRoot}>
                  <input
                    type="text"
                    className="custom-app-input"
                    placeholder={'C:\\Users\\you\\Documents\\CarvyNotes'}
                    value={rootInput}
                    onChange={(event) => setRootInput(event.target.value)}
                    disabled={!permissions.computerControl || savingPermissions}
                    aria-label="Allowed file root folder"
                  />
                  <button
                    type="submit"
                    className="custom-add-btn"
                    disabled={
                      !permissions.computerControl ||
                      savingPermissions ||
                      !rootInput.trim()
                    }
                  >
                    <FolderPlus size={14} /> Add
                  </button>
                </form>
                <div className="allowed-root-list">
                  {(permissions.allowedRoots || []).length === 0 ? (
                    <p className="system-hint">
                      No approved roots. File tools stay blocked until a folder is added.
                    </p>
                  ) : (
                    (permissions.allowedRoots || []).map((root) => (
                      <div className="allowed-root-row" key={root}>
                        <FolderOpen size={13} />
                        <span>{root}</span>
                        <button
                          type="button"
                          className="automation-btn danger"
                          onClick={() => removeAllowedRoot(root)}
                          disabled={savingPermissions}
                          aria-label={`Remove ${root}`}
                        >
                          <Trash2 size={12} />
                        </button>
                      </div>
                    ))
                  )}
                </div>
                <p className="system-hint">
                  Use absolute folder paths. Drive roots, your home folder itself, and relative
                  paths are rejected. Symlinks are resolved before checking access.
                </p>
              </div>
            </section>

            <section className="mission-panel system-panel system-personality">
              <div className="panel-heading">
                <div>
                  <span className="panel-eyebrow">Voice &amp; Personality</span>
                  <h2>Carvy&apos;s character</h2>
                </div>
                <span className="panel-icon">
                  <Volume2 size={15} />
                </span>
              </div>
              {draft ? (
                <form className="personality-form" onSubmit={savePersonality}>
                  <div className="personality-section">
                    <h3>
                      <Clock size={13} /> Idle sleep &amp; wake word
                    </h3>
                    <div className="personality-fields">
                      <label className="wide-field">
                        <span>Sleep after inactivity</span>
                        <select
                          value={sleepMinutes}
                          onChange={updateSleepMinutes}
                          aria-label="Sleep after inactivity"
                        >
                          {SLEEP_TIMEOUT_OPTIONS.map((minutes) => (
                            <option key={minutes} value={minutes}>
                              {minutes} minutes
                            </option>
                          ))}
                        </select>
                      </label>
                      <label className="wide-field">
                        <span>&quot;Hey Carvy&quot; wake word</span>
                        <select
                          value={wakeWordEnabled ? 'on' : 'off'}
                          onChange={updateWakeWord}
                          aria-label="Hey Carvy wake word"
                        >
                          <option value="off">Off</option>
                          <option value="on">Listen while Carvy is open</option>
                        </select>
                      </label>
                    </div>
                  </div>

                  <div className="personality-section">
                    <h3>
                      <Sparkles size={13} /> Identity
                    </h3>
                    <div className="personality-fields">
                      <label>
                        <span>Name</span>
                        <input
                          type="text"
                          value={draft.identity?.name || ''}
                          onChange={(event) =>
                            updateDraft('identity', 'name', event.target.value)
                          }
                        />
                      </label>
                      <label>
                        <span>Role</span>
                        <input
                          type="text"
                          value={draft.identity?.role || ''}
                          onChange={(event) =>
                            updateDraft('identity', 'role', event.target.value)
                          }
                        />
                      </label>
                      <label className="wide-field">
                        <span>Character</span>
                        <input
                          type="text"
                          value={draft.identity?.character || ''}
                          onChange={(event) =>
                            updateDraft('identity', 'character', event.target.value)
                          }
                        />
                      </label>
                    </div>
                  </div>

                  <div className="personality-section">
                    <h3>
                      <BrainCircuit size={13} /> Communication style
                    </h3>
                    <div className="personality-fields four">
                      {Object.entries(COMMUNICATION_OPTIONS).map(([key, options]) => (
                        <label key={key}>
                          <span>{key.replace(/_/g, ' ')}</span>
                          <select
                            value={draft.communication?.[key] || options[0]}
                            onChange={(event) =>
                              updateDraft('communication', key, event.target.value)
                            }
                          >
                            {options.map((option) => (
                              <option key={option} value={option}>
                                {option}
                              </option>
                            ))}
                          </select>
                        </label>
                      ))}
                    </div>
                  </div>

                  <div className="personality-section">
                    <h3>Behavior</h3>
                    <div className="personality-fields">
                      {BEHAVIOR_FIELDS.map((field) => (
                        <label key={field.key}>
                          <span>{field.label}</span>
                          <input
                            type="text"
                            value={draft.behavior?.[field.key] || ''}
                            onChange={(event) =>
                              updateDraft('behavior', field.key, event.target.value)
                            }
                          />
                        </label>
                      ))}
                    </div>
                  </div>

                  <div className="personality-section">
                    <h3>
                      <Volume2 size={13} /> Voice profile
                    </h3>
                    <div className="personality-fields">
                      <label className="wide-field">
                        <span>Edge-TTS voice</span>
                        <select
                          value={draft.voice?.voice || 'en-GB-SoniaNeural'}
                          onChange={(event) =>
                            updateDraft('voice', 'voice', event.target.value)
                          }
                        >
                          {draft.voice?.voice &&
                            !EDGE_VOICE_GROUPS.some((group) =>
                              group.voices.some((voice) => voice.value === draft.voice.voice)
                            ) && (
                              <option value={draft.voice.voice}>
                                {draft.voice.voice} (current)
                              </option>
                            )}
                          {EDGE_VOICE_GROUPS.map((group) => (
                            <optgroup key={group.label} label={group.label}>
                              {group.voices.map((voice) => (
                                <option key={voice.value} value={voice.value}>
                                  {voice.label} - {voice.value}
                                </option>
                              ))}
                            </optgroup>
                          ))}
                        </select>
                      </label>
                      <label>
                        <span>Rate</span>
                        <input
                          type="text"
                          value={draft.voice?.rate || ''}
                          onChange={(event) =>
                            updateDraft('voice', 'rate', event.target.value)
                          }
                        />
                      </label>
                      <label>
                        <span>Pitch</span>
                        <input
                          type="text"
                          value={draft.voice?.pitch || ''}
                          onChange={(event) =>
                            updateDraft('voice', 'pitch', event.target.value)
                          }
                        />
                      </label>
                      <label>
                        <span>Volume</span>
                        <input
                          type="text"
                          value={draft.voice?.volume || ''}
                          onChange={(event) =>
                            updateDraft('voice', 'volume', event.target.value)
                          }
                        />
                      </label>
                      <label>
                        <span>Min chars for speech</span>
                        <input
                          type="number"
                          min={20}
                          max={600}
                          value={draft.voice?.min_chars ?? 60}
                          onChange={(event) =>
                            updateDraft('voice', 'min_chars', event.target.value)
                          }
                        />
                      </label>
                    </div>
                  </div>

                  <button
                    type="submit"
                    className="mission-btn primary wide"
                    disabled={savingPersonality}
                  >
                    <Save size={14} />
                    {savingPersonality ? 'Saving…' : 'Save personality & voice'}
                  </button>
                  <p className="system-hint">
                    Applies to this backend session immediately. Environment overrides are
                    applied again on restart.
                  </p>
                </form>
              ) : (
                <p className="system-hint">Personality settings unavailable.</p>
              )}
            </section>

            <section className="mission-panel system-panel system-audit">
              <div className="panel-heading">
                <div>
                  <span className="panel-eyebrow">Security &amp; Activity</span>
                  <h2>Audit log</h2>
                </div>
                <span className="count-pill">{audit.length}</span>
              </div>
              {audit.length === 0 ? (
                <div className="mission-empty">
                  <span className="mission-empty-icon">
                    <ShieldCheck size={20} />
                  </span>
                  <strong>No audit events yet</strong>
                  <p>Approvals, tool runs, retries, and permission changes appear here.</p>
                </div>
              ) : (
                <div className="audit-list">
                  {audit.map((entry, index) => (
                    <div className="audit-row" key={`${entry.timestamp}-${index}`}>
                      <span className="audit-dot" />
                      <div className="audit-main">
                        <div className="audit-head">
                          <strong>{String(entry.event || 'event').replace(/_/g, ' ')}</strong>
                          <span>{formatLogTime(entry.timestamp)}</span>
                        </div>
                        {auditSummary(entry) && <p>{auditSummary(entry)}</p>}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>
        </>
      )}
    </div>
  );
}
