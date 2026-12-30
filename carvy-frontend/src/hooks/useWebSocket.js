import { useCallback, useEffect, useRef, useState } from 'react';
import { normalizeEmotionMeta } from '../lib/carvyEmotion';

const WS_URL = import.meta.env.VITE_WS_URL || 'ws://localhost:8001/ws';

function hasEmotionMetadata(payload) {
  return Boolean(
    payload &&
      (payload.emotion !== undefined ||
        payload.activity !== undefined ||
        payload.intensity !== undefined)
  );
}

function getAuthToken() {
  try {
    return (
      import.meta.env.VITE_CARVY_AUTH_TOKEN ||
      localStorage.getItem('carvy_auth_token') ||
      ''
    ).trim();
  } catch {
    return (import.meta.env.VITE_CARVY_AUTH_TOKEN || '').trim();
  }
}

function getClientId() {
  try {
    let id = localStorage.getItem('carvy_client_id');
    if (!id) {
      id =
        typeof crypto !== 'undefined' && crypto.randomUUID
          ? crypto.randomUUID().replace(/-/g, '')
          : `carvy${Date.now()}${Math.random().toString(36).slice(2, 10)}`;
      localStorage.setItem('carvy_client_id', id);
    }
    return id;
  } catch {
    return '';
  }
}

function buildWsUrl() {
  const token = getAuthToken();
  const clientId = getClientId();
  try {
    const url = new URL(WS_URL);
    if (token) url.searchParams.set('token', token);
    if (clientId) url.searchParams.set('client_id', clientId);
    return url.toString();
  } catch {
    return WS_URL;
  }
}

const DEFAULT_PERMISSIONS = {
  contextEnabled: true,
  readVisibleText: true,
  browserControl: true,
  computerControl: false,
  systemControls: true,
  appControls: true,
  powerControls: true,
  reminders: true,
  fileAccess: true,
  allowedRoots: [],
  apps: {
    vscode: true,
    browser: true,
    terminal: true,
  },
  customApps: [],
};

function loadLocalPermissions() {
  try {
    const raw = localStorage.getItem('carvy_permissions');
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        return {
          ...DEFAULT_PERMISSIONS,
          ...parsed,
          apps: { ...DEFAULT_PERMISSIONS.apps, ...(parsed.apps || {}) },
          customApps: Array.isArray(parsed.customApps) ? parsed.customApps : [],
        };
      }
    }
  } catch {
    // ignore
  }
  return DEFAULT_PERMISSIONS;
}

