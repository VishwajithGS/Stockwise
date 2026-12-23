import axios from 'axios'

const TOKEN_KEY = 'stockwise.token'

export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (token) => localStorage.setItem(TOKEN_KEY, token),
  clear: () => localStorage.removeItem(TOKEN_KEY),
}

export const api = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || '/api',
})

// Attach the JWT to every request.
api.interceptors.request.use((config) => {
  const token = tokenStore.get()
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

// When a logged-in request comes back 401 (expired / deactivated), log out.
let unauthorizedHandler = null
export function setUnauthorizedHandler(fn) {
  unauthorizedHandler = fn
}

api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401 && tokenStore.get()) {
      tokenStore.clear()
      unauthorizedHandler?.()
    }
    return Promise.reject(error)
  },
)

/** The human-readable message from the backend's {"error": {...}} shape. */
export function errorMessage(error, fallback = 'Something went wrong. Please try again.') {
  return error?.response?.data?.error?.message || (error?.response ? fallback : error?.message) || fallback
}

export function errorCode(error) {
  return error?.response?.data?.error?.code
}

/** Field-level messages from a 422 validation error: { fieldName: message }. */
export function fieldErrors(error) {
  const details = error?.response?.data?.error?.details
  if (!Array.isArray(details)) return {}
  return Object.fromEntries(
    details
      .filter((d) => d.field)
      .map((d) => [d.field.split('.')[0], d.message.replace(/^Value error, /, '')]),
  )
}

/** Drop empty values so they are not sent as query parameters. */
function clean(params = {}) {
  return Object.fromEntries(
    Object.entries(params).filter(([, v]) => v !== '' && v !== null && v !== undefined),
  )
}

const data = (r) => r.data

export const authApi = {
  setupStatus: () => api.get('/auth/setup-status').then(data),
  login: (email, password) => api.post('/auth/login', { email, password }).then(data),
  register: (body) => api.post('/auth/register', body).then(data),
  me: () => api.get('/auth/me').then(data),
}

export const usersApi = {
  list: () => api.get('/users').then(data),
  update: (id, body) => api.patch(`/users/${id}`, body).then(data),
}

export const categoriesApi = {
  list: () => api.get('/categories').then(data),
  create: (body) => api.post('/categories', body).then(data),
}

export const suppliersApi = {
  list: (params) => api.get('/suppliers', { params: clean(params) }).then(data),
  get: (id) => api.get(`/suppliers/${id}`).then(data),
  create: (body) => api.post('/suppliers', body).then(data),
  update: (id, body) => api.patch(`/suppliers/${id}`, body).then(data),
  remove: (id) => api.delete(`/suppliers/${id}`),
}

export const productsApi = {
  list: (params) => api.get('/products', { params: clean(params) }).then(data),
  get: (id) => api.get(`/products/${id}`).then(data),
  create: (body) => api.post('/products', body).then(data),
  update: (id, body) => api.patch(`/products/${id}`, body).then(data),
  deactivate: (id) => api.post(`/products/${id}/deactivate`).then(data),
  activate: (id) => api.post(`/products/${id}/activate`).then(data),
  movements: (id, params) => api.get(`/products/${id}/movements`, { params: clean(params) }).then(data),
  adjust: (id, body) => api.post(`/products/${id}/adjustments`, body).then(data),
}

export const clockApi = {
  get: () => api.get('/simulation/clock').then(data),
  /** Returns 202 with the job that resets the timeline. */
  setStartDate: (start_date) => api.post('/simulation/start-date', { start_date, confirm: true }).then(data),
  /** Returns 202 with the job that replays `days` days (1, 7 or 30). */
  advance: (days) => api.post('/simulation/advance', { days }).then(data),
}

export const jobsApi = {
  list: (params) => api.get('/jobs', { params: clean(params) }).then(data),
  get: (id) => api.get(`/jobs/${id}`).then(data),
}

export const settingsApi = {
  get: () => api.get('/settings').then(data),
  cleaningReport: () => api.get('/data/cleaning-report').then(data),
}

function upload(url, file) {
  const form = new FormData()
  form.append('file', file)
  return api.post(url, form).then(data)
}

export const salesApi = {
  list: (params) => api.get('/sales', { params: clean(params) }).then(data),
  create: (lines) => api.post('/sales', { lines }).then(data),
  importPreview: (file) => upload('/sales/import/preview', file),
  importConfirm: (file) => upload('/sales/import/confirm', file),
}

export const lostSalesApi = {
  list: (params) => api.get('/lost-sales', { params: clean(params) }).then(data),
}

export const purchaseOrdersApi = {
  list: (params) => api.get('/purchase-orders', { params: clean(params) }).then(data),
  get: (id) => api.get(`/purchase-orders/${id}`).then(data),
  create: (body) => api.post('/purchase-orders', body).then(data),
  update: (id, body) => api.put(`/purchase-orders/${id}`, body).then(data),
  /** action: approve | mark-ordered | mark-delivered | cancel */
  act: (id, action, note) => api.post(`/purchase-orders/${id}/${action}`, note ? { note } : {}).then(data),
}

export const analyticsApi = {
  sales: (params) => api.get('/analytics/sales', { params: clean(params) }).then(data),
  financial: (params) => api.get('/analytics/financial', { params: clean(params) }).then(data),
  health: (params) => api.get('/analytics/inventory-health', { params: clean(params) }).then(data),
  seasonality: (params) => api.get('/analytics/seasonality', { params: clean(params) }).then(data),
  basketStatus: () => api.get('/analytics/basket').then(data),
  /** Returns 202 with the queued job. */
  basketRun: (body) => api.post('/analytics/basket/run', body ?? {}).then(data),
  basketRules: (params) => api.get('/analytics/basket/rules', { params: clean(params) }).then(data),
  frequentlyBoughtWith: (productId) => api.get(`/products/${productId}/frequently-bought-with`).then(data),
}
