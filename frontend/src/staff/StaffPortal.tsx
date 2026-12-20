import { t, pick, useLanguage, locale, LanguageSwitch, catalogName, direction } from '../i18n'
import { createPortal } from 'react-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useLocation, useMatch } from 'react-router'
import { ReportMap } from '../ReportMap'
import { affectedByReportChange, type ReportChange } from './reportRefresh'
import { csvCell } from './csv'
import { PageBoundary, Progress } from '../Progress'
import Gallery from './Gallery'
import Guidance from './Guidance'
import { lazy, useCallback, useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import {
  api,
  ApiError,
  message,
  write,
  type AnalysisList,
  type Identity,
  type QueueReport,
  type Report,
  type Suggestion,
} from './api'

const Analytics = lazy(() => import('./Analytics'))
const Library = lazy(() => import('./Library'))
const Admin = lazy(() => import('./Admin'))

const labels = (): Record<string, string> => ({
  ADMIN: t('مسؤول البلدية'),
  HEAD: t('رئيس القسم'),
  EMPLOYEE: t('موظف'),
  SUBMITTED: t('جديد'),
  NEEDS_INFORMATION: t('بانتظار معلومات'),
  UNDER_REVIEW: t('قيد المراجعة'),
  ACCEPTED: t('مقبول'),
  IN_PROGRESS: t('قيد التنفيذ'),
  RESOLVED: t('تم الحل'),
  CLOSED: t('مغلق'),
  REJECTED: t('مرفوض'),
  LOW: t('منخفض'),
  MEDIUM: t('متوسط'),
  HIGH: t('مرتفع'),
  CRITICAL: t('حرج'),
  UNKNOWN: t('غير مؤكد'),
  EXACT: t('نقطة موقع'),
  APPROXIMATE: t('تقريبي'),
  COMPLETE: t('مكتمل'),
  PARTIAL: t('مكتمل جزئياً'),
  PENDING: t('بانتظار التنفيذ'),
  RUNNING: t('قيد التنفيذ'),
  RETRY_PENDING: t('بانتظار إعادة المحاولة'),
  SUCCEEDED: t('ناجح'),
  FAILED: t('تعذّر التحليل'),
  CANCELLED: t('ملغى'),
  APPLIED: t('مطبّقة'),
  DISMISSED: t('مستبعدة'),
  CATEGORY_CHECK: t('التصنيف'),
  DEPARTMENT: t('القسم المقترح'),
  PRIORITY: t('الأولوية'),
  LOCATION: t('الموقع'),
  IMAGE: t('صورة'),
  AUDIO: t('تسجيل'),
  EVIDENCE: t('دليل'),
  triage: t('التصنيف'),
  priority: t('الأولوية'),
  location: t('الموقع'),
  description: t('وصف البلاغ'),
  category: t('تصنيف المواطن'),
})
const label = (key: string | null) => (key ? (labels()[key] ?? key) : '—')
const date = (value: string) =>
  new Intl.DateTimeFormat(locale(), {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(new Date(value))

function useResource<T>(path: string | null) {
  const query = useQuery({
    queryKey: ['staff', path],
    queryFn: ({ signal }) => api<T>(path!, { signal }),
    enabled: path !== null,
    staleTime: path?.startsWith('/staff/reports?') || path?.endsWith('/overview') ? 30000 : 15000,
  })
  return {
    fetching: query.isFetching,
    refetch: query.refetch,
    data: query.error ? undefined : query.data,
    error: query.error ? message(query.error) : undefined,
    failure: query.error,
    retry: () => {
      void query.refetch()
    },
  }
}

function useQueueOffset() {
  const { search } = useLocation()
  const value = Number(new URLSearchParams(search).get('offset'))
  return Number.isSafeInteger(value) ? Math.max(0, Math.min(10000, value)) : 0
}

function queueLink(offset: number) {
  const params = new URLSearchParams(location.search)
  if (offset) params.set('offset', String(offset))
  else params.delete('offset')
  return '/staff' + (params.size ? '?' + params : '')
}

function ReadError({
  error,
  failure,
  retry,
  onExpired,
}: {
  error: string
  failure: unknown
  retry: () => void
  onExpired: () => void
}) {
  return (
    <div className="staff-read-error">
      <p role="alert" className="staff-error">
        {error}
      </p>
      {failure instanceof ApiError && failure.status === 401 ? (
        <button type="button" onClick={onExpired}>
          {t('تسجيل الدخول مجدداً')}
        </button>
      ) : (
        <button type="button" onClick={retry}>
          {t('إعادة المحاولة')}
        </button>
      )}
    </div>
  )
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
      onLogin(
        await api<Identity>('/auth/staff/login', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        }),
      )
    } catch (failure) {
      setError(message(failure))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="staff-card staff-login">
      <h1>{t('دخول موظفي البلدية')}</h1>
      <form onSubmit={submit}>
        <label htmlFor="staff-user">{t('اسم المستخدم')}</label>
        <input id="staff-user" name="username" autoComplete="username" required dir="ltr" />
        <label htmlFor="staff-password">{t('كلمة المرور')}</label>
        <input
          id="staff-password"
          name="password"
          type="password"
          autoComplete="current-password"
          required
          dir="ltr"
        />
        {error && (
          <p role="alert" className="staff-error">
            {error}
          </p>
        )}
        <button className="staff-primary" disabled={busy} aria-busy={busy}>
          {busy ? t('جارٍ الدخول…') : t('تسجيل الدخول')}
        </button>
      </form>
    </section>
  )
}

function views() {
  return {
    all: pick('الكل', 'All'),
    overdue: t('متأخر'),
    verification: pick('للتحقق', 'Verification'),
    critical: t('حرج'),
    unassigned: pick('بانتظار الإسناد', 'Unassigned'),
  }
}

function Overview() {
  const { data, error, retry } = useResource<{
    open: number
    overdue: number
    critical: number
    unassigned: number
    verification: number
    alerts: QueueReport[] | null
  }>('/staff/reports/overview')
  return (
    <section className="staff-card">
      <h1>{pick('نظرة عامة', 'Work overview')}</h1>
      {error ? (
        <button onClick={retry}>
          {error} · {t('إعادة المحاولة')}
        </button>
      ) : !data ? (
        <Progress>
          {pick('تحميل نظرة عامة…', 'Loading overview…')}
        </Progress>
      ) : (
        <>
          <div className="overview-metrics">
            {(['open', 'overdue', 'critical', 'verification', 'unassigned'] as const).map((k) => (
              <Link key={k} to={'/staff?view=' + k}>
                <strong>{data[k].toLocaleString(locale())}</strong>
                {k === 'open' ? pick('مفتوحة', 'Open') : views()[k]}
              </Link>
            ))}
          </div>
          <h2>{pick('تحتاج انتباهك', 'Needs your attention')}</h2>
          <ul className="tracking-list">
            {data.alerts?.map((a) => (
              <li key={a.id}>
                <Link to={'/staff/reports/' + a.id}>
                  <bdi>{a.reference}</bdi>
                  <span>
                    {label(a.status)} · {label(a.priority)} {a.overdue && t('متأخر')}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
          {!data.alerts?.length && <p>{pick('لا تنبيهات حالياً', 'No alerts right now')}</p>}
        </>
      )}
    </section>
  )
}

function Exports({ path }: { path: string }) {
  const [busy, setBusy] = useState(false)
  const [error, fail] = useState('')
  async function download() {
    setBusy(true)
    fail('')
    try {
      const rows = await api<
        Pick<QueueReport, 'reference' | 'status' | 'priority' | 'category' | 'received_at' | 'overdue'>[]
      >('/staff/reports/export?' + path)
      const values = [
        [
          t('الرقم المرجعي'),
          t('الحالة'),
          pick('التصنيف', 'Category'),
          pick('الأولوية', 'Priority'),
          pick('الاستلام', 'Received'),
          t('متأخر'),
        ],
        ...rows.map((r) => [
          r.reference,
          label(r.status),
          catalogName(r.category),
          label(r.priority),
          r.received_at,
          r.overdue ? pick('نعم', 'Yes') : pick('لا', 'No'),
        ]),
      ]
      const link = document.createElement('a')
      link.href = URL.createObjectURL(
        new Blob(['\uFEFF' + values.map((row) => row.map(csvCell).join(',')).join('\r\n')], {
          type: 'text/csv;charset=utf-8',
        }),
      )
      link.download = 'balagh-reports.csv'
      link.click()
      setTimeout(() => URL.revokeObjectURL(link.href), 1000)
    } catch (e) {
      fail(
        e instanceof ApiError && e.status === 422
          ? pick('قلّل النتائج إلى ألف بلاغ أو أقل', 'Narrow results to 1,000 reports or fewer')
          : message(e),
      )
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <button disabled={busy} aria-busy={busy} onClick={download}>
        {pick('تنزيل النتائج المصفاة', 'Download filtered results')} · CSV
      </button>
      {error && <p role="alert">{error}</p>}
    </>
  )
}

function PrintSummary({ id }: { id: string }) {
  const [printing, setPrinting] = useState(false)
  const [summary, setSummary] = useState<Report>()
  const [error, fail] = useState('')
  useEffect(() => {
    if (!summary) return
    const prior = document.title
    document.title = summary.reference
    const reset = () => setSummary(undefined)
    window.addEventListener('afterprint', reset)
    try {
      window.print()
    } catch {
      reset()
      fail(pick('تعذّرت الطباعة', 'Printing unavailable'))
    }
    return () => {
      document.title = prior
      window.removeEventListener('afterprint', reset)
    }
  }, [summary])
  return (
    <>
      <button
        disabled={printing}
        aria-busy={printing}
        onClick={async () => {
          setPrinting(true)
          fail('')
          try {
            setSummary(await api<Report>('/staff/reports/' + id))
          } catch (e) {
            fail(message(e))
          } finally {
            setPrinting(false)
          }
        }}
      >
        {pick('طباعة أو حفظ بصيغة PDF', 'Print or save as PDF')}
      </button>
      {error && <span role="alert">{error}</span>}
      {summary &&
        createPortal(
          <article className="print-summary" dir={direction()}>
            <h1>{pick('بلاغ · ملخص البلاغ', 'Balagh · Report summary')}</h1>
            <p>
              <bdi dir="ltr">{summary.reference}</bdi> · {date(summary.received_at)}
            </p>
            <p>
              {t('التصنيف الرسمي')} · {catalogName(summary.category)}
            </p>
            <p>
              {t('الحالة الرسمية')} · {label(summary.status)}
            </p>
            <p>
              {t('الأولوية الرسمية')} · {label(summary.priority)}
            </p>
            <p>
              {pick('القسم', 'Department')} · {summary.assignment?.department ?? '—'}
            </p>
            <h2>{pick('سجل الحالات', 'Status history')}</h2>
            <ol>
              {summary.history.map((event, i) => (
                <li key={i}>
                  {date(event.created_at)} · {label(event.new_status)}
                </li>
              ))}
            </ol>
          </article>,
          document.body,
        )}
    </>
  )
}

function Queue({ identity, onExpired }: { identity: Identity; onExpired: () => void }) {
  const offset = useQueueOffset()
  const location = useLocation()
  const params = new URLSearchParams(location.search)
  const navigate = useNavigate()
  const { data, error, failure, retry } = useResource<QueueReport[]>(
    '/staff/reports?' + (params.toString() || 'offset=0'),
  )
  return (
    <section className="staff-card report-list">
      <div className="staff-heading">
        <h1>{t('قائمة البلاغات')}</h1>
        {data && <Exports path={params.toString()} />}
      </div>
      <p className="staff-muted">{t('راجع البلاغات الواردة وتابع حالتها.')}</p>
      {params.get('view') === 'priority_review' && (
        <p className="scope-note">{pick(
          'بلاغات مفتوحة اقترح التحليل رفع أولويتها إلى مرتفعة أو حرجة. يبقى القرار للمسؤول.',
          'Open reports flagged for a possible increase to High or Critical. A supervisor must decide.',
        )}</p>
      )}
      {params.get('start') && (
        <p className="scope-note">
          <bdi>
            {params.get('start')} – {params.get('end')}
          </bdi>{' '}
          · {pick('نتائج ضمن نطاق الإحصاءات', 'Filtered analytics results')}
        </p>
      )}
      <form
        key={'filters:' + location.search}
        className="filters"
        onSubmit={(e) => {
          e.preventDefault()
          const values = new URLSearchParams()
          new FormData(e.currentTarget).forEach((v, k) => {
            if (v) values.set(k, String(v))
          })
          navigate('/staff?' + values.toString())
        }}
      >
        {['start', 'end', 'category', 'department'].map((key) =>
          params.has(key) ? <input type="hidden" key={key} name={key} value={params.get(key) ?? ''} /> : null,
        )}
        <label>
          {pick('بحث في البلاغات', 'Search reports')}
          <input
            type="search"
            dir="auto"
            name="q"
            maxLength={80}
            placeholder={pick('مرجع أو تصنيف', 'Reference or category')}
            defaultValue={params.get('q') || ''}
          />
        </label>
        <label>
          {t('الحالة')}
          <select name="state" defaultValue={params.get('state') || ''}>
            <option value="">{pick('كل الحالات', 'All statuses')}</option>
            {[
              'SUBMITTED',
              'NEEDS_INFORMATION',
              'UNDER_REVIEW',
              'ACCEPTED',
              'REJECTED',
              'IN_PROGRESS',
              'RESOLVED',
              'CLOSED',
            ].map((s) => (
              <option key={s} value={s}>
                {label(s)}
              </option>
            ))}
          </select>
        </label>
        <label>
          {pick('عرض', 'View')}
          <select name="view" defaultValue={params.get('view') || 'all'}>
            {identity.staff.role !== 'EMPLOYEE' && (
              <option value="priority_review">{pick('أولوية مقترحة للمراجعة', 'Review priority flags')}</option>
            )}
            {Object.entries({ ...views(), open: pick('مفتوحة', 'Open') }).map(([key, value]) => (
              <option key={key} value={key}>
                {value}
              </option>
            ))}
          </select>
        </label>
        <label>
          {pick('الترتيب', 'Order')}
          <select name="order" defaultValue={params.get('order') || 'new'}>
            <option value="new">{pick('الأحدث', 'Newest')}</option>
            <option value="old">{pick('الأقدم', 'Oldest')}</option>
          </select>
        </label>
        <div className="staff-actions">
          <button className="staff-primary">{pick('بحث', 'Search')}</button>
          <Link to="/staff">{pick('مسح', 'Clear')}</Link>
        </div>
      </form>
      {error && <ReadError error={error} failure={failure} retry={retry} onExpired={onExpired} />}
      {!error && !data && <Progress>{t('جارٍ تحميل البلاغات…')}</Progress>}
      {data?.length === 0 && <p>{t('لا توجد بلاغات في هذه الصفحة.')}</p>}
      {!error && !!data?.length && (
        <ReportMap key={'map:' + location.search} reports={data} search={location.search} />
      )}
      {!error && !!data?.length && (
        <div className="staff-table-scroll">
          <table className="staff-queue" role="table">
            <thead>
              <tr>
                <th>{t('الرقم المرجعي')}</th>
                <th>{t('التصنيف')}</th>
                <th>{t('الحالة')}</th>
                <th>{t('الأولوية')}</th>
                <th>{t('تاريخ البلاغ')}</th>
              </tr>
            </thead>
            <tbody>
              {data.map((entry) => (
                <tr key={entry.id}>
                  <td>
                    <Link
                      to={`/staff/reports/${entry.id}${location.search}`}
                      title={entry.reference}
                      aria-label={`${pick('البلاغ', 'Report')} ${entry.reference}`}
                    >
                      <bdi dir="ltr">
                        {entry.reference.length > 20 ? `…${entry.reference.slice(-10)}` : entry.reference}
                      </bdi>
                    </Link>
                  </td>
                  <td>
                    <bdi>{catalogName(entry.category)}</bdi>
                  </td>
                  <td>
                    <span className="status-pill" data-status={entry.status}>
                      {label(entry.status)}
                    </span>{' '}
                    {entry.overdue && <span className="staff-warning">{t('متأخر')}</span>}
                  </td>
                  <td>
                    {label(entry.priority)}{' '}
                    {entry.suggested_priority && (
                      <Link className="review-flag" to={`/staff/reports/${entry.id}${location.search}#analysis-review`}>
                        {pick('اقتراح للمراجعة', 'Review suggestion')} · {label(entry.suggested_priority)}
                      </Link>
                    )}
                    {entry.priority === 'CRITICAL' && identity.staff.role !== 'EMPLOYEE' && (
                      <span className="staff-warning">{t('تصعيد')}</span>
                    )}
                  </td>
                  <td>{date(entry.received_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <nav className="staff-actions" aria-label={t('صفحات البلاغات')}>
        {offset > 0 && <Link to={queueLink(Math.max(0, offset - 50))}>{t('الصفحة السابقة')}</Link>}
        {data?.length === 50 && offset < 10000 && (
          <Link to={queueLink(offset + 50)}>{t('الصفحة التالية')}</Link>
        )}
      </nav>
    </section>
  )
}

function proposalValue(item: Suggestion) {
  return item.suggestion_type === 'CATEGORY_CHECK' ? catalogName(item.value_label) : label(item.value_label)
}

function comparison(report: Report, item: Suggestion) {
  if (item.suggestion_type === 'LOCATION') return report.location_text || report.area || label(report.location_confidence || 'UNKNOWN')
  if (item.suggestion_type === 'PRIORITY')
    return report.priority ? label(report.priority) : pick('لم تُحدّد', 'Unset')
  if (item.suggestion_type === 'CATEGORY_CHECK') return catalogName(report.category)
  if (item.suggestion_type === 'DEPARTMENT') return report.assignment?.department || pick('غير مسند', 'Unassigned')
  return null
}

function ReviewNext({ item, report, workflow }: {
  item: Suggestion
  report: Report
  workflow?: WorkflowOptions
}) {
  if (item.status === 'APPLIED') return null
  const ask = workflow?.actions.includes('ask_information')
  const dismissed = item.status === 'DISMISSED'
  switch (item.suggestion_type) {
    case 'LOCATION':
      return <div className="review-next">
        <p>{dismissed
          ? pick('استُبعد الفحص فقط. لم يتغيّر موقع المواطن ولم تُرسل له رسالة.', 'Check dismissed. The reported location is unchanged. No message was sent.')
          : pick('إن كان الموقع صحيحاً فلا يلزم إجراء. الاستبعاد لا يغيّر الموقع ولا يرسل رسالة.', 'If the location is correct, no action is needed. Dismissing keeps it and sends no message.')}</p>
        {!item.evidence.includes('location') && <a href="#reported-location">{pick('راجع الموقع المسجّل', 'Check the reported location')}</a>}
        {ask ? <p>
          {pick('الموقع غير واضح؟ اختر ', 'Unclear or incorrect? Choose ')}
          <a href="#workflow-action">{t('طلب معلومات من المواطن')}</a>
          {pick(' واطلب نقطة موقع جديدة ثم احفظ الإجراء.', ' and ask for a new map pin. Save the action to send your request.')}
        </p> : report.status === 'NEEDS_INFORMATION' && workflow && <p>
          {pick('البلاغ بانتظار معلومات. راجع آخر طلب في سجل الحالة.', 'Waiting for information. Check the last request in the status history.')}
        </p>}
      </div>
    case 'PRIORITY':
      return <div className="review-next">
        {dismissed
          ? pick('لم يغيّر الاستبعاد الأولوية الرسمية.', 'Dismissal did not change the official priority.')
          : pick('استبعاد الاقتراح يبقي الأولوية الرسمية كما هي.', 'Dismissing keeps the current official priority.')}
        {workflow?.can_set_priority && <> <a href="#manual-priority">
          {pick('تحديد الأولوية يدوياً', 'Set priority manually')}
        </a></>}
      </div>
    case 'DEPARTMENT':
      return <div className="review-next">
        {pick('اقتراح القسم لا يسند البلاغ. راجع التصنيف أولاً.', 'Check the category first. This suggestion does not assign the report.')}
        {workflow?.actions.includes('accept') && <> <a href="#workflow-action">
          {pick('اختر القسم عند قبول البلاغ', 'Choose the department when accepting the report')}
        </a></>}
        {!!workflow?.employees.length && <> <a href="#workflow-employee">{t('الموظف المسؤول')}</a></>}
      </div>
    case 'CATEGORY_CHECK':
      return <p className="review-next">{dismissed
        ? pick('بقي التصنيف الرسمي كما هو عند الاستبعاد.', 'Dismissing left the official category unchanged.')
        : pick('التصنيف يحدّد الأقسام المتاحة عند القبول. الاستبعاد لا يغيّره.', 'The category determines which teams can take the report. Dismissing keeps the category.')}</p>
    default:
      return null
  }
}

function Review({
  reportId,
  identity,
  report,
  workflow,
  onDecision,
}: {
  reportId: string
  identity: Identity
  report: Report
  workflow?: WorkflowOptions
  onDecision: (action: 'apply' | 'dismiss' | 'reanalyze' | 'conflict') => void
}) {
  const { attachments } = report
  const { hash } = useLocation()
  useEffect(() => {
    if (hash === '#analysis-review') document.getElementById('analysis-review')?.focus()
  }, [hash, reportId])
  const [version, setVersion] = useState<number>()
  const [reasons, setReasons] = useState<Record<string, string>>({})
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const actionPending = useRef(false)
  const [feedback, setFeedback] = useState('')
  const requestKey = useRef<string | null>(null)
  const base = `/staff/reports/${reportId}`
  const analysis = useResource<AnalysisList>(`${base}/analysis`)
  // A failed refresh can leave an earlier authorized result in the query cache.
  const analyses = analysis.error ? undefined : analysis.data?.analyses
  const latest = analyses?.[0]
  const selected = analyses?.find((item) => item.analysis_version === version) ?? latest
  const cache = useQueryClient()
  const awaitingImages = useRef<string | null>(null)
  useEffect(() => {
    const key = base + '/' + latest?.analysis_version
    if (latest?.status === 'PENDING' && attachments.some((a) => a.media_type === 'IMAGE' && !a.image_description)) {
      awaitingImages.current = key
    } else if (latest && latest.status !== 'PENDING' && awaitingImages.current === key) {
      // Captions live on report detail. Keep the existing image URLs and reload metadata once.
      awaitingImages.current = null
      void cache.invalidateQueries({ queryKey: ['staff', base], exact: true })
    }
  }, [attachments, base, cache, latest])
  const findings = useResource<Suggestion[]>(
    selected && selected.status !== 'PENDING' ? `${base}/suggestions?version=${selected.analysis_version}` : null,
  )
  const availability = analysis.data?.availability
  const notices: Record<string, string> = {
    historical: pick('هذا البلاغ سابق لتاريخ تفعيل التحليل.', 'This report predates analysis activation.'),
    runtime_disabled: pick('التحليل غير مفعّل حالياً.', 'Analysis is currently off.'),
    unconfigured: pick('إعداد التحليل غير مكتمل.', 'Analysis setup is incomplete.'),
    municipal_pause: pick('أوقفت البلدية التحليل مؤقتاً.', 'Analysis paused by the municipality.'),
    worker_unavailable: pick(
      'قد تتأخر النتيجة. طلب التحليل محفوظ.',
      'Results may be delayed. Your analysis request is saved.',
    ),
    monthly_limit: pick('استُنفدت حصة المعالجة الشهرية.', 'Monthly processing allowance reached.'),
    no_job: pick('لم يُطلب تحليل هذا البلاغ.', 'No analysis has been requested for this report.'),
  }
  const poll =
    availability === 'available' &&
    latest &&
    ['PENDING', 'RUNNING', 'RETRY_PENDING'].includes(latest.job_status)
  const [pausedVersion, pause] = useState<number>()
  const refresh = analysis.refetch
  const versionToPoll = poll ? latest.analysis_version : undefined
  useEffect(() => {
    if (versionToPoll === undefined) return
    // A slow response must finish, even when another tick falls due.
    const timer = setInterval(() => {
      if (!document.hidden) void refresh({ cancelRefetch: false })
    }, 4000)
    const timeout = setTimeout(() => {
      clearInterval(timer)
      pause(versionToPoll)
    }, 180000)
    return () => {
      clearInterval(timer)
      clearTimeout(timeout)
    }
  }, [refresh, versionToPoll])

  async function reanalyze() {
    if (actionPending.current) return
    actionPending.current = true
    const key = requestKey.current ?? crypto.randomUUID()
    requestKey.current = key
    setBusy(true)
    setError('')
    setFeedback('')
    try {
      await api(`${base}/reanalyze`, write(identity, {}, { 'Idempotency-Key': key }))
      requestKey.current = null
      setReasons({})
      onDecision('reanalyze')
      setVersion(undefined)
      setFeedback(t('تمت جدولة إعادة التحليل.'))
    } catch (failure) {
      if (failure instanceof ApiError && failure.status < 500) requestKey.current = null
      setError(message(failure))
    } finally {
      await refresh()
      actionPending.current = false
      setBusy(false)
    }
  }

  async function decide(id: string, action: 'apply' | 'dismiss') {
    if (actionPending.current || selected !== latest || findings.fetching) return
    actionPending.current = true
    setBusy(true)
    setError('')
    setFeedback('')
    try {
      await api(`/staff/suggestions/${id}/${action}`, write(identity, { reason: reasons[id]?.trim() || null }))
      setReasons((values) => ({ ...values, [id]: '' }))
      onDecision(action)
      setFeedback(action === 'apply' ? t('تم تطبيق التوصية.') : t('تم استبعاد التوصية.'))
    } catch (failure) {
      setError(message(failure))
      if (failure instanceof ApiError && failure.status === 409) onDecision('conflict')
    } finally {
      await findings.refetch()
      actionPending.current = false
      setBusy(false)
    }
  }

  const items = findings.error
    ? []
    : findings.data?.filter((item) => item.analysis_version === selected?.analysis_version) ?? []
  const pending = items.filter((i) => i.status === 'PENDING' && selected === latest)
  const urgent = pending.find((i) => i.suggestion_type === 'PRIORITY' &&
    ['CRITICAL', 'HIGH'].includes(i.value) && i.can_apply && report.priority !== 'CRITICAL' && report.priority !== i.value)
  return (
    <section className="staff-card" id="analysis-review" tabIndex={-1}>
      <div className="staff-heading">
        <h2>{t('التحليل والتوصيات')}</h2>
        <button
          type="button"
          onClick={reanalyze}
          disabled={busy || !analysis.data?.enabled || !latest || latest.status === 'PENDING'}
        >
          {t('إعادة التحليل')}{' '}
        </button>
      </div>
      {busy && <Progress>{pick('جارٍ حفظ الطلب وتحديث التحليل…', 'Saving and refreshing the analysis…')}</Progress>}
      {!busy && feedback && <p role="status">{feedback}</p>}
      {(error || analysis.error || findings.error) && (
        <p role="alert" className="staff-error">
          {error || analysis.error || findings.error}{' '}
          {(analysis.error || findings.error) && (
            <button type="button" onClick={analysis.error ? analysis.retry : findings.retry}>
              {t('إعادة المحاولة')}
            </button>
          )}
        </p>
      )}
      {availability && notices[availability] && <p role="status">{notices[availability]}</p>}
      {!analysis.error && (poll || (availability && notices[availability])) && (
        <button type="button" disabled={analysis.fetching || busy} onClick={analysis.retry}>
          {pick('تحديث الحالة', 'Refresh status')}
        </button>
      )}
      {!analysis.error && !analysis.data && <Progress>{t('جارٍ تحميل التحليل…')}</Progress>}

      {selected && (
        <>
          <label htmlFor="analysis-version">{t('نسخة التحليل')}</label>
          <select
            id="analysis-version"
            disabled={busy}
            value={selected.analysis_version}
            onChange={(event) => {
              setReasons({})
              setFeedback('')
              setVersion(Number(event.target.value))
            }}
          >
            {analysis.data?.analyses.map((item) => (
              <option key={item.analysis_version} value={item.analysis_version}>
                {item.analysis_version} · {label(item.status)}
              </option>
            ))}
          </select>
          {selected === latest && poll && pausedVersion !== versionToPoll ? (
            <Progress>
              {label(selected.job_status)} · {pick('تُحدَّث النتائج تلقائياً', 'Results refresh automatically')}
            </Progress>
          ) : (
            <p role="status">
              {label(selected.status === 'PENDING' ? selected.job_status : selected.status)}
              {selected === latest && poll && pausedVersion === versionToPoll && pick(
                ' · توقف التحديث التلقائي. اختر تحديث الحالة للتحقق من النتيجة.',
                ' · Automatic updates paused. Choose Refresh status to check again.',
              )}
            </p>
          )}
          {selected !== latest && <p className="scope-note">{pick(
            'نسخة سابقة للقراءة فقط. تعرض المقارنة الوضع الرسمي الحالي.',
            'Read-only earlier analysis. Comparisons use current official values.',
          )}</p>}
          {selected.status === 'PARTIAL' && <p className="guidance-warning">{pick(
            'اكتمل جزء من التحليل فقط. راجع الخطوات المتعذّرة والأدلة الأصلية.',
            'Partial analysis. Check failed steps and original evidence.',
          )}</p>}
          {urgent && <a className="review-flag" href={'#suggestion-' + urgent.id}>
            {pick('راجع اقتراح رفع الأولوية', 'Review possible priority escalation')} · {label(urgent.value)}
          </a>}
          {selected.summary_text && (
            <div className="answer-panel">
              <h3>{pick('ملخص آلي للمراجعة', 'AI summary for review')}</h3>
              <Guidance text={selected.summary_text} />
              <a href="#report-description">{pick('قارن بوصف المواطن', 'Compare with the citizen’s description')}</a>
            </div>
          )}
          {pending.length > 0 && (
            <nav className="review-index" aria-label={pick('المقترحات قيد المراجعة', 'Pending suggestions')}>
              {pending.map((item) => (
                <a key={item.id} href={'#suggestion-' + item.id}>
                  <small>{label(item.suggestion_type)}</small>
                  <strong>{proposalValue(item)}</strong>
                  {item.uncertainty === 'HIGH' && <small>{pick('تحقّق إضافي', 'Verify carefully')}</small>}
                </a>
              ))}
            </nav>
          )}
          {selected.sources?.length ? (
            <section>
              <h3>
                {pick('مراجع لمراجعة التصنيف والأولوية', 'Evidence for classification and priority review')}
              </h3>
              <p>
                {pick(
                  'نصوص من المصادر للمقارنة بمقترحات الذكاء الاصطناعي. القرار للموظف.',
                  'Compare these source passages with the AI suggestions. Staff decide.',
                )}
              </p>
              {selected.sources.map((s, i) => (
                <details id={'source-' + i} key={i}>
                  <summary>
                    {s.guidance
                      ? pick('إرشاد غير رسمي', 'Unofficial guidance')
                      : s.visibility === 'PUBLIC'
                        ? pick('عام', 'Public')
                        : pick('داخلي', 'Internal')}{' '}
                    · <bdi>{s.title}</bdi> · {pick('المقطع', 'Passage')} {s.ordinal + 1}
                  </summary>
                  <blockquote><Guidance text={s.content} /></blockquote>
                </details>
              ))}
            </section>
          ) : (
            selected.policy_state &&
            selected.policy_state !== 'SKIPPED' && (
              <p>
                {selected.policy_state === 'UNAVAILABLE'
                  ? pick('تعذّر عرض المراجع', 'References unavailable')
                  : pick('لا يوجد مرجع متاح', 'No eligible reference available')}
              </p>
            )
          )}
          {selected.agents.length > 0 && (
            <details className="analysis-steps" open={selected.status === 'PARTIAL' || selected.status === 'FAILED'}>
              <summary>
                {pick('خطوات التحليل الناجحة', 'Successful analysis steps')} ·{' '}
                <bdi dir="ltr">{selected.agents.filter((agent) => agent.status === 'SUCCEEDED').length} / {selected.agents.length}</bdi>
              </summary>
              <ul className="staff-agents" aria-label={pick('خطوات التحليل', 'Analysis steps')}>
                {selected.agents.map((agent) => (
                  <li key={agent.name} data-state={agent.status}>
                    <strong>{label(agent.name)}</strong> · {label(agent.status)}
                    {agent.name === 'location' && <> · {pick('فحص محلي', 'Local check')}</>}
                    {agent.duration_ms != null && <> · {agent.duration_ms.toLocaleString(locale())} {pick('مللي ثانية', 'ms')}</>}
                    {agent.attempts > 1 && <> {t('· المحاولات:')} {agent.attempts}</>}
                  </li>
                ))}
              </ul>
            </details>
          )}
          {!!items.length && (
            <p className="scope-note">
              {pick('راجع الأدلة قبل اتخاذ أي قرار. لا تُطبّق التوصيات تلقائياً.', 'Check the evidence before deciding. Suggestions require human review.')}
            </p>
          )}
          {items.map((item) => (
            <article key={item.id} data-state={item.status} id={'suggestion-' + item.id} tabIndex={-1} className="staff-suggestion">
              <div className="staff-heading">
                <h3>
                  {item.suggestion_type === 'LOCATION' ? pick('فحص الموقع', 'Location check') : label(item.suggestion_type)} · <bdi>{proposalValue(item)}</bdi>
                </h3>
                <span className="status-pill">{item.status === 'PENDING'
                  ? selected === latest ? pick('للمراجعة', 'For review') : pick('دون قرار', 'No decision')
                  : label(item.status)}</span>
              </div>
              {comparison(report, item) !== null && (
                <p className="review-current">
                  {pick('الوضع الرسمي الحالي', 'Current official value')} · <bdi>{comparison(report, item)}</bdi>
                </p>
              )}
              {item.stale && item.status === 'PENDING' && selected === latest && (
                <p className="guidance-warning">{pick(
                  'تختلف بيانات البلاغ الآن عن وقت التحليل. راجع السجل الحالي قبل طلب تحليل جديد.',
                  'This check no longer matches the report. Review the current details before requesting a new analysis.',
                )}</p>
              )}
              <span className="uncertainty" data-level={item.uncertainty}>
                {item.uncertainty === 'HIGH'
                  ? pick('عدم يقين مرتفع · راجع الأدلة بعناية', 'High uncertainty · check the evidence carefully')
                  : <>{t('عدم اليقين:')} {label(item.uncertainty)}</>}
              </span>
              {item.suggestion_type === 'LOCATION' ? <p>
                {item.value === 'EXACT'
                  ? pick('أرسل المواطن نقطة على الخريطة. تحقّق من مطابقتها للوصف.', 'The resident supplied a pin. Check it against the description.')
                  : item.value === 'APPROXIMATE'
                    ? pick('الموقع وصف مكتوب دون نقطة دقيقة.', 'The resident supplied a written location without a pin.')
                    : pick('لم يحدّد الفحص موقعاً صالحاً للقبول.', 'The check found no usable location for acceptance.')}
              </p> : <Guidance text={item.reason} />}
              {item.suggestion_type !== 'LOCATION' &&
                selected.sources?.map((s, i) => (
                  <a
                    key={i}
                    href={'#source-' + i}
                    onClick={() => document.getElementById('source-' + i)?.setAttribute('open', '')}
                  >
                    {pick('قارن بالمصدر', 'Compare with source')} · <bdi>{s.title}</bdi> §{s.ordinal + 1}{' '}
                  </a>
                ))}
              <div className="evidence-links">
                <strong>{pick('الأدلة', 'Evidence')}</strong>
                {item.evidence.map((ref, index) => {
                  const image = attachments.find((a) => 'image:' + a.id === ref)
                  if (image) {
                    return <a key={index} href={'#attachment-' + image.id}>
                      {pick('الصورة', 'Photo')} {image.display_order}
                    </a>
                  }
                  const target = ref === 'description' ? '#report-description'
                    : ref === 'location' ? '#reported-location' : '#report-facts'
                  return ref.startsWith('image:')
                    ? <span key={index}>{pick('صورة غير متاحة', 'Photo unavailable')}</span>
                    : <a key={index} href={target}>{label(ref)}</a>
                })}
              </div>
              {item.provider === 'groq' && (
                <details>
                  <summary>{pick('كيف أُعدّ هذا الاقتراح؟', 'How was this suggestion prepared?')}</summary>
                  <p><bdi>{item.model}</bdi> · {pick(
                    'اعتمد التحليل على وصف البلاغ والتصنيف وأوصاف الصور المتاحة. مراجع البلدية للمقارنة بعد التحليل.',
                    'Analysis used the report description, category and available photo descriptions. Municipal passages are retrieved separately for review.',
                  )}</p>
                </details>
              )}
              {item.decision === 'APPLIED' && item.suggestion_type === 'PRIORITY' && (
                <p>{pick('عند الاعتماد', 'When approved')} · {item.previous_value
                  ? label(item.previous_value) : pick('لم تُحدّد', 'Unset')} {pick('إلى', 'to')} {label(item.new_value)}</p>
              )}
              {item.decision === 'DISMISSED' && item.suggestion_type === 'PRIORITY' && item.previous_value && (
                <p>{pick('الأولوية عند الاستبعاد', 'Priority at dismissal')} · {label(item.previous_value)}</p>
              )}
              {item.decided_by && (
                <p className="staff-muted">
                  {item.decided_by} · {item.decided_at && date(item.decided_at)}
                  {item.decision_reason && ` · ${item.decision_reason}`}
                </p>
              )}
              {selected === latest && <ReviewNext item={item} report={report} workflow={workflow} />}
              {selected === latest && (item.can_apply || item.can_dismiss) && (
                <details className="decision-note">
                  <summary>{t('سبب القرار (اختياري)')}</summary>
                  <textarea aria-label={t('سبب القرار (اختياري)') + ' · ' + label(item.suggestion_type)}
                    disabled={busy} dir="auto" value={reasons[item.id] ?? ''} maxLength={800}
                    onChange={(event) => setReasons({ ...reasons, [item.id]: event.target.value })} />
                </details>
              )}
              <div className="staff-actions">
                {selected === latest && item.can_apply && (
                  <button
                    type="button"
                    className="staff-primary"
                    disabled={busy || findings.fetching}
                    onClick={() => decide(item.id, 'apply')}
                  >
                    {t('تطبيق')} {label(item.suggestion_type)}
                  </button>
                )}
                {selected === latest && item.can_dismiss && (
                  <button type="button" disabled={busy || findings.fetching} onClick={() => decide(item.id, 'dismiss')}>
                    {item.suggestion_type === 'LOCATION'
                      ? pick('استبعاد فحص الموقع', 'Dismiss location check')
                      : pick('استبعاد اقتراح', 'Dismiss suggestion for') + ' ' + label(item.suggestion_type)}
                  </button>
                )}
              </div>
            </article>
          ))}
          {selected.status !== 'PENDING' && !findings.error && !findings.data && (
            <Progress>{pick('جارٍ تحميل التوصيات…', 'Loading recommendations…')}</Progress>
          )}
          {!findings.error && findings.data && selected.status !== 'FAILED' && !items.length && (
            <p>{t('لا توجد توصيات لهذه النسخة.')}</p>
          )}
        </>
      )}
    </section>
  )
}

const workflowLabels = () => ({
  review: t('بدء المراجعة'),
  ask_information: t('طلب معلومات من المواطن'),
  accept: t('قبول البلاغ'),
  reject: t('رفض البلاغ'),
  start_work: t('بدء العمل'),
  resolve: t('تسجيل الحل'),
  verify: t('التحقق والإغلاق'),
  return_to_work: t('إعادة البلاغ إلى التنفيذ'),
  reopen_rejected: t('إعادة البلاغ إلى المراجعة'),
  reopen_closed: t('إعادة فتح البلاغ'),
  administrative_close: t('إغلاق إداري'),
})
type WorkflowAction = keyof ReturnType<typeof workflowLabels>
type WorkflowOptions = {
  priority: string | null
  can_set_priority: boolean
  citizen_lifecycle?: boolean
  can_add_evidence?: boolean
  replacements?: { id: string; full_name: string }[] | null
  pending_reopen?: { id: string; reason: string } | null
  version: number
  actions: WorkflowAction[]
  departments: { id: string; name: string }[]
  employees: { id: string; full_name: string }[]
}

function PriorityEditor({ current, disabled, onSave }: {
  current: string | null
  disabled: boolean
  onSave: (event: FormEvent<HTMLFormElement>) => void
}) {
  const [priority, setPriority] = useState(current ?? '')
  const [reason, setReason] = useState('')
  return (
    <form className="staff-reason priority-editor" onSubmit={onSave}>
      <label htmlFor="manual-priority">{t('الأولوية الرسمية')}</label>
      <select id="manual-priority" name="priority" required value={priority} disabled={disabled}
        onChange={(e) => setPriority(e.target.value)}>
        {!current && <option value="">{pick('لم تُحدّد بعد', 'Not set yet')}</option>}
        {['LOW', 'MEDIUM', 'HIGH', 'CRITICAL'].map((level) => (
          <option key={level} value={level}>{label(level)}</option>
        ))}
      </select>
      {priority && priority !== current && <>
        <label>
          {pick('سبب التغيير للسجل الداخلي', 'Reason for the internal record')}
          <textarea name="reason" value={reason} onChange={(e) => setReason(e.target.value)}
            disabled={disabled} required maxLength={600} dir="auto" />
        </label>
        <div className="staff-actions">
          <button className="staff-primary" disabled={disabled || !reason.trim()}>
            {pick('حفظ الأولوية', 'Save priority')}
          </button>
          <button type="button" disabled={disabled} onClick={() => { setPriority(current ?? ''); setReason('') }}>
            {pick('إلغاء', 'Cancel')}
          </button>
        </div>
      </>}
    </form>
  )
}

function Workflow({
  workflow,
  reportId,
  identity,
  onChange,
  onExpired,
}: {
  reportId: string
  identity: Identity
  onChange: (change: 'workflow' | 'priority') => void
  workflow: ReturnType<typeof useResource<WorkflowOptions>>
  onExpired: () => void
}) {
  const base = `/staff/reports/${reportId}`
  const { data, error, failure, retry, fetching } = workflow
  const [action, setAction] = useState<WorkflowAction | ''>('')
  const [saving, setSaving] = useState(false)
  const [notice, setNotice] = useState('')
  const [saveError, setSaveError] = useState('')
  const selected = data?.actions.includes(action as WorkflowAction) ? action : ''
  const [decision, setDecision] = useState('')
  const replacement = data?.replacements && (
    <label>
      {pick('الموظف السابق غير متاح. اختر موظفاً بديلاً', 'Previous assignee unavailable. Choose a replacement')}
      <select required name="replacement" defaultValue="">
        <option value="">{t('اختر موظفاً')}</option>
        {data.replacements.map((entry) => (
          <option key={entry.id} value={entry.id}>{entry.full_name}</option>
        ))}
      </select>
      {!data.replacements.length && pick('لا يوجد موظف متاح في القسم.', 'No active employee in this department.')}
    </label>
  )

  async function savePriority(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!data?.can_set_priority || saving || fetching) return
    const form = new FormData(event.currentTarget)
    setSaving(true)
    setSaveError('')
    setNotice('')
    try {
      await api(`${base}/priority`, write(identity, {
        version: data.version, priority: form.get('priority'), reason: form.get('reason'),
      }))
      setNotice(pick('تم حفظ الأولوية الرسمية.', 'Official priority saved.'))
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setSaveError(message(failure))
    } finally {
      onChange('priority')
      await workflow.refetch()
      setSaving(false)
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>, assignment: boolean) {
    event.preventDefault()
    if (!data || saving || (!assignment && !selected)) return
    const formNode = event.currentTarget
    const form = new FormData(formNode)
    const reason = String(form.get('reason') ?? '').trim() || null
    const values = assignment
      ? { employee_id: form.get('employee'), reason }
      : {
          action: selected,
          replacement_id: form.get('replacement'),
          reason,
          department_id: form.get('department') || null,
          public_summary: form.get('public_summary') || null,
        }
    setSaving(true)
    setNotice('')
    setSaveError('')
    try {
      await api(
        `${base}/${assignment ? 'assignments' : 'transitions'}`,
        write(identity, { ...values, version: data.version }),
      )
      formNode.reset()
      setAction('')
      setNotice(assignment ? t('تم حفظ الإسناد.') : t('تم حفظ حالة البلاغ.'))
      retry()
      onChange('workflow')
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setSaveError(message(failure))
      if (failure instanceof ApiError && failure.status === 409) {
        retry()
        onChange('workflow')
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
        await api(
          `${base}/reopen/${data.pending_reopen.id}`,
          write(identity, {
            version: data.version,
            reason: form.get('reason'),
            replacement_id: form.get('replacement'),
            approve: form.get('decision') === 'approve',
          }),
        )
        setDecision('')
      } else {
        const file = form.get('file')
        if (!(file instanceof File) || !file.size || file.size > 5 * 1024 * 1024) {
          setSaveError(t('اختر صورة لا تتجاوز ٥ ميغابايت.'))
          return
        }
        await api(`${base}/evidence/${form.get('position')}`, {
          method: 'POST',
          headers: { 'X-CSRF-Token': identity.csrf_token },
          body: file,
        })
      }
      setNotice(t('تم الحفظ.'))
      retry()
      onChange('workflow')
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setSaveError(message(failure))
      if (failure instanceof ApiError && failure.status === 409) {
        setDecision('')
        retry()
        onChange('workflow')
      }
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="staff-card">
      <h2>{t('إجراءات البلاغ')}</h2>
      {error && <ReadError error={error} failure={failure} retry={retry} onExpired={onExpired} />}
      {!error && !data && <Progress>{t('جارٍ تحميل الإجراءات…')}</Progress>}
      {saving && <Progress>{pick('جارٍ الحفظ…', 'Saving…')}</Progress>}
      {notice && <p role="status">{notice}</p>}
      {saveError && (
        <p role="alert" className="staff-error">
          {saveError}
        </p>
      )}
      {data?.can_set_priority && (
        <PriorityEditor key={data.version} current={data.priority} disabled={saving || fetching} onSave={savePriority} />
      )}
      {!error && data?.actions.length ? (
        <form
          className="staff-reason"
          onSubmit={(event) => {
            void submit(event, false)
          }}
        >
          <label htmlFor="workflow-action">{t('الإجراء')}</label>
          <select
            id="workflow-action"
            value={selected}
            onChange={(event) => setAction(event.target.value as WorkflowAction | '')}
            required
          >
            <option value="">{t('اختر إجراءً')}</option>
            {data.actions.map((option) => (
              <option key={option} value={option}>
                {workflowLabels()[option]}
              </option>
            ))}
          </select>
          {selected === 'reopen_closed' && replacement}
          {selected === 'accept' && (
            <label>
              {t('القسم المسؤول')}{' '}
              <select name="department" required defaultValue="">
                <option value="">{t('اختر القسم')}</option>
                {data.departments.map((entry) => (
                  <option key={entry.id} value={entry.id}>
                    {entry.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          {selected && (
            <label key={selected}>
              {selected === 'ask_information' || selected === 'reject'
                ? t('الرسالة التي ستصل إلى المواطن')
                : t('الملاحظة أو سبب الإجراء')}
              <textarea
                name="reason"
                maxLength={600}
                required={!['review', 'accept', 'start_work'].includes(selected)}
              />
            </label>
          )}
          {selected === 'verify' && data.citizen_lifecycle && (
            <label>
              {t('ملخص الحل الذي سيظهر للمواطن')} <textarea name="public_summary" required maxLength={600} />
            </label>
          )}
          <button className="staff-primary" disabled={saving || fetching || !selected}>
            {t('حفظ الإجراء')}
          </button>
        </form>
      ) : null}
      {!error && data?.employees.length ? (
        <form
          className="staff-reason"
          onSubmit={(event) => {
            void submit(event, true)
          }}
        >
          <label htmlFor="workflow-employee">{t('الموظف المسؤول')}</label>
          <select id="workflow-employee" name="employee" required defaultValue="">
            <option value="">{t('اختر موظفاً')}</option>
            {data.employees.map((entry) => (
              <option key={entry.id} value={entry.id}>
                {entry.full_name}
              </option>
            ))}
          </select>
          <label>
            {t('سبب إعادة الإسناد')}
            <textarea name="reason" maxLength={600} />
          </label>
          <button disabled={saving || fetching}>{t('حفظ الإسناد')}</button>
        </form>
      ) : null}
      {!error && data?.can_add_evidence && (
        <form
          className="staff-reason"
          onSubmit={(e) => {
            void extra(e, 'evidence')
          }}
        >
          <h3>{t('توثيق العمل')}</h3>
          <label>
            {t('مرحلة التوثيق')}
            <select name="position">
              <option value="before">{t('قبل التنفيذ')}</option>
              <option value="after">{t('بعد التنفيذ')}</option>
            </select>
          </label>
          <label>
            {t('صورة التوثيق')}
            <input name="file" type="file" accept="image/jpeg,image/png,image/webp" required />
          </label>
          <button disabled={saving || fetching}>{t('إرفاق الصورة')}</button>
        </form>
      )}
      {!error && data?.pending_reopen && (
        <form
          className="staff-reason"
          onSubmit={(e) => {
            void extra(e, 'reopen')
          }}
        >
          <h3>{t('طلب المواطن إعادة الفتح')}</h3>
          <p dir="auto">{data.pending_reopen.reason}</p>
          <p className="staff-muted">
            {pick('يرجى البتّ في الطلب قبل متابعة إجراءات البلاغ.', 'Decide this request before taking further action.')}
          </p>
          <label>
            {t('القرار')}
            <select name="decision" required value={decision} onChange={(e) => setDecision(e.target.value)}>
              <option value="">{pick('اختر القرار', 'Choose a decision')}</option>
              <option value="approve">{t('الموافقة')}</option>
              <option value="decline">{t('الرفض')}</option>
            </select>
          </label>
          {decision === 'approve' && replacement}
          <label>
            {t('سبب القرار الداخلي')}
            <textarea name="reason" required maxLength={600} />
          </label>
          <button disabled={saving || fetching}>{t('حفظ القرار')}</button>
        </form>
      )}
      {!error &&
        data &&
        data.actions.length === 0 &&
        data.employees.length === 0 &&
        !data.pending_reopen &&
        !data.can_add_evidence && <p>{t('لا توجد إجراءات متاحة.')}</p>}
    </section>
  )
}

type Pair = { id: string; reference: string }
const matchReasons = {
  NEAR_TEXT: ['موقع قريب ونص متشابه', 'Nearby with similar wording'],
  NEAR: ['موقع قريب · تحقّق من نوع المشكلة', 'Nearby · check the issue'],
  TEXT: ['تشابه نصّي · المسافة غير معروفة', 'Similar wording · distance unknown'],
  MEANING_ONLY: ['اقتراح بالمعنى فقط · تحقّق من الموقع', 'AI meaning match only · verify location'],
  DISTANT: ['خارج نطاق القرب · قد تكون حادثة أخرى', 'Outside search radius · possibly a different incident'],
} as const

type Matches = {
  reviewable: boolean
  version: number
  candidates: (Pair & {
    version: number
    metres: number | null
    basis: keyof typeof matchReasons
    excerpt: string
    place: string | null
    received_at: string
    category: number
    status: string
    semantic: number | null
    score: number
    lexical: number
  })[]
  links: (Pair & { relationship_type: string; confirmed_at: string; full_name: string })[]
}
function Duplicates({ base, identity, changed, report }: {
  base: string
  identity: Identity
  changed: () => void
  report: Report
}) {
  const path = base + '/duplicates'
  const { data, error, retry, fetching } = useResource<Matches>(path)
  const [problem, fail] = useState('')
  const [busy, lock] = useState(false)
  if (error)
    return (
      <p role="alert">
        {error} <button onClick={retry}>{pick('إعادة المحاولة', 'Retry')}</button>
      </p>
    )
  if (!data) return <Progress>{pick('جارٍ البحث عن بلاغات مشابهة…', 'Checking similar reports…')}</Progress>
  return (
    <section className="staff-card">
      {busy && <Progress>{pick('جارٍ حفظ القرار…', 'Saving decision…')}</Progress>}
      <div className="match-heading">
        <h2>{pick('بلاغات مرتبطة ومتشابهة', 'Links and possible duplicates')}</h2>
        <button type="button" onClick={retry} disabled={busy || fetching}>{pick('تحديث', 'Refresh')}</button>
      </div>
      {!data.candidates.length && (
        <p role="status">{data.reviewable
          ? pick('لا توجد تطابقات جديدة ضمن صلاحياتك.', 'No new matches in your scope.')
          : pick('تظهر المقترحات عندما يكون البلاغ قيد المراجعة.', 'Suggestions appear while this report is under review.')}</p>
      )}
      {data.candidates.length > 0 && <p>{pick(
        'تُعرض أولاً البلاغات القريبة ذات النص المتشابه. درجة التشابه لا تثبت التكرار.',
        'Nearby reports with similar wording appear first. A similarity score cannot establish a duplicate.',
      )}</p>}
      {problem && <p role="alert">{problem}</p>}
      {data.links.map((link) => (
        <p key={link.id}>
          <Link to={'/staff/reports/' + link.id}>
            <bdi>{link.reference}</bdi>
          </Link>{' '}
          ·{link.relationship_type === 'DUPLICATE_OF' ? pick('مكرر', 'Duplicate') : pick('ذو صلة', 'Related')}{' '}
          · {link.full_name} · {date(link.confirmed_at)}
        </p>
      ))}
      {data.candidates.map((c) => (
        <details key={c.id} className="match-card" data-basis={c.basis}>
          <summary>
            <bdi>{c.reference}</bdi> · {label(c.status)}
            <strong>{pick(matchReasons[c.basis][0], matchReasons[c.basis][1])}</strong>
            <small>{c.semantic === null
              ? pick('مقارنة دون ذكاء اصطناعي', 'Basic comparison without AI')
              : pick('مقارنة مدعومة بالذكاء الاصطناعي', 'AI-assisted comparison')}</small>
          </summary>
          <div className="match-quote">
            <strong>{pick('البلاغ الحالي', 'Current report')}</strong> · {date(report.received_at)}
            <p dir="auto">{report.description.slice(0, 240)}{report.description.length > 240 && '…'}</p>
            <bdi>{report.location_text || report.area}</bdi>
          </div>
          <div className="match-quote">
            <strong>{pick('البلاغ السابق', 'Earlier report')}</strong> · {date(c.received_at)}
            <p dir="auto">{c.excerpt}{c.excerpt.length >= 240 && '…'}</p>
            <bdi>{c.place}</bdi>
          </div>
          <Link to={'/staff/reports/' + c.id}>{pick('مراجعة البلاغ السابق كاملاً', 'Review full earlier report')}</Link>
          <ul>
            <li>{c.category ? pick('نفس التصنيف', 'Same category') :
              pick('تصنيف مختلف يتبع للقسم نفسه', 'Different category in a shared department')}</li>
            <li>{c.metres === null
              ? pick('تأكّد من المكان، لا تتوفر إحداثيات للبلاغين معاً.', 'Check the location. GPS comparison unavailable.')
              : pick('المسافة التقريبية', 'Approximate distance') + ' ' + Math.round(c.metres) + pick(' متر', ' m')}</li>
            <li>{pick('تشابه النص والمكان المكتوب', 'Text and written location similarity')} {Math.round(c.lexical * 100)}%</li>
            {c.semantic !== null && <li>{pick('تشابه المعنى', 'Semantic similarity')} {Math.round(c.semantic * 100)}%</li>}
            <li>{pick('درجة الترتيب', 'Ranking score')} <bdi>{Math.round(c.score * 100)}/100</bdi></li>
          </ul>
          {['RESOLVED', 'CLOSED'].includes(c.status) && <p className="match-caution">{pick(
            'قد تكون المشكلة قد عادت بعد الحل. تحقّق من التواريخ قبل الإغلاق.',
            'This may be a recurrence. Check the dates before closing.',
          )}</p>}
          <form
            onSubmit={async (e) => {
              e.preventDefault()
              if (busy) return
              const form = new FormData(e.currentTarget)
              lock(true)
              fail('')
              try {
                await api(
                  path,
                  write(identity, {
                    candidate: c.id,
                    version: data.version,
                    candidate_version: c.version,
                    action: form.get('action'),
                    reason: form.get('reason'),
                  }),
                )
                changed()
              } catch (e) {
                fail(message(e))
                retry()
              } finally {
                lock(false)
              }
            }}
          >
            <label>
              {pick('قرار المراجعة', 'Decision')}
              <select required defaultValue="" name="action">
                <option value="" disabled>
                  {pick('اختر القرار', 'Choose an action')}
                </option>
                <option value="reject">{pick('استبعاد التطابق', 'Dismiss match')}</option>
                <option value="related">{pick('ربط دون إغلاق', 'Link without closing')}</option>
                <option value="confirm">
                  {pick('تأكيد التكرار وإغلاق البلاغ الحالي', 'Confirm duplicate and close this report')}
                </option>
              </select>
            </label>
            <label>
              {pick('سبب القرار', 'Reason')}
              <textarea name="reason" maxLength={600} required />
            </label>
            <button disabled={busy || fetching}>{pick('تسجيل القرار', 'Record decision')}</button>
          </form>
        </details>
      ))}
    </section>
  )
}

function Detail({
  reportId,
  identity,
  onExpired,
}: {
  reportId: string
  identity: Identity
  onExpired: () => void
}) {
  const [showMatches, setShowMatches] = useState(false)
  const [copyStatus, setCopyStatus] = useState('')
  const { data, error, failure, retry } = useResource<Report>(`/staff/reports/${reportId}`)
  const workflow = useResource<WorkflowOptions>(data?.workflow_enabled ? `/staff/reports/${reportId}/workflow` : null)
  const offset = useQueueOffset()
  const queryClient = useQueryClient()
  function changed(action: ReportChange) {
    void queryClient.invalidateQueries({
      predicate: ({ queryKey }) => affectedByReportChange(queryKey, reportId, action),
    })
  }
  const [note, setNote] = useState('')
  const [savingNote, setSavingNote] = useState(false)
  const notePending = useRef(false)
  const back = <Link to={queueLink(offset)}>{t('العودة إلى قائمة البلاغات')}</Link>
  if (error || !data)
    return (
      <section className="staff-card">
        {back}
        <h1>{t('تفاصيل البلاغ')}</h1>
        {error ? (
          <ReadError error={error} failure={failure} retry={retry} onExpired={onExpired} />
        ) : (
          <Progress>{t('جارٍ تحميل البلاغ…')}</Progress>
        )}
      </section>
    )
  async function copyReference(reference: string) {
    try {
      await navigator.clipboard.writeText(reference)
      setCopyStatus(t('تم نسخ الرقم المرجعي.'))
    } catch {
      setCopyStatus(t('تعذّر النسخ التلقائي. حدّد الرقم المرجعي لنسخه.'))
    }
  }
  return (
    <div className="report-workspace">
      <aside>
        {data.workflow_enabled && (
          <Workflow reportId={reportId} identity={identity} workflow={workflow} onExpired={onExpired} onChange={changed} />
        )}
        {data.workflow_enabled && identity.staff.role !== 'EMPLOYEE' && (
          <details className="staff-card" onToggle={(e) => setShowMatches(e.currentTarget.open)}>
            <summary>{pick('مراجعة البلاغات المتشابهة', 'Review similar reports')}</summary>
            {showMatches && (
              <Duplicates report={data} base={'/staff/reports/' + reportId} identity={identity} changed={() => changed('duplicate')} />
            )}
          </details>
        )}
      </aside>
      <section className="staff-card">
        {back}
        <h1>{t('تفاصيل البلاغ')}</h1>
        <div className="staff-actions staff-reference">
          <bdi dir="ltr">{data.reference}</bdi>
          <button
            type="button"
            onClick={() => {
              void copyReference(data.reference)
            }}
          >
            {t('نسخ الرقم المرجعي')}
          </button>
          <a href="#analysis-review">{pick('الانتقال إلى التحليل', 'Jump to analysis')}</a>
          <PrintSummary id={reportId} />
          {copyStatus && <span role="status">{copyStatus}</span>}
        </div>
        {data.assignment && (
          <p>
            {data.assignment.department} · {data.assignment.employee || pick('غير مسند', 'Unassigned')}
          </p>
        )}
        {data.priority === 'CRITICAL' && !['REJECTED', 'CLOSED'].includes(data.status) && (
          <p className="staff-warning">
            {pick('أولوية حرجة · تتطلب متابعة عاجلة', 'Critical priority · urgent follow-up required')}
          </p>
        )}
        <dl id="report-facts" tabIndex={-1} className="staff-facts">
          {data.workflow_enabled &&
            ['SUBMITTED', 'UNDER_REVIEW'].includes(data.status) &&
            data.review_due_at && (
              <div>
                <dt>{pick('موعد المراجعة', 'Review due')}</dt>
                <dd>{date(data.review_due_at)}</dd>
              </div>
            )}
          {data.workflow_enabled &&
            ['ACCEPTED', 'IN_PROGRESS', 'RESOLVED'].includes(data.status) &&
            data.resolution_due_at && (
              <div>
                <dt>{pick('موعد الحل', 'Resolution due')}</dt>
                <dd>{date(data.resolution_due_at)}</dd>
              </div>
            )}
          {data.status === 'NEEDS_INFORMATION' && (
            <div>
              <dt>{pick('مهلة المعالجة', 'Service clock')}</dt>
              <dd>{pick('متوقفة حتى وصول الرد', 'Paused until reply')}</dd>
            </div>
          )}
          <div>
            <dt>{t('الحالة الرسمية')}</dt>
            <dd>{label(data.status)}</dd>
          </div>
          <div>
            <dt>{t('الأولوية الرسمية')}</dt>
            <dd>{data.priority ? label(data.priority) : pick('لم تُحدّد بعد', 'Not set yet')}{' '}
              {workflow.data?.can_set_priority && <a href="#manual-priority">{pick('تحديد يدوياً', 'Set manually')}</a>}
            </dd>
          </div>
          <div>
            <dt>{t('التصنيف الرسمي')}</dt>
            <dd>{catalogName(data.category)}</dd>
          </div>
          <div id="reported-location" tabIndex={-1}>
            <dt>{t('الموقع')}</dt>
            <dd>
              {data.location_text ||
                data.area ||
                (data.latitude !== null && data.longitude !== null ? (
                  <bdi>
                    {data.latitude}, {data.longitude}
                  </bdi>
                ) : (
                  t('غير مؤكد')
                ))}
            </dd>
          </div>
        </dl>
        <ReportMap key={reportId} reports={data} />
        <h2>{data.input_method === 'VOICE' ? t('التفريغ الصوتي المؤكد') : t('وصف المواطن')}</h2>
        <p id="report-description" tabIndex={-1} className="staff-original" dir="auto">
          {data.description}
        </p>
        {data.attachments.length > 0 && (
          <>
            <h2>{t('المرفقات')}</h2>
            <Gallery key={reportId} report={reportId} attachments={data.attachments} />
          </>
        )}
        {!!data.assignments?.length && (
          <details>
            <summary>{pick('سجل الإسناد', 'Assignment history')}</summary>
            <ol>
              {data.assignments.map((a, i) => (
                <li key={i}>
                  {date(a.created_at)} · <bdi>{a.department}</bdi> ·{' '}
                  <bdi>{a.employee ?? pick('دون موظف', 'Unassigned')}</bdi> · {pick('بواسطة', 'by')}{' '}
                  <bdi>{a.assigned_by}</bdi>
                </li>
              ))}
            </ol>
          </details>
        )}
        {data.history.length > 0 && (
          <>
            <h2>{t('سجل الحالة')}</h2>
            <ul>
              {data.history.map((item, index) => (
                <li key={`${item.created_at}-${index}`}>
                  {label(item.new_status)} · {date(item.created_at)}
                  {item.reason && ` · ${item.reason}`}
                </li>
              ))}
            </ul>
          </>
        )}
        {data.notes.length > 0 && (
          <>
            <h2>{t('ملاحظات داخلية')}</h2>
            <ul>
              {data.notes.map((item, index) => (
                <li key={`${item.created_at}-${index}`}>
                  {item.body} · {date(item.created_at)}
                </li>
              ))}
            </ul>
          </>
        )}
        {data.workflow_enabled && (
          <form
            className="staff-reason"
            onSubmit={async (e) => {
              e.preventDefault()
              if (notePending.current) return
              notePending.current = true
              const form = e.currentTarget
              setSavingNote(true)
              setNote('')
              try {
                await api(
                  '/staff/reports/' + reportId + '/notes',
                  write(identity, { body: new FormData(form).get('note') }),
                )
                form.reset()
                setNote(t('تم الحفظ.'))
                retry()
              } catch (err) {
                setNote(message(err))
              } finally {
                notePending.current = false
                setSavingNote(false)
              }
            }}
          >
            <label>
              {pick('ملاحظة داخلية للموظفين فقط', 'Internal staff note')}
              <textarea disabled={savingNote} required name="note" maxLength={1500} />
            </label>
            <button disabled={savingNote} aria-busy={savingNote}>
              {savingNote ? pick('جارٍ حفظ الملاحظة…', 'Saving note…') : pick('إضافة ملاحظة', 'Add note')}
            </button>
            <p role="status">{note}</p>
          </form>
        )}
      </section>
      <Review reportId={reportId} identity={identity} report={data} workflow={workflow.data} onDecision={changed} />
    </div>
  )
}

export default function StaffPortal() {
  useLanguage()
  const session = useQuery({
    queryKey: ['staff-session'],
    queryFn: async ({ signal }) => {
      try {
        return await api<Identity>('/auth/me', { signal })
      } catch (failure) {
        if (failure instanceof ApiError && failure.status === 401) return null
        throw failure
      }
    },
    gcTime: 0,
    staleTime: Infinity,
    retry: false,
  })
  const identity = session.data
  const [error, setError] = useState('')
  const client = useQueryClient()
  const reportId = useMatch('/staff/reports/:reportId')?.params.reportId
  const { pathname } = useLocation()
  const analytics = useMatch('/staff/analytics')
  const library = useMatch('/staff/library')
  const overview = useMatch('/staff/overview')
  const admin = useMatch('/staff/admin')
  const queue = useMatch('/staff')
  const sessions = useRef<BroadcastChannel | null>(null)
  const expire = useCallback(() => {
    void client.cancelQueries({ queryKey: ['staff'] })
    client.removeQueries({ queryKey: ['staff'] })
    client.setQueryData(['staff-session'], null)
  }, [client])
  useEffect(() => {
    window.addEventListener('staff-expired', expire)
    if (typeof BroadcastChannel !== 'undefined') {
      sessions.current = new BroadcastChannel('balagh-staff-session')
      sessions.current.onmessage = () => {
        expire()
        void client.invalidateQueries({ queryKey: ['staff-session'] })
      }
    }
    return () => {
      sessions.current?.close()
      sessions.current = null
      window.removeEventListener('staff-expired', expire)
      client.removeQueries({ queryKey: ['staff'] })
    }
  }, [client, expire])

  const [signingOut, setSigningOut] = useState(false)
  async function logout() {
    if (!identity || signingOut) return
    setSigningOut(true)
    setError('')
    try {
      await api('/auth/logout', write(identity))
      sessions.current?.postMessage('changed')
      expire()
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) expire()
      else setError(message(failure))
    } finally {
      setSigningOut(false)
    }
  }

  return (
    <div className="staff-shell">
      <header className="staff-header">
        <LanguageSwitch />
        <Link to="/staff" className="brand">
          {t('بلاغ')} <small>{t('لوحة الموظفين')}</small>
        </Link>
        {identity && (
          <div className="staff-actions">
            <span>
              {identity.staff.full_name} · {label(identity.staff.role)}
            </span>
            <button type="button" disabled={signingOut} aria-busy={signingOut} onClick={logout}>
              {t('تسجيل الخروج')}
            </button>
          </div>
        )}
      </header>
      <div className={identity ? 'staff-layout' : 'staff-layout staff-layout-login'}>
        {identity && (
          <nav className="staff-nav" aria-label={t('تنقل الموظفين')}>
            <Link to="/staff/overview" aria-current={overview ? 'page' : undefined}>
              {pick('نظرة عامة', 'Overview')}
            </Link>
            <Link
              to="/staff"
              aria-current={!analytics && !library && !overview && !admin ? 'page' : undefined}
            >
              {t('البلاغات')}
            </Link>
            {identity.library_enabled && identity.staff.role !== 'EMPLOYEE' && (
              <Link to="/staff/analytics" aria-current={analytics ? 'page' : undefined}>
                {pick('الإحصاءات', 'Analytics')}
              </Link>
            )}
            {identity.library_enabled && (
              <Link to="/staff/library" aria-current={library ? 'page' : undefined}>
                {pick('مساعد الموظفين', 'Staff assistant')}
              </Link>
            )}
            {identity.administration_enabled && (
              <Link to="/staff/admin" aria-current={admin ? 'page' : undefined}>
                {t('إدارة البلدية')}
              </Link>
            )}
          </nav>
        )}
        <main className="staff-main">
          {error && (
            <p role="alert" className="staff-error">
              {error}
            </p>
          )}
          {session.isPending && (
            <Progress>
              {t('جارٍ التحقق من الجلسة…')}
            </Progress>
          )}
          {session.isError && (
            <section className="staff-card">
              <p role="alert">{message(session.error)}</p>
              <button onClick={() => void session.refetch()}>{t('إعادة المحاولة')}</button>
            </section>
          )}
          {identity === null && (
            <Login
              onLogin={(value) => {
                setError('')
                client.removeQueries({ queryKey: ['staff'] })
                client.setQueryData(['staff-session'], value)
                sessions.current?.postMessage('changed')
              }}
            />
          )}
          {identity && (
            <PageBoundary key={pathname}>
              {analytics && identity.library_enabled && identity.staff.role !== 'EMPLOYEE' ? (
                <Analytics identity={identity} />
              ) : library && identity.library_enabled ? (
                <Library identity={identity} />
              ) : overview ? (
                <Overview />
              ) : reportId ? (
                <Detail key={reportId} reportId={reportId} identity={identity} onExpired={expire} />
              ) : admin && identity.administration_enabled ? (
                <Admin identity={identity} onExpired={expire} />
              ) : queue ? (
                <Queue identity={identity} onExpired={expire} />
              ) : (
                <section className="staff-card">
                  <h1>{pick('الصفحة غير متاحة', 'Page unavailable')}</h1>
                  <Link to="/staff">{t('العودة إلى قائمة البلاغات')}</Link>
                </section>
              )}
            </PageBoundary>
          )}
        </main>
      </div>
    </div>
  )
}
