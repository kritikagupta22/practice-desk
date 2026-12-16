const API_BASE = import.meta.env.VITE_API_BASE_URL || '/api'

export class ApiError extends Error {
  constructor(status, message, data = null) {
    super(message)
    this.status = status
    this.data = data
  }
}

export function getStoredToken() {
  return localStorage.getItem('pd_token')
}

export function setStoredToken(token) {
  if (token) {
    localStorage.setItem('pd_token', token)
  } else {
    localStorage.removeItem('pd_token')
  }
}

export async function apiRequest(path, options = {}) {
  const token = getStoredToken()
  const headers = new Headers(options.headers || {})
  if (token) {
    headers.set('Authorization', `Bearer ${token}`)
  }
  if (!(options.body instanceof FormData) && !headers.has('Content-Type') && options.body) {
    headers.set('Content-Type', 'application/json')
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  })

  if (res.status === 204) {
    return null
  }

  const contentType = res.headers.get('content-type') || ''
  let data = null
  if (contentType.includes('application/json')) {
    data = await res.json()
  } else {
    data = await res.text()
  }

  if (!res.ok) {
    const msg = (data && typeof data === 'object' && data.detail) || `Request failed (${res.status})`
    throw new ApiError(res.status, msg, data)
  }
  return data
}

export async function fetchAuthorizedBlobUrl(path) {
  const token = getStoredToken()
  const res = await fetch(`${API_BASE}${path}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
  if (!res.ok) {
    let msg = `Unable to load resource (${res.status})`
    try {
      const data = await res.json()
      if (data?.detail) msg = data.detail
    } catch {}
    throw new ApiError(res.status, msg)
  }
  const blob = await res.blob()
  return URL.createObjectURL(blob)
}

export const api = {
  health: () => apiRequest('/health'),
  seedDemo: () => apiRequest('/system/seed-demo', { method: 'POST' }),
  signup: (body) => apiRequest('/auth/signup', { method: 'POST', body: JSON.stringify(body) }),
  login: (body) => apiRequest('/auth/login', { method: 'POST', body: JSON.stringify(body) }),
  me: () => apiRequest('/auth/me'),

  listFirms: () => apiRequest('/firms'),
  createFirm: (body) => apiRequest('/firms', { method: 'POST', body: JSON.stringify(body) }),
  listFirmMembers: (firmId) => apiRequest(`/firms/${firmId}/members`),
  addFirmMember: (firmId, body) =>
    apiRequest(`/firms/${firmId}/members`, { method: 'POST', body: JSON.stringify(body) }),

  listClients: (firmId) => apiRequest(`/clients${firmId ? `?firm_id=${encodeURIComponent(firmId)}` : ''}`),
  createClient: (body) => apiRequest('/clients', { method: 'POST', body: JSON.stringify(body) }),
  getClient: (clientId) => apiRequest(`/clients/${clientId}`),
  listClientMembers: (clientId) => apiRequest(`/clients/${clientId}/members`),
  assignClientMember: (clientId, body) =>
    apiRequest(`/clients/${clientId}/members`, { method: 'POST', body: JSON.stringify(body) }),
  removeClientMember: (clientId, userId) =>
    apiRequest(`/clients/${clientId}/members/${userId}`, { method: 'DELETE' }),

  listDocuments: (clientId) => apiRequest(`/clients/${clientId}/documents`),
  uploadDocuments: (clientId, formData) =>
    apiRequest(`/clients/${clientId}/documents`, { method: 'POST', body: formData }),
  getDocument: (docId) => apiRequest(`/documents/${docId}`),
  getDocumentStatus: (docId) => apiRequest(`/documents/${docId}/status`),
  getDocumentExtraction: (docId) => apiRequest(`/documents/${docId}/extraction`),
  retryDocument: (docId, body = {}) =>
    apiRequest(`/documents/${docId}/retry`, { method: 'POST', body: JSON.stringify(body) }),

  listChatSessions: (clientId) => apiRequest(`/clients/${clientId}/chat/sessions`),
  createChatSession: (clientId) => apiRequest(`/clients/${clientId}/chat/sessions`, { method: 'POST' }),
  getChatSession: (clientId, sessionId) => apiRequest(`/clients/${clientId}/chat/sessions/${sessionId}`),
  sendChatQuestion: (clientId, body) =>
    apiRequest(`/clients/${clientId}/chat`, { method: 'POST', body: JSON.stringify(body) }),
}
