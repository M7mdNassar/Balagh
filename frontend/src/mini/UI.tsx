import { useState, useEffect } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  api,
  category,
  label,
  date,
  type PickText,
  type Report,
} from './client'
const lines: Record<string, string> = {
  home: 'M3 10 12 3l9 7v10h-6v-7H9v7H3Z',
  list: 'M8 4H4v17h16V4h-4 M8 2h8v5H8z M8 11h8m-8 5h6',
  help: 'M22 11a10 10 0 1 0-20 0 10 10 0 0 0 20 0 M9 8a3 3 0 1 1 4 3c-1 1-1 1-1 2m0 4h.01',
  chat: 'M5 4h14q3 0 3 3v8q0 3-3 3h-9l-6 4v-4q-2 0-2-3V7q0-3 3-3 M7 10h10m-10 4h6',
  roads: 'M7 3 2 21m15-18 5 18M12 3v3m0 4v4m0 4v3',
  water: 'M12 2Q4 11 4 14a8 8 0 0 0 16 0q0-3-8-12ZM8 14q0 3 3 4',
  waste: 'M3 6h18m-15 0 1 15h10l1-15m-8 4v7m4-7v7M9 6V3h6v3',
  'street-lighting': 'M9 17c0-4-4-4-4-9a7 7 0 0 1 14 0c0 5-4 5-4 9ZM10 21h4',
  pin: 'M12 22S4 15 4 9a8 8 0 0 1 16 0c0 6-8 13-8 13ZM15 9a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  plus: 'M12 4v16M4 12h16',
  check: 'm4 12 5 5L20 6',
  arrow: 'm9 5 7 7-7 7',
  clock: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2',
  mic: 'M9 5a3 3 0 1 1 6 0v7a3 3 0 1 1-6 0ZM5 11a7 7 0 1 0 14 0M12 19v3',
  camera: 'M3 7h4l2-3h6l2 3h4v13H3ZM16 13a4 4 0 1 1-8 0 4 4 0 1 1 8 0',
}
export function Icon({ name }: { name: string }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      className={'ico ' + name}
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d={lines[name] || lines.pin} />
    </svg>
  )
}
export function Town() {
  return (
    <svg aria-hidden="true" viewBox="0 0 186 172" className="town">
      <circle cx="91" cy="98" r="74" fill="#308076" />
      <circle cx="37" cy="54" r="14" fill="#ffcf79" />
      <path fill="#83c5aa" d="M0 105Q33 60 87 88T186 81V172H0Z" />
      <path fill="#479e90" d="M0 85Q60 133 115 100T186 89V172H0Z" />
      <g stroke="#095451" strokeWidth="2.4" strokeLinejoin="round">
        <path fill="#eaf6e2" d="M24 137V89h42v49m51-1V79h38v59" />
        <path
          fill="#ffdfa3"
          d="M16 90l28-18 30 18zm94-11 26-17 26 17zM61 136V100h62v36"
        />
        <path fill="#fbf6df" d="M73 100a19 19 0 0 1 38 0z" />
        <path
          d="M84 136v-16a8 8 0 1 1 16 0v16M35 99v7m14-7v7m-14 9v7m14-7v7m83-31v7m12-7v7m-12 8v7m12-7v7"
          strokeWidth="5"
        />
        <path
          fill="#bfe59c"
          d="M13 141q-15-2-8-17t11-10q19 23-3 27zm149-7q-13 0-7-18t10-16q23 31-3 34z"
        />
        <path fill="#83c5aa" d="M0 132q84 14 186-5v45H0" />
        <path fill="#edf8da" d="m83 136-32 38h90l-41-38" />
      </g>
      <path
        fill="#f8cb73"
        stroke="#07534c"
        strokeWidth="3"
        d="M92 76Q63 50 63 34a29 29 0 1 1 58 0q0 16-29 42Z"
      />
      <circle cx="92" cy="34" r="12" fill="#07534c" />
      <path stroke="#fff" strokeWidth="3" fill="none" d="m86 34 4 4 8-9" />
    </svg>
  )
}
export function Row({
  r,
  t,
  open,
}: {
  r: Report
  t: PickText
  open: (id: string) => void
}) {
  return (
    <button className="row" onClick={() => open(r.id)}>
      <span className="symbol">
        <Icon name={r.slug} />
      </span>
      <span className="grow">
        <b>{category(r, t)}</b>
        <small>
          <bdi>#{r.reference.slice(-6)}</bdi> · {date(r.received_at, t)}
        </small>
      </span>
      <span className={'badge ' + r.status}>{label(r.status, t)}</span>
      <Icon name="arrow" />
    </button>
  )
}
function Photo({ id, t }: { id: string; t: PickText }) {
  const q = useQuery({
    queryKey: ['photo', id],
    queryFn: () => api<Blob>('/photos/' + id),
    gcTime: 0,
  })
  const [src, set] = useState('')
  useEffect(() => {
    if (q.data) {
      const u = URL.createObjectURL(q.data)
      set(u)
      return () => URL.revokeObjectURL(u)
    }
  }, [q.data])
  return src ? (
    <img src={src} alt={t('صورة البلاغ', 'Report photo')} />
  ) : q.isError ? (
    <button onClick={() => q.refetch()}>{t('إعادة', 'Retry')}</button>
  ) : (
    <span className="pulse" />
  )
}
export function Photos({
  ids,
  t,
  remove,
}: {
  ids: string[]
  t: PickText
  remove?: (id: string) => void
}) {
  return (
    <div className="photos">
      {ids.map((id) => (
        <div key={id}>
          <Photo id={id} t={t} />
          {remove && (
            <button
              aria-label={t('حذف الصورة', 'Remove photo')}
              onClick={() => remove(id)}
            >
              ×
            </button>
          )}
        </div>
      ))}
    </div>
  )
}
