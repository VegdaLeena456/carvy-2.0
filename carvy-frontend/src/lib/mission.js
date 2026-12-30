export const REGIONS = [
  {
    key: 'reasoning',
    label: 'Reasoning',
    color: '#38bdf8',
    soft: 'rgba(56, 189, 248, 0.16)',
    description: 'Interprets requests, evaluates context, and shapes the answer.',
  },
  {
    key: 'planning',
    label: 'Planning',
    color: '#a78bfa',
    soft: 'rgba(167, 139, 250, 0.16)',
    description: 'Selects skills, tools, and the execution strategy for the task.',
  },
  {
    key: 'memory',
    label: 'Memory',
    color: '#34d399',
    soft: 'rgba(52, 211, 153, 0.16)',
    description: 'Recalls saved preferences and relevant context for this turn.',
  },
  {
    key: 'personality',
    label: 'Personality',
    color: '#f472b6',
    soft: 'rgba(244, 114, 182, 0.16)',
    description: 'Adapts tone, warmth, and communication style to the moment.',
  },
  {
    key: 'execution',
    label: 'Execution',
    color: '#fbbf24',
    soft: 'rgba(251, 191, 36, 0.16)',
    description: 'Runs tool calls, approvals, retries, and verification.',
  },
];

export const REGION_MAP = Object.fromEntries(REGIONS.map((region) => [region.key, region]));

export const STATUS_META = {
  created: { label: 'Created', tone: 'neutral' },
  understanding: { label: 'Understanding', tone: 'cyan' },
  planning: { label: 'Planning', tone: 'violet' },
  waiting_for_approval: { label: 'Awaiting Approval', tone: 'amber' },
  executing: { label: 'Executing', tone: 'blue' },
  completed: { label: 'Completed', tone: 'emerald' },
  failed: { label: 'Failed', tone: 'rose' },
  paused: { label: 'Paused', tone: 'slate' },
  cancelled: { label: 'Cancelled', tone: 'slate' },
};

export const ACTIVE_STATUSES = new Set([
  'created',
  'understanding',
  'planning',
  'waiting_for_approval',
  'executing',
  'paused',
]);

export const LIFECYCLE_STEPS = [
  { key: 'created', label: 'Created' },
  { key: 'understanding', label: 'Understanding' },
  { key: 'planning', label: 'Planning' },
  { key: 'waiting_for_approval', label: 'Approval' },
  { key: 'executing', label: 'Execution' },
  { key: 'completed', label: 'Finished' },
];

export function statusMeta(status) {
  return STATUS_META[status] || { label: status || 'Unknown', tone: 'slate' };
}

export function isActiveStatus(status) {
  return ACTIVE_STATUSES.has(status);
}

export function lifecycleIndex(status) {
  if (status === 'completed' || status === 'failed' || status === 'cancelled') return 5;
  if (status === 'waiting_for_approval') return 3;
  if (status === 'executing') return 4;
  if (status === 'paused') return 4;
  const index = LIFECYCLE_STEPS.findIndex((step) => step.key === status);
  return index >= 0 ? index : 0;
}

export function formatClock(timestamp) {
  if (!timestamp) return '--:--:--';
  const date = timestamp > 1e12 ? new Date(timestamp) : new Date(timestamp * 1000);
  return date.toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

export function formatDateTime(timestamp) {
  if (!timestamp) return '—';
  const date = timestamp > 1e12 ? new Date(timestamp) : new Date(timestamp * 1000);
  return date.toLocaleString([], {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function timeAgo(timestamp) {
  if (!timestamp) return '—';
  const ms = timestamp > 1e12 ? timestamp : timestamp * 1000;
  const seconds = Math.max(0, Math.round((Date.now() - ms) / 1000));
  if (seconds < 5) return 'just now';
  if (seconds < 60) return `${seconds}s ago`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}

export function formatDuration(ms) {
  if (ms === null || ms === undefined || Number.isNaN(Number(ms))) return '—';
  const value = Math.max(0, Number(ms));
  if (value < 1000) return `${Math.round(value)}ms`;
  const seconds = value / 1000;
  if (seconds < 60) return `${seconds.toFixed(seconds < 10 ? 2 : 1)}s`;
  const minutes = Math.floor(seconds / 60);
  const rest = Math.round(seconds % 60);
  return `${minutes}m ${rest}s`;
}

export function taskDuration(task) {
  if (!task?.createdAt) return null;
  const end = task.finishedAt || Date.now() / 1000;
  return Math.max(0, (end - task.createdAt) * 1000);
}

export function eventLabel(event) {
  if (!event) return '';
  if (event.message) return event.message;
  return (event.type || 'event').replace(/_/g, ' ');
}
