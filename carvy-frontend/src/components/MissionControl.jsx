import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  BrainCircuit,
  CheckCircle2,
  Clock,
  Cpu,
  Database,
  ExternalLink,
  FileText,
  GitBranch,
  History,
  ListChecks,
  Pause,
  PauseCircle,
  Play,
  Radio,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Square,
  Terminal,
  Timer,
  UserCheck,
  Wifi,
  WifiOff,
  Wrench,
  XCircle,
  Zap,
} from 'lucide-react';
import {
  LIFECYCLE_STEPS,
  REGIONS,
  REGION_MAP,
  eventLabel,
  formatClock,
  formatDateTime,
  formatDuration,
  isActiveStatus,
  lifecycleIndex,
  statusMeta,
  taskDuration,
  timeAgo,
} from '../lib/mission';

const EVENT_ICONS = {
  mission_created: Sparkles,
  understanding_started: BrainCircuit,
  planning_started: GitBranch,
  plan_created: ListChecks,
  memory_used: Database,
  personality_applied: Sparkles,
  execution_started: Play,
  execution_resumed: Play,
  approval_waiting: Clock,
  step_started: Play,
  step_completed: CheckCircle2,
  step_failed: XCircle,
  tool_started: Terminal,
  tool_completed: CheckCircle2,
  tool_failed: XCircle,
  tool_retry: RotateCcw,
  approval_requested: ShieldAlert,
  approval_resolved: ShieldCheck,
  task_completed: CheckCircle2,
  task_failed: XCircle,
  task_paused: PauseCircle,
  task_resumed: Play,
  task_cancelled: XCircle,
  task_retry_requested: RotateCcw,
  failure_recorded: AlertTriangle,
  approval_denied: ShieldAlert,
  artifact_created: FileText,
};

const FILTERS = [
  { id: 'all', label: 'All' },
  { id: 'active', label: 'Active' },
  { id: 'completed', label: 'Completed' },
  { id: 'failed', label: 'Failed' },
];

function StatusBadge({ status, size = 'md' }) {
  const meta = statusMeta(status);
  return (
    <span className={`mission-status tone-${meta.tone} size-${size}`}>
      <span className="mission-status-dot" />
      {meta.label}
    </span>
  );
}

function StatCard({ icon: Icon, label, value, hint, tone = 'cyan' }) {
  return (
    <div className={`stat-card tone-${tone}`}>
      <div className="stat-card-top">
        <span className="stat-icon">
          <Icon size={16} />
        </span>
        <span className="stat-label">{label}</span>
      </div>
      <div className="stat-value">{value}</div>
      <div className="stat-hint">{hint}</div>
    </div>
  );
}

function EmptyState({ icon: Icon, title, text }) {
  return (
    <div className="mission-empty">
      <span className="mission-empty-icon">
        <Icon size={20} />
      </span>
      <strong>{title}</strong>
      <p>{text}</p>
    </div>
  );
}

function LifecycleRail({ status }) {
  const currentIndex = lifecycleIndex(status);
  const failed = status === 'failed' || status === 'cancelled';
  return (
    <div className="lifecycle-rail" aria-label={`Lifecycle: ${statusMeta(status).label}`}>
      {LIFECYCLE_STEPS.map((step, index) => {
        const done = index < currentIndex || (status === 'completed' && index <= currentIndex);
        const current = index === currentIndex;
        const errorState = current && failed;
        const activeState = current && !failed && status !== 'completed';
        return (
          <div
            key={step.key}
            className={`lifecycle-step ${done ? 'done' : ''} ${current ? 'current' : ''} ${
              errorState ? 'error' : ''
            } ${activeState ? 'active' : ''} ${status === 'completed' && current ? 'done current' : ''}`}
          >
            <span className="lifecycle-node">
              {errorState ? (
                <XCircle size={11} />
              ) : done ? (
                <CheckCircle2 size={11} />
              ) : (
                <span className="lifecycle-node-dot" />
              )}
            </span>
            <span className="lifecycle-label">{step.label}</span>
          </div>
        );
      })}
    </div>
  );
}

