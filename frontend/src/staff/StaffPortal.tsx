import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import {
  api, ApiError, message, write,
  type AnalysisList, type Attachment, type Identity, type QueueReport,
  type Report, type Suggestion,
} from './api'
import './staff.css'

const labels: Record<string, string> = {
  ADMIN: 'مسؤول البلدية', HEAD: 'رئيس القسم', EMPLOYEE: 'موظف',
  SUBMITTED: 'جديد', NEEDS_INFORMATION: 'بانتظار معلومات', UNDER_REVIEW: 'قيد المراجعة',
  ACCEPTED: 'مقبول', IN_PROGRESS: 'قيد التنفيذ', RESOLVED: 'تم الحل', CLOSED: 'مغلق',
  REJECTED: 'مرفوض', LOW: 'منخفض', MEDIUM: 'متوسط', HIGH: 'مرتفع', CRITICAL: 'حرج',
  UNKNOWN: 'غير مؤكد', EXACT: 'نقطة موقع', APPROXIMATE: 'تقريبي',
  COMPLETE: 'مكتمل', PARTIAL: 'مكتمل جزئياً', PENDING: 'بانتظار التنفيذ',
  RUNNING: 'قيد التنفيذ', RETRY_PENDING: 'بانتظار إعادة المحاولة', SUCCEEDED: 'ناجح',
  FAILED: 'تعذّر التحليل', CANCELLED: 'ملغى', APPLIED: 'مطبّقة', DISMISSED: 'مستبعدة',
  CATEGORY_CHECK: 'التصنيف', DEPARTMENT: 'القسم المقترح', PRIORITY: 'الأولوية',
  LOCATION: 'الموقع', IMAGE: 'صورة', AUDIO: 'تسجيل', EVIDENCE: 'دليل',
  triage: 'التصنيف', priority: 'الأولوية', location: 'الموقع',
  description: 'وصف البلاغ', category: 'تصنيف المواطن',
}
const label = (key: string | null) => key ? (labels[key] ?? key) : '—'
const date = (value: string) => new Intl.DateTimeFormat('ar-PS', {
  dateStyle: 'medium', timeStyle: 'short',
}).format(new Date(value))

function useResource<T>(path: string, revision = 0) {
  const [data, setData] = useState<T>()
  const [error, setError] = useState<string>()
  useEffect(() => {
    const controller = new AbortController()
    api<T>(path, { signal: controller.signal }).then((value) => {
      setData(value)
      setError(undefined)
    }).catch((failure: unknown) => {
      if (!controller.signal.aborted) setError(message(failure))
    })
    return () => controller.abort()
  }, [path, revision])
  return { data, error }
}

function Login({ onLogin }: { onLogin: (identity: Identity) => void }) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const body = { username: form.get('username'), password: form.get('password') }
    setBusy(true)
    setError('')
    try {
      onLogin(await api<Identity>('/auth/staff/login', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      }))
    } catch (failure) {
      setError(message(failure))
    } finally {
      setBusy(false)
    }
  }

  return <section className="staff-card staff-login">
    <h1>دخول موظفي البلدية</h1>
    <form onSubmit={submit}>
      <label htmlFor="staff-user">اسم المستخدم</label>
      <input id="staff-user" name="username" autoComplete="username" required dir="ltr" />
      <label htmlFor="staff-password">كلمة المرور</label>
      <input id="staff-password" name="password" type="password" autoComplete="current-password" required dir="ltr" />
      {error && <p role="alert" className="staff-error">{error}</p>}
      <button className="staff-primary" disabled={busy}>{busy ? 'جارٍ الدخول…' : 'تسجيل الدخول'}</button>
    </form>
  </section>
}

