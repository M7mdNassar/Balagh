import { Progress } from '../Progress'
import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router'
import { locale, pick } from '../i18n'
import { api, message, write, type Identity } from './api'

type Letter = {
  id: string
  notification_type: string
  attempt_count: number
  error: string
  created_at: string
  retryable: boolean
}
type Activity = {
  delivery: { sent: number; total: number }
  dead: Letter[]
  more: boolean
  agents: {
    operation: string
    model: string | null
    status: string
    error: string | null
    runs: number
    attempts: number
    failure_pct: number | null
    p95_ms: number | null
  }[]
  failures: { report_id: string; reference: string; outcome: string }[]
}
type Event = { created_at: string; actor_type: string; entity_type: string; action: string }

const base = '/staff/admin/'
function time(value: string) {
  return new Date(value).toLocaleString(locale())
}
function Pages({ offset, more, set }: { offset: number; more: boolean; set: (n: number) => void }) {
  return (
    <div className="staff-actions">
      <button disabled={!offset} onClick={() => set(offset - 25)}>
        {pick('السابق', 'Previous')}
      </button>
      <span>{offset / 25 + 1}</span>
      <button disabled={!more || offset >= 10000} onClick={() => set(offset + 25)}>
        {pick('التالي', 'Next')}
      </button>
    </div>
  )
}