function TaskListItem({ task, active, onSelect }) {
  const completed = task.completedStepCount || 0;
  const total = task.stepCount || 0;
  const progress = total ? Math.round((completed / total) * 100) : task.status === 'completed' ? 100 : 0;
  return (
    <button
      type="button"
      className={`task-card ${active ? 'selected' : ''}`}
      onClick={() => onSelect(task.id)}
    >
      <div className="task-card-head">
        <StatusBadge status={task.status} size="sm" />
        <span className="task-card-time">{timeAgo(task.updatedAt)}</span>
      </div>
      <p className="task-card-objective">{task.objective}</p>
      <div className="task-card-meta">
        <span className="task-chip">
          {task.source === 'voice' ? 'Voice' : task.source === 'retry' ? 'Retry' : 'Chat'}
        </span>
        {task.intent && <span className="task-chip">{task.intent}</span>}
        {task.assignedAgent && (
          <span className="task-chip agent">
            <UserCheck size={10} /> {task.assignedAgent}
          </span>
        )}
        {task.retryOf && <span className="task-chip gold">Retry</span>}
        {task.pendingApprovalCount > 0 && (
          <span className="task-chip amber">
            <ShieldAlert size={10} /> {task.pendingApprovalCount}
          </span>
        )}
      </div>
      <div className="task-progress-row">
        <div className="task-progress-track">
          <span className="task-progress-fill" style={{ width: `${Math.max(4, progress)}%` }} />
        </div>
        <span className="task-progress-text">
          {total ? `${completed}/${total} steps` : formatDuration(taskDuration(task))}
        </span>
      </div>
    </button>
  );
}

function EventDetails({ event }) {
  const payload = event.payload || {};
  const details = [];
  if (payload.tool) details.push({ label: 'Tool', value: payload.tool });
  if (payload.source) details.push({ label: 'Source', value: payload.source });
  if (payload.status) details.push({ label: 'Status', value: payload.status });
  if (payload.durationMs !== undefined && payload.durationMs !== null) {
    details.push({ label: 'Duration', value: formatDuration(payload.durationMs) });
  }
  if (payload.attempt || payload.attempts) {
    details.push({ label: 'Attempt', value: payload.attempts || payload.attempt });
  }
  if (payload.reason) details.push({ label: 'Reason', value: payload.reason });
  if (payload.retryable !== undefined) {
    details.push({ label: 'Retryable', value: payload.retryable ? 'yes' : 'no' });
  }
  const hasArguments = payload.arguments && Object.keys(payload.arguments).length > 0;
  const hasSkills = Array.isArray(payload.skills) && payload.skills.length > 0;
  if (!details.length && !hasArguments && !hasSkills) return null;
  return (
    <div className="timeline-details">
      {details.length > 0 && (
        <div className="timeline-chips">
          {details.map((item) => (
            <span className="event-chip" key={`${item.label}-${item.value}`}>
              <span>{item.label}</span> {String(item.value)}
            </span>
          ))}
        </div>
      )}
      {hasSkills && (
        <div className="timeline-chips">
          {payload.skills.map((skill) => (
            <span className="event-chip violet" key={skill}>
              {skill}
            </span>
          ))}
        </div>
      )}
      {hasArguments && (
        <details className="event-payload">
          <summary>Inspect arguments</summary>
          <pre>{JSON.stringify(payload.arguments, null, 2)}</pre>
        </details>
      )}
    </div>
  );
}

function Timeline({ events, loading }) {
  const bottomRef = useRef(null);
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [events.length]);

  if (!events.length) {
    return (
      <EmptyState
        icon={Clock}
        title={loading ? 'Loading timeline…' : 'No timeline events yet'}
        text={
          loading
            ? 'Fetching persisted events for this mission.'
            : 'Events will appear here as Carvy reasons, plans, and executes.'
        }
      />
    );
  }

  return (
    <div className="mission-timeline">
      {events.map((event, index) => {
        const region = REGION_MAP[event.region] || REGION_MAP.reasoning;
        const Icon = EVENT_ICONS[event.type] || Activity;
        const failed =
          event.type.includes('failed') ||
          event.type.includes('failure') ||
          event.type === 'task_cancelled';
        const success = event.type.includes('completed') || event.type === 'task_completed';
        const rowClass = failed ? 'failed' : success ? 'success' : '';
        return (
          <div
            key={event.id ?? `${event.type}-${index}`}
            className={`timeline-item ${rowClass}`}
            style={{ '--event-color': region.color }}
          >
            <div className="timeline-rail">
              <span className="timeline-node">
                <Icon size={12} />
              </span>
              {index < events.length - 1 && <span className="timeline-line" />}
            </div>
            <div className="timeline-body">
              <div className="timeline-head">
                <span className="timeline-type">{event.type.replace(/_/g, ' ')}</span>
                <span className="timeline-region" style={{ color: region.color }}>
                  {region.label}
                </span>
                <span className="timeline-time">{formatClock(event.createdAt)}</span>
              </div>
              <p className="timeline-message">{eventLabel(event)}</p>
              <EventDetails event={event} />
            </div>
          </div>
        );
      })}
      <div ref={bottomRef} />
    </div>
  );
}