function Queue({ identity }: { identity: Identity }) {
  const offset = Math.max(0, Math.min(10000, Number(new URLSearchParams(location.search).get('offset')) || 0))
  const { data, error } = useResource<QueueReport[]>(`/staff/reports?offset=${offset}`)
  return <section className="staff-card">
    <h1>قائمة البلاغات</h1>
    {error && <p role="alert" className="staff-error">{error}</p>}
    {!error && !data && <p role="status">جارٍ تحميل البلاغات…</p>}
    {data?.length === 0 && <p>لا توجد بلاغات في هذه الصفحة.</p>}
    {!!data?.length && <div className="staff-table-scroll"><table>
      <thead><tr><th>الرقم المرجعي</th><th>التصنيف</th><th>الحالة</th><th>الأولوية</th><th>تاريخ البلاغ</th></tr></thead>
      <tbody>{data.map((entry) => <tr key={entry.id}>
        <td><a href={`/staff/reports/${entry.id}`} dir="ltr">{entry.reference}</a></td>
        <td>{entry.category}</td>
        <td>{label(entry.status)} {entry.overdue && <span className="staff-warning">متأخر</span>}</td>
        <td>{label(entry.priority)} {entry.priority === 'CRITICAL' && identity.staff.role !== 'EMPLOYEE'
          && <span className="staff-warning">تصعيد</span>}</td>
        <td>{date(entry.received_at)}</td>
      </tr>)}</tbody>
    </table></div>}
    <nav className="staff-actions" aria-label="صفحات البلاغات">
      {offset > 0 && <a href={`/staff?offset=${Math.max(0, offset - 50)}`}>الصفحة السابقة</a>}
      {data?.length === 50 && offset < 10000 && <a href={`/staff?offset=${offset + 50}`}>الصفحة التالية</a>}
    </nav>
  </section>
}

function PrivateMedia({ reportId, attachment }: { reportId: string; attachment: Attachment }) {
  const [url, setUrl] = useState<string>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function load() {
    setBusy(true)
    setError('')
    try {
      const response = await api<{ url: string }>(
        `/reports/${reportId}/media/${attachment.id}/url`,
      )
      setUrl(response.url)
    } catch (failure) {
      setError(message(failure))
    } finally {
      setBusy(false)
    }
  }
  return <li className="staff-media">
    <p>{label(attachment.media_type)}</p>
    {attachment.image_description && <p>وصف آلي: {attachment.image_description}</p>}
    <button type="button" disabled={busy} onClick={load}>{url ? 'تجديد الرابط' : 'عرض المرفق'}</button>
    {url && <a href={url} target="_blank" rel="noreferrer">فتح المرفق في تبويب جديد</a>}
    {error && <p role="alert" className="staff-error">{error}</p>}
  </li>
}

