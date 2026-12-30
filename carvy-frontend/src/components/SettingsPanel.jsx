import { useState } from 'react';
import { Code2, Eye, Globe, Mic, Monitor, Plus, ShieldCheck, Terminal, X } from 'lucide-react';
import { SLEEP_TIMEOUT_OPTIONS } from '../lib/sleepSettings';

const DESKTOP_SCOPES = [
  {
    key: 'systemControls',
    label: 'Volume, Media, Display & Dark Mode',
    description: 'System volume, mute, media keys, brightness, Night Light, and dark mode',
  },
  {
    key: 'appControls',
    label: 'Open & Close Desktop Apps',
    description: 'Launch allowlisted apps and close their windows/processes',
  },
  {
    key: 'powerControls',
    label: 'Lock & Power Actions',
    description: 'Lock, sleep, restart, or shut down; power actions always ask first',
  },
  {
    key: 'reminders',
    label: 'Reminders, Alarms & Routines',
    description: 'Save reminders and alarms, and run ordered desktop routines',
  },
  {
    key: 'fileAccess',
    label: 'Scoped File Operations',
    description: 'Read, write, copy, move, or delete files inside approved roots',
  },
];

export default function SettingsPanel({
  permissions,
  onUpdatePermissions,
  contextPreview,
  onRequestPreview,
  sleepMinutes,
  onSleepMinutesChange,
  wakeWordEnabled,
  onWakeWordChange,
  onClose,
}) {
  const [customInput, setCustomInput] = useState('');

  const toggleRoot = (key) => {
    onUpdatePermissions({
      ...permissions,
      [key]: !permissions[key],
    });
  };

  const toggleApp = (appKey) => {
    onUpdatePermissions({
      ...permissions,
      apps: {
        ...permissions.apps,
        [appKey]: !permissions.apps?.[appKey],
      },
    });
  };

  const handleAddCustom = (e) => {
    e.preventDefault();
    const val = customInput.trim().toLowerCase();
    if (!val) return;
    const existing = permissions.customApps || [];
    if (!existing.includes(val)) {
      onUpdatePermissions({
        ...permissions,
        customApps: [...existing, val],
      });
    }
    setCustomInput('');
  };

  const removeCustom = (item) => {
    onUpdatePermissions({
      ...permissions,
      customApps: (permissions.customApps || []).filter((c) => c !== item),
    });
  };

  return (
    <div className="settings-panel">
      <div className="settings-header">
        <div className="settings-title-wrap">
          <ShieldCheck size={16} className="text-cyan" />
          <h3>Context &amp; App Permissions</h3>
        </div>
        <button
          type="button"
          className="icon-btn"
          onClick={onClose}
          title="Back to Chat"
        >
          <X size={14} />
        </button>
      </div>

      <div className="settings-scroll">
        <div className="setting-card">
          <div className="setting-row">
            <div>
              <div className="setting-label">Sleep after inactivity</div>
              <div className="setting-desc">
                Carvy drifts to sleep when no task is active; click the robot to wake
              </div>
            </div>
            <select
              className="setting-select"
              value={sleepMinutes}
              onChange={(event) => onSleepMinutesChange(Number(event.target.value))}
              aria-label="Sleep after inactivity"
            >
              {SLEEP_TIMEOUT_OPTIONS.map((minutes) => (
                <option key={minutes} value={minutes}>
                  {minutes} min
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="setting-card">
          <div className="setting-row">
            <div>
              <div className="setting-label">Desktop Context Access</div>
              <div className="setting-desc">
                Allow Carvy to read your active permitted app when you ask a question
              </div>
            </div>
            <button
              type="button"
              className={`toggle-switch ${permissions.contextEnabled ? 'on' : ''}`}
              onClick={() => toggleRoot('contextEnabled')}
              aria-pressed={permissions.contextEnabled}
            >
              <span className="toggle-knob" />
            </button>
          </div>

          <div className="setting-row">
            <div>
              <div className="setting-label">Read Visible Window Text</div>
              <div className="setting-desc">
                Extract visible editor/browser text via Windows UI Automation (in addition to window title)
              </div>
            </div>
            <button
              type="button"
              className={`toggle-switch ${permissions.readVisibleText ? 'on' : ''}`}
              onClick={() => toggleRoot('readVisibleText')}
              disabled={!permissions.contextEnabled}
              aria-pressed={permissions.readVisibleText}
            >
              <span className="toggle-knob" />
            </button>
          </div>

          <div className="setting-row">
            <div>
              <div className="setting-label">Browser Control &amp; Automation</div>
              <div className="setting-desc">
                Allow Carvy to open websites, search YouTube, click buttons, type text, and read pages
              </div>
            </div>
            <button
              type="button"
              className={`toggle-switch ${permissions.browserControl !== false ? 'on' : ''}`}
              onClick={() => toggleRoot('browserControl')}
              aria-pressed={permissions.browserControl !== false}
            >
              <span className="toggle-knob" />
            </button>
          </div>

          <div className="setting-row">
            <div>
              <div className="setting-label">Computer Control &amp; Automation</div>
              <div className="setting-desc">
                Allow approved desktop actions: windows, apps, mouse, keyboard, clipboard, and screenshots
              </div>
            </div>
            <button
              type="button"
              className={`toggle-switch ${permissions.computerControl === true ? 'on' : ''}`}
              onClick={() => toggleRoot('computerControl')}
              aria-pressed={permissions.computerControl === true}
            >
              <span className="toggle-knob" />
            </button>
          </div>

          {DESKTOP_SCOPES.map((scope) => {
            const enabled = permissions[scope.key] === true;
            return (
              <div className="setting-row setting-row-indent" key={scope.key}>
                <div>
                  <div className="setting-label">{scope.label}</div>
                  <div className="setting-desc">{scope.description}</div>
                </div>
                <button
                  type="button"
                  className={`toggle-switch ${enabled ? 'on' : ''}`}
                  onClick={() => toggleRoot(scope.key)}
                  disabled={permissions.computerControl !== true}
                  aria-pressed={enabled}
                  aria-label={`Toggle ${scope.label}`}
                >
                  <span className="toggle-knob" />
                </button>
              </div>
            );
          })}
        </div>

        <div className="setting-section-title">Voice Wake Word</div>
        <div className="setting-card">
          <div className="setting-row">
            <div className="setting-app-info">
              <Mic size={16} />
              <div>
                <div className="setting-label">&quot;Hey Carvy&quot; wake word</div>
                <div className="setting-desc">
                  Listen while Carvy is open, then capture the command after the phrase. Uses the
                  browser speech service.
                </div>
              </div>
            </div>
            <button
              type="button"
              className={`toggle-switch ${wakeWordEnabled ? 'on' : ''}`}
              onClick={() => onWakeWordChange?.(!wakeWordEnabled)}
              aria-pressed={Boolean(wakeWordEnabled)}
              aria-label="Toggle Hey Carvy wake word"
            >
              <span className="toggle-knob" />
            </button>
          </div>
        </div>

        <div className="setting-section-title">Permitted Applications</div>
        <div className="setting-card">
          <div className="setting-row">
            <div className="setting-app-info">
              <Code2 size={16} />
              <div>
                <div className="setting-label">VS Code &amp; Code Editors</div>
                <div className="setting-desc">VS Code, Cursor, Antigravity, Windsurf</div>
              </div>
            </div>
            <button
              type="button"
              className={`toggle-switch ${permissions.apps?.vscode ? 'on' : ''}`}
              onClick={() => toggleApp('vscode')}
              disabled={!permissions.contextEnabled}
              aria-pressed={Boolean(permissions.apps?.vscode)}
              aria-label="Toggle VS Code and Code Editors"
            >
              <span className="toggle-knob" />
            </button>
          </div>

          <div className="setting-row">
            <div className="setting-app-info">
              <Globe size={16} />
              <div>
                <div className="setting-label">Web Browsers</div>
                <div className="setting-desc">Chrome, Edge, Firefox, Brave, Opera, Arc</div>
              </div>
            </div>
            <button
              type="button"
              className={`toggle-switch ${permissions.apps?.browser ? 'on' : ''}`}
              onClick={() => toggleApp('browser')}
              disabled={!permissions.contextEnabled}
              aria-pressed={Boolean(permissions.apps?.browser)}
              aria-label="Toggle Web Browsers"
            >
              <span className="toggle-knob" />
            </button>
          </div>

          <div className="setting-row">
            <div className="setting-app-info">
              <Terminal size={16} />
              <div>
                <div className="setting-label">Terminal &amp; PowerShell</div>
                <div className="setting-desc">Windows Terminal, PowerShell, CMD</div>
              </div>
            </div>
            <button
              type="button"
              className={`toggle-switch ${permissions.apps?.terminal ? 'on' : ''}`}
              onClick={() => toggleApp('terminal')}
              disabled={!permissions.contextEnabled}
              aria-pressed={Boolean(permissions.apps?.terminal)}
              aria-label="Toggle Terminal and PowerShell"
            >
              <span className="toggle-knob" />
            </button>
          </div>
        </div>

        <div className="setting-section-title">Custom Permitted Apps</div>
        <div className="setting-card">
          <form className="custom-app-form" onSubmit={handleAddCustom}>
            <input
              id="carvy-custom-app-input"
              name="customApp"
              type="text"
              className="custom-app-input"
              placeholder="App name or keyword (e.g. notepad, postman, excel)"
              value={customInput}
              onChange={(e) => setCustomInput(e.target.value)}
              disabled={!permissions.contextEnabled}
            />
            <button
              type="submit"
              className="custom-add-btn"
              disabled={!permissions.contextEnabled || !customInput.trim()}
            >
              <Plus size={14} />
              <span>Add</span>
            </button>
          </form>

          {(permissions.customApps || []).length > 0 && (
            <div className="custom-chips">
              {permissions.customApps.map((app) => (
                <span key={app} className="custom-chip">
                  {app}
                  <button
                    type="button"
                    className="custom-chip-del"
                    onClick={() => removeCustom(app)}
                    aria-label={`Remove ${app}`}
                  >
                    <X size={11} />
                  </button>
                </span>
              ))}
            </div>
          )}
        </div>

        <div className="setting-section-title">Live Context Preview</div>
        <div className="setting-card">
          <div className="preview-actions">
            <button
              type="button"
              className="preview-btn"
              onClick={onRequestPreview}
            >
              <Eye size={14} />
              <span>Preview Active Window</span>
            </button>
          </div>

          {contextPreview && (
            <div className="preview-result">
              <div className="preview-meta">
                <span>
                  Status:{' '}
                  <strong style={{ color: contextPreview.permitted ? '#34d399' : '#f87171' }}>
                    {contextPreview.permitted ? 'Permitted' : 'Blocked'}
                  </strong>
                </span>
                {contextPreview.app && <span>App: {contextPreview.app}</span>}
              </div>
              {contextPreview.title && (
                <div className="preview-title">Title: {contextPreview.title}</div>
              )}
              {contextPreview.activeFile && (
                <div className="preview-title">Open File: {contextPreview.activeFile}</div>
              )}
              {contextPreview.reason && (
                <div className="preview-reason">{contextPreview.reason}</div>
              )}
              {(contextPreview.activeFileContent || contextPreview.visibleText) && (
                <pre className="preview-text">
                  {contextPreview.activeFileContent || contextPreview.visibleText}
                </pre>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
