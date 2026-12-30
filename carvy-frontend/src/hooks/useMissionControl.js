import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { API_URL, apiFetch, getAuthToken } from '../lib/api';

const EMPTY_STATS = {
  totalTasks: 0,
  activeTasks: 0,
  pausedTasks: 0,
  executingTasks: 0,
  completedTasks: 0,
  failedTasks: 0,
  pendingApprovals: 0,
  unresolvedFailures: 0,
  totalRetries: 0,
  successRate: 0,
  averageDurationMs: 0,
};

function resolveMissionWsBase() {
  if (import.meta.env.VITE_MISSION_WS_URL) return import.meta.env.VITE_MISSION_WS_URL;
  const chatUrl = import.meta.env.VITE_WS_URL;
  if (chatUrl) {
    try {
      const url = new URL(chatUrl);
      url.pathname = '/mission';
      url.search = '';
      url.hash = '';
      return url.toString();
    } catch {
      // fall back to the API origin below
    }
  }
  return `${API_URL.replace(/^http/i, 'ws')}/mission`;
}

function buildMissionWsUrl() {
  const base = resolveMissionWsBase();
  const token = getAuthToken();
  if (!token) return base;
  try {
    const url = new URL(base);
    url.searchParams.set('token', token);
    return url.toString();
  } catch {
    return base;
  }
}

function sortTasks(tasks) {
  return [...tasks].sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0));
}

function upsertTask(tasks, nextTask) {
  if (!nextTask?.id) return tasks;
  const exists = tasks.some((task) => task.id === nextTask.id);
  if (!exists) return sortTasks([nextTask, ...tasks]).slice(0, 200);
  return sortTasks(tasks.map((task) => (task.id === nextTask.id ? { ...task, ...nextTask } : task)));
}

function appendEvent(events, nextEvent) {
  if (!nextEvent?.id) return events;
  if (events.some((event) => event.id === nextEvent.id)) return events;
  return [...events, nextEvent].slice(-250);
}