function Review({
  reportId, identity, attachments, onDecision,
}: { reportId: string; identity: Identity; attachments: Attachment[]; onDecision: () => void }) {
  const [revision, setRevision] = useState(0)
  const [version, setVersion] = useState<number>()
  const [reason, setReason] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState('')
  const requestKey = useRef<string | null>(null)
  const base = `/staff/reports/${reportId}`
  const analysis = useResource<AnalysisList>(`${base}/analysis`, revision)
  const latest = analysis.data?.analyses[0]
  const selected = analysis.data?.analyses.find((item) => item.analysis_version === version) ?? latest
  const findings = useResource<Suggestion[]>(
    `${base}/suggestions${selected ? `?version=${selected.analysis_version}` : ''}`, revision,
  )
  const poll = analysis.data?.enabled && (!latest || latest.status === 'PENDING')
  useEffect(() => {
    if (!poll || analysis.error) return
    const timer = setInterval(() => setRevision((current) => current + 1), 4000)
    return () => clearInterval(timer)
  }, [poll, analysis.error])

  async function reanalyze() {
    const key = requestKey.current ?? crypto.randomUUID()
    requestKey.current = key
    setBusy(true)
    setError('')
    setFeedback('')
    try {
      await api(`${base}/reanalyze`, write(identity, {}, { 'Idempotency-Key': key }))
      requestKey.current = null
      setVersion(undefined)
      setRevision((current) => current + 1)
      setFeedback('تمت جدولة إعادة التحليل.')
    } catch (failure) {
      if (failure instanceof ApiError && failure.status < 500) requestKey.current = null
      setError(message(failure))
      setRevision((current) => current + 1)
    } finally {
      setBusy(false)
    }
  }

  async function decide(id: string, action: 'apply' | 'dismiss') {
    setBusy(true)
    setError('')
    setFeedback('')
    try {
      await api(`/staff/suggestions/${id}/${action}`, write(identity, { reason: reason || null }))
      setReason('')
      onDecision()
      setFeedback(action === 'apply' ? 'تم تطبيق التوصية.' : 'تم استبعاد التوصية.')
    } catch (failure) {
      setError(message(failure))
    } finally {
      setRevision((current) => current + 1)
      setBusy(false)
    }
  }

  const items = findings.data?.filter((item) => item.analysis_version === selected?.analysis_version) ?? []
  return <section className="staff-card">
    <div className="staff-heading">
      <h2>التحليل والتوصيات</h2>
      <button type="button" onClick={reanalyze}
        disabled={busy || !analysis.data?.enabled || !latest || latest.status === 'PENDING'}>
        إعادة التحليل
      </button>
    </div>
    {feedback && <p role="status">{feedback}</p>}
    {(error || analysis.error || findings.error) && <p role="alert" className="staff-error">
      {error || analysis.error || findings.error}
    </p>}
    {analysis.data && !analysis.data.enabled && <p>التحليل الآلي معطّل لهذه البلدية.</p>}
    {!analysis.error && !analysis.data && <p role="status">جارٍ تحميل التحليل…</p>}
    {analysis.data?.enabled && !selected && <p role="status">بانتظار التحليل الأول.</p>}
    {selected && <>
      <label htmlFor="analysis-version">نسخة التحليل</label>
      <select id="analysis-version" value={selected.analysis_version}
        onChange={(event) => setVersion(Number(event.target.value))}>
        {analysis.data?.analyses.map((item) => <option key={item.analysis_version} value={item.analysis_version}>
          {item.analysis_version} · {label(item.status)}
        </option>)}
      </select>
      <p role="status">{label(selected.status === 'PENDING' ? selected.job_status : selected.status)}</p>
      {selected.summary_text && <p>{selected.summary_text}</p>}
      <ul className="staff-agents">{selected.agents.map((agent) => <li key={agent.name}>
        {label(agent.name)} · {label(agent.status)} · المحاولات: {agent.attempts}
      </li>)}</ul>
      {items.some((item) => item.can_apply || item.can_dismiss) && <label className="staff-reason">
        سبب القرار (اختياري)
        <textarea value={reason} onChange={(event) => setReason(event.target.value)} maxLength={800} />
      </label>}
      {items.map((item) =>
        <article key={item.id} className="staff-suggestion">
          <div className="staff-heading"><h3>{label(item.suggestion_type)}: {label(item.value_label)}</h3>
            <span>{label(item.status)}</span></div>
          <p>{item.reason}</p>
          <p>عدم اليقين: {label(item.uncertainty)} · الأدلة: {item.evidence.map((ref) =>
            ref.startsWith('image:')
              ? `وصف الصورة ${attachments.findIndex((attachment) => attachment.id === ref.slice(6)) + 1}`
              : label(ref),
          ).join('، ')}</p>
          <p dir="ltr" className="staff-model">{item.provider} · {item.model}</p>
          {item.decided_by && <p>{item.decided_by} · {item.decided_at && date(item.decided_at)}
            {item.decision_reason && ` · ${item.decision_reason}`}</p>}
          <div className="staff-actions">
            {item.can_apply && <button type="button" className="staff-primary" disabled={busy}
              onClick={() => decide(item.id, 'apply')}>تطبيق {label(item.suggestion_type)}</button>}
            {item.can_dismiss && <button type="button" disabled={busy}
              onClick={() => decide(item.id, 'dismiss')}>استبعاد {label(item.suggestion_type)}</button>}
          </div>
        </article>,
      )}
      {selected.status !== 'PENDING' && !items.length && <p>لا توجد توصيات لهذه النسخة.</p>}
    </>}
  </section>
}