export function useWebSocket({ audioLevelRef, bandsRef }) {
  const [connectionState, setConnectionState] = useState('connecting');
  const [status, setStatus] = useState('idle'); // idle | listening | thinking | speaking
  const [messages, setMessages] = useState([]);
  const [permissions, setPermissions] = useState(loadLocalPermissions);
  const [contextPreview, setContextPreview] = useState(null);
  const [approval, setApproval] = useState(null);
  const [emotionMeta, setEmotionMeta] = useState(null);
  const [lastError, setLastError] = useState(null);
  const [computerCursor, setComputerCursor] = useState({
    visible: false,
    x: 0,
    y: 0,
  });
  const [reminderAlerts, setReminderAlerts] = useState([]);

  const permissionsRef = useRef(permissions);
  useEffect(() => {
    permissionsRef.current = permissions;
  }, [permissions]);

  const wsRef = useRef(null);
  const reconnectTimerRef = useRef(null);
  const audioCtxRef = useRef(null);
  const analyserRafRef = useRef(null);
  const activeAudioSourceRef = useRef(null);
  const audioQueueRef = useRef([]);
  const audioPumpRef = useRef(false);
  const streamActiveRef = useRef(false);
  const streamingMsgIdRef = useRef(null);
  const demoTimersRef = useRef({ start: null, interval: null, end: null });
  const playbackGenRef = useRef(0);
  const ignoreStreamRef = useRef(false);
  const isUnmountedRef = useRef(false);
  const appendTokenRef = useRef(null);
  const finalizeDoneRef = useRef(null);
  const pendingDoneRef = useRef(null);
  const errorSeqRef = useRef(0);

  const applyEmotionMetadata = useCallback((payload) => {
    const meta = normalizeEmotionMeta(payload);
    if (meta) setEmotionMeta(meta);
    return meta;
  }, []);

  const cancelDemoResponse = useCallback(() => {
    const timers = demoTimersRef.current;
    if (timers.start) {
      clearTimeout(timers.start);
      timers.start = null;
    }
    if (timers.interval) {
      clearInterval(timers.interval);
      timers.interval = null;
    }
    if (timers.end) {
      clearTimeout(timers.end);
      timers.end = null;
    }
  }, []);

  const stopOutputAnalyser = useCallback(() => {
    if (analyserRafRef.current) {
      cancelAnimationFrame(analyserRafRef.current);
      analyserRafRef.current = null;
    }
    if (audioLevelRef) audioLevelRef.current = 0;
    if (bandsRef) bandsRef.current = [0, 0, 0, 0];
  }, [audioLevelRef, bandsRef]);

  const stopAudioPlayback = useCallback(() => {
    playbackGenRef.current += 1;
    audioQueueRef.current = [];
    pendingDoneRef.current = null;
    cancelDemoResponse();
    if (activeAudioSourceRef.current) {
      try {
        activeAudioSourceRef.current.stop();
      } catch {
        // ignore
      }
      activeAudioSourceRef.current = null;
    }
    stopOutputAnalyser();
    setStatus('idle');
  }, [cancelDemoResponse, stopOutputAnalyser]);

  const playBase64Audio = useCallback(
    (base64Data, mimeType = 'audio/mp3', text = '') => {
      if (!base64Data) {
        if (text) appendTokenRef.current?.(text);
        return;
      }
      audioQueueRef.current.push({ data: base64Data, mimeType, text });
      if (audioPumpRef.current) return;

      audioPumpRef.current = true;
      const gen = playbackGenRef.current;

      const pump = async () => {
        try {
          const AudioContextClass = window.AudioContext || window.webkitAudioContext;
          while (
            audioQueueRef.current.length > 0 &&
            gen === playbackGenRef.current &&
            !isUnmountedRef.current
          ) {
            const item = audioQueueRef.current.shift();
            let bytes;
            try {
              const binary = atob(item.data);
              bytes = new Uint8Array(binary.length);
              for (let i = 0; i < binary.length; i++) {
                bytes[i] = binary.charCodeAt(i);
              }
            } catch {
              if (item.text) appendTokenRef.current?.(item.text);
              continue;
            }

            if (!audioCtxRef.current) {
              audioCtxRef.current = new AudioContextClass();
            }
            const ctx = audioCtxRef.current;
            if (ctx.state === 'suspended') {
              try {
                await ctx.resume();
              } catch {
                // ignore
              }
            }
            if (gen !== playbackGenRef.current || isUnmountedRef.current) break;

            let audioBuffer;
            try {
              audioBuffer = await ctx.decodeAudioData(bytes.buffer.slice(0));
            } catch {
              if (item.text) appendTokenRef.current?.(item.text);
              continue;
            }
            if (gen !== playbackGenRef.current || isUnmountedRef.current) break;

            const source = ctx.createBufferSource();
            source.buffer = audioBuffer;

            const analyser = ctx.createAnalyser();
            analyser.fftSize = 128;
            const dataArray = new Uint8Array(analyser.frequencyBinCount);

            source.connect(analyser);
            analyser.connect(ctx.destination);

            activeAudioSourceRef.current = source;
            if (item.text) appendTokenRef.current?.(item.text);
            setStatus('speaking');

            await new Promise((resolve) => {
              let raf = 0;
              const tick = () => {
                if (gen !== playbackGenRef.current || isUnmountedRef.current) {
                  resolve();
                  return;
                }
                analyser.getByteFrequencyData(dataArray);
                let sum = 0;
                for (let i = 0; i < dataArray.length; i++) sum += dataArray[i];
                const avg = sum / (dataArray.length * 255);
                if (audioLevelRef) audioLevelRef.current = Math.min(1, avg * 2.2);

                if (bandsRef) {
                  const slice = Math.floor(dataArray.length / 4);
                  const bands = [0, 1, 2, 3].map((b) => {
                    let bSum = 0;
                    for (let j = b * slice; j < (b + 1) * slice; j++) {
                      bSum += dataArray[j];
                    }
                    return Math.min(1, (bSum / (slice * 255)) * 2.4);
                  });
                  bandsRef.current = bands;
                }
                raf = requestAnimationFrame(tick);
              };

              source.onended = () => {
                cancelAnimationFrame(raf);
                if (activeAudioSourceRef.current === source) {
                  activeAudioSourceRef.current = null;
                }
                resolve();
              };

              source.start(0);
              raf = requestAnimationFrame(tick);
            });
            analyserRafRef.current = null;
          }
        } catch (err) {
          console.warn('Audio playback error:', err);
        } finally {
          audioPumpRef.current = false;
          const pendingDone = pendingDoneRef.current;
          if (pendingDone) {
            pendingDoneRef.current = null;
            finalizeDoneRef.current?.(pendingDone);
          }
          stopOutputAnalyser();
          if (gen === playbackGenRef.current && !isUnmountedRef.current) {
            const nextStatus = streamActiveRef.current ? 'thinking' : 'idle';
            setStatus((prev) => (prev === 'speaking' ? nextStatus : prev));
          }
        }
      };

      pump();
    },
    [audioLevelRef, bandsRef, stopOutputAnalyser]
  );

  const appendToken = useCallback((piece) => {
    let targetId = streamingMsgIdRef.current;
    if (!targetId) {
      targetId = `ai-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
      streamingMsgIdRef.current = targetId;
      const timestamp = new Date().toLocaleTimeString([], {
        hour: '2-digit',
        minute: '2-digit',
      });
      setMessages((prev) => [
        ...prev,
        {
          id: targetId,
          role: 'assistant',
          content: piece,
          streaming: true,
          timestamp,
        },
      ]);
      return;
    }

    setMessages((prev) =>
      prev.map((m) =>
        m.id === targetId ? { ...m, content: m.content + piece } : m
      )
    );
  }, []);

  const finishStream = useCallback(() => {
    const targetId = streamingMsgIdRef.current;
    if (targetId) {
      setMessages((prev) =>
        prev.map((m) => (m.id === targetId ? { ...m, streaming: false } : m))
      );
      streamingMsgIdRef.current = null;
    }
  }, []);

  appendTokenRef.current = appendToken;

  const appendErrorMessage = useCallback((text) => {
    setMessages((prev) => [
      ...prev,
      {
        id: `err-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
        role: 'assistant',
        content: text || 'An error occurred.',
        isError: true,
        timestamp: new Date().toLocaleTimeString([], {
          hour: '2-digit',
          minute: '2-digit',
        }),
      },
    ]);
  }, []);

  const finalizeDone = useCallback(
    (payload) => {
      streamActiveRef.current = false;
      setComputerCursor({ visible: false, x: 0, y: 0 });
      window.carvyOverlay?.setCursorState?.({ visible: false });
      if (!ignoreStreamRef.current) {
        const hadContent = Boolean(streamingMsgIdRef.current);
        if (!hadContent && payload?.text) {
          appendToken(payload.text);
        }
        finishStream();
        if (!hadContent && !payload?.text) {
          appendErrorMessage(
            'No response was received from the model. The AI endpoint may be offline, unreachable, or timed out.'
          );
        }
      }
    },
    [appendErrorMessage, appendToken, finishStream]
  );

  finalizeDoneRef.current = finalizeDone;

  const runDemoResponse = useCallback(
    (userText) => {
      cancelDemoResponse();
      setStatus('thinking');
      const demoReply =
        `Carvy HUD is online in Demo Mode (backend not connected on ${WS_URL}). ` +
        `I received: "${userText}". Start FastAPI on port 8001 to connect your live Whisper, Ollama, and MCP tools.`;

      demoTimersRef.current.start = setTimeout(() => {
        demoTimersRef.current.start = null;
        setStatus('speaking');
        const words = demoReply.split(' ');
        let idx = 0;
        demoTimersRef.current.interval = setInterval(() => {
          if (idx < words.length) {
            appendToken((idx === 0 ? '' : ' ') + words[idx]);
            idx += 1;
          } else {
            clearInterval(demoTimersRef.current.interval);
            demoTimersRef.current.interval = null;
            finishStream();
            demoTimersRef.current.end = setTimeout(() => {
              demoTimersRef.current.end = null;
              setStatus('idle');
            }, 900);
          }
        }, 48);
      }, 650);
    },
    [appendToken, cancelDemoResponse, finishStream]
  );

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
      const ws = new WebSocket(buildWsUrl());
      wsRef.current = ws;

      ws.onopen = () => {
        if (isUnmountedRef.current) {
          ws.close();
          return;
        }
        ignoreStreamRef.current = false;
        streamActiveRef.current = false;
        streamingMsgIdRef.current = null;
        pendingDoneRef.current = null;
        setConnectionState('connected');
        setStatus('idle');
        setLastError(null);
        setEmotionMeta(null);
      };

      ws.onmessage = (event) => {
        try {
          const payload = JSON.parse(event.data);
          switch (payload.type) {
            case 'status':
              if (!ignoreStreamRef.current) {
                applyEmotionMetadata(payload);
                setStatus(payload.status || 'idle');
              }
              break;
            case 'transcript':
              if (payload.text && !ignoreStreamRef.current) {
                setMessages((prev) => [
                  ...prev,
                  {
                    id: `user-${Date.now()}`,
                    role: 'user',
                    content: payload.text,
                    timestamp: new Date().toLocaleTimeString([], {
                      hour: '2-digit',
                      minute: '2-digit',
                    }),
                  },
                ]);
              }
              break;
            case 'emotion':
              if (!ignoreStreamRef.current) {
                applyEmotionMetadata(payload);
              }
              break;
            case 'token':
              if (payload.content && !ignoreStreamRef.current) {
                if (hasEmotionMetadata(payload)) applyEmotionMetadata(payload);
                appendToken(payload.content);
              }
              break;
            case 'done': {
              if (!ignoreStreamRef.current) {
                if (hasEmotionMetadata(payload)) applyEmotionMetadata(payload);
                setLastError(null);
              }
              if (audioPumpRef.current || audioQueueRef.current.length > 0) {
                // Let the last queued chunk reveal its text and finish playing
                // before closing out the stream and hiding the cursor.
                pendingDoneRef.current = payload;
              } else {
                finalizeDoneRef.current?.(payload);
              }
              break;
            }
            case 'history': {
              if (!ignoreStreamRef.current && Array.isArray(payload.messages)) {
                const restored = payload.messages.map((message, index) => ({
                  id: `history-${index}-${message.role}`,
                  role: message.role,
                  content: message.content,
                  timestamp: '',
                }));
                setMessages(restored);
              }
              break;
            }
            case 'history_cleared':
              ignoreStreamRef.current = false;
              streamActiveRef.current = false;
              setApproval(null);
              setEmotionMeta(null);
              setLastError(null);
              break;
            case 'approval_request':
              applyEmotionMetadata(payload);
              setApproval(payload);
              break;
            case 'approval_result':
              setApproval((prev) =>
                prev && prev.id === payload.id ? null : prev
              );
              setEmotionMeta((prev) =>
                prev &&
                (prev.emotion === 'waiting_for_approval' ||
                  prev.activity === 'waiting_for_approval')
                  ? null
                  : prev
              );
              break;
            case 'computer_cursor': {
              const nextCursor = {
                visible: Boolean(payload.visible),
                stopped: Boolean(payload.stopped),
                x: Number(payload.x) || 0,
                y: Number(payload.y) || 0,
                action: payload.action || '',
              };
              setComputerCursor(nextCursor);
              window.carvyOverlay?.setCursorState?.(nextCursor);
              break;
            }
            case 'audio':
              if (payload.data && !ignoreStreamRef.current) {
                if (hasEmotionMetadata(payload)) applyEmotionMetadata(payload);
                playBase64Audio(payload.data, payload.mimeType, payload.text || '');
              }
              break;
            case 'settings':
              if (payload.permissions) {
                setPermissions(payload.permissions);
                permissionsRef.current = payload.permissions;
                try {
                  localStorage.setItem('carvy_permissions', JSON.stringify(payload.permissions));
                } catch {
                  // ignore
                }
              }
              break;
            case 'context_preview':
              setContextPreview(payload.context || null);
              break;
            case 'automation_event': {
              if (payload.event === 'reminder_due' && payload.reminder) {
                const alert = {
                  ...payload.reminder,
                  alertKey: `${payload.reminder.id || 'reminder'}-${Date.now()}`,
                };
                setReminderAlerts((prev) => [
                  ...prev.filter((item) => item.id !== alert.id),
                  alert,
                ].slice(-5));
                window.dispatchEvent(new CustomEvent('carvy:automation-refresh'));
              }
              break;
            }
            case 'error':
              streamActiveRef.current = false;
              setApproval(null);
              setComputerCursor({ visible: false, x: 0, y: 0 });
              window.carvyOverlay?.setCursorState?.({ visible: false });
              if (ignoreStreamRef.current) {
                ignoreStreamRef.current = false;
              } else {
                finishStream();
                setStatus('idle');
                errorSeqRef.current += 1;
                setLastError({
                  id: errorSeqRef.current,
                  message: payload.message || 'An error occurred.',
                  at: Date.now(),
                });
                if (hasEmotionMetadata(payload)) applyEmotionMetadata(payload);
                appendErrorMessage(payload.message || 'An error occurred.');
              }
              break;
            default:
              break;
          }
        } catch (err) {
          console.error('Malformed WS payload:', err);
        }
      };

      ws.onerror = () => {
        if (!isUnmountedRef.current) {
        setConnectionState('disconnected');
        setApproval(null);
        }
      };

      ws.onclose = (event) => {
        if (wsRef.current === ws) {
          wsRef.current = null;
        }
        if (isUnmountedRef.current) return;
        setConnectionState('disconnected');
        setComputerCursor({ visible: false, x: 0, y: 0 });
        window.carvyOverlay?.setCursorState?.({ visible: false });
        if (reconnectTimerRef.current) clearTimeout(reconnectTimerRef.current);
        if (event.code === 1008) {
          appendErrorMessage(
            'Authentication failed. Set CARVY_AUTH_TOKEN on the backend and VITE_CARVY_AUTH_TOKEN on the frontend.'
          );
          return;
        }
        reconnectTimerRef.current = setTimeout(connect, 3500);
      };
    } catch {
      if (!isUnmountedRef.current) {
        setConnectionState('disconnected');
      }
    }
  }, [appendErrorMessage, appendToken, applyEmotionMetadata, finishStream, playBase64Audio]);

  useEffect(() => {
    isUnmountedRef.current = false;
    connect();
    return () => {
      isUnmountedRef.current = true;
      cancelDemoResponse();
      if (reconnectTimerRef.current) {
        clearTimeout(reconnectTimerRef.current);
        reconnectTimerRef.current = null;
      }
      if (wsRef.current) {
        const wsToClose = wsRef.current;
        wsRef.current = null;
        if (wsToClose.readyState === WebSocket.OPEN) {
          wsToClose.close();
        }
        // If CONNECTING, ws.onopen checks isUnmountedRef.current and closes cleanly
      }
      audioQueueRef.current = [];
      if (activeAudioSourceRef.current) {
        try {
          activeAudioSourceRef.current.stop();
        } catch {
          // ignore
        }
        activeAudioSourceRef.current = null;
      }
      if (audioCtxRef.current) {
        audioCtxRef.current.close().catch(() => {});
        audioCtxRef.current = null;
      }
      stopOutputAnalyser();
    };
  }, [cancelDemoResponse, connect, stopOutputAnalyser]);

  const sendText = useCallback(
    (text) => {
      const trimmed = text.trim();
      if (!trimmed) return;

      ignoreStreamRef.current = false;
      cancelDemoResponse();
      setLastError(null);
      setEmotionMeta(null);

      setMessages((prev) => [
        ...prev,
        {
          id: `user-${Date.now()}`,
          role: 'user',
          content: trimmed,
          timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
        },
      ]);

      streamingMsgIdRef.current = null;
      streamActiveRef.current = true;

      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        setStatus('thinking');
        wsRef.current.send(
          JSON.stringify({
            type: 'text',
            text: trimmed,
          })
        );
      } else {
        runDemoResponse(trimmed);
      }
    },
    [cancelDemoResponse, runDemoResponse]
  );

  const sendAudio = useCallback((base64Audio, mimeType, transcript = '') => {
    ignoreStreamRef.current = false;
    cancelDemoResponse();
    setLastError(null);
    setEmotionMeta(null);
    streamingMsgIdRef.current = null;
    streamActiveRef.current = true;
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      setStatus('thinking');
      const payload = {
        type: 'audio',
        data: base64Audio,
        mimeType,
      };
      const fallback = String(transcript || '').trim();
      if (fallback) payload.transcript = fallback.slice(0, 8000);
      wsRef.current.send(JSON.stringify(payload));
    } else {
      setMessages((prev) => [
        ...prev,
        {
          id: `user-${Date.now()}`,
          role: 'user',
          content: '🎤 [Voice clip captured in Demo Mode]',
          timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
        },
      ]);
      runDemoResponse('Voice input');
    }
  }, [cancelDemoResponse, runDemoResponse]);

  const respondApproval = useCallback((id, approved) => {
    setApproval(null);
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(
        JSON.stringify({
          type: 'approval',
          id,
          approved: Boolean(approved),
        })
      );
    }
  }, []);

  const stopComputerControl = useCallback(() => {
    setComputerCursor({ visible: false, stopped: true, x: 0, y: 0 });
    window.carvyOverlay?.setCursorState?.({ visible: false, stopped: true });
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: 'computer_stop' }));
    }
  }, []);

  const stopEverything = useCallback(() => {
    ignoreStreamRef.current = true;
    streamActiveRef.current = false;
    pendingDoneRef.current = null;
    cancelDemoResponse();
    setEmotionMeta(null);
    setLastError(null);
    stopAudioPlayback();
    finishStream();
    setApproval(null);
    setComputerCursor({ visible: false, stopped: true, x: 0, y: 0 });
    window.carvyOverlay?.setCursorState?.({ visible: false, stopped: true });
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: 'stop' }));
    }
  }, [cancelDemoResponse, finishStream, stopAudioPlayback]);

  useEffect(() => {
    const cleanup = window.carvyOverlay?.onEmergencyStop?.(() => {
      stopEverything();
    });
    return () => {
      if (typeof cleanup === 'function') cleanup();
    };
  }, [stopEverything]);

  useEffect(() => {
    const cleanup = window.carvyOverlay?.onStop?.(() => {
      stopEverything();
    });
    return () => {
      if (typeof cleanup === 'function') cleanup();
    };
  }, [stopEverything]);

  const clearMessages = useCallback(() => {
    ignoreStreamRef.current = true;
    streamActiveRef.current = false;
    streamingMsgIdRef.current = null;
    setMessages([]);
    setEmotionMeta(null);
    setLastError(null);
    stopAudioPlayback();
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: 'clear' }));
    }
  }, [stopAudioPlayback]);

  const updatePermissions = useCallback((nextPerms) => {
    setPermissions(nextPerms);
    permissionsRef.current = nextPerms;
    try {
      localStorage.setItem('carvy_permissions', JSON.stringify(nextPerms));
    } catch {
      // ignore
    }
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(
        JSON.stringify({ type: 'settings', permissions: nextPerms })
      );
    }
  }, []);

  useEffect(() => {
    const syncPermissions = (event) => {
      const next = event?.detail?.permissions || event?.detail;
      if (!next || typeof next !== 'object') return;
      setPermissions((prev) => ({ ...prev, ...next }));
      permissionsRef.current = { ...permissionsRef.current, ...next };
      try {
        localStorage.setItem('carvy_permissions', JSON.stringify(next));
      } catch {
        // ignore
      }
    };
    window.addEventListener('carvy:permissions-updated', syncPermissions);
    return () =>
      window.removeEventListener('carvy:permissions-updated', syncPermissions);
  }, []);

  const requestContextPreview = useCallback(() => {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: 'preview_context' }));
    } else {
      setContextPreview({
        permitted: false,
        reason: 'Backend WebSocket is not connected (Demo Mode).',
      });
    }
  }, []);

  const dismissReminderAlert = useCallback((alertKey) => {
    setReminderAlerts((prev) => prev.filter((item) => item.alertKey !== alertKey));
  }, []);

  return {
    connectionState,
    status,
    setStatus,
    messages,
    sendText,
    sendAudio,
    clearMessages,
    stopAudioPlayback,
    permissions,
    updatePermissions,
    contextPreview,
    requestContextPreview,
    approval,
    respondApproval,
    emotionMeta,
    lastError,
    computerCursor,
    stopComputerControl,
    stopEverything,
    reminderAlerts,
    dismissReminderAlert,
  };
}