export default function Operations({ identity }: { identity: Identity }) {
  const client = useQueryClient()
  const [offset, page] = useState(0)
  const [opened, open] = useState(false)
  const [busy, lock] = useState(false)
  const [notice, set] = useState('')
  const query = useQuery({
    queryKey: ['staff', 'operations', offset],
    enabled: opened,
    queryFn: () => api<Activity>(base + 'operations?offset=' + offset),
  })
  const data = query.data
  async function act(job: Letter, action: 'retry' | 'archive') {
    if (
      busy ||
      !confirm(
        action === 'retry'
          ? pick(
              'إعادة المحاولة حتى ثلاث مرات؟ قد يتكرر الإشعار.',
              'Allow three more attempts? Delivery may be duplicated.',
            )
          : pick('أرشفة الإشعار دون إرساله؟', 'Archive without sending?'),
      )
    )
      return
    lock(true)
    try {
      await api(base + 'notifications/' + job.id, write(identity, { action, attempts: job.attempt_count }))
      set(pick('تم تسجيل الإجراء', 'Action recorded'))
      page(0)
    } catch (e) {
      set(message(e))
    } finally {
      await Promise.all(
        ['operations', 'events', 'controls'].map((key) =>
          client.invalidateQueries({ queryKey: ['staff', key] }),
        ),
      )
      lock(false)
    }
  }
  return (
    <>
      <details onToggle={(e) => open(e.currentTarget.open)}>
        <summary>
          {pick('تشخيص المعالجة والإشعارات المتوقفة', 'Processing diagnostics and dead letters')}
        </summary>
        {busy && <Progress>{pick('جارٍ تسجيل الإجراء…', 'Recording action…')}</Progress>}
        <button disabled={busy || query.isFetching} onClick={() => void query.refetch()}>{pick('تحديث', 'Refresh')}</button>
        {query.error ? (
          <p role="alert">{message(query.error)}</p>
        ) : !data ? (
          <Progress>
            {pick('تحميل سجل التشغيل…', 'Loading operations…')}
          </Progress>
        ) : (
          <>
            <h3>{pick('آخر سبعة أيام حسب تاريخ الإنشاء', 'Created in the last seven days')}</h3>
            <p>
              {pick('الإشعارات المرسلة من الإجمالي', 'Notifications sent out of total')} ·{' '}
              {data.delivery.sent} / {data.delivery.total}
              {data.delivery.total > 0 &&
                ' · ' + Math.round((100 * data.delivery.sent) / data.delivery.total) + '%'}
            </p>
            <div style={{ overflowX: 'auto' }} tabIndex={0}>
              <table>
                <thead>
                  <tr>
                    <th>{pick('المهمة والنموذج', 'Operation and model')}</th>
                    <th>{pick('الحالة والخطأ', 'Status and error')}</th>
                    <th>{pick('المهام / المحاولات', 'Runs / attempts')}</th>
                    <th>{pick('فشل المهمة ٪', 'Operation failure %')}</th>
                    <th>{pick('المئين ٩٥ للمدة بالمللي ثانية', 'p95 duration (ms)')}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.agents.map((a, i) => (
                    <tr key={i}>
                      <td>
                        <bdi>
                          {a.operation} · {a.model ?? '—'}
                        </bdi>
                      </td>
                      <td>
                        <bdi>
                          {a.status} {a.error}
                        </bdi>
                      </td>
                      <td>
                        {a.runs} / {a.attempts}
                      </td>
                      <td>{a.failure_pct ?? 0}</td>
                      <td>{a.p95_ms ?? '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <h3>
              {pick(
                'آخر تحليل غير مكتمل لكل بلاغ · حتى ٢٥',
                'Latest incomplete analysis per report · up to 25',
              )}
            </h3>
            {data.failures.map((r) => (
              <p key={r.report_id}>
                <Link to={'/staff/reports/' + r.report_id}>
                  <bdi>{r.reference}</bdi> · {r.outcome}
                </Link>
              </p>
            ))}
            <h3>{pick('الإشعارات المتوقفة · كل الفترات', 'Dead notifications · all dates')}</h3>
            {notice && <p role="status">{notice}</p>}
            {!data.dead.length && <p>{pick('لا توجد إشعارات متوقفة', 'No dead letters')}</p>}
            {data.dead.map((j) => (
              <article key={j.id}>
                <p>
                  <bdi>
                    {j.id.slice(0, 8)} ·{' '}
                    {j.notification_type === 'QUESTION_FAILED'
                      ? pick('إشعار تعذّر الإجابة', 'Question failure notice')
                      : j.notification_type}{' '}
                    · {j.error}
                  </bdi>{' '}
                  · {time(j.created_at)} · {pick('المحاولات', 'Attempts')} {j.attempt_count}
                </p>
                {j.retryable ? (
                  <button disabled={busy} onClick={() => void act(j, 'retry')}>
                    {pick('إعادة المحاولة', 'Retry')}
                  </button>
                ) : (
                  <span>{pick('غير صالح لإعادة الإرسال', 'Ineligible for retry')}</span>
                )}
                <button disabled={busy} onClick={() => void act(j, 'archive')}>
                  {pick('أرشفة', 'Archive')}
                </button>
              </article>
            ))}
            <Pages more={data.more} offset={offset} set={page} />
          </>
        )}
      </details>
      <Audit />
    </>
  )
}

function Audit() {
  const [offset, page] = useState(0)
  const [prefix, filter] = useState('')
  const [opened, open] = useState(false)
  const query = useQuery({
    queryKey: ['staff', 'events', prefix, offset],
    enabled: opened,
    queryFn: () => api<Event[]>(base + 'events?action=' + encodeURIComponent(prefix) + '&offset=' + offset),
  })
  return (
    <details onToggle={(e) => open(e.currentTarget.open)}>
      <summary>{pick('تصفح سجل التدقيق', 'Browse audit history')}</summary>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          filter(String(new FormData(e.currentTarget).get('action')))
          page(0)
        }}
      >
        <label>
          {pick('بداية رمز الإجراء', 'Action prefix')}
          <input name="action" placeholder="NOTIFICATION" dir="ltr" maxLength={80} pattern="[a-zA-Z0-9_]*" />
        </label>
        <button disabled={query.isFetching}>{pick('بحث', 'Search')}</button>
      </form>
      {query.isFetching && <Progress>{pick('جارٍ تحميل السجل…', 'Loading audit history…')}</Progress>}
      {query.error ? (
        <p role="alert">{message(query.error)}{' '}
          <button disabled={query.isFetching} onClick={() => void query.refetch()}>{pick('إعادة المحاولة', 'Retry')}</button>
        </p>
      ) : (
        query.data?.slice(0, 25).map((r, i) => (
          <p key={i}>
            {time(r.created_at)} ·{' '}
            <bdi>
              {r.actor_type} · {r.entity_type} · {r.action}
            </bdi>
          </p>
        ))
      )}
      <Pages offset={offset} more={query.data?.length === 26} set={page} />
    </details>
  )
}