function Detail({ reportId, identity }: { reportId: string; identity: Identity }) {
  const [revision, setRevision] = useState(0)
  const { data, error } = useResource<Report>(`/staff/reports/${reportId}`, revision)
  if (error) return <p role="alert" className="staff-error">{error}</p>
  if (!data) return <p role="status">جارٍ تحميل البلاغ…</p>
  return <>
    <section className="staff-card">
      <h1>بلاغ <bdi>{data.reference}</bdi></h1>
      <dl className="staff-facts">
        <div><dt>الحالة الرسمية</dt><dd>{label(data.status)}</dd></div>
        <div><dt>الأولوية الرسمية</dt><dd>{label(data.priority)}</dd></div>
        <div><dt>التصنيف الرسمي</dt><dd>{data.category}</dd></div>
        <div><dt>الموقع</dt><dd>{data.location_text || data.area || (
          data.latitude !== null && data.longitude !== null
            ? <bdi>{data.latitude}, {data.longitude}</bdi> : 'غير مؤكد'
        )}</dd></div>
      </dl>
      <h2>{data.input_method === 'VOICE' ? 'التفريغ الصوتي المؤكد' : 'وصف المواطن'}</h2>
      <p className="staff-original">{data.description}</p>
      {data.attachments.length > 0 && <><h2>المرفقات</h2><ul>{data.attachments.map((attachment) =>
        <PrivateMedia key={attachment.id} reportId={reportId} attachment={attachment} />,
      )}</ul></>}
      {data.history.length > 0 && <><h2>سجل الحالة</h2><ul>{data.history.map((item, index) =>
        <li key={`${item.created_at}-${index}`}>{label(item.new_status)} · {date(item.created_at)}
          {item.reason && ` · ${item.reason}`}</li>,
      )}</ul></>}
      {data.notes.length > 0 && <><h2>ملاحظات داخلية</h2><ul>{data.notes.map((item, index) =>
        <li key={`${item.created_at}-${index}`}>{item.body} · {date(item.created_at)}</li>,
      )}</ul></>}
    </section>
    <Review reportId={reportId} identity={identity} attachments={data.attachments} onDecision={() => setRevision((value) => value + 1)} />
  </>
}

export default function StaffPortal() {
  const [identity, setIdentity] = useState<Identity | null>()
  const [error, setError] = useState('')
  const reportId = /^\/staff\/reports\/([a-fA-F0-9-]{36})\/?$/.exec(location.pathname)?.[1]
  useEffect(() => {
    const controller = new AbortController()
    api<Identity>('/auth/me', { signal: controller.signal }).then(setIdentity).catch((failure: unknown) => {
      if (controller.signal.aborted) return
      if (!(failure instanceof ApiError) || failure.status !== 401) setError(message(failure))
      setIdentity(null)
    })
    return () => controller.abort()
  }, [])

  async function logout() {
    if (!identity) return
    setError('')
    try {
      await api('/auth/logout', write(identity))
      setIdentity(null)
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) setIdentity(null)
      else setError(message(failure))
    }
  }

  return <div className="staff-shell" dir="rtl" lang="ar">
    <header className="staff-header"><a href="/staff">بلاغ · لوحة الموظفين</a>
      {identity && <div className="staff-actions">
        <span>{identity.staff.full_name} · {label(identity.staff.role)}</span>
        <button type="button" onClick={logout}>تسجيل الخروج</button>
      </div>}
    </header>
    <main className="staff-main">
      {error && <p role="alert" className="staff-error">{error}</p>}
      {identity === undefined && <p role="status">جارٍ التحقق من الجلسة…</p>}
      {identity === null && <Login onLogin={(value) => { setError(''); setIdentity(value) }} />}
      {identity && (reportId
        ? <Detail reportId={reportId} identity={identity} />
        : <Queue identity={identity} />)}
    </main>
  </div>
}
