/**
 * Shared Axios instance for all API calls.
 * Normalizes VITE_API_URL so both `https://space.hf.space` and
 * `https://space.hf.space/api` resolve cleanly to `.../api`.
 */
import axios from 'axios'

function resolveApiBaseUrl() {
  const raw = (import.meta.env.VITE_API_URL || '').trim().replace(/\/+$/, '')
  if (!raw) return '/api'
  return raw.endsWith('/api') ? raw : `${raw}/api`
}

export const API_BASE_URL = resolveApiBaseUrl()

export const api = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
})
