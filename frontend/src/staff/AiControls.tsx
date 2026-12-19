import { Progress } from '../Progress'
import { useQuery } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { locale, pick } from '../i18n'
import { api, message, write, type Identity } from './api'

const features = {
  speech: ['تفريغ الصوت', 'Voice transcription'],
  vision: ['وصف الصور', 'Image descriptions'],
  citizen: ['إجابات المواطنين', 'Citizen answers'],
  employee: ['إجابات الموظفين', 'Staff answers'],
  policy: ['مراجع التحليل', 'Policy evidence'],
  analytics: ['اقتراح مؤشرات الإحصاءات', 'Analytics suggestions'],
  semantic: ['التشابه الدلالي', 'Semantic matching'],
} as const

type Feature = keyof typeof features
type Controls = { disabled: Feature[]; monthly_requests: number | null }
type Usage = {
  operation: string
  provider: string
  model: string
  state: string
  error_code: string | null
  attempts: number
  tokens: number | null
  measured: number
  latest: string
}
type Snapshot = {
  controls: Controls
  used: number
  api: Record<string, boolean>
  worker: {
    questions_7d?: { cited: number; abstained: number; generation_failed: number; delivery_failed: number } | null
    pending_questions: number
    failed_questions: number
    sampled_at: string
    fresh: boolean
    capabilities: Record<string, boolean>
  } | null
  usage: Usage[]
}

function names() {
  return {
    ...features,
    analysis: ['تحليل البلاغ', 'Report analysis'],
    priority: ['الأولوية', 'Priority'],
    triage: ['التصنيف', 'Triage'],
    index: ['فهرسة المستندات', 'Indexing'],
    citizen_query: ['تضمين سؤال المواطن', 'Citizen query embedding'],
    employee_query: ['تضمين سؤال الموظف', 'Staff query embedding'],
  } as const
}

function name(key: string) {
  const label = names()[key as keyof ReturnType<typeof names>]
  return label ? pick(label[0], label[1]) : key
}

function capability(value: boolean | undefined) {
  if (value == null) return pick('غير مؤكد', 'Unknown')
  return value ? pick('مهيأ', 'Configured') : pick('غير متاح', 'Unavailable')
}

