import { Progress } from './Progress'
import { t, pick, useLanguage, locale, LanguageSwitch, catalogName } from './i18n'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { ReportMap } from './ReportMap'
import { Link, useMatch, useNavigate } from 'react-router'
import { api, ApiError, message } from './staff/api'

type Summary = { id: string; reference: string; status: string; category: string; received_at: string }
type Tracking = Omit<Summary, 'category'> & {
  latitude: number | null
  longitude: number | null
  older_history?: boolean
  history: { new_status: string; created_at: string }[]
  resolution: string | null
  information_prompt: string | null
  rating: number | null
  can_feedback: boolean
  can_reopen: boolean
  reopen_status: string | null
}

const labels = (): Record<string, string> => ({
  SUBMITTED: t('استلمنا البلاغ'),
  UNDER_REVIEW: t('قيد المراجعة'),
  NEEDS_INFORMATION: t('بحاجة لمعلومات'),
  ACCEPTED: t('تم قبول البلاغ'),
  IN_PROGRESS: t('العمل جارٍ'),
  RESOLVED: t('بانتظار التحقق'),
  CLOSED: t('مغلق'),
  REJECTED: t('لم يُقبل البلاغ'),
  PENDING: t('بانتظار مراجعة البلدية'),
  APPROVED: t('تمت الموافقة'),
  DECLINED: t('لم تتم الموافقة'),
})
const status = (value: string) => labels()[value] || value
const date = (value: string) =>
  new Intl.DateTimeFormat(locale(), { dateStyle: 'medium' }).format(new Date(value))
const json = (value: object) => ({
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(value),
})

const pageSize = 50

function Pages({ offset, more, change }: { offset: number; more?: boolean; change: (n: number) => void }) {
  if (!offset && !more) return null
  return (
    <div className="staff-actions">
      <button disabled={!offset} onClick={() => change(offset - pageSize)}>{pick('الأحدث', 'Newer')}</button>
      <span aria-live="polite">{pick('الصفحة', 'Page')} {offset / pageSize + 1}</span>
      <button disabled={!more} onClick={() => change(offset + pageSize)}>{pick('الأقدم', 'Older')}</button>
    </div>
  )
}

