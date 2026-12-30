import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlarmClock,
  BellRing,
  CheckCircle2,
  Clock,
  Edit3,
  Play,
  Plus,
  RefreshCw,
  Save,
  Trash2,
  X,
} from 'lucide-react';
import { apiFetch } from '../lib/api';

const RECURRENCE_OPTIONS = [
  { value: 'none', label: 'Once' },
  { value: 'daily', label: 'Every day' },
  { value: 'weekdays', label: 'Weekdays' },
];

const ROUTINE_TOOLS = [
  { value: 'computer_set_volume', label: 'Set volume', placeholder: '{"level": 30}' },
  { value: 'computer_media_control', label: 'Media control', placeholder: '{"action": "play_pause"}' },
  { value: 'computer_set_brightness', label: 'Set brightness', placeholder: '{"level": 60}' },
  { value: 'computer_set_night_light', label: 'Night light', placeholder: '{"enabled": true}' },
  { value: 'computer_set_dark_mode', label: 'Dark mode', placeholder: '{"enabled": true}' },
  { value: 'computer_open_app', label: 'Open app', placeholder: '{"app": "notepad"}' },
  { value: 'computer_close_app', label: 'Close app', placeholder: '{"app": "notepad"}' },
  { value: 'computer_focus_window', label: 'Focus window', placeholder: '{"title": "Notepad"}' },
  { value: 'computer_lock', label: 'Lock workstation', placeholder: '{}' },
  { value: 'computer_power', label: 'Power action', placeholder: '{"action": "sleep"}' },
  { value: 'computer_screenshot', label: 'Screenshot', placeholder: '{}' },
  { value: 'computer_file_read', label: 'Read file', placeholder: '{"action": "read", "path": "notes.txt"}' },
  { value: 'computer_file_write', label: 'Write file', placeholder: '{"action": "write", "path": "notes.txt", "content": "Hello"}' },
  { value: 'computer_schedule_reminder', label: 'Schedule reminder', placeholder: '{"title": "Stretch", "when": "in 10 minutes"}' },
];

const DANGEROUS_TOOLS = new Set([
  'computer_lock',
  'computer_power',
  'computer_file_write',
]);

function pad(value) {
  return String(value).padStart(2, '0');
}

