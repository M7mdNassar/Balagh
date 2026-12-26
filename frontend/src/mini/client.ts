import { QueryClient } from '@tanstack/react-query'

type Bridge = {
  isVersionAtLeast?(version: string): boolean
  initData: string
  colorScheme?: string
  ready(): void
  expand(): void
  close(): void
  onEvent?(name: string, fn: () => void): void
  enableClosingConfirmation?(): void
  disableClosingConfirmation?(): void
  BackButton?: {
    show(): void
    hide(): void
    onClick(fn: () => void): void
    offClick(fn: () => void): void
  }
  LocationManager?: {
    init(cb: () => void): void
    isLocationAvailable: boolean
    getLocation(cb: (p: Point | null) => void): void
  }
}
export const tg = (window as Window & { Telegram?: { WebApp?: Bridge } })
  .Telegram?.WebApp
export type Point = { latitude: number; longitude: number }
export type Category = { id: string; name: string; slug: string }
export type Report = Category & {
  status: string
  reference: string
  received_at: string
}
export type Detail = Report & {
  description: string
  location_text: string | null
  latitude: number | null
  longitude: number | null
  resolution: string | null
  history: { new_status: string; created_at: string }[]
  older_history: boolean
  waiting: boolean
  information_prompt: string | null
  photos: string[]
  version: number
  can_feedback: boolean
  can_reopen: boolean
  rating: number | null
  reopen_status: string | null
}
export type Draft = {
  nonce: string
  category_id: string
  description: string
  state: string
  photos: string[]
  location_clarified: boolean
  location_text: string
  latitude: number | null
  longitude: number | null
  area: string
  conflict: boolean
  edit: string | null
  expires_at: string
}
export type Home = {
  active: number
  resolved: number
  recent: Report[]
  categories: Category[]
  locale: string
  draft: Draft | null
  speech: boolean
  questions: boolean
  expired: boolean
  reply: string | null
}
export type PickText = (ar: string, en: string) => string
export const cache = new QueryClient({
  defaultOptions: {
    queries: {
      retry: false,
      refetchOnWindowFocus: false,
      staleTime: 15000,
      gcTime: 60000,
    },
  },
})
export class Failure extends Error {
  constructor(public status: number) {
    super(String(status))
  }
}
const base = import.meta.env.VITE_API_BASE_URL || '/api/v1'
let token = ''
const headers = (): Record<string, string> =>
  token ? { Authorization: 'Bearer ' + token } : {}
export function url(path: string) {
  return base + (path.startsWith('/citizen/') ? '' : '/mini') + path
}
export async function api<T>(
  path: string,
  method = 'GET',
  data?: unknown,
): Promise<T> {
  const r = await fetch(url(path), {
    method,
    credentials: 'omit',
    cache: 'no-store',
    signal: AbortSignal.timeout?.(18000),
    headers: {
      ...headers(),
      ...(data ? { 'Content-Type': 'application/json' } : {}),
    },
    body: data ? JSON.stringify(data) : undefined,
  })
  if (!r.ok) throw new Failure(r.status)
  if (path.startsWith('/photos/')) return (await r.blob()) as T
  return r.status === 204 ? (undefined as T) : r.json()
}
export async function launch() {
  if (!tg?.initData) throw new Failure(401)
  const { token: key, ...home } = await api<Home & { token: string }>(
    '/session',
    'POST',
    { init_data: tg.initData },
  )
  token = key
  return home
}
export function upload<T>(
  path: string,
  file: Blob,
  progress: (n: number) => void,
) {
  return new Promise<T>((ok, fail) => {
    const req = new XMLHttpRequest()
    req.open('POST', url(path))
    req.timeout = 45000
    req.setRequestHeader('Authorization', 'Bearer ' + token)
    req.responseType = 'json'
    req.upload.onprogress = (e) => {
      if (e.lengthComputable) progress(Math.round((e.loaded / e.total) * 100))
    }
    req.onerror = req.ontimeout = () => fail(new Failure(0))
    req.onload = () =>
      req.status === 200 ? ok(req.response) : fail(new Failure(req.status))
    req.send(file)
  })
}
export function locate(): Promise<Point> {
  return new Promise((resolve, reject) => {
    const finish = (p: Point | null) =>
      p ? resolve({ latitude: p.latitude, longitude: p.longitude }) : reject()
    const m = tg?.LocationManager
    const timeout = setTimeout(reject, 15000)
    const done = (p: Point | null) => {
      clearTimeout(timeout)
      finish(p)
    }
    if (m && (!tg?.isVersionAtLeast || tg.isVersionAtLeast('8.0')))
      m.init(() => (m.isLocationAvailable ? m.getLocation(done) : done(null)))
    else if (navigator.geolocation)
      navigator.geolocation.getCurrentPosition(
        (p) => done(p.coords),
        () => done(null),
        { timeout: 12000 },
      )
    else done(null)
  })
}
export const states: Record<string, [string, string]> = {
  SUBMITTED: ['تم الاستلام', 'Submitted'],
  UNDER_REVIEW: ['قيد المراجعة', 'Under review'],
  NEEDS_INFORMATION: ['بانتظار ردك', 'Reply needed'],
  ACCEPTED: ['مقبول', 'Accepted'],
  IN_PROGRESS: ['قيد العمل', 'In progress'],
  RESOLVED: ['تم الحل', 'Resolved'],
  CLOSED: ['مغلق', 'Closed'],
  REJECTED: ['مرفوض', 'Rejected'],
}
export function category(c: Category | undefined, t: PickText) {
  const names: Record<string, string> = {
    roads: 'Roads',
    water: 'Water',
    waste: 'Waste',
    'street-lighting': 'Street lighting',
  }
  return c ? t(c.name, names[c.slug] || c.name) : '—'
}
export function label(s: string, t: PickText) {
  return states[s] ? t(...states[s]) : s
}
export const date = (s: string, t: PickText) =>
  new Date(s).toLocaleDateString(t('ar-PS', 'en-GB'), {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    timeZone: 'Asia/Hebron',
  })
export function errorText(e: unknown, t: PickText) {
  switch (e instanceof Failure ? e.status : 0) {
    case 401:
    case 403:
      return t(
        'افتح المحادثة الخاصة، أرسل /start ثم افتح بلاغ من جديد.',
        'Send /start in your private bot chat and reopen Balagh.',
      )
    case 409:
      return t(
        'تغيّرت البيانات أو لديك طلب قيد التنفيذ. حدّث وتأكد قبل إعادة المحاولة.',
        'A change or pending request was detected. Refresh before retrying.',
      )
    case 422:
    case 413:
      return t(
        'تعذّر قبول البيانات. تحقق من النص أو الموقع أو حجم الملف.',
        'Check the text, location or file size and retry.',
      )
    case 429:
      return t('انتظر دقيقة وحاول من جديد.', 'Wait a minute and try again.')
    default:
      return t(
        'تعذّر تأكيد العملية. تحقق من الاتصال وحاول مجدداً.',
        'Could not confirm this action. Check your connection and retry.',
      )
  }
}
