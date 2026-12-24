// Thin fetch/WebSocket helpers with automatic CSRF token propagation.
// The browser only sends intents; the server validates moves and owns clocks.

function readCookie(name) {
  if (typeof document === 'undefined' || !document.cookie) return '';
  const prefix = `${name}=`;
  for (const part of document.cookie.split(';')) {
    const trimmed = part.trim();
    if (trimmed.startsWith(prefix)) {
      return decodeURIComponent(trimmed.slice(prefix.length));
    }
  }
  return '';
}

export function getCsrfToken() {
  return readCookie('neon_csrf') || window.__NEON_CSRF__ || '';
}

export function setCsrfToken(token) {
  window.__NEON_CSRF__ = token || '';
}

export async function api(path, { method = 'GET', body, headers = {} } = {}) {
  const upper = String(method || 'GET').toUpperCase();
  const mergedHeaders = { Accept: 'application/json', ...headers };
  if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(upper) && !mergedHeaders['X-CSRF-Token']) {
    const csrf = getCsrfToken();
    if (csrf) mergedHeaders['X-CSRF-Token'] = csrf;
  }
  const options = {
    method: upper,
    credentials: 'same-origin',
    headers: mergedHeaders,
  };
  if (body !== undefined) {
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error('Unable to reach server. Please check your network connection.');
  }
  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (data && typeof data.csrf_token === 'string' && data.csrf_token) {
    setCsrfToken(data.csrf_token);
  }
  if (!response.ok) {
    const detail = data && data.detail;
    let message = `Request failed (${response.status}).`;
    if (typeof detail === 'string') message = detail;
    else if (Array.isArray(detail)) message = detail.map((item) => item.msg || String(item)).join(', ');
    const error = new Error(message);
    error.status = response.status;
    error.data = data;
    throw error;
  }
  return data;
}

export function wsUrl(path) {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${protocol}//${window.location.host}${path}`;
}

export const get = (path) => api(path);
export const post = (path, body = {}) => api(path, { method: 'POST', body });
export const put = (path, body = {}) => api(path, { method: 'PUT', body });
export const patch = (path, body = {}) => api(path, { method: 'PATCH', body });
export const del = (path, body) => api(path, { method: 'DELETE', body });
