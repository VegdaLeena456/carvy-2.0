export const API_URL = (import.meta.env.VITE_API_URL || 'http://localhost:8001').replace(/\/$/, '');

export function getAuthToken() {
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

export async function apiFetch(path, { method = 'GET', body, signal } = {}) {
  const token = getAuthToken();
  const headers = { Accept: 'application/json' };
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (token) headers.Authorization = `Bearer ${token}`;
  let response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      method,
      headers,
      signal,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (err) {
    if (err?.name === 'AbortError') throw err;
    throw new Error('Backend is unreachable. Make sure Carvy is running on port 8001.');
  }
  const contentType = response.headers.get('content-type') || '';
  const payload = contentType.includes('application/json')
    ? await response.json().catch(() => null)
    : await response.text().catch(() => '');
  if (!response.ok) {
    const detail =
      payload && typeof payload === 'object' ? payload.detail : payload;
    const error = new Error(
      typeof detail === 'string' && detail
        ? detail
        : `Request failed with status ${response.status}.`
    );
    error.status = response.status;
    throw error;
  }
  return payload;
}