const path = '/staff/admin/ai'
export default function AiControls({ identity }: { identity: Identity }) {
  const [opened, open] = useState(false)
  const [saving, busy] = useState(false)
  const [notice, set] = useState('')
  const query = useQuery({
    queryKey: ['staff', path],
    queryFn: ({ signal }) => api<Snapshot>(path, { signal }),
    enabled: opened,
    retry: false,
  })
  const data = query.data
  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (!data || saving) return
    const form = new FormData(e.currentTarget)
    const limit = String(form.get('limit') ?? '')
    const updated = {
      disabled: Object.keys(features).filter((key) => !form.has(key)),
      monthly_requests: limit === '' ? null : Number(limit),
    }
    if (
      !confirm(
        pick('تطبيق الإعدادات على الطلبات الجديدة للبلدية؟', 'Apply settings to new municipal requests?'),
      )
    )
      return
    busy(true)
    try {
      await api(path, { ...write(identity, { previous: data.controls, updated }), method: 'PUT' })
      set(pick('حُفظت الإعدادات', 'Settings saved'))
    } catch (error) {
      set(message(error))
    } finally {
      await query.refetch()
      busy(false)
    }
  }
  const worker = data?.worker
  return (
    <details onToggle={(e) => open(e.currentTarget.open)}>
      <summary>{pick('الذكاء الاصطناعي والاستهلاك الشهري', 'AI controls and monthly usage')}</summary>
      <button disabled={query.isFetching || saving} onClick={() => void query.refetch()}>
        {pick('تحديث', 'Refresh')}
      </button>
      {saving && <Progress>{pick('جارٍ حفظ الإعدادات…', 'Saving settings…')}</Progress>}
      {query.error ? (
        <p role="alert">{message(query.error)}</p>
      ) : !data ? (
        <Progress>
          {pick('تحميل إعدادات الذكاء الاصطناعي…', 'Loading AI controls…')}
        </Progress>
      ) : (
        <>
          <p role="status">
            {worker?.fresh
              ? pick('آخر اتصال للمعالج', 'Worker check-in')
              : pick('لا يوجد اتصال حديث للمعالج', 'No recent worker heartbeat')}{' '}
            {worker && new Date(worker.sampled_at).toLocaleString(locale())}
          </p>
          {worker && (
            <p>
              {pick('الأسئلة عند آخر اتصال', 'Questions at last check-in')} ·{' '}
              {pick('قيد الانتظار', 'Pending')} {worker.pending_questions} · {pick('متعذرة', 'Failed')}{' '}
              {worker.failed_questions}
            </p>
          )}
          {worker?.questions_7d && (
            <section className="scope-note">
              <h3>{pick('إجابات المواطنين خلال ٧ أيام حتى آخر اتصال', 'Citizen replies in the seven days before check-in')}</h3>
              <dl className="reply-counts">
                {([
                  ['cited', pick('أُرسلت بمصادر', 'Sent with sources')],
                  ['abstained', pick('أدلة غير كافية', 'Insufficient evidence')],
                  ['generation_failed', pick('تعذّر الإعداد', 'Generation failed')],
                  ['delivery_failed', pick('تعذّر الإرسال', 'Delivery failed')],
                ] as const).map(([key, title]) => (
                  <div key={key} data-alert={key.endsWith('_failed') && !!worker.questions_7d?.[key]}>
                    <dt>{title}</dt>
                    <dd>{worker.questions_7d?.[key].toLocaleString(locale())}</dd>
                  </div>
                ))}
              </dl>
            </section>
          )}
          <p>
            {pick(
              'نجاح طلب النموذج لا يضمن قبول المصادر أو وصول الإجابة. يعرض الجدول محاولات الشهر.',
              'Monthly model attempts below do not confirm that citations passed or replies arrived.',
            )}
          </p>
          <p>
            API ·{' '}
            {Object.entries(data.api)
              .map(([key, ok]) => name(key) + ' — ' + capability(ok))
              .join(' / ')}
          </p>
          {worker?.fresh && (
            <p>
              Worker ·{' '}
              {Object.entries(worker.capabilities)
                .map(([key, ok]) => name(key) + ' — ' + capability(ok))
                .join(' / ')}
            </p>
          )}
          <form key={JSON.stringify(data.controls)} onSubmit={save}>
            <fieldset disabled={saving}>
              <legend>
                {pick('الوظائف المسموحة ضمن إعدادات الخادم', 'Allowed within server configuration')}
              </legend>
              {(Object.keys(features) as Feature[]).map((key) => (
                <label key={key}>
                  <input type="checkbox" name={key} defaultChecked={!data.controls.disabled.includes(key)} />{' '}
                  {name(key)}
                </label>
              ))}
              <label>
                {pick('حد طلبات Groq الشهري', 'Monthly Groq request limit')}
                <input
                  type="number"
                  name="limit"
                  min={0}
                  max={10000000}
                  step={1}
                  defaultValue={data.controls.monthly_requests ?? ''}
                />
              </label>
              <p>
                {pick(
                  'صفر يوقف الطلبات المستضافة. الحقل الفارغ يلغي الحد المحلي.',
                  'Zero blocks hosted requests. Blank removes the local limit.',
                )}
              </p>
              <button>{pick('حفظ إعدادات البلدية', 'Save municipal settings')}</button>
            </fieldset>
          </form>
          {notice && <p role="status">{notice}</p>}
          <h3>{pick('الشهر الحالي بتوقيت فلسطين', 'Current month in Palestine time')}</h3>
          <p>
            Groq · {data.used} / {data.controls.monthly_requests ?? pick('بلا حد محلي', 'No local cap')}
          </p>
          <p>
            {pick(
              'الحد يشمل المحاولات الفاشلة والمحجوزة. راجع فاتورة المزوّد للتكلفة الفعلية. الرموز تخص الاستجابات المقاسة فقط.',
              'Reservations and failures count toward the limit. Check the provider invoice for actual cost. Tokens cover measured responses only.',
            )}
          </p>
          {data.usage.length ? (
            <div className="usage-scroll" tabIndex={0}>
              <table>
                <thead>
                  <tr>
                    <th>{pick('العملية والنموذج', 'Operation and model')}</th>
                    <th>{pick('الحالة والسبب', 'Outcome and reason')}</th>
                    <th>{pick('المحاولات', 'Attempts')}</th>
                    <th>{pick('الرموز / الاستجابات المقاسة', 'Tokens / measured responses')}</th>
                    <th>{pick('آخر محاولة', 'Last attempt')}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.usage.map((row, i) => (
                    <tr key={i}>
                      <td>
                        {name(row.operation)}
                        <br />
                        <bdi>
                          {row.provider} · {row.model}
                        </bdi>
                      </td>
                      <td>
                        <bdi>
                          {row.state} {row.error_code}
                        </bdi>
                      </td>
                      <td>{row.attempts}</td>
                      <td>
                        {row.tokens ?? '—'} / {row.measured}
                      </td>
                      <td>{new Date(row.latest).toLocaleString(locale())}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p>{pick('لم تسجل محاولات بعد.', 'No attempts recorded yet.')}</p>
          )}
        </>
      )}
    </details>
  )
}