function StepsList({ steps }) {
  if (!steps?.length) return null;
  return (
    <div className="mission-steps">
      {steps.map((step) => {
        const failed = step.status === 'failed';
        const done = step.status === 'completed';
        return (
          <div key={step.id} className={`mission-step ${failed ? 'failed' : ''} ${done ? 'done' : ''}`}>
            <div className="mission-step-index">{String(step.sequence).padStart(2, '0')}</div>
            <div className="mission-step-main">
              <div className="mission-step-title">
                <span>{step.tool || step.title}</span>
                <span className={`step-status ${step.status}`}>{step.status}</span>
              </div>
              <div className="mission-step-meta">
                {step.durationMs !== null && step.durationMs !== undefined && (
                  <span>
                    <Timer size={11} /> {formatDuration(step.durationMs)}
                  </span>
                )}
                {step.attempt > 1 && <span>attempts {step.attempt}</span>}
                {step.verificationOk === true && (
                  <span className="verify-ok">
                    <ShieldCheck size={11} /> verified
                  </span>
                )}
                {step.verificationOk === false && (
                  <span className="verify-fail">
                    <ShieldAlert size={11} /> verification failed
                  </span>
                )}
                {step.resultChars > 0 && <span>{step.resultChars} chars</span>}
              </div>
              {step.error && <p className="mission-step-error">{step.error}</p>}
              {step.verificationReason && !step.error && (
                <p className="mission-step-note">{step.verificationReason}</p>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function ToolCallsList({ calls }) {
  if (!calls?.length) return null;
  return (
    <div className="tool-call-list">
      {calls.map((call) => (
        <div
          key={call.id}
          className={`tool-call-row ${call.status === 'failed' ? 'failed' : ''} ${
            call.status === 'completed' ? 'done' : ''
          }`}
        >
          <span className="tool-call-icon">
            <Wrench size={12} />
          </span>
          <div className="tool-call-main">
            <div className="tool-call-title">
              <strong>{call.tool}</strong>
              <span className="task-chip">{call.source || 'tool'}</span>
              <span className={`step-status ${call.status}`}>{call.status}</span>
              {call.approvalRequired && (
                <span className="task-chip amber">
                  <ShieldCheck size={10} /> approved
                </span>
              )}
              {call.attempts > 1 && (
                <span className="task-chip">
                  <RotateCcw size={10} /> {call.attempts} attempts
                </span>
              )}
              {call.durationMs !== null && call.durationMs !== undefined && (
                <span className="tool-call-time">{formatDuration(call.durationMs)}</span>
              )}
            </div>
            {call.error && <p className="mission-step-error">{call.error}</p>}
            {call.resultSummary && (
              <p className="tool-call-result">{call.resultSummary}</p>
            )}
            {call.arguments && Object.keys(call.arguments).length > 0 && (
              <details className="event-payload">
                <summary>Arguments preview</summary>
                <pre>{JSON.stringify(call.arguments, null, 2)}</pre>
              </details>
            )}
          </div>
        </div>
      ))}
    </div>
  );
}

function ArtifactsList({ artifacts }) {
  if (!artifacts?.length) return null;
  return (
    <div className="artifact-grid">
      {artifacts.map((artifact) => (
        <div className="artifact-card" key={artifact.id}>
          <span className="artifact-icon">
            <FileText size={16} />
          </span>
          <div className="artifact-main">
            <div className="artifact-title">
              <strong>{artifact.title}</strong>
              <span className="task-chip">{artifact.kind || 'file'}</span>
            </div>
            {artifact.preview && <p>{artifact.preview}</p>}
            {artifact.path && <code className="artifact-path">{artifact.path}</code>}
            {artifact.url && (
              <a
                className="artifact-link"
                href={artifact.url}
                target="_blank"
                rel="noreferrer"
              >
                Open output <ExternalLink size={11} />
              </a>
            )}
          </div>
        </div>
      ))}
    </div>
  );
}

function ApprovalCard({
  approval,
  connected,
  onDecision,
  onCancel,
  cancelling,
}) {
  const remaining = approval.expiresAt
    ? Math.max(0, Math.round(approval.expiresAt - Date.now() / 1000))
    : null;
  return (
    <div className="approval-center-card">
      <div className="approval-center-head">
        <span className="approval-center-icon">
          <ShieldAlert size={14} />
        </span>
        <div>
          <strong>{approval.tool}</strong>
          <span>{approval.source || 'local'} · {timeAgo(approval.requestedAt)}</span>
        </div>
      </div>
      <p className="approval-center-summary">{approval.summary}</p>
      {approval.requestReason && (
        <p className="approval-reason">{approval.requestReason}</p>
      )}
      {Array.isArray(approval.permissions) && approval.permissions.length > 0 && (
        <div className="approval-permissions">
          {approval.permissions.map((permission) => (
            <span className="task-chip amber" key={permission}>
              <ShieldAlert size={10} /> {permission}
            </span>
          ))}
        </div>
      )}
      {remaining !== null && (
        <div className={`approval-expiry ${remaining === 0 ? 'expired' : ''}`}>
          <Clock size={11} />
          {remaining > 0 ? `Expires in ${remaining}s` : 'Approval expired'}
        </div>
      )}
      {approval.taskObjective && (
        <div className="approval-center-task">{approval.taskObjective}</div>
      )}
      {approval.arguments && Object.keys(approval.arguments).length > 0 && (
        <details className="approval-center-details">
          <summary>Request preview</summary>
          <pre>{JSON.stringify(approval.arguments, null, 2)}</pre>
        </details>
      )}
      <div className="approval-center-actions">
        <button
          type="button"
          className="mission-btn ghost small"
          disabled={!connected || cancelling}
          onClick={() => onCancel(approval.id)}
        >
          {cancelling ? 'Cancelling…' : 'Cancel'}
        </button>
        <button
          type="button"
          className="mission-btn danger"
          disabled={!connected || cancelling}
          onClick={() => onDecision(approval.id, false)}
        >
          Deny
        </button>
        <button
          type="button"
          className="mission-btn approve"
          disabled={!connected || cancelling}
          onClick={() => onDecision(approval.id, true)}
        >
          <ShieldCheck size={13} /> Approve
        </button>
      </div>
    </div>
  );
}

function ApprovalCenter({
  pendingApprovals,
  recentApprovals,
  connected,
  onDecision,
  onCancel,
  cancellingApprovalId,
}) {
  return (
    <section className="mission-panel side-panel">
      <div className="panel-heading">
        <div>
          <span className="panel-eyebrow">Approval Center</span>
          <h2>Human decisions</h2>
        </div>
        <span className={`count-pill ${pendingApprovals.length ? 'amber' : ''}`}>
          {pendingApprovals.length}
        </span>
      </div>
      {pendingApprovals.length === 0 ? (
        <EmptyState
          icon={ShieldCheck}
          title="No approvals waiting"
          text="Mutating actions request your approval here before they can run."
        />
      ) : (
        <div className="approval-center-list">
          {pendingApprovals.map((approval) => (
            <ApprovalCard
              key={approval.id}
              approval={approval}
              connected={connected}
              onDecision={onDecision}
              onCancel={onCancel}
              cancelling={cancellingApprovalId === approval.id}
            />
          ))}
        </div>
      )}
      {recentApprovals.length > 0 && (
        <div className="recent-approvals">
          <span className="recent-approvals-title">Recent decisions</span>
          {recentApprovals.slice(0, 4).map((approval) => (
            <div className="recent-approval-row" key={approval.id}>
              <span className={`decision-dot ${approval.status}`} />
              <span className="recent-approval-tool">{approval.tool}</span>
              <span className={`decision-label ${approval.status}`}>{approval.status}</span>
              <span className="recent-approval-time">{timeAgo(approval.resolvedAt || approval.requestedAt)}</span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function FailureCenter({ failures, connected, onRetry, retryingId }) {
  return (
    <section className="mission-panel side-panel">
      <div className="panel-heading">
        <div>
          <span className="panel-eyebrow">Failure Center</span>
          <h2>Unresolved issues</h2>
        </div>
        <span className={`count-pill ${failures.length ? 'rose' : ''}`}>{failures.length}</span>
      </div>
      {failures.length === 0 ? (
        <EmptyState
          icon={CheckCircle2}
          title="No unresolved failures"
          text="Errors and failed steps are collected here with manual retry controls."
        />
      ) : (
        <div className="failure-list">
          {failures.slice(0, 6).map((failure) => {
            const canRetry =
              !failure.taskStatus || !isActiveStatus(failure.taskStatus);
            return (
              <div className="failure-card" key={failure.id}>
                <div className="failure-head">
                  <span className="failure-category">{failure.category || 'error'}</span>
                  {failure.tool && (
                    <span className="task-chip">
                      <Wrench size={10} /> {failure.tool}
                    </span>
                  )}
                  {failure.attempts > 1 && (
                    <span className="task-chip">{failure.attempts} attempts</span>
                  )}
                  {failure.retryable && <span className="task-chip amber">retryable</span>}
                  <span className="failure-time">{timeAgo(failure.createdAt)}</span>
                </div>
                <p>{failure.message}</p>
                {failure.rootCause && (
                  <div className="failure-root-cause">
                    <span>Root cause</span>
                    <p>{failure.rootCause}</p>
                  </div>
                )}
                {failure.recoverySuggestion && (
                  <div className="failure-recovery">
                    <span>Suggested recovery</span>
                    <p>{failure.recoverySuggestion}</p>
                  </div>
                )}
                {failure.taskObjective && (
                  <div className="failure-task">{failure.taskObjective}</div>
                )}
                <button
                  type="button"
                  className="mission-btn ghost small"
                  disabled={!connected || !canRetry || retryingId === failure.taskId}
                  onClick={() => onRetry(failure.taskId)}
                >
                  <RotateCcw size={12} />
                  {retryingId === failure.taskId
                    ? 'Queued…'
                    : canRetry
                      ? 'Retry mission'
                      : 'Mission still active'}
                </button>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}

function AgentMonitor({ agents, events, onOpenBrain, connected }) {
  const regionStats = useMemo(() => {
    const nowSeconds = Date.now() / 1000;
    const base = Object.fromEntries(
      REGIONS.map((region) => [region.key, { count: 0, last: 0 }])
    );
    (events || []).forEach((event) => {
      const region = REGION_MAP[event.region] ? event.region : 'reasoning';
      if (nowSeconds - (event.createdAt || 0) <= 120) {
        base[region].count += 1;
      }
      if ((event.createdAt || 0) > base[region].last) {
        base[region].last = event.createdAt || 0;
      }
    });
    return base;
  }, [events]);
  const rows =
    agents && agents.length > 0
      ? agents
      : REGIONS.map((region) => ({
          id: region.key,
          name: `${region.label} Agent`,
          region: region.key,
          role: region.description,
          status: 'idle',
          activeTasks: 0,
          totalTasks: 0,
          currentAction: '',
        }));
  const maxCount = Math.max(
    1,
    ...rows.map((agent) => (regionStats[agent.region]?.count || 0) + (agent.activeTasks || 0))
  );

  return (
    <section className="mission-panel side-panel agent-monitor-panel">
      <div className="panel-heading">
        <div>
          <span className="panel-eyebrow">Agent Monitor</span>
          <h2>Live agents</h2>
        </div>
        <span className={`count-pill ${connected ? 'cyan' : ''}`}>
          {connected ? <Radio size={11} /> : <WifiOff size={11} />}
        </span>
      </div>
      <div className="agent-list">
        {rows.map((agent) => {
          const region = REGION_MAP[agent.region] || REGION_MAP.reasoning;
          const signalCount = regionStats[agent.region]?.count || 0;
          const width = Math.max(
            agent.activeTasks ? 8 : 0,
            Math.round(((signalCount + (agent.activeTasks || 0)) / maxCount) * 100)
          );
          return (
            <div className={`agent-card status-${agent.status}`} key={agent.id}>
              <div className="agent-card-head">
                <span className="agent-monitor-dot" style={{ background: region.color }} />
                <div className="agent-card-name">
                  <strong>{agent.name}</strong>
                  <span>{agent.role}</span>
                </div>
                <span className={`agent-state ${agent.status}`}>
                  {agent.status === 'active' && <span className="agent-pulse" />}
                  {agent.status}
                </span>
              </div>
              {agent.currentAction && (
                <p className="agent-current-action">{agent.currentAction}</p>
              )}
              {!agent.currentAction && agent.currentTask && (
                <p className="agent-current-action">{agent.currentTask}</p>
              )}
              <div className="agent-monitor-track">
                <span
                  className="agent-monitor-fill"
                  style={{
                    width: `${width}%`,
                    background: region.color,
                    boxShadow: `0 0 14px ${region.color}`,
                  }}
                />
              </div>
              <div className="agent-card-meta">
                <span>{agent.activeTasks || 0} active</span>
                <span>{agent.totalTasks || 0} assigned</span>
                <span>{signalCount} signals / 2m</span>
              </div>
            </div>
          );
        })}
      </div>
      <p className="agent-monitor-note">
        Agent assignments and activity are derived from real backend mission events.
      </p>
      <button type="button" className="mission-btn ghost wide" onClick={onOpenBrain}>
        <BrainCircuit size={14} /> Open Agent Brain <ArrowUpRight size={13} />
      </button>
    </section>
  );
}

export default function MissionControl({ mission, onNavigate }) {
  const {
    connectionState,
    stats,
    tasks,
    agents,
    events,
    taskDetails,
    error,
    pendingApprovals,
    unresolvedFailures,
    loadTask,
    refresh,
    resolveApproval,
    retryTask,
    runTaskControl,
    cancelApproval,
    dismissError,
  } = mission;
  const [selectedId, setSelectedId] = useState(null);
  const [filter, setFilter] = useState('all');
  const [retryingId, setRetryingId] = useState(null);
  const [pendingAction, setPendingAction] = useState(null);
  const [cancellingApprovalId, setCancellingApprovalId] = useState(null);
  const connected = connectionState === 'connected';

  useEffect(() => {
    if (selectedId && tasks.some((task) => task.id === selectedId)) return;
    if (!tasks.length) {
      setSelectedId(null);
      return;
    }
    const active = tasks.find((task) => isActiveStatus(task.status));
    setSelectedId((active || tasks[0]).id);
  }, [tasks, selectedId]);

  useEffect(() => {
    if (selectedId && connected) loadTask(selectedId);
  }, [selectedId, connected, loadTask]);

  useEffect(() => {
    if (!retryingId) return undefined;
    const timer = setTimeout(() => setRetryingId(null), 2500);
    return () => clearTimeout(timer);
  }, [retryingId]);

  const filteredTasks = useMemo(() => {
    if (filter === 'all') return tasks;
    if (filter === 'active') return tasks.filter((task) => isActiveStatus(task.status));
    if (filter === 'completed') return tasks.filter((task) => task.status === 'completed');
    if (filter === 'failed') {
      return tasks.filter((task) => task.status === 'failed' || task.status === 'cancelled');
    }
    return tasks;
  }, [tasks, filter]);

  const selectedTask =
    (selectedId && taskDetails[selectedId]) ||
    tasks.find((task) => task.id === selectedId) ||
    null;

  const selectedEvents = useMemo(() => {
    if (!selectedTask) return [];
    if (Array.isArray(selectedTask.events) && selectedTask.events.length > 0) {
      return selectedTask.events;
    }
    return events.filter((event) => event.taskId === selectedTask.id);
  }, [selectedTask, events]);

  const recentApprovals = useMemo(() => {
    const rows = [];
    tasks.forEach((task) => {
      (task.approvals || []).forEach((approval) => {
        if (approval.status !== 'pending') {
          rows.push({ ...approval, taskObjective: task.objective });
        }
      });
    });
    return rows.sort(
      (a, b) => (b.resolvedAt || b.requestedAt || 0) - (a.resolvedAt || a.requestedAt || 0)
    );
  }, [tasks]);

  const handleRetry = async (taskId) => {
    if (!taskId) return;
    const accepted = await retryTask(taskId);
    if (accepted) {
      setRetryingId(taskId);
    }
  };

  const handleTaskControl = async (action) => {
    if (!selectedTask || pendingAction) return;
    let reason = `${action} by user from Mission Control`;
    if (action === 'cancel') {
      const confirmed = window.confirm(
        `Cancel "${selectedTask.objective}"? Running work will stop and pending approvals will be revoked.`
      );
      if (!confirmed) return;
      reason = 'Cancelled by user from Mission Control';
    }
    setPendingAction(action);
    await runTaskControl(selectedTask.id, action, reason);
    setPendingAction(null);
  };

  const handleCancelApproval = async (approvalId) => {
    if (!approvalId || cancellingApprovalId) return;
    setCancellingApprovalId(approvalId);
    await cancelApproval(approvalId);
    setCancellingApprovalId(null);
  };

  const selectedActive = selectedTask ? isActiveStatus(selectedTask.status) : false;
  const selectedFailed =
    selectedTask &&
    (selectedTask.status === 'failed' || selectedTask.status === 'cancelled');
  const selectedPaused = selectedTask?.status === 'paused';
  const canPause = selectedTask && selectedActive && !selectedPaused;
  const canCancel = selectedTask && selectedActive;

  return (
    <div className="mission-page">
      {error && (
        <div className="mission-toast" role="alert">
          <AlertTriangle size={14} />
          <span>{error}</span>
          <button type="button" onClick={dismissError} aria-label="Dismiss error">
            Dismiss
          </button>
        </div>
      )}

      <section className="mission-hero">
        <div>
          <div className="mission-eyebrow">
            <Radio size={13} /> LIVE OPERATIONS
          </div>
          <h1>Mission Control</h1>
          <p>
            Real-time task orchestration across reasoning, tools, approvals, failures,
            and completed history.
          </p>
        </div>
        <div className="mission-hero-actions">
          <span className={`mission-live-pill ${connected ? 'connected' : 'offline'}`}>
            {connected ? <Wifi size={13} /> : <WifiOff size={13} />}
            {connected ? 'Event stream connected' : 'Event stream offline'}
          </span>
          <button type="button" className="mission-btn ghost" onClick={refresh}>
            <RefreshCw size={14} /> Refresh
          </button>
        </div>
      </section>

      <section className="stat-grid">
        <StatCard
          icon={ListChecks}
          label="Total Missions"
          value={stats.totalTasks}
          hint={`${stats.totalRetries || 0} retries recorded`}
          tone="cyan"
        />
        <StatCard
          icon={Activity}
          label="Active"
          value={stats.activeTasks}
          hint="In progress or paused"
          tone="violet"
        />
        <StatCard
          icon={CheckCircle2}
          label="Completed"
          value={stats.completedTasks}
          hint={`Avg ${formatDuration(stats.averageDurationMs)}`}
          tone="emerald"
        />
        <StatCard
          icon={Zap}
          label="Success Rate"
          value={`${Math.round((stats.successRate || 0) * 100)}%`}
          hint={`${stats.failedTasks} failed missions`}
          tone="blue"
        />
        <StatCard
          icon={ShieldAlert}
          label="Pending Approvals"
          value={stats.pendingApprovals}
          hint="Awaiting human decision"
          tone="amber"
        />
        <StatCard
          icon={AlertTriangle}
          label="Open Failures"
          value={stats.unresolvedFailures}
          hint="Unresolved error records"
          tone="rose"
        />
      </section>

      <div className="mission-grid">
        <aside className="mission-panel mission-list-panel">
          <div className="panel-heading">
            <div>
              <span className="panel-eyebrow">Mission Queue</span>
              <h2>Tasks &amp; history</h2>
            </div>
            <span className="count-pill">{filteredTasks.length}</span>
          </div>
          <div className="mission-filters" role="tablist" aria-label="Filter missions">
            {FILTERS.map((item) => (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={filter === item.id}
                className={`filter-chip ${filter === item.id ? 'active' : ''}`}
                onClick={() => setFilter(item.id)}
              >
                {item.label}
              </button>
            ))}
          </div>
          <div className="task-list">
            {filteredTasks.length === 0 ? (
              <EmptyState
                icon={ListChecks}
                title="No missions here"
                text="Start a conversation with Carvy and its task will appear in Mission Control."
              />
            ) : (
              filteredTasks.map((task) => (
                <TaskListItem
                  key={task.id}
                  task={task}
                  active={task.id === selectedId}
                  onSelect={setSelectedId}
                />
              ))
            )}
          </div>
        </aside>

        <section className="mission-panel mission-timeline-panel">
          {selectedTask ? (
            <>
              <div className="selected-task-header">
                <div className="selected-task-title-row">
                  <div>
                    <span className="panel-eyebrow">
                      {selectedTask.source === 'retry'
                        ? 'Retried mission'
                        : selectedTask.source === 'voice'
                          ? 'Voice mission'
                          : 'Chat mission'}
                    </span>
                    <h2>{selectedTask.objective}</h2>
                  </div>
                  <div className="selected-task-actions">
                    <StatusBadge status={selectedTask.status} />
                    {canPause && (
                      <button
                        type="button"
                        className="mission-btn ghost small"
                        disabled={!connected || Boolean(pendingAction)}
                        onClick={() => handleTaskControl('pause')}
                        title="Pause this mission"
                      >
                        <Pause size={13} />
                        {pendingAction === 'pause' ? 'Pausing…' : 'Pause'}
                      </button>
                    )}
                    {selectedPaused && (
                      <button
                        type="button"
                        className="mission-btn primary small"
                        disabled={!connected || Boolean(pendingAction)}
                        onClick={() => handleTaskControl('resume')}
                        title="Resume this mission"
                      >
                        <Play size={13} />
                        {pendingAction === 'resume' ? 'Resuming…' : 'Resume'}
                      </button>
                    )}
                    {canCancel && (
                      <button
                        type="button"
                        className="mission-btn danger small"
                        disabled={!connected || Boolean(pendingAction)}
                        onClick={() => handleTaskControl('cancel')}
                        title="Cancel this mission"
                      >
                        <Square size={12} />
                        Cancel
                      </button>
                    )}
                    {!selectedActive && (
                      <button
                        type="button"
                        className="mission-btn ghost small"
                        disabled={!connected || retryingId === selectedTask.id}
                        onClick={() => handleRetry(selectedTask.id)}
                         title="Start a new mission with the same objective"
                      >
                        <RotateCcw size={13} />
                        {retryingId === selectedTask.id ? 'Queued…' : selectedTask.status === 'completed' ? 'Run again' : 'Retry mission'}
                      </button>
                    )}
                    <button
                      type="button"
                      className="mission-btn ghost small"
                      onClick={() => onNavigate?.('assistant')}
                    >
                      <Sparkles size={13} /> Assistant
                    </button>
                  </div>
                </div>

                <div className="selected-task-meta">
                  <span>
                    <Clock size={12} /> {formatDateTime(selectedTask.createdAt)}
                  </span>
                  <span>
                    <Timer size={12} /> {formatDuration(taskDuration(selectedTask))}
                  </span>
                  <span>
                    <Cpu size={12} /> {selectedTask.intent || 'chat'}
                  </span>
                  <span>
                    <UserCheck size={12} /> {selectedTask.assignedAgent || 'reasoning'} agent
                  </span>
                  {selectedTask.currentAction && selectedActive && (
                    <span className="current-action-text">
                      <Sparkles size={12} /> {selectedTask.currentAction}
                    </span>
                  )}
                  {selectedTask.retryOf && (
                    <span className="gold-text">
                      <RotateCcw size={12} /> retry of {selectedTask.retryOf.slice(0, 8)}
                    </span>
                  )}
                  {selectedTask.retries > 0 && (
                    <span>
                      <RotateCcw size={12} /> {selectedTask.retries} retries
                    </span>
                  )}
                </div>

                <LifecycleRail status={selectedTask.status} />

                {selectedTask.failureReason && (
                  <div className="selected-task-alert error">
                    <AlertTriangle size={14} />
                    <span>{selectedTask.failureReason}</span>
                  </div>
                )}
                {selectedTask.resultSummary && selectedTask.status === 'completed' && (
                  <div className="selected-task-result">
                    <CheckCircle2 size={14} />
                    <span>{selectedTask.resultSummary}</span>
                  </div>
                )}
              </div>

              <div className="timeline-section">
                <div className="section-heading">
                  <div>
                    <span className="panel-eyebrow">Execution Timeline</span>
                    <h3>Live mission events</h3>
                  </div>
                  <span className="timeline-count">
                    {selectedEvents.length} event{selectedEvents.length === 1 ? '' : 's'}
                  </span>
                </div>
                <StepsList steps={selectedTask.steps} />
                {selectedTask.toolCalls?.length > 0 && (
                  <div className="execution-subsection">
                    <div className="subsection-heading">
                      <Wrench size={13} /> Tool activity
                      <span>{selectedTask.toolCalls.length}</span>
                    </div>
                    <ToolCallsList calls={selectedTask.toolCalls} />
                  </div>
                )}
                {selectedTask.artifacts?.length > 0 && (
                  <div className="execution-subsection">
                    <div className="subsection-heading">
                      <FileText size={13} /> Files &amp; outputs
                      <span>{selectedTask.artifacts.length}</span>
                    </div>
                    <ArtifactsList artifacts={selectedTask.artifacts} />
                  </div>
                )}
                <Timeline events={selectedEvents} loading={!selectedTask.events && connected} />
              </div>
            </>
          ) : (
            <div className="timeline-placeholder">
              <EmptyState
                icon={History}
                title="Select a mission"
                text="Choose a task from the queue to inspect its lifecycle, steps, and live event timeline."
              />
            </div>
          )}
        </section>

        <aside className="mission-side">
          <ApprovalCenter
            pendingApprovals={pendingApprovals}
            recentApprovals={recentApprovals}
            connected={connected}
            onDecision={resolveApproval}
            onCancel={handleCancelApproval}
            cancellingApprovalId={cancellingApprovalId}
          />
          <FailureCenter
            failures={unresolvedFailures}
            connected={connected}
            onRetry={handleRetry}
            retryingId={retryingId}
          />
          <AgentMonitor
            agents={agents}
            events={events}
            connected={connected}
            onOpenBrain={() => onNavigate?.('brain')}
          />
        </aside>
      </div>
    </div>
  );
}
