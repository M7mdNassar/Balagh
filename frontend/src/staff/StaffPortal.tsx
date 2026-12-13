import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useLocation, useMatch } from 'react-router'
import Admin from './Admin'
import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import {
  api, ApiError, message, write,
  type AnalysisList, type Attachment, type Identity, type QueueReport,
  type Report, type Suggestion,
} from './api'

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

export function useResource<T>(path: string | null, revision = 0) {
  const client = useQueryClient()
  const previous = useRef(revision)
  const query = useQuery({
    queryKey: ['staff', path],
    queryFn: ({ signal }) => api<T>(path!, { signal }),
    enabled: path !== null,
  })
  useEffect(() => {
    if (previous.current !== revision && path) {
      void client.invalidateQueries({ queryKey: ['staff', path], exact: true })
      previous.current = revision
    }
  }, [client, path, revision])
  return { data: query.data, error: query.error ? message(query.error) : undefined,
    failure: query.error, retry: () => { void query.refetch() } }
}

function useQueueOffset() {
  const { search } = useLocation()
  const value = Number(new URLSearchParams(search).get('offset'))
  return Number.isSafeInteger(value) ? Math.max(0, Math.min(10000, value)) : 0
}

function queueLink(offset: number) {
  return offset ? `/staff?offset=${offset}` : '/staff'
}