export function useMissionControl() {
  const [connectionState, setConnectionState] = useState('connecting');
  const [stats, setStats] = useState(EMPTY_STATS);
  const [tasks, setTasks] = useState([]);
  const [agents, setAgents] = useState([]);
  const [events, setEvents] = useState([]);
  const [taskDetails, setTaskDetails] = useState({});
  const [latestEvent, setLatestEvent] = useState(null);
  const [error, setError] = useState('');

  const wsRef = useRef(null);
  const reconnectTimerRef = useRef(null);
  const isUnmountedRef = useRef(false);

  const sendMessage = useCallback((payload) => {
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) return false;
    ws.send(JSON.stringify(payload));
    return true;
  }, []);

  const applySnapshot = useCallback((data) => {
    if (!data || typeof data !== 'object') return;
    setStats({ ...EMPTY_STATS, ...(data.stats || {}) });
    setTasks(Array.isArray(data.tasks) ? sortTasks(data.tasks) : []);
    setAgents(Array.isArray(data.agents) ? data.agents : []);
    setEvents(Array.isArray(data.recentEvents) ? data.recentEvents : []);
  }, []);

  const loadOverview = useCallback(async () => {
    try {
      const data = await apiFetch('/mission/overview?limit=60');
      if (!isUnmountedRef.current) applySnapshot(data);
      return true;
    } catch {
      return false;
    }
  }, [applySnapshot]);

  const connect = useCallback(() => {
    if (isUnmountedRef.current) return;
    if (
      wsRef.current &&
      (wsRef.current.readyState === WebSocket.OPEN ||
        wsRef.current.readyState === WebSocket.CONNECTING)
    ) {
      return;
    }
    setConnectionState('connecting');
    try {
      const ws = new WebSocket(buildMissionWsUrl());
      wsRef.current = ws;

      ws.onopen = () => {
        if (isUnmountedRef.current) {
          ws.close();
          return;
        }
        setConnectionState('connected');
      };

      ws.onmessage = (rawEvent) => {
        try {
          const payload = JSON.parse(rawEvent.data);
          if (payload.type === 'mission_snapshot') {
            applySnapshot(payload.data);
          } else if (payload.type === 'mission_event') {
            const event = payload.event;
            if (payload.stats) setStats({ ...EMPTY_STATS, ...payload.stats });
            if (Array.isArray(payload.agents)) setAgents(payload.agents);
            if (payload.task) {
              setTasks((prev) => upsertTask(prev, payload.task));
              setTaskDetails((prev) => {
                const existing = prev[payload.task.id];
                if (!existing) return prev;
                const mergedEvents = event
                  ? appendEvent(existing.events || [], event)
                  : existing.events || [];
                return {
                  ...prev,
                  [payload.task.id]: {
                    ...existing,
                    ...payload.task,
                    events: mergedEvents,
                  },
                };
              });
            }
            if (event) {
              setEvents((prev) => appendEvent(prev, event));
              setLatestEvent(event);
            }
          } else if (payload.type === 'mission_control_result') {
            if (payload.stats) setStats({ ...EMPTY_STATS, ...payload.stats });
            if (Array.isArray(payload.agents)) setAgents(payload.agents);
            if (payload.task?.id) {
              setTasks((prev) => upsertTask(prev, payload.task));
              setTaskDetails((prev) => {
                const existing = prev[payload.task.id];
                if (!existing) return prev;
                return { ...prev, [payload.task.id]: { ...existing, ...payload.task } };
              });
            }
          } else if (payload.type === 'mission_error') {
            setError(payload.message || 'Mission Control command failed.');
          }
        } catch (err) {
          console.error('Malformed mission WS payload:', err);
        }
      };

      ws.onerror = () => {
        if (!isUnmountedRef.current) setConnectionState('disconnected');
      };

      ws.onclose = () => {
        if (wsRef.current === ws) wsRef.current = null;
        if (isUnmountedRef.current) return;
        setConnectionState('disconnected');
        loadOverview();
        if (reconnectTimerRef.current) clearTimeout(reconnectTimerRef.current);
        reconnectTimerRef.current = setTimeout(connect, 3000);
      };
    } catch {
      if (!isUnmountedRef.current) setConnectionState('disconnected');
      loadOverview();
    }
  }, [applySnapshot, loadOverview]);

  useEffect(() => {
    isUnmountedRef.current = false;
    loadOverview();
    connect();
    return () => {
      isUnmountedRef.current = true;
      if (reconnectTimerRef.current) {
        clearTimeout(reconnectTimerRef.current);
        reconnectTimerRef.current = null;
      }
      const ws = wsRef.current;
      wsRef.current = null;
      if (ws && ws.readyState === WebSocket.OPEN) ws.close();
    };
  }, [connect, loadOverview]);

  useEffect(() => {
    if (!error) return undefined;
    const timer = setTimeout(() => setError(''), 5000);
    return () => clearTimeout(timer);
  }, [error]);

  const loadTask = useCallback(async (taskId) => {
    if (!taskId) return null;
    try {
      const data = await apiFetch(`/mission/tasks/${encodeURIComponent(taskId)}`);
      if (!isUnmountedRef.current) {
        setTaskDetails((prev) => ({ ...prev, [taskId]: data }));
      }
      return data;
    } catch {
      return null;
    }
  }, []);

  const refresh = useCallback(() => {
    if (!sendMessage({ type: 'request_snapshot' })) {
      setError('Mission Control is not connected — refreshing from REST.');
      loadOverview();
    }
  }, [sendMessage, loadOverview]);

  const resolveApproval = useCallback(
    (approvalId, approved) => {
      const sent = sendMessage({
        type: 'approval_decision',
        id: approvalId,
        approved: Boolean(approved),
      });
      if (!sent) setError('Mission Control is not connected.');
      return sent;
    },
    [sendMessage]
  );

  const applyControlResponse = useCallback((data) => {
    if (!data) return;
    if (data.stats) setStats({ ...EMPTY_STATS, ...data.stats });
    if (Array.isArray(data.agents)) setAgents(data.agents);
    if (data.task?.id) {
      setTasks((prev) => upsertTask(prev, data.task));
      setTaskDetails((prev) => {
        const existing = prev[data.task.id];
        if (!existing) return prev;
        return { ...prev, [data.task.id]: { ...existing, ...data.task } };
      });
    }
  }, []);

  const retryTask = useCallback(
    async (taskId) => {
      if (!taskId) return false;
      if (sendMessage({ type: 'retry_task', taskId })) return true;
      try {
        await apiFetch(`/mission/tasks/${encodeURIComponent(taskId)}/retry`, {
          method: 'POST',
        });
        return true;
      } catch (err) {
        setError(err.message || 'Could not queue retry.');
        return false;
      }
    },
    [sendMessage]
  );

  const runTaskControl = useCallback(
    async (taskId, action, reason = '') => {
      if (!taskId) return false;
      if (sendMessage({ type: `${action}_task`, taskId, reason })) return true;
      try {
        const data = await apiFetch(
          `/mission/tasks/${encodeURIComponent(taskId)}/${action}`,
          { method: 'POST', body: { reason } }
        );
        applyControlResponse(data);
        loadTask(taskId);
        return true;
      } catch (err) {
        setError(err.message || `Could not ${action} mission.`);
        return false;
      }
    },
    [applyControlResponse, loadTask, sendMessage]
  );

  const cancelApproval = useCallback(
    async (approvalId, reason = 'Cancelled by user') => {
      if (!approvalId) return false;
      if (sendMessage({ type: 'cancel_approval', approvalId, reason })) return true;
      try {
        await apiFetch(`/mission/approvals/${encodeURIComponent(approvalId)}/cancel`, {
          method: 'POST',
          body: { reason },
        });
        await loadOverview();
        return true;
      } catch (err) {
        setError(err.message || 'Could not cancel approval.');
        return false;
      }
    },
    [loadOverview, sendMessage]
  );

  const pendingApprovals = useMemo(() => {
    const byId = new Map();
    tasks.forEach((task) => {
      (task.approvals || []).forEach((approval) => {
        if (approval.status === 'pending') {
          byId.set(approval.id, {
            ...approval,
            taskObjective: task.objective,
          });
        }
      });
    });
    return [...byId.values()].sort((a, b) => (a.requestedAt || 0) - (b.requestedAt || 0));
  }, [tasks]);

  const unresolvedFailures = useMemo(() => {
    const rows = [];
    tasks.forEach((task) => {
      (task.failures || []).forEach((failure) => {
        if (!failure.resolved) {
          rows.push({ ...failure, taskObjective: task.objective, taskStatus: task.status });
        }
      });
    });
    return rows.sort((a, b) => (b.createdAt || 0) - (a.createdAt || 0));
  }, [tasks]);

  return {
    connectionState,
    stats,
    tasks,
    agents,
    events,
    taskDetails,
    latestEvent,
    error,
    pendingApprovals,
    unresolvedFailures,
    loadTask,
    refresh,
    resolveApproval,
    retryTask,
    runTaskControl,
    cancelApproval,
    dismissError: () => setError(''),
  };
}