function toLocalInputValue(date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function defaultReminderTime() {
  const next = new Date(Date.now() + 30 * 60 * 1000);
  next.setSeconds(0, 0);
  return toLocalInputValue(next);
}

function formatDue(timestamp) {
  const date = new Date(Number(timestamp) || 0);
  if (Number.isNaN(date.getTime())) return 'Unknown time';
  return date.toLocaleString([], {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

const EMPTY_REMINDER_FORM = {
  kind: 'reminder',
  title: '',
  at: defaultReminderTime(),
  recurrence: 'none',
};

const EMPTY_ROUTINE_FORM = {
  id: null,
  name: '',
  description: '',
  steps: [{ tool: 'computer_set_volume', arguments: '{"level": 30}' }],
};

export default function AutomationCenter() {
  const [reminders, setReminders] = useState([]);
  const [routines, setRoutines] = useState([]);
  const [enabled, setEnabled] = useState(true);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [reminderForm, setReminderForm] = useState(EMPTY_REMINDER_FORM);
  const [routineForm, setRoutineForm] = useState(EMPTY_ROUTINE_FORM);

  const load = useCallback(async ({ silent = false } = {}) => {
    if (silent) setRefreshing(true);
    else setLoading(true);
    try {
      const data = await apiFetch('/automation');
      setReminders(Array.isArray(data.reminders) ? data.reminders : []);
      setRoutines(Array.isArray(data.routines) ? data.routines : []);
      setEnabled(Boolean(data.enabled));
      setError('');
    } catch (err) {
      setError(err.message || 'Could not load automation.');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    const refresh = () => load({ silent: true });
    window.addEventListener('carvy:automation-refresh', refresh);
    return () => window.removeEventListener('carvy:automation-refresh', refresh);
  }, [load]);

  useEffect(() => {
    if (!notice) return undefined;
    const timer = setTimeout(() => setNotice(''), 4000);
    return () => clearTimeout(timer);
  }, [notice]);

  useEffect(() => {
    if (!error) return undefined;
    const timer = setTimeout(() => setError(''), 8000);
    return () => clearTimeout(timer);
  }, [error]);

  const sortedReminders = useMemo(
    () =>
      [...reminders].sort((a, b) => {
        if (a.enabled !== b.enabled) return a.enabled ? -1 : 1;
        return Number(a.at) - Number(b.at);
      }),
    [reminders]
  );

  const createReminder = async (event) => {
    event.preventDefault();
    if (busy) return;
    const date = new Date(reminderForm.at);
    if (Number.isNaN(date.getTime()) || date.getTime() <= Date.now()) {
      setError('Choose a future date and time.');
      return;
    }
    setBusy('create-reminder');
    setError('');
    try {
      await apiFetch('/automation/reminders', {
        method: 'POST',
        body: {
          kind: reminderForm.kind,
          title: reminderForm.title.trim(),
          at: date.toISOString(),
          recurrence: reminderForm.recurrence,
        },
      });
      setReminderForm({
        ...EMPTY_REMINDER_FORM,
        kind: reminderForm.kind,
        at: defaultReminderTime(),
        recurrence: reminderForm.kind === 'alarm' ? 'daily' : 'none',
      });
      setNotice(reminderForm.kind === 'alarm' ? 'Alarm saved.' : 'Reminder saved.');
      await load({ silent: true });
    } catch (err) {
      setError(err.message || 'Could not save reminder.');
    } finally {
      setBusy('');
    }
  };

  const reminderAction = async (id, action) => {
    if (busy) return;
    setBusy(`reminder-${id}-${action}`);
    setError('');
    try {
      if (action === 'toggle') {
        const item = reminders.find((entry) => entry.id === id);
        if (!item) return;
        await apiFetch(`/automation/reminders/${id}`, {
          method: 'PUT',
          body: { enabled: !item.enabled },
        });
      } else if (action === 'snooze') {
        await apiFetch(`/automation/reminders/${id}/snooze`, {
          method: 'POST',
          body: { minutes: 5 },
        });
        setNotice('Snoozed for 5 minutes.');
      } else if (action === 'delete') {
        await apiFetch(`/automation/reminders/${id}`, { method: 'DELETE' });
        setNotice('Reminder deleted.');
      }
      await load({ silent: true });
    } catch (err) {
      setError(err.message || 'Could not update reminder.');
    } finally {
      setBusy('');
    }
  };

  const updateStep = (index, field, value) => {
    setRoutineForm((prev) => ({
      ...prev,
      steps: prev.steps.map((step, stepIndex) =>
        stepIndex === index ? { ...step, [field]: value } : step
      ),
    }));
  };

  const addStep = () => {
    setRoutineForm((prev) => ({
      ...prev,
      steps: [...prev.steps, { tool: 'computer_set_volume', arguments: '{"level": 30}' }],
    }));
  };

  const removeStep = (index) => {
    setRoutineForm((prev) => ({
      ...prev,
      steps: prev.steps.filter((_, stepIndex) => stepIndex !== index),
    }));
  };

  const buildStepsPayload = () => {
    if (!routineForm.steps.length) throw new Error('Add at least one step.');
    return routineForm.steps.map((step, index) => {
      let parsed = {};
      const raw = String(step.arguments || '').trim();
      if (raw) {
        try {
          parsed = JSON.parse(raw);
        } catch {
          throw new Error(`Step ${index + 1} arguments are not valid JSON.`);
        }
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
          throw new Error(`Step ${index + 1} arguments must be a JSON object.`);
        }
      }
      return { tool: step.tool, arguments: parsed };
    });
  };

  const submitRoutine = async (event) => {
    event.preventDefault();
    if (busy) return;
    if (!routineForm.name.trim()) {
      setError('Give the routine a name.');
      return;
    }
    setBusy('save-routine');
    setError('');
    try {
      const steps = buildStepsPayload();
      const path = routineForm.id
        ? `/automation/routines/${routineForm.id}`
        : '/automation/routines';
      await apiFetch(path, {
        method: routineForm.id ? 'PUT' : 'POST',
        body: {
          name: routineForm.name.trim(),
          description: routineForm.description.trim(),
          steps,
        },
      });
      setRoutineForm(EMPTY_ROUTINE_FORM);
      setNotice(routineForm.id ? 'Routine updated.' : 'Routine saved.');
      await load({ silent: true });
    } catch (err) {
      setError(err.message || 'Could not save routine.');
    } finally {
      setBusy('');
    }
  };

  const editRoutine = (routine) => {
    setRoutineForm({
      id: routine.id,
      name: routine.name || '',
      description: routine.description || '',
      steps: (routine.steps || []).map((step) => ({
        tool: step.tool,
        arguments: JSON.stringify(step.arguments || {}, null, 2),
      })),
    });
    window.requestAnimationFrame(() => {
      document.getElementById('automation-routine-form')?.scrollIntoView({ behavior: 'smooth' });
    });
  };

  const deleteRoutine = async (routine) => {
    if (busy) return;
    if (!window.confirm(`Delete the routine "${routine.name}"?`)) return;
    setBusy(`delete-routine-${routine.id}`);
    setError('');
    try {
      await apiFetch(`/automation/routines/${routine.id}`, { method: 'DELETE' });
      if (routineForm.id === routine.id) setRoutineForm(EMPTY_ROUTINE_FORM);
      setNotice('Routine deleted.');
      await load({ silent: true });
    } catch (err) {
      setError(err.message || 'Could not delete routine.');
    } finally {
      setBusy('');
    }
  };

  const runRoutine = async (routine) => {
    if (busy) return;
    const dangerous = (routine.steps || []).some((step) => DANGEROUS_TOOLS.has(step.tool));
    if (
      dangerous &&
      !window.confirm(
        `Run "${routine.name}"? It includes lock, power, or file-write steps that need confirmation.`
      )
    ) {
      return;
    }
    setBusy(`run-routine-${routine.id}`);
    setError('');
    try {
      const result = await apiFetch(`/automation/routines/${routine.id}/run`, {
        method: 'POST',
        body: { confirm: dangerous },
      });
      setNotice(
        result?.ok
          ? `${routine.name}: ${result.summary || 'Routine finished.'}`
          : `${routine.name}: ${result?.summary || 'Routine failed.'}`
      );
      await load({ silent: true });
    } catch (err) {
      setError(err.message || 'Could not run routine.');
    } finally {
      setBusy('');
    }
  };

  const editing = Boolean(routineForm.id);

  return (
    <div className="mission-page automation-page">
      {(error || notice) && (
        <div className={`mission-toast ${error ? '' : 'success'}`} role={error ? 'alert' : 'status'}>
          {error ? null : <CheckCircle2 size={14} />}
          <span>{error || notice}</span>
          <button
            type="button"
            onClick={() => {
              setError('');
              setNotice('');
            }}
            aria-label="Dismiss message"
          >
            Dismiss
          </button>
        </div>
      )}

      <section className="mission-hero">
        <div>
          <div className="mission-eyebrow">
            <BellRing size={13} /> AUTOMATION
          </div>
          <h1>Reminders, alarms &amp; routines</h1>
          <p>
            Schedule voice reminders, repeating alarms, and ordered desktop routines.
            Sensitive routine steps ask for confirmation before running.
          </p>
        </div>
        <div className="mission-hero-actions">
          <span className={`mission-live-pill ${enabled ? 'connected' : ''}`}>
            <Clock size={13} /> {enabled ? 'Automation active' : 'Automation disabled'}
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

      {!enabled && (
        <div className="system-warning">
          <AlarmClock size={14} />
          <div>
            <strong>Automation is off</strong>
            <p>
              Enable Computer Control and Reminders under System Control to create or run
              automation.
            </p>
          </div>
        </div>
      )}

      {loading ? (
        <section className="mission-panel">
          <div className="mission-empty">
            <span className="mission-empty-icon">
              <AlarmClock size={20} />
            </span>
            <strong>Loading automation...</strong>
            <p>Reading saved reminders, alarms, and routines.</p>
          </div>
        </section>
      ) : (
        <div className="automation-grid">
          <section className="mission-panel automation-panel">
            <div className="panel-heading">
              <div>
                <span className="panel-eyebrow">Scheduled</span>
                <h2>Reminders &amp; alarms</h2>
              </div>
              <span className="count-pill cyan">{reminders.length}</span>
            </div>

            <form className="automation-form" onSubmit={createReminder}>
              <div className="automation-form-row">
                <label>
                  <span>Type</span>
                  <select
                    value={reminderForm.kind}
                    onChange={(event) => {
                      const kind = event.target.value;
                      setReminderForm((prev) => ({
                        ...prev,
                        kind,
                        recurrence: kind === 'alarm' ? 'daily' : prev.recurrence,
                      }));
                    }}
                    disabled={!enabled}
                  >
                    <option value="reminder">Reminder</option>
                    <option value="alarm">Alarm</option>
                  </select>
                </label>
                <label>
                  <span>Repeat</span>
                  <select
                    value={reminderForm.recurrence}
                    onChange={(event) =>
                      setReminderForm((prev) => ({ ...prev, recurrence: event.target.value }))
                    }
                    disabled={!enabled}
                  >
                    {RECURRENCE_OPTIONS.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <label>
                <span>{reminderForm.kind === 'alarm' ? 'Label (optional)' : 'Remind me to'}</span>
                <input
                  type="text"
                  value={reminderForm.title}
                  onChange={(event) =>
                    setReminderForm((prev) => ({ ...prev, title: event.target.value }))
                  }
                  placeholder={reminderForm.kind === 'alarm' ? 'Wake up' : 'Drink water'}
                  maxLength={120}
                  disabled={!enabled}
                />
              </label>
              <label>
                <span>Date &amp; time</span>
                <input
                  type="datetime-local"
                  value={reminderForm.at}
                  onChange={(event) =>
                    setReminderForm((prev) => ({ ...prev, at: event.target.value }))
                  }
                  disabled={!enabled}
                />
              </label>
              <button
                type="submit"
                className="mission-btn primary"
                disabled={!enabled || busy === 'create-reminder'}
              >
                <Plus size={14} /> {busy === 'create-reminder' ? 'Saving...' : 'Add to schedule'}
              </button>
            </form>

            <div className="automation-list">
              {sortedReminders.length === 0 ? (
                <div className="automation-empty">
                  <BellRing size={18} />
                  <span>No reminders or alarms yet.</span>
                </div>
              ) : (
                sortedReminders.map((item) => (
                  <article
                    key={item.id}
                    className={`automation-card ${item.enabled ? '' : 'automation-card-done'}`}
                  >
                    <div className="automation-card-head">
                      <span className={`automation-kind ${item.kind === 'alarm' ? 'alarm' : 'reminder'}`}>
                        {item.kind === 'alarm' ? <AlarmClock size={12} /> : <BellRing size={12} />}
                        {item.kind === 'alarm' ? 'Alarm' : 'Reminder'}
                      </span>
                      <span className="automation-recurrence">
                        {RECURRENCE_OPTIONS.find((option) => option.value === item.recurrence)?.label ||
                          item.recurrence}
                      </span>
                    </div>
                    <strong>{item.title}</strong>
                    <div className="automation-due">
                      <Clock size={12} /> {formatDue(item.at)}
                    </div>
                    <div className="automation-card-actions">
                      <button
                        type="button"
                        className="automation-btn"
                        onClick={() => reminderAction(item.id, 'snooze')}
                        disabled={!enabled || busy === `reminder-${item.id}-snooze`}
                      >
                        Snooze 5m
                      </button>
                      <button
                        type="button"
                        className="automation-btn"
                        onClick={() => reminderAction(item.id, 'toggle')}
                        disabled={!enabled || busy === `reminder-${item.id}-toggle`}
                      >
                        {item.enabled ? 'Pause' : 'Resume'}
                      </button>
                      <button
                        type="button"
                        className="automation-btn danger"
                        onClick={() => reminderAction(item.id, 'delete')}
                        disabled={!enabled || busy === `reminder-${item.id}-delete`}
                        aria-label={`Delete ${item.title}`}
                      >
                        <Trash2 size={12} />
                      </button>
                    </div>
                  </article>
                ))
              )}
            </div>
          </section>

          <section className="mission-panel automation-panel automation-routine-panel">
            <div className="panel-heading">
              <div>
                <span className="panel-eyebrow">Routines</span>
                <h2>Saved desktop routines</h2>
              </div>
              <span className="count-pill violet">{routines.length}</span>
            </div>

            <div className="automation-list">
              {routines.length === 0 ? (
                <div className="automation-empty">
                  <Play size={18} />
                  <span>No routines saved yet. Build one on the right.</span>
                </div>
              ) : (
                routines.map((routine) => (
                  <article className="automation-card" key={routine.id}>
                    <div className="automation-card-head">
                      <strong>{routine.name}</strong>
                      <span className="automation-recurrence">
                        {routine.steps?.length || 0} steps
                      </span>
                    </div>
                    {routine.description && (
                      <p className="automation-desc">{routine.description}</p>
                    )}
                    <div className="automation-steps-preview">
                      {(routine.steps || []).map((step, index) => (
                        <span key={`${routine.id}-${index}`} className="automation-step-chip">
                          {index + 1}. {step.tool.replace(/^computer_/, '').replace(/_/g, ' ')}
                        </span>
                      ))}
                    </div>
                    {routine.lastRunSummary && (
                      <div className={`automation-run-status ${routine.lastRunStatus || ''}`}>
                        {routine.lastRunSummary}
                      </div>
                    )}
                    <div className="automation-card-actions">
                      <button
                        type="button"
                        className="automation-btn primary"
                        onClick={() => runRoutine(routine)}
                        disabled={!enabled || busy === `run-routine-${routine.id}`}
                      >
                        <Play size={12} />
                        {busy === `run-routine-${routine.id}` ? 'Running...' : 'Run'}
                      </button>
                      <button
                        type="button"
                        className="automation-btn"
                        onClick={() => editRoutine(routine)}
                        disabled={!enabled}
                      >
                        <Edit3 size={12} /> Edit
                      </button>
                      <button
                        type="button"
                        className="automation-btn danger"
                        onClick={() => deleteRoutine(routine)}
                        disabled={!enabled || busy === `delete-routine-${routine.id}`}
                        aria-label={`Delete ${routine.name}`}
                      >
                        <Trash2 size={12} />
                      </button>
                    </div>
                  </article>
                ))
              )}
            </div>
          </section>

          <section className="mission-panel automation-panel automation-routine-panel automation-builder">
            <div className="panel-heading">
              <div>
                <span className="panel-eyebrow">{editing ? 'Editing routine' : 'Routine builder'}</span>
                <h2>{editing ? routineForm.name || 'Edit routine' : 'Create a routine'}</h2>
              </div>
              {editing ? (
                <button
                  type="button"
                  className="automation-btn"
                  onClick={() => setRoutineForm(EMPTY_ROUTINE_FORM)}
                >
                  <X size={12} /> Cancel
                </button>
              ) : (
                <span className="panel-icon">
                  <Play size={15} />
                </span>
              )}
            </div>

            <form className="automation-form" id="automation-routine-form" onSubmit={submitRoutine}>
              <div className="automation-form-row">
                <label>
                  <span>Routine name</span>
                  <input
                    type="text"
                    value={routineForm.name}
                    onChange={(event) =>
                      setRoutineForm((prev) => ({ ...prev, name: event.target.value }))
                    }
                    placeholder="Morning setup"
                    maxLength={80}
                    disabled={!enabled}
                  />
                </label>
                <label>
                  <span>Description (optional)</span>
                  <input
                    type="text"
                    value={routineForm.description}
                    onChange={(event) =>
                      setRoutineForm((prev) => ({ ...prev, description: event.target.value }))
                    }
                    placeholder="Low volume and dim screen"
                    maxLength={500}
                    disabled={!enabled}
                  />
                </label>
              </div>

              <div className="automation-step-editor">
                {routineForm.steps.map((step, index) => {
                  const selectedTool = ROUTINE_TOOLS.find((tool) => tool.value === step.tool);
                  return (
                    <div className="automation-step-row" key={`step-${index}`}>
                      <select
                        value={step.tool}
                        onChange={(event) => {
                          const nextTool = ROUTINE_TOOLS.find(
                            (tool) => tool.value === event.target.value
                          );
                          updateStep(index, 'tool', event.target.value);
                          if (nextTool) updateStep(index, 'arguments', nextTool.placeholder);
                        }}
                        disabled={!enabled}
                        aria-label={`Step ${index + 1} tool`}
                      >
                        {ROUTINE_TOOLS.map((tool) => (
                          <option key={tool.value} value={tool.value}>
                            {tool.label}
                          </option>
                        ))}
                      </select>
                      <textarea
                        rows={1}
                        value={step.arguments}
                        onChange={(event) => updateStep(index, 'arguments', event.target.value)}
                        placeholder={selectedTool?.placeholder || '{}'}
                        disabled={!enabled}
                        aria-label={`Step ${index + 1} arguments`}
                      />
                      <button
                        type="button"
                        className="automation-btn danger"
                        onClick={() => removeStep(index)}
                        disabled={!enabled || routineForm.steps.length <= 1}
                        aria-label={`Remove step ${index + 1}`}
                      >
                        <Trash2 size={12} />
                      </button>
                    </div>
                  );
                })}
              </div>

              <div className="automation-builder-actions">
                <button
                  type="button"
                  className="automation-btn"
                  onClick={addStep}
                  disabled={!enabled || routineForm.steps.length >= 30}
                >
                  <Plus size={12} /> Add step
                </button>
                <button
                  type="submit"
                  className="mission-btn primary"
                  disabled={!enabled || busy === 'save-routine'}
                >
                  <Save size={14} />
                  {editing ? 'Save changes' : 'Save routine'}
                </button>
              </div>
              <p className="system-hint">
                Steps run in order. Lock, power, and file-write steps require explicit
                confirmation. Desktop actions also need their matching permission scopes.
              </p>
            </form>
          </section>
        </div>
      )}
    </div>
  );
}