function Report({ reportId }: { reportId: string }) {
  const client = useQueryClient()
  const [offset, setOffset] = useState(0)
  const queryKey = ['citizen', 'report', reportId]
  const path = `/citizen/reports/${reportId}`
  const query = useQuery({
    queryKey: [...queryKey, offset],
    staleTime: 15000,
    queryFn: ({ signal }) => api<Tracking>(offset ? path + '?history_offset=' + offset : path, { signal }),
  })
  const update = useMutation({
    mutationFn: ({ action, values }: { action: 'feedback' | 'reopen'; values: object }) =>
      api(`${path}/${action}`, json(values)),
    onSuccess: () => client.invalidateQueries({ queryKey }),
  })

  function submit(event: FormEvent<HTMLFormElement>, action: 'feedback' | 'reopen') {
    event.preventDefault()
    if (update.isPending) return
    const form = new FormData(event.currentTarget)
    update.mutate({
      action,
      values:
        action === 'feedback'
          ? { rating: Number(form.get('rating')), comment: String(form.get('comment') ?? '').trim() || null }
          : { reason: form.get('reason') },
    })
  }

  return (
    <>
      <Link to="/track">{t('العودة إلى بلاغاتي')}</Link>
      {query.isPending && <Progress>{t('جارٍ تحميل حالة البلاغ…')}</Progress>}
      {query.error && (
        <p role="alert" className="staff-error">
          {message(query.error)}{' '}
          <button disabled={query.isFetching} onClick={() => void query.refetch()}>{t('إعادة المحاولة')}</button>
        </p>
      )}
      {!query.error && query.data && (
        <section className="staff-card tracking-card">
          <h1>
            <span className="status-pill" data-status={query.data.status}>
              {status(query.data.status)}
            </span>
          </h1>
          <p>
            <time>{date(query.data.received_at)}</time> · <bdi>{query.data.reference}</bdi>
          </p>
          <ReportMap key={reportId} reports={query.data} />
          {query.data.information_prompt && (
            <aside className="tracking-notice">
              <h2>{t('تحتاج البلدية إلى معلومات')}</h2>
              <p>{query.data.information_prompt}</p>
              <p>
                {t('تابع في تيليغرام عبر إرسال')} <code dir="ltr">/info {query.data.reference}</code>
              </p>
              <a className="cta" href="https://t.me/BalaghPS_Bot">
                {t('افتح البوت')}
              </a>
            </aside>
          )}
          {query.data.resolution && (
            <section>
              <h2>
                {query.data.status === 'REJECTED'
                  ? pick('سبب الرفض', 'Reason for rejection')
                  : t('نتيجة المعالجة')}
              </h2>
              <p>{query.data.resolution}</p>
            </section>
          )}
          <h2>{t('سجل الحالة')}</h2>
          <ol className="tracking-timeline">
            {query.data.history.map((item, index) => (
              <li key={`${item.created_at}-${index}`}>
                <strong>{status(item.new_status)}</strong>
                <time dateTime={item.created_at}>{date(item.created_at)}</time>
              </li>
            ))}
          </ol>
          <Pages offset={offset} more={query.data.older_history} change={setOffset} />
          {query.data.rating && (
            <p>
              {t('تقييمك')} {query.data.rating} {t('من ٥.')}
            </p>
          )}
          {query.data.reopen_status && (
            <p>
              {t('طلب إعادة الفتح ·')} {status(query.data.reopen_status)}
            </p>
          )}
          {update.isPending && <Progress>{update.variables.action === 'feedback'
            ? pick('جارٍ إرسال تقييمك…', 'Sending your feedback…')
            : pick('جارٍ إرسال طلب إعادة الفتح…', 'Sending your reopening request…')}</Progress>}
          {update.isSuccess && <p className="scope-note" role="status">{update.variables.action === 'feedback'
            ? pick('شكراً لك. تم حفظ تقييمك.', 'Thank you. Your feedback has been saved.')
            : pick('تم إرسال طلبك إلى البلدية للمراجعة.', 'Your request was sent to the municipality for review.')}</p>}
          {update.error && (
            <p role="alert" className="staff-error">
              {message(update.error)}
            </p>
          )}
          {query.data.can_feedback && (
            <form className="staff-reason" onSubmit={(e) => submit(e, 'feedback')}>
              <h2>{t('كيف كانت معالجة بلاغك؟')}</h2>
              <label>
                {t('التقييم')}{' '}
                <select name="rating" defaultValue="" required>
                  <option value="">{t('اختر من ١ إلى ٥')}</option>
                  {[1, 2, 3, 4, 5].map((rating) => (
                    <option value={rating} key={rating}>
                      {rating}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {t('ملاحظاتك (اختياري)')}
                <textarea maxLength={600} name="comment" />
              </label>
              <button className="staff-primary" disabled={update.isPending}>
                {t('إرسال التقييم')}
              </button>
            </form>
          )}
          {query.data.can_reopen && (
            <form className="staff-reason" onSubmit={(e) => submit(e, 'reopen')}>
              <h2>{t('هل ما زالت المشكلة قائمة؟')}</h2>
              <label>
                {t('سبب طلب إعادة الفتح')}
                <textarea name="reason" required maxLength={600} />
              </label>
              <button disabled={update.isPending}>{t('طلب إعادة الفتح')}</button>
            </form>
          )}
        </section>
      )}
    </>
  )
}

export default function CitizenPortal() {
  useLanguage()
  const navigate = useNavigate()
  const client = useQueryClient()
  const report = useMatch('/track/:reportId')?.params.reportId
  const [offset, setOffset] = useState(0)
  const [expired, setExpired] = useState(false)
  const [notice, setNotice] = useState('')
  const [exchanging, setExchanging] = useState(() => new URLSearchParams(location.hash.slice(1)).has('t'))
  const sessions = useRef<BroadcastChannel | null>(null)
  const pending = useRef<AbortController | null>(null)
  const expire = useCallback(() => {
    pending.current?.abort()
    setExchanging(false)
    setOffset(0)
    setExpired(true)
    setNotice('')
    void client.cancelQueries({ queryKey: ['citizen'] })
    client.removeQueries({ queryKey: ['citizen'] })
    void navigate('/track', { replace: true })
  }, [client, navigate])
  useEffect(
    () => () => {
      pending.current?.abort()
      client.removeQueries({ queryKey: ['citizen'] })
    },
    [client],
  )
  useEffect(() => {
    if (typeof BroadcastChannel !== 'undefined') {
      sessions.current = new BroadcastChannel('balagh-citizen-session')
      sessions.current.onmessage = expire
    }
    window.addEventListener('citizen-expired', expire)
    return () => {
      sessions.current?.close()
      sessions.current = null
      window.removeEventListener('citizen-expired', expire)
    }
  }, [expire])
  useEffect(() => {
    function exchange() {
      const token = new URLSearchParams(location.hash.slice(1)).get('t')
      if (token === null) return
      pending.current?.abort()
      const controller = new AbortController()
      pending.current = controller
      history.replaceState(history.state, '', location.pathname + location.search)
      setOffset(0)
      setExchanging(true)
      setNotice('')
      void client.cancelQueries({ queryKey: ['citizen'] })
      client.removeQueries({ queryKey: ['citizen'] })
      void api('/citizen/exchange', { ...json({ token }), signal: controller.signal })
        .then(() => {
          if (controller.signal.aborted) return
          sessions.current?.postMessage('changed')
          setExpired(false)
        })
        .catch(() => {
          if (controller.signal.aborted) return
          // A rejected link must never fall back to an earlier visitor's cookie.
          sessions.current?.postMessage('changed')
          expire()
          setNotice(t('انتهت صلاحية الرابط أو تعذّر تفعيله. اطلب رابطاً جديداً من البوت.'))
        })
        .finally(() => {
          if (pending.current === controller) {
            pending.current = null
            setExchanging(false)
          }
        })
    }
    exchange()
    window.addEventListener('hashchange', exchange)
    return () => window.removeEventListener('hashchange', exchange)
  }, [client, expire])

  const query = useQuery({
    queryKey: ['citizen', 'reports', offset],
    staleTime: 30000,
    enabled: !expired && !exchanging && !report,
    queryFn: ({ signal }) => api<Summary[]>(`/citizen/reports?offset=${offset}&limit=${pageSize + 1}`, { signal }),
  })
  const logout = useMutation({
    mutationFn: () => api('/citizen/logout', json({})),
    onSuccess: () => {
      sessions.current?.postMessage('changed')
      expire()
      setNotice(t('تم تسجيل الخروج. يمكنك فتح رابط جديد من تيليغرام.'))
    },
  })
  const needsLink = expired || (query.error instanceof ApiError && [401, 404].includes(query.error.status))
  return (
    <div className="public-shell">
      <header className="public-nav">
        <LanguageSwitch />
        <Link to="/" className="brand">
          {t('بلاغ')}
        </Link>
        {(query.isSuccess || report) && !exchanging && !needsLink && (
          <button onClick={() => logout.mutate()} disabled={logout.isPending} aria-busy={logout.isPending}>
            {t('تسجيل الخروج')}
          </button>
        )}
      </header>
      <main className="tracking-main">
        {notice && <p role="status">{notice}</p>}
        {logout.error && (
          <p role="alert" className="staff-error">
            {message(logout.error)}
          </p>
        )}
        {exchanging ? (
          <Progress>{t('جارٍ التحقق من الرابط…')}</Progress>
        ) : report && !expired ? (
          <Report key={report} reportId={report} />
        ) : (
          <section className="staff-card tracking-card">
            <h1>{t('بلاغاتي')}</h1>
            {!needsLink && query.isPending && <Progress>{t('جارٍ تحميل البلاغات…')}</Progress>}
            {needsLink && (
              <>
                <p>
                  {t('اطلب رابط متابعة خاصاً من البوت باستخدام')} <bdi>/track</bdi>.
                </p>
                <a href="https://t.me/BalaghPS_Bot?start=track" className="cta">
                  {t('افتح البوت')}
                </a>
              </>
            )}
            {query.error && !needsLink && (
              <>
                <p role="alert" className="staff-error">
                  {message(query.error)}
                </p>
                <button onClick={() => void query.refetch()}>{t('إعادة المحاولة')}</button>
              </>
            )}
            {!needsLink && !query.error && !offset && query.data?.length === 0 && (
              <section className="staff-card">
                <p>{t('ليس لديك بلاغات مسجّلة بعد.')}</p>
                <a className="cta" href="https://t.me/BalaghPS_Bot?start=report">
                  {pick('تقديم بلاغ عبر تيليغرام', 'Report via Telegram')}
                </a>
              </section>
            )}
            {!expired && !!query.data?.length && !query.error && (
              <ul className="tracking-list">
                {query.data.slice(0, pageSize).map((entry) => (
                  <li key={entry.id}>
                    <Link to={`/track/${entry.id}`}>
                      <span>
                        <strong>{catalogName(entry.category)}</strong>
                        <small>{date(entry.received_at)}</small>
                      </span>
                      <span>
                        <strong className="status-pill" data-status={entry.status}>
                          {status(entry.status)}
                        </strong>
                        <small>
                          <bdi>{entry.reference}</bdi>
                        </small>
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
            {!needsLink && query.data && (
              <Pages offset={offset} more={query.data.length > pageSize} change={setOffset} />
            )}
          </section>
        )}
      </main>
    </div>
  )
}
