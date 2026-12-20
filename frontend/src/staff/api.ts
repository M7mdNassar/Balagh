import { t } from '../i18n'
export type Staff = {
  id: string
  full_name: string
  role: 'EMPLOYEE' | 'HEAD' | 'ADMIN'
}

export type Identity = {
  staff: Staff
  csrf_token: string
  administration_enabled?: boolean
  library_enabled?: boolean
}

export type QueueReport = {
  id: string
  reference: string
  category: string
  status: string
  priority: string | null
  suggested_priority?: 'HIGH' | 'CRITICAL' | null
  received_at: string
  overdue: boolean
  latitude: number | null
  longitude: number | null
}

export type Attachment = {
  id: string
  display_order: number
  media_type: string
  mime_type: string
  image_description: string | null
}

export type Report = Pick<QueueReport, 'reference' | 'status' | 'priority' | 'received_at'> & {
  description: string
  category: string
  input_method: 'TEXT' | 'VOICE'
  area: string | null
  location_text: string | null
  location_confidence: string | null
  latitude: number | null
  longitude: number | null
  attachments: Attachment[]
  history: { new_status: string; created_at: string; reason: string | null }[]
  notes: { body: string; created_at: string }[]
  assignment?: { department: string; employee: string | null } | null
  assignments?: {
    created_at: string
    department: string | null
    employee: string | null
    assigned_by: string
  }[]
  review_due_at?: string | null
  resolution_due_at?: string | null
  workflow_enabled?: boolean
}

export type Analysis = {
  analysis_version: number
  status: string
  job_status: string
  summary_text: string | null
  policy_state?: string
  sources?: {
    title: string
    visibility: string
    guidance: boolean
    content: string
    ordinal: number
    content_hash: string
  }[]
  agents: { name: string; status: string; attempts: number; duration_ms: number | null; error: string | null }[]
}

export type AnalysisList = { enabled: boolean; availability: string; analyses: Analysis[] }

export type Suggestion = {
  id: string
  analysis_version: number
  suggestion_type: string
  value: string
  value_label: string
  reason: string
  uncertainty: string
  evidence: string[]
  provider: string
  model: string
  status: string
  stale: boolean
  can_apply: boolean
  can_dismiss: boolean
  decision: string | null
  previous_value: string | null
  new_value: string | null
  decided_by: string | null
  decided_at: string | null
  decision_reason: string | null
}

export class ApiError extends Error {
  readonly status: number

  constructor(status: number) {
    const messages: Record<number, string> = {
      401: t('تحقق من بيانات تسجيل الدخول أو سجّل الدخول مجدداً.'),
      403: t('ليست لديك صلاحية لتنفيذ هذا الإجراء.'),
      404: t('هذا البلاغ أو المورد غير متاح.'),
      409: t('تغيّرت بيانات البلاغ أو أصبح الإجراء غير متاح. حدّث البيانات وحاول مجدداً.'),
      422: t('راجع الحقول المطلوبة.'),
      429: t('تكررت المحاولات. حاول مجدداً بعد قليل.'),
      503: t('الخدمة غير متاحة حالياً.'),
    }
    super(messages[status] ?? t('تعذّر تنفيذ الطلب.'))
    this.status = status
  }
}

const apiRoot = (import.meta.env.VITE_API_BASE_URL || '/api/v1').replace(/\/$/, '')

export async function privateResponse(path: string, options: RequestInit = {}): Promise<Response> {
  const url = new URL(apiRoot + path, location.origin)
  if (url.origin !== location.origin) throw new ApiError(503)
  const response = await fetch(url, {
    ...options,
    credentials: 'same-origin',
    cache: 'no-store',
    headers: { Accept: 'application/json', ...options.headers },
  })
  if (response.status === 401 && !path.endsWith('/login') && path !== '/auth/me') {
    window.dispatchEvent(new Event(path.startsWith('/citizen/') ? 'citizen-expired' : 'staff-expired'))
  }
  if (!response.ok) throw new ApiError(response.status)
  return response
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await privateResponse(path, options)
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export function message(error: unknown): string {
  return error instanceof ApiError ? error.message : t('تعذّر الاتصال بالخدمة.')
}

export function write(identity: Identity, body: object = {}, headers?: Record<string, string>) {
  return {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-CSRF-Token': identity.csrf_token,
      ...headers,
    },
    body: JSON.stringify(body),
  }
}
