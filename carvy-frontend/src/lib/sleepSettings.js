export const SLEEP_TIMEOUT_OPTIONS = [2, 3, 5, 10, 15, 30];
export const DEFAULT_SLEEP_TIMEOUT_MINUTES = 2;
export const SLEEP_TIMEOUT_STORAGE_KEY = 'carvy_sleep_timeout_minutes';
export const SLEEP_TIMEOUT_EVENT = 'carvy-sleep-timeout-change';

export function getSleepTimeoutMinutes() {
  try {
    const raw = localStorage.getItem(SLEEP_TIMEOUT_STORAGE_KEY);
    const minutes = Number(raw);
    if (SLEEP_TIMEOUT_OPTIONS.includes(minutes)) return minutes;
  } catch {
    // ignore
  }
  return DEFAULT_SLEEP_TIMEOUT_MINUTES;
}

export function saveSleepTimeoutMinutes(minutes) {
  const value = Number(minutes);
  const next = SLEEP_TIMEOUT_OPTIONS.includes(value)
    ? value
    : DEFAULT_SLEEP_TIMEOUT_MINUTES;
  try {
    localStorage.setItem(SLEEP_TIMEOUT_STORAGE_KEY, String(next));
  } catch {
    // ignore
  }
  window.dispatchEvent(new CustomEvent(SLEEP_TIMEOUT_EVENT, { detail: next }));
  return next;
}
