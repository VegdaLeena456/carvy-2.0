export const WAKE_WORD_STORAGE_KEY = 'carvy_wake_word_enabled';
export const WAKE_WORD_EVENT = 'carvy-wake-word-change';

export function getWakeWordEnabled() {
  try {
    return localStorage.getItem(WAKE_WORD_STORAGE_KEY) === 'true';
  } catch {
    return false;
  }
}

export function saveWakeWordEnabled(enabled) {
  const next = Boolean(enabled);
  try {
    localStorage.setItem(WAKE_WORD_STORAGE_KEY, String(next));
  } catch {
    // ignore
  }
  window.dispatchEvent(new CustomEvent(WAKE_WORD_EVENT, { detail: next }));
  return next;
}
