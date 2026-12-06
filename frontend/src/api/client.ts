import axios from 'axios'
import type { Payload } from './types'

const http = axios.create({ baseURL: '/api/v1', timeout: 12000, headers: { Accept: 'application/json', 'X-Vaultforge-CSRF': '1' } })
export class ApiFailure extends Error {
  constructor(message: string, readonly status: number | null, readonly uncertain: boolean) {
    super(message); this.name = 'ApiFailure'
  }
}
function failure(error: unknown): ApiFailure {
  if (!axios.isAxiosError(error)) return new ApiFailure(error instanceof Error ? error.message : 'Неизвестная ошибка', null, true)
  const status = error.response?.status ?? null
  const path = error.config?.url ?? ''
  if (status === 401 && !['/auth/login','/auth/register','/auth/token','/auth/me','/auth/logout'].includes(path)) {
    window.dispatchEvent(new Event('vf-auth-required'))
  }
  const detail: unknown = error.response?.data?.detail
  let message = status ? 'HTTP ' + status : 'Нет ответа от API. Проверьте подключение.'
  if (typeof detail === 'string') message = detail
  else if (Array.isArray(detail)) message = detail.map(x => Array.isArray(x.loc) ? x.loc.join('.') + ': ' + x.msg : String(x.msg ?? x)).join('; ')
  else if (detail && typeof detail === 'object') {
    const info = detail as { code?: string; message?: string }
    message = [info.code, info.message].filter(Boolean).join(' — ') || message
  }
  return new ApiFailure(message, status, status === null || status >= 500)
}
export async function get<T>(path: string, params?: Payload): Promise<T> {
  try { return (await http.get<T>(path, {params})).data } catch (e) { throw failure(e) }
}
export async function post<T>(path: string, body: Payload): Promise<T> {
  try { return (await http.post<T>(path, body)).data } catch (e) { throw failure(e) }
}
// Bounded pagination for the local console. Fail visibly rather than silently truncate.
export async function getAll<T>(path: string, params: Payload = {}): Promise<T[]> {
  const rows: T[] = []
  for (let offset = 0; offset < 10000; offset += 500) {
    const page = await get<T[]>(path, {...params, limit: 500, offset})
    rows.push(...page)
    if (page.length < 500) return rows
  }
  throw new ApiFailure('Слишком много записей для локальной панели. Уточните выборку.', null, false)
}
