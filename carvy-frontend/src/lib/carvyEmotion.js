export const EMOTIONS = [
  'neutral',
  'happy',
  'excited',
  'sad',
  'thinking',
  'listening',
  'confused',
  'surprised',
  'angry',
  'error',
  'sleeping',
  'waiting_for_approval',
];

export const ACTIVITIES = [
  'idle',
  'listening',
  'thinking',
  'speaking',
  'executing',
  'sleeping',
  'waiting_for_approval',
  'error',
];

const EMOTION_SET = new Set(EMOTIONS);
const ACTIVITY_SET = new Set(ACTIVITIES);

export function normalizeEmotion(value, fallback = 'neutral') {
  const text = String(value || '').trim().toLowerCase().replace(/[-\s]+/g, '_');
  if (EMOTION_SET.has(text)) return text;
  return EMOTION_SET.has(fallback) ? fallback : 'neutral';
}

export function normalizeActivity(value, fallback = 'idle') {
  const text = String(value || '').trim().toLowerCase().replace(/[-\s]+/g, '_');
  if (ACTIVITY_SET.has(text)) return text;
  return ACTIVITY_SET.has(fallback) ? fallback : 'idle';
}

export function clampIntensity(value, fallback = 0.5) {
  const number = Number(value);
  if (!Number.isFinite(number)) return fallback;
  return Math.min(1, Math.max(0, number));
}

export function normalizeEmotionMeta(payload) {
  if (!payload || typeof payload !== 'object') return null;
  const hasMeta =
    payload.emotion !== undefined ||
    payload.intensity !== undefined ||
    payload.activity !== undefined;
  if (!hasMeta) return null;
  return {
    emotion: normalizeEmotion(payload.emotion, 'neutral'),
    intensity: clampIntensity(payload.intensity, 0.5),
    activity: normalizeActivity(payload.activity, 'idle'),
    message: typeof payload.message === 'string' ? payload.message : '',
    speechText:
      typeof payload.speech_text === 'string'
        ? payload.speech_text
        : typeof payload.speechText === 'string'
          ? payload.speechText
          : '',
    receivedAt: Date.now(),
  };
}

export const EMOTION_THEMES = {
  neutral: {
    eye: '#67e8f9',
    eyeCore: '#e0fbff',
    eyeGlow: 'rgba(34, 211, 238, 0.75)',
    accent: '#22d3ee',
    mouth: '#7dd3fc',
    aura: 'rgba(34, 211, 238, 0.34)',
    rim: 'rgba(94, 234, 212, 0.55)',
    lid: '#7dd3fc',
  },
  happy: {
    eye: '#5eead4',
    eyeCore: '#f0fffd',
    eyeGlow: 'rgba(45, 212, 191, 0.85)',
    accent: '#2dd4bf',
    mouth: '#99f6e4',
    aura: 'rgba(45, 212, 191, 0.4)',
    rim: 'rgba(94, 234, 212, 0.68)',
    lid: '#5eead4',
  },
  excited: {
    eye: '#7dd3fc',
    eyeCore: '#ffffff',
    eyeGlow: 'rgba(56, 189, 248, 0.95)',
    accent: '#38bdf8',
    mouth: '#bae6fd',
    aura: 'rgba(56, 189, 248, 0.48)',
    rim: 'rgba(125, 211, 252, 0.78)',
    lid: '#7dd3fc',
  },
  sad: {
    eye: '#7dd3fc',
    eyeCore: '#dbeafe',
    eyeGlow: 'rgba(59, 130, 246, 0.55)',
    accent: '#60a5fa',
    mouth: '#93c5fd',
    aura: 'rgba(59, 130, 246, 0.22)',
    rim: 'rgba(125, 211, 252, 0.4)',
    lid: '#93c5fd',
  },
  thinking: {
    eye: '#a5b4fc',
    eyeCore: '#eef2ff',
    eyeGlow: 'rgba(129, 140, 248, 0.8)',
    accent: '#818cf8',
    mouth: '#c7d2fe',
    aura: 'rgba(129, 140, 248, 0.36)',
    rim: 'rgba(165, 180, 252, 0.6)',
    lid: '#a5b4fc',
  },
  listening: {
    eye: '#67e8f9',
    eyeCore: '#ecfeff',
    eyeGlow: 'rgba(34, 211, 238, 0.9)',
    accent: '#22d3ee',
    mouth: '#a5f3fc',
    aura: 'rgba(34, 211, 238, 0.38)',
    rim: 'rgba(103, 232, 249, 0.68)',
    lid: '#67e8f9',
  },
  confused: {
    eye: '#93c5fd',
    eyeCore: '#eff6ff',
    eyeGlow: 'rgba(129, 140, 248, 0.72)',
    accent: '#a78bfa',
    mouth: '#c4b5fd',
    aura: 'rgba(139, 92, 246, 0.32)',
    rim: 'rgba(167, 139, 250, 0.58)',
    lid: '#a5b4fc',
  },
  surprised: {
    eye: '#bae6fd',
    eyeCore: '#ffffff',
    eyeGlow: 'rgba(56, 189, 248, 0.95)',
    accent: '#38bdf8',
    mouth: '#e0f2fe',
    aura: 'rgba(56, 189, 248, 0.42)',
    rim: 'rgba(186, 230, 253, 0.72)',
    lid: '#bae6fd',
  },
  angry: {
    eye: '#fdba74',
    eyeCore: '#fff7ed',
    eyeGlow: 'rgba(249, 115, 22, 0.72)',
    accent: '#fb923c',
    mouth: '#fdba74',
    aura: 'rgba(249, 115, 22, 0.28)',
    rim: 'rgba(251, 146, 60, 0.58)',
    lid: '#fdba74',
  },
  error: {
    eye: '#fb7185',
    eyeCore: '#fff1f2',
    eyeGlow: 'rgba(244, 63, 94, 0.82)',
    accent: '#f43f5e',
    mouth: '#fda4af',
    aura: 'rgba(244, 63, 94, 0.3)',
    rim: 'rgba(251, 113, 133, 0.62)',
    lid: '#fb7185',
  },
  sleeping: {
    eye: '#7dd3fc',
    eyeCore: '#e0f2fe',
    eyeGlow: 'rgba(56, 189, 248, 0.4)',
    accent: '#38bdf8',
    mouth: '#bae6fd',
    aura: 'rgba(56, 189, 248, 0.16)',
    rim: 'rgba(125, 211, 252, 0.32)',
    lid: '#7dd3fc',
  },
  waiting_for_approval: {
    eye: '#c4b5fd',
    eyeCore: '#f5f3ff',
    eyeGlow: 'rgba(167, 139, 250, 0.82)',
    accent: '#a78bfa',
    mouth: '#ddd6fe',
    aura: 'rgba(167, 139, 250, 0.34)',
    rim: 'rgba(196, 181, 253, 0.62)',
    lid: '#c4b5fd',
  },
};

export const EMOTION_LABELS = {
  neutral: 'Ready',
  happy: 'Happy',
  excited: 'Excited',
  sad: 'Empathetic',
  thinking: 'Thinking',
  listening: 'Attentive',
  confused: 'Curious',
  surprised: 'Surprised',
  angry: 'Concerned',
  error: 'Problem detected',
  sleeping: 'Sleeping',
  waiting_for_approval: 'Waiting for approval',
};

export const ACTIVITY_LABELS = {
  idle: 'Standby',
  listening: 'Listening',
  thinking: 'Thinking',
  speaking: 'Speaking',
  executing: 'Executing task',
  sleeping: 'Sleeping',
  waiting_for_approval: 'Needs approval',
  error: 'Error',
};