function ReadError({ error, failure, retry, onExpired }: {
  error: string; failure: unknown; retry: () => void; onExpired: () => void
}) {
  return <div className="staff-read-error">
    <p role="alert" className="staff-error">{error}</p>
    {failure instanceof ApiError && failure.status === 401
      ? <button type="button" onClick={onExpired}>تسجيل الدخول مجدداً</button>
      : <button type="button" onClick={retry}>إعادة المحاولة</button>}
  </div>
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

function Queue({ identity, onExpired }: { identity: Identity; onExpired: () => void }) {
  const offset = useQueueOffset()
  const { data, error, failure, retry } = useResource<QueueReport[]>(`/staff/reports?offset=${offset}`)
  return <section className="staff-card">
    <h1>قائمة البلاغات</h1>
    <p className="staff-muted">راجع البلاغات الواردة وتابع حالتها.</p>
    {error && <ReadError error={error} failure={failure} retry={retry} onExpired={onExpired} />}
    {!error && !data && <p role="status">جارٍ تحميل البلاغات…</p>}
    {data?.length === 0 && <p>لا توجد بلاغات في هذه الصفحة.</p>}
    {!error && !!data?.length && <div className="staff-table-scroll"><table className="staff-queue" role="table">
      <thead><tr><th>الرقم المرجعي</th><th>التصنيف</th><th>الحالة</th><th>الأولوية</th><th>تاريخ البلاغ</th></tr></thead>
      <tbody>{data.map((entry) => <tr key={entry.id}>
        <td><Link to={`/staff/reports/${entry.id}${offset ? `?offset=${offset}` : ''}`}
          title={entry.reference} aria-label={`البلاغ ${entry.reference}`}>
          <bdi dir="ltr">{entry.reference.length > 20 ? `…${entry.reference.slice(-10)}` : entry.reference}</bdi>
        </Link></td>
        <td><bdi>{entry.category}</bdi></td>
        <td><span className="status-pill" data-status={entry.status}>{label(entry.status)}</span> {entry.overdue && <span className="staff-warning">متأخر</span>}</td>
        <td>{label(entry.priority)} {entry.priority === 'CRITICAL' && identity.staff.role !== 'EMPLOYEE'
          && <span className="staff-warning">تصعيد</span>}</td>
        <td>{date(entry.received_at)}</td>
      </tr>)}</tbody>
    </table></div>}
    <nav className="staff-actions" aria-label="صفحات البلاغات">
      {offset > 0 && <Link to={queueLink(Math.max(0, offset - 50))}>الصفحة السابقة</Link>}
      {data?.length === 50 && offset < 10000 && <Link to={queueLink(offset + 50)}>الصفحة التالية</Link>}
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
    selected ? `${base}/suggestions?version=${selected.analysis_version}` : null, revision,
  )
  const poll = analysis.data?.enabled && (!latest || ['PENDING', 'RUNNING', 'RETRY_PENDING'].includes(latest.job_status))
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

const workflowLabels = {
  review: 'بدء المراجعة', ask_information: 'طلب معلومات من المواطن', accept: 'قبول البلاغ',
  reject: 'رفض البلاغ', start_work: 'بدء العمل', resolve: 'تسجيل الحل', verify: 'التحقق والإغلاق',
  return_to_work: 'إعادة البلاغ إلى التنفيذ', reopen_rejected: 'إعادة البلاغ إلى المراجعة',
  reopen_closed: 'إعادة فتح البلاغ', administrative_close: 'إغلاق إداري',
}
type WorkflowAction = keyof typeof workflowLabels
type WorkflowOptions = {
  citizen_lifecycle?: boolean
  can_add_evidence?: boolean
  pending_reopen?: { id: string; reason: string } | null
  version: number
  actions: WorkflowAction[]
  departments: { id: string; name: string }[]
  employees: { id: string; full_name: string }[]
}

function Workflow({ reportId, identity, onChange, onExpired }: {
  reportId: string; identity: Identity; onChange: () => void; onExpired: () => void
}) {
  const base = `/staff/reports/${reportId}`
  const { data, error, failure, retry } = useResource<WorkflowOptions>(`${base}/workflow`)
  const [action, setAction] = useState<WorkflowAction | ''>('')
  const [saving, setSaving] = useState(false)
  const [notice, setNotice] = useState('')
  const [saveError, setSaveError] = useState('')
  const selected = data?.actions.includes(action as WorkflowAction) ? action : ''

  async function submit(event: FormEvent<HTMLFormElement>, assignment: boolean) {
    event.preventDefault()
    if (!data || saving || (!assignment && !selected)) return
    const formNode = event.currentTarget
    const form = new FormData(formNode)
    const reason = String(form.get('reason') ?? '').trim() || null
    const values = assignment
      ? { employee_id: form.get('employee'), reason }
      : { action: selected, reason, department_id: form.get('department') || null,
          public_summary: form.get('public_summary') || null }
    setSaving(true)
    setNotice('')
    setSaveError('')
    try {
      await api(`${base}/${assignment ? 'assignments' : 'transitions'}`,
        write(identity, { ...values, version: data.version }))
      formNode.reset()
      setAction('')
      setNotice(assignment ? 'تم حفظ الإسناد.' : 'تم حفظ حالة البلاغ.')
      retry()
      onChange()
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setSaveError(message(failure))
      if (failure instanceof ApiError && failure.status === 409) {
        retry()
        onChange()
      }
    } finally {
      setSaving(false)
    }
  }

  async function extra(event: FormEvent<HTMLFormElement>, type: 'reopen' | 'evidence') {
    event.preventDefault()
    if (!data || saving) return
    const form = new FormData(event.currentTarget)
    setSaving(true)
    setNotice('')
    setSaveError('')
    try {
      if (type === 'reopen' && data.pending_reopen) {
        await api(`${base}/reopen/${data.pending_reopen.id}`, write(identity, {
          version: data.version, reason: form.get('reason'), approve: form.get('decision') === 'approve',
        }))
      } else {
        const file = form.get('file')
        if (!(file instanceof File) || !file.size || file.size > 5 * 1024 * 1024) {
          setSaveError('اختر صورة لا تتجاوز ٥ ميغابايت.')
          return
        }
        await api(`${base}/evidence/${form.get('position')}`, {
          method: 'POST', headers: { 'X-CSRF-Token': identity.csrf_token }, body: file,
        })
      }
      setNotice('تم الحفظ.')
      retry()
      onChange()
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setSaveError(message(failure))
    } finally {
      setSaving(false)
    }
  }

  return <section className="staff-card">
    <h2>إجراءات البلاغ</h2>
    {error && <ReadError error={error} failure={failure} retry={retry} onExpired={onExpired} />}
    {!error && !data && <p role="status">جارٍ تحميل الإجراءات…</p>}
    {notice && <p role="status">{notice}</p>}
    {saveError && <p role="alert" className="staff-error">{saveError}</p>}
    {!error && data?.actions.length ? <form className="staff-reason" onSubmit={(event) => { void submit(event, false) }}>
      <label htmlFor="workflow-action">الإجراء</label>
      <select id="workflow-action" value={selected}
        onChange={(event) => setAction(event.target.value as WorkflowAction | '')} required>
        <option value="">اختر إجراءً</option>
        {data.actions.map((option) => <option key={option} value={option}>{workflowLabels[option]}</option>)}
      </select>
      {selected === 'accept' && <label>القسم المسؤول
        <select name="department" required defaultValue="">
          <option value="">اختر القسم</option>
          {data.departments.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
        </select>
      </label>}
      {selected && <label key={selected}>
        {selected === 'ask_information' || selected === 'reject' ? 'الرسالة التي ستصل إلى المواطن' : 'الملاحظة أو سبب الإجراء'}
        <textarea name="reason" maxLength={600} required={!['review', 'accept', 'start_work'].includes(selected)} />
      </label>}
      {selected === 'verify' && data.citizen_lifecycle && <label>ملخص الحل الذي سيظهر للمواطن
        <textarea name="public_summary" required maxLength={600} />
      </label>}
      <button className="staff-primary" disabled={saving || !selected}>حفظ الإجراء</button>
    </form> : null}
    {!error && data?.employees.length ? <form className="staff-reason" onSubmit={(event) => { void submit(event, true) }}>
      <label htmlFor="workflow-employee">الموظف المسؤول</label>
      <select id="workflow-employee" name="employee" required defaultValue="">
        <option value="">اختر موظفاً</option>
        {data.employees.map((entry) => <option key={entry.id} value={entry.id}>{entry.full_name}</option>)}
      </select>
      <label>سبب إعادة الإسناد<textarea name="reason" maxLength={600} /></label>
      <button disabled={saving}>حفظ الإسناد</button>
    </form> : null}
    {!error && data?.can_add_evidence && <form className="staff-reason" onSubmit={(e) => { void extra(e,'evidence') }}>
      <h3>توثيق العمل</h3>
      <label>مرحلة التوثيق<select name="position">
        <option value="before">قبل التنفيذ</option><option value="after">بعد التنفيذ</option>
      </select></label>
      <label>صورة التوثيق<input name="file" type="file" accept="image/jpeg,image/png,image/webp" required /></label>
      <button disabled={saving}>إرفاق الصورة</button>
    </form>}
    {!error && data?.pending_reopen && <form className="staff-reason" onSubmit={(e) => { void extra(e,'reopen') }}>
      <h3>طلب المواطن إعادة الفتح</h3><p>{data.pending_reopen.reason}</p>
      <label>القرار<select name="decision"><option value="approve">الموافقة</option><option value="decline">الرفض</option></select></label>
      <label>سبب القرار الداخلي<textarea name="reason" required maxLength={600} /></label>
      <button disabled={saving}>حفظ القرار</button>
    </form>}
    {!error && data && data.actions.length === 0 && data.employees.length === 0
      && !data.pending_reopen && !data.can_add_evidence && <p>لا توجد إجراءات متاحة.</p>}
  </section>
}

function Detail({ reportId, identity, onExpired }: {
  reportId: string; identity: Identity; onExpired: () => void
}) {
  const [copyStatus, setCopyStatus] = useState('')
  const { data, error, failure, retry } = useResource<Report>(`/staff/reports/${reportId}`)
  const offset = useQueueOffset()
  const queryClient = useQueryClient()
  function changed() {
    retry()
    void queryClient.invalidateQueries({
      predicate: ({ queryKey }) => queryKey[0] === 'staff' &&
        typeof queryKey[1] === 'string' && queryKey[1].startsWith('/staff/reports?'),
    })
  }
  const back = <Link to={queueLink(offset)}>العودة إلى قائمة البلاغات</Link>
  if (error || !data) return <section className="staff-card">
    {back}
    <h1>تفاصيل البلاغ</h1>
    {error ? <ReadError error={error} failure={failure} retry={retry} onExpired={onExpired} />
      : <p role="status">جارٍ تحميل البلاغ…</p>}
  </section>
  async function copyReference(reference: string) {
    try {
      await navigator.clipboard.writeText(reference)
      setCopyStatus('تم نسخ الرقم المرجعي.')
    } catch {
      setCopyStatus('تعذّر النسخ التلقائي. حدّد الرقم المرجعي لنسخه.')
    }
  }
  return <>
    <section className="staff-card">
      {back}
      <h1>تفاصيل البلاغ</h1>
      <div className="staff-actions staff-reference">
        <bdi dir="ltr">{data.reference}</bdi>
        <button type="button" onClick={() => { void copyReference(data.reference) }}>نسخ الرقم المرجعي</button>
        {copyStatus && <span role="status">{copyStatus}</span>}
      </div>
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
    {data.workflow_enabled && <Workflow reportId={reportId} identity={identity} onExpired={onExpired}
      onChange={changed} />}
    <Review reportId={reportId} identity={identity} attachments={data.attachments} onDecision={changed} />
  </>
}

export default function StaffPortal() {
  const [identity, setIdentity] = useState<Identity | null>()
  const [error, setError] = useState('')
  const client = useQueryClient()
  const reportId = useMatch('/staff/reports/:reportId')?.params.reportId
  const admin = useMatch('/staff/admin')
  function expire() {
    void client.cancelQueries({ queryKey: ['staff'] })
    client.removeQueries({ queryKey: ['staff'] })
    setIdentity(null)
  }
  useEffect(() => {
    window.addEventListener('staff-expired', expire)
    const controller = new AbortController()
    api<Identity>('/auth/me', { signal: controller.signal }).then(setIdentity).catch((failure: unknown) => {
      if (controller.signal.aborted) return
      if (!(failure instanceof ApiError) || failure.status !== 401) setError(message(failure))
      setIdentity(null)
    })
    return () => { controller.abort(); window.removeEventListener('staff-expired', expire) }
  }, [])

  async function logout() {
    if (!identity) return
    setError('')
    try {
      await api('/auth/logout', write(identity))
      expire()
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) expire()
      else setError(message(failure))
    }
  }

  return <div className="staff-shell" dir="rtl" lang="ar">
    <header className="staff-header"><Link to="/staff" className="brand">بلاغ <small>لوحة الموظفين</small></Link>
      {identity && <div className="staff-actions">
        <span>{identity.staff.full_name} · {label(identity.staff.role)}</span>
        <button type="button" onClick={logout}>تسجيل الخروج</button>
      </div>}
    </header>
    <div className={identity ? 'staff-layout' : 'staff-layout staff-layout-login'}>
      {identity && <nav className="staff-nav" aria-label="تنقل الموظفين">
        <Link to="/staff" aria-current={!admin ? 'page' : undefined}>البلاغات</Link>
        {identity.administration_enabled && <Link to="/staff/admin" aria-current={admin ? 'page' : undefined}>إدارة البلدية</Link>}
      </nav>}
      <main className="staff-main">
        {error && <p role="alert" className="staff-error">{error}</p>}
        {identity === undefined && <p role="status">جارٍ التحقق من الجلسة…</p>}
        {identity === null && <Login onLogin={(value) => { setError(''); setIdentity(value) }} />}
        {identity && (reportId
          ? <Detail key={reportId} reportId={reportId} identity={identity} onExpired={expire} />
          : admin && identity.administration_enabled
            ? <Admin identity={identity} onExpired={expire} />
            : <Queue identity={identity} onExpired={expire} />)}
      </main>
    </div>
  </div>
}
