import { Progress } from '../Progress'
import { csvCell } from './csv'
import { useState } from 'react'
import { Link } from 'react-router'
import { HotspotMap } from '../ReportMap'
import { useMutation, useQuery } from '@tanstack/react-query'
import { pick, locale, catalogName } from '../i18n'
import { api, write, message, type Identity } from './api'

type Filter = {
  start: string
  end: string
  department: string | null
  category: string | null
  question: string
  selected?: string[]
  period?: string | null
}
type Value = number | string | null
type Row = Record<string, Value>
type Output = { filters: Filter; results: Record<string, Row[]>; refused: boolean }
type Option = { id: string; name: string }
const labels: Record<string, [string, string]> = {
  response_comparison: ['مقارنة سرعة المراجعة', 'Review speed comparison'],
  previous_review_h: ['متوسط الساعات السابق', 'Previous mean hours'],
  reviewed: ['تمت مراجعتها', 'Reviewed'],
  previous_reviewed: ['تمت مراجعتها سابقاً', 'Previously reviewed'],
  daily_flow: ['حركة البلاغات', 'Report flow'],
  resolved: ['حُلّت', 'Resolved'],
  report_statistics: ['حالات البلاغات', 'Report statistics'],
  department_workload: ['عبء الأقسام', 'Department workload'],
  date_range_comparison: ['الفترة السابقة', 'Period comparison'],
  overdue_reports: ['البلاغات المتأخرة', 'Overdue reports'],
  geographic_aggregation: ['تجمعات البلاغات', 'Report clusters'],
  category_distribution: ['توزيع التصنيفات', 'Category distribution'],
  feedback_analysis: ['رضا المواطنين', 'Citizen feedback'],
  employee_load: ['عبء العمل المفتوح حسب الموظف', 'Open workload by employee'],
  department_overdue: ['البلاغات المتأخرة حسب القسم المسند إليه', 'Overdue by assigned department'],
  category_growth: ['التصنيفات التي زادت', 'Growing categories'],
  increase: ['الزيادة', 'Increase'],
  agents: ['تنفيذ خطوات التحليل', 'Analysis steps'],
  succeeded: ['ناجحة', 'Succeeded'],
  failed: ['متعثّرة', 'Failed'],
  unfinished: ['قيد التنفيذ أو الانتظار', 'In progress or retrying'],
  suggestions: ['المقترحات', 'Suggestions'],
  timing: ['الأوقات والأهداف', 'Times and targets'],
  label: ['المجموعة', 'Group'],
  reports: ['البلاغات', 'Reports'],
  previous: ['السابق', 'Previous'],
  active: ['مفتوح', 'Open'],
  assigned: ['مسند', 'Assigned'],
  overdue: ['متأخر', 'Overdue'],
  mean_hours_overdue: ['متوسط ساعات التأخر', 'Mean hours overdue'],
  share_pct: ['الحصة ٪', 'Share %'],
  ratings: ['التقييمات', 'Ratings'],
  mean_rating: ['متوسط التقييم', 'Average rating'],
  delay_mentions: ['ذكر التأخير', 'Delay mentions'],
  thanks_mentions: ['ذكر الشكر', 'Thanks mentions'],
  runs: ['المرات', 'Runs'],
  mean_ms: ['المتوسط بالمللي ثانية', 'Mean ms'],
  failed_pct: ['الفشل ٪', 'Failed %'],
  review_mean_h: ['متوسط ساعات المراجعة', 'Mean review hours'],
  review_median_h: ['وسيط ساعات المراجعة', 'Median review hours'],
  resolution_mean_h: ['متوسط ساعات الحل', 'Mean resolution hours'],
  resolution_median_h: ['وسيط ساعات الحل', 'Median resolution hours'],
  review_met_pct: ['المراجعة في الوقت ٪', 'Review on time %'],
  resolution_met_pct: ['الحل في الوقت ٪', 'Resolution on time %'],
  reassigned_pct: ['تغيير الإسناد ٪', 'Reassigned %'],
  reopen_requested: ['طلبات إعادة الفتح', 'Reopen requests'],
  SUBMITTED: ['جديد', 'Submitted'],
  UNDER_REVIEW: ['قيد المراجعة', 'Under review'],
  ACCEPTED: ['مقبول', 'Accepted'],
  NEEDS_INFORMATION: ['بانتظار المعلومات', 'Needs information'],
  IN_PROGRESS: ['قيد التنفيذ', 'In progress'],
  RESOLVED: ['تم الحل', 'Resolved'],
  REJECTED: ['مرفوض', 'Rejected'],
  CLOSED: ['مغلق', 'Closed'],
  PENDING: ['معلق', 'Pending'],
  APPLIED: ['مطبّق', 'Applied'],
  DISMISSED: ['مستبعد', 'Dismissed'],
  triage: ['التصنيف', 'Triage'],
  location: ['فحص الموقع المحلي', 'Local location check'],
  priority: ['الأولوية', 'Priority'],
}
const name = (k: string) => (labels[k] ? pick(...labels[k]) : catalogName(k))
const asDate = (before: number) =>
  new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Hebron' }).format(Date.now() - before * 86400000)
function exportFile(data: Output) {
  const rows: Value[][] = [['start', 'end', 'department', 'category', 'metric', 'group', 'field', 'value']]
  const { start, end, department, category } = data.filters
  for (const [metric, groups] of Object.entries(data.results)) {
    if (metric === 'employee_load') continue
    for (const row of groups)
      for (const [field, value] of Object.entries(row)) {
        if (field !== 'label') rows.push([start, end, department, category, metric, row.label, field, value])
      }
  }
  const link = document.createElement('a')
  link.href = URL.createObjectURL(
    new Blob(['\uFEFF' + rows.map((r) => r.map(csvCell).join(',')).join('\r\n')], {
      type: 'text/csv;charset=utf-8',
    }),
  )
  link.download =
    'balagh-' + (data.filters.period ? data.filters.period + '-' : '') + start + '-' + end + '.csv'
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}

export default function Analytics({ identity }: { identity: Identity }) {
  const [filters, apply] = useState<Filter>({
    start: asDate(29),
    end: asDate(0),
    department: null,
    category: null,
    question: '',
  })
  const options = useQuery({
    queryKey: ['staff', 'metrics-filters'],
    queryFn: ({ signal }) => api<{ departments: Option[]; categories: Option[]; suggestions: boolean }>('/staff/analytics/filters', { signal }),
  })
  const dashboard = useQuery({
    queryKey: ['staff', 'metrics', filters],
    // A submitted question produces an audit event. Never resubmit on tab focus.
    refetchOnWindowFocus: !filters.question,
    refetchOnReconnect: !filters.question,
    queryFn: ({ signal }) => api<Output>('/staff/analytics', { ...write(identity, filters), signal }),
    retry: false,
  })
  const [question, setQuestion] = useState('')
  const proposal = useMutation({
    mutationFn: (question: string) =>
      api<{ tools: string[] }>('/staff/analytics/suggest', write(identity, { question })),
    retry: false,
  })
  function changeQuestion(value: string) {
    setQuestion(value)
    proposal.reset()
  }
  const data = dashboard.error ? undefined : dashboard.data
  const questions = [
    pick('قارن أوقات المراجعة', 'Compare review times'),
    pick('ما التصنيفات التي زادت؟', 'Which categories grew?'),
    pick('كم عدد البلاغات', 'How many reports'),
    pick('عبء الأقسام', 'Department workload'),
    pick('قارن الفترات', 'Compare periods'),
    pick('كم عدد البلاغات المتأخرة', 'Overdue reports'),
    pick('أين تتركز البلاغات', 'Hotspots'),
    pick('البلاغات حسب التصنيف', 'Reports by category'),
    pick('متوسط التقييم', 'Average rating'),
  ]
  return (
    <div className="metrics">
      <section className="staff-card">
        <h1>{pick('إحصاءات الخدمة', 'Service analytics')}</h1>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            const fields = new FormData(e.currentTarget)
            const value = (key: string) => String(fields.get(key) ?? '')
            const action = (e.nativeEvent as SubmitEvent).submitter?.getAttribute('value')
            const period = action === 'week' || action === 'month' ? action : null
            const example = action?.startsWith('example:') ? action.slice(8) : ''
            const text = period || action === 'overview' ? '' : example || question.trim()
            const next = {
              period,
              start: value('start'),
              end: value('end'),
              department: value('department') || null,
              category: value('category') || null,
              question: text,
              selected: action === 'confirmed' ? proposal.data?.tools : undefined,
            }
            changeQuestion(text)
            if (JSON.stringify(next) === JSON.stringify(filters)) void dashboard.refetch()
            else apply(next)
          }}
        >
          <label>
            {pick('من', 'From')}
            <input type="date" required name="start" defaultValue={filters.start} />
          </label>
          <label>
            {pick('إلى', 'To')}
            <input type="date" required name="end" defaultValue={filters.end} />
          </label>
          <label>
            {pick('القسم', 'Department')}
            <select name="department">
              {identity.staff.role === 'ADMIN' && <option value="">{pick('الكل', 'All')}</option>}
              {options.data?.departments.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            {pick('التصنيف', 'Category')}
            <select name="category">
              <option value="">{pick('الكل', 'All')}</option>
              {options.data?.categories.map((o) => (
                <option key={o.id} value={o.id}>
                  {catalogName(o.name)}
                </option>
              ))}
            </select>
          </label>
          <div className="metric-actions">
            <button value="overview" disabled={dashboard.isFetching}>
              {pick('عرض كل المؤشرات', 'Show all metrics')}
            </button>
            <button disabled={dashboard.isFetching} value="week">
              {pick('آخر ٧ أيام مكتملة', 'Last 7 complete days')}
            </button>
            <button disabled={dashboard.isFetching} value="month">
              {pick('الشهر السابق', 'Previous month')}
            </button>
          </div>
          <small>{pick(
            'التقريران الأسبوعي والشهري يستخدمان القسم والتصنيف فقط ويستبعدان أسماء الموظفين.',
            'Weekly and monthly reports use only department and category filters and omit staff names.',
          )}</small>
          <section className="metric-ask">
            <h2>{pick('اسأل عن أداء الخدمة', 'Ask about service performance')}</h2>
            <div className="metric-actions examples">
              {[questions[0], questions[1], questions[5], questions[6]].map((q) => (
                <button key={q} value={'example:' + q} disabled={dashboard.isFetching}>{q}</button>
              ))}
            </div>
            <div className="metric-actions">
              <label className="metrics-question">
                {pick('سؤال عن مؤشر واحد', 'Ask about one metric')}
                <input dir="auto" name="question" list="tools" maxLength={160}
                  value={question} onChange={(e) => changeQuestion(e.target.value)}
                  placeholder={pick('مثلاً، كم عدد بلاغات الطرق هذا الشهر؟', 'How many road reports this month?')}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                      e.preventDefault()
                      e.currentTarget.form?.querySelector<HTMLButtonElement>('.staff-primary')?.click()
                    }
                  }} />
              </label>
              <datalist id="tools">
                {questions.map((q) => <option value={q} key={q} />)}
              </datalist>
              <button className="staff-primary" disabled={dashboard.isFetching || proposal.isPending || !question.trim()}>
                {pick('عرض الإجابة', 'Show answer')}
              </button>
            </div>
            <small>{pick(
              'المدة المذكورة في السؤال تحل محل التاريخين. تُسجّل الأسئلة للتدقيق، فلا تكتب معلومات شخصية.',
              'Named periods override the dates. Questions are audited. Omit personal information.',
            )}</small>
            {options.data?.suggestions && <>
              <div className="metric-actions">
                <button type="button" aria-busy={proposal.isPending} disabled={!question.trim() || proposal.isPending || dashboard.isFetching}
                  onClick={() => proposal.mutate(question.trim())}>
                  {proposal.isPending ? pick('جارٍ الاقتراح…', 'Suggesting…') :
                    pick('اقتراح مؤشرات بالذكاء الاصطناعي', 'Suggest metrics with AI')}
                </button>
                <small>{pick(
                  'للأسئلة المركّبة، يرسل هذا الزر نص السؤال فقط إلى Groq.',
                  'For compound questions, this button sends only your question to Groq.',
                )}</small>
              </div>
              {proposal.isError && <p role="alert">{pick(
                'تعذّر الاقتراح. اختر سؤالاً جاهزاً أو اعرض كل المؤشرات.',
                'Suggestions unavailable. Try a preset or show all metrics.',
              )}</p>}
              {proposal.data && <div role="status">
                {proposal.data.tools.length ? <>
                  <strong>{proposal.data.tools.map(name).join(' · ')}</strong>
                  <p>{pick(
                    'راجع التواريخ والقسم والتصنيف أعلاه. ستُستخدم هذه الحقول فقط حتى لو ذكرت غيرها في السؤال.',
                    'Check the dates, department and category above. Only these fields set the scope, even if the question differs.',
                  )}</p>
                  <button value="confirmed" className="staff-primary" disabled={dashboard.isFetching}>
                    {pick('حساب المؤشرات المقترحة', 'Calculate suggested metrics')}
                  </button>
                </> : pick('لا يوجد مؤشر مناسب. اختر مثالاً.', 'No matching metric. Try a preset.')}
              </div>}
            </>}
          </section>
        </form>
        {dashboard.isFetching && <Progress>{pick('جارٍ الحساب…', 'Calculating…')}</Progress>}
        {(dashboard.error || options.error) && (
          <p role="alert">
            {message(dashboard.error || options.error)}{' '}
            <button disabled={dashboard.isFetching || options.isFetching} onClick={() => {
              if (dashboard.error) void dashboard.refetch()
              if (options.error) void options.refetch()
            }}>{pick('إعادة المحاولة', 'Retry')}</button>
          </p>
        )}
        {data?.refused && (
          <p role="status">
            {pick(
              'السؤال غير واضح أو غير مدعوم. اسأل عن مؤشر واحد أو اختر مثالاً.',
              'Unsupported or ambiguous. Ask for one metric or choose an example.',
            )}
          </p>
        )}
        {data && !data.refused && (
          <>
            {data.filters.period && (
              <section aria-live="polite">
                <h2>
                  {data.filters.period === 'month'
                    ? pick('التقرير الشهري', 'Monthly management report')
                    : pick('التقرير الأسبوعي', 'Weekly management report')}
                </h2>
                <p>{name('reports')} · {data.results.date_range_comparison[0].reports} · {summary('date_range_comparison', data.results.date_range_comparison)}</p>
                <p>
                  {name('overdue_reports')} ·{' '}
                  {data.results.overdue_reports.reduce((total, row) => total + Number(row.reports), 0)}
                </p>
                <p>{summary('timing', data.results.timing)}</p>
                <p>{summary('feedback_analysis', data.results.feedback_analysis)}</p>
              </section>
            )}
            <h2>{data.filters.question || pick('النتائج', 'Results')}</h2>
            <p>
              <bdi>
                {data.filters.start} – {data.filters.end}
              </bdi>{' '}
              ·{' '}
              {options.data?.departments.find((x) => x.id === data.filters.department)?.name ??
                pick('النطاق المصرح', 'Authorized scope')}{' '}
              ·{' '}
              {options.data?.categories.find((x) => x.id === data.filters.category)?.name ??
                pick('كل التصنيفات', 'All categories')}
            </p>
            {data.filters.selected?.length ? <p>{pick(
              'حُسبت المؤشرات حسب المرشحات المعروضة. لا تثبت الأرقام سبب التغيّر.',
              'Calculated with the displayed filters. These figures cannot establish causes.',
            )}</p> : null}
            {data.filters.question && <p>
              {pick('الفترة السابقة', 'Previous period')} · <bdi dir="ltr">{previousRange(data.filters)}</bdi>
            </p>}
            <details open={Boolean(data.filters.question)}>
              <summary>{pick('كيف تُحسب النتائج؟', 'How are results calculated?')}</summary>
              <p>
                {pick(
                  'حسب تاريخ الاستلام المحلي والحالة الحالية. الفترة السابقة مساوية في الطول. الأوقات بالساعات من الاستلام حتى أول مراجعة أو الحل المسجل، والالتزام بين الحالات ذات المواعيد المعروفة والمنجزة.',
                  'Reports received on these local dates, grouped by current status. Previous means the preceding equal interval. Times run from receipt to first review or recorded resolution. Compliance includes completed events with known targets.',
                )}
              </p>
              <p>
                {pick(
                  'التأخر عن الهدف الحالي. التقييم من ٥ والإشارات بالكلمات. الخلايا الجغرافية ٠٫٠١ درجة بثلاثة بلاغات فأكثر. حتى ٦٠ مجموعة لكل جدول. عبء العمل ليس تقييماً للموظف.',
                  'Overdue uses current targets. Ratings use a 5-point scale and mentions use keywords. Grid cells span 0.01° and require three reports. Up to 60 groups per table. Workload counts describe assignments only.',
                )}
              </p>
            </details>
            <button onClick={() => exportFile(data)}>{pick('تنزيل الجداول', 'Download tables')} · CSV</button>
          </>
        )}
      </section>
      {data && !dashboard.error && data.results.daily_flow && (
        <Flow key={JSON.stringify(data.filters)} data={data} />
      )}
      {data?.results.agents && data.results.suggestions && (
        <ReviewOutcomes agents={data.results.agents} suggestions={data.results.suggestions} />
      )}
      {data &&
        !dashboard.error &&
        Object.entries(data.results)
          .filter(([tool]) => tool !== 'daily_flow')
          .map(([tool, rows]) => (
            <section key={tool} className="staff-card">
              <h2>{name(tool)}</h2>
              {data.filters.question && rows.length > 0 && <p role="status">{summary(tool, rows)}</p>}
              {tool === 'geographic_aggregation' && <HotspotMap rows={rows} />}
              {rows.length === 0 ? (
                <p>{tool === 'geographic_aggregation'
                  ? pick('لا توجد خلية تضم ثلاثة بلاغات محددة الموقع على الأقل.', 'No cell has at least three geolocated reports.')
                  : tool === 'category_growth' ? pick('لم يرتفع عدد البلاغات في أي تصنيف.', 'No category increased.')
                  : pick('لا توجد بيانات', 'No data')}</p>
              ) : (
                <div style={{ overflowX: 'auto' }} tabIndex={0}>
                  <table>
                    <thead>
                      <tr>
                        {Object.keys(rows[0]).map((k) => (
                          <th key={k} scope="col">
                            {name(k)}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {rows.map((r, i) => (
                        <tr key={i}>
                          {Object.entries(r).map(([k, v]) => (
                            <td key={k}>
                              {tool === 'report_statistics' && k === 'label' && typeof v === 'string' ? (
                                <Link to={queue(data.filters, { state: v })}>{name(v)}</Link>
                              ) : typeof v === 'number' ? (
                                v.toLocaleString(locale())
                              ) : v ? (
                                name(v)
                              ) : (
                                '—'
                              )}
                              {k === 'reports' && typeof v === 'number' && (
                                <meter
                                  style={{ display: 'block', accentColor: '#08736c' }}
                                  aria-label={name(k)}
                                  min={0}
                                  max={Math.max(1, ...rows.map((x) => Number(x.reports)))}
                                  value={v}
                                />
                              )}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          ))}
    </div>
  )
}

function ReviewOutcomes({ agents, suggestions }: { agents: Row[]; suggestions: Row[] }) {
  const modelSteps = agents.filter((r) => r.label === 'triage' || r.label === 'priority')
  if (!modelSteps.length && !suggestions.length) return null
  const count = (key: string) => modelSteps.reduce((total, r) => total + Number(r[key] ?? 0), 0)
  const decisions = (key: string) => Number(suggestions.find((r) => r.label === key)?.suggestions ?? 0)
  const applied = decisions('APPLIED')
  const dismissed = decisions('DISMISSED')
  const completed = count('succeeded') + count('failed')
  const percent = (part: number, total: number) => total
    ? (part / total).toLocaleString(locale(), { style: 'percent', maximumFractionDigits: 1 })
    : '—'
  return (
    <section className="staff-card review-outcomes">
      <h2>{pick('من التحليل إلى قرار الموظف', 'From analysis to staff decisions')}</h2>
      <dl className="reply-counts">
        <div>
          <dt>{pick('نجاح التصنيف والأولوية', 'Triage and priority success')}</dt>
          <dd>{percent(count('succeeded'), completed)}</dd>
          <small>{pick('خطوات ناجحة من المكتملة', 'Successful / finished steps')} · <bdi dir="ltr">{count('succeeded')} / {completed}</bdi></small>
        </div>
        <div>
          <dt>{pick('توصيات طبّقها الموظفون', 'Suggestions applied by staff')}</dt>
          <dd>{applied.toLocaleString(locale())}</dd>
          <small>{pick('مستبعدة', 'Dismissed')} · {dismissed.toLocaleString(locale())}</small>
        </div>
        <div data-alert={count('failed') > 0}>
          <dt>{pick('خطوات متعثّرة', 'Failed steps')}</dt>
          <dd>{count('failed').toLocaleString(locale())}</dd>
          <small>{name('unfinished')} · {count('unfinished').toLocaleString(locale())}</small>
        </div>
      </dl>
      <p>{pick(
        'تشمل كل نسخ التحليل للبلاغات الواردة ضمن المرشحات. النجاح يعني اكتمال التنفيذ ولا يقيس الدقة. بعض المقترحات، مثل الموقع، للمراجعة فقط.',
        'Includes all analysis versions for reports in this filter. Success measures execution, not accuracy. Some suggestions, including location, are advisory only.',
      )}</p>
    </section>
  )
}

function previousRange({ start, end }: Filter) {
  const first = Date.parse(start)
  const day = 86400000
  const iso = (ms: number) => new Date(ms).toISOString().slice(0, 10)
  return iso(first - (Date.parse(end) - first + day)) + ' – ' + iso(first - day)
}

function summary(tool: string, rows: Row[]) {
  const r = rows[0]
  const missing = pick('لا توجد بيانات كافية', 'Insufficient data')
  if (tool === 'response_comparison') {
    if (r.review_mean_h == null || r.previous_review_h == null) return missing
    const delta = Number(r.review_mean_h) - Number(r.previous_review_h)
    if (!delta) return pick('لم يتغيّر متوسط وقت المراجعة', 'Mean review time was unchanged')
    const hours = Math.abs(delta).toLocaleString(locale(), { maximumFractionDigits: 1 })
    return delta < 0
      ? pick(`أصبحت المراجعة أسرع بمتوسط ${hours} ساعة`, `Review averaged ${hours} hours faster`)
      : pick(`أصبحت المراجعة أبطأ بمتوسط ${hours} ساعة`, `Review averaged ${hours} hours slower`)
  }
  if (tool === 'category_growth')
    return name(String(r.label)) + ' · ' + name('increase') + ' ' + r.increase
  if (tool === 'timing')
    return ['review_mean_h', 'resolution_mean_h']
      .map((key) => name(key) + ' · ' + (r[key] ?? missing))
      .join(' / ')
  if (tool === 'feedback_analysis')
    return r.ratings ? name('mean_rating') + ' · ' + r.mean_rating + ' / 5' : missing
  if (tool === 'date_range_comparison') {
    const delta = Number(r.reports) - Number(r.previous)
    const amount = Math.abs(delta).toLocaleString(locale())
    if (!delta) return pick('عدد البلاغات لم يتغيّر', 'Report volume was unchanged')
    return delta > 0
      ? pick(`زيادة بمقدار ${amount} مقارنة بالفترة السابقة`, `${amount} more reports than the previous period`)
      : pick(`انخفاض بمقدار ${amount} مقارنة بالفترة السابقة`, `${amount} fewer reports than the previous period`)
  }
  if (['report_statistics', 'overdue_reports'].includes(tool))
    return name('reports') + ' · ' + rows.reduce((n, v) => n + Number(v.reports), 0)
  return (
    pick('أول نتيجة حسب الترتيب', 'First ranked group') +
    ' · ' +
    (r.label ? name(String(r.label)) : pick('غير مسند', 'Unassigned')) +
    ' · ' +
    name('reports') +
    ' ' +
    r.reports
  )
}

function queue(filters: Filter, extra: Record<string, string> = {}) {
  const { start, end, category, department } = filters
  const params = new URLSearchParams({ start, end, ...extra })
  if (category) params.set('category', category)
  if (department) params.set('department', department)
  return '/staff?' + params
}

type Bucket = { start: string; end: string; received: number; resolved: number }
function periods(rows: Row[], unit: string) {
  const result = new Map<string, Bucket>()
  for (const row of rows) {
    const day = String(row.label)
    const date = new Date(day + 'T00:00:00Z')
    date.setUTCDate(date.getUTCDate() - ((date.getUTCDay() + 6) % 7))
    const key = unit === 'week' ? date.toISOString().slice(0, 10) : unit === 'month' ? day.slice(0, 7) : day
    const item = result.get(key) ?? { start: day, end: day, received: 0, resolved: 0 }
    item.end = day
    item.received += Number(row.reports)
    item.resolved += Number(row.resolved)
    result.set(key, item)
  }
  return Array.from(result.values())
}

function Flow({ data }: { data: Output }) {
  const { filters, results } = data
  const rows = results.daily_flow
  const [unit, group] = useState(rows.length > 100 ? 'month' : rows.length > 31 ? 'week' : 'day')
  const [index, select] = useState<number>()
  const series = periods(rows, unit)
  const active = series[index ?? series.length - 1]
  if (!active) return null
  const maximum = Math.max(1, ...series.flatMap((b) => [b.received, b.resolved]))
  const sum = (items: Row[], key: string) => items.reduce((n, item) => n + Number(item[key] ?? 0), 0)
  const received = sum(rows, 'reports')
  const previous = Number(results.date_range_comparison[0].previous)
  const delta = received - previous
  const comparison =
    (delta > 0 ? '+' : '') +
    delta.toLocaleString(locale()) +
    (previous
      ? ' (' + ((100 * delta) / previous).toLocaleString(locale(), { maximumFractionDigits: 1 }) + '%)'
      : '')
  const overdue = sum(results.overdue_reports, 'reports')
  const open = sum(
    results.report_statistics.filter((r) => r.label !== 'CLOSED' && r.label !== 'REJECTED'),
    'reports',
  )
  const met = results.timing[0]?.resolution_met_pct
  const label = (b: Bucket) => (b.start === b.end ? b.start : b.start + ' – ' + b.end)
  const counts = (b: Bucket) =>
    pick('واردة', 'Received') + ' ' + b.received + ' · ' + name('resolved') + ' ' + b.resolved
  return (
    <section className="staff-card trends">
      <div className="kpis">
        <Link to={queue(filters)}>
          {pick('البلاغات الواردة', 'Received')}
          <strong>{received.toLocaleString(locale())}</strong>
          <small>
            {pick('مقارنة بالسابق', 'vs previous')} <bdi dir="ltr">{comparison}</bdi>
          </small>
        </Link>
        <Link to={queue(filters, { view: 'open' })}>
          {pick('ما زالت مفتوحة', 'Still open')}
          <strong>{open.toLocaleString(locale())}</strong>
        </Link>
        <Link to={queue(filters, { view: 'overdue' })}>
          {name('overdue_reports')}
          <strong>{overdue.toLocaleString(locale())}</strong>
        </Link>
        <div>
          {pick('حُلّت خلال الفترة', 'Resolved during period')}
          <strong>{sum(rows, 'resolved').toLocaleString(locale())}</strong>
        </div>
        <div>
          {name('resolution_met_pct')}
          <strong>{met == null ? '—' : Number(met).toLocaleString(locale()) + '%'}</strong>
        </div>
      </div>
      {filters.department && (
        <p>{pick('تشمل النتائج البلاغات المسندة حالياً إلى القسم فقط.', 'Only reports currently assigned to the selected department are included.')}</p>
      )}
      <h2>{name('daily_flow')}</h2>
      <p>
        {pick(
          'بتوقيت فلسطين. يُحتسب آخر حل مسجّل ولو ورد البلاغ قبل الفترة. يُستبعد البلاغ المعاد فتحه حتى يُحلّ مجدداً.',
          'Palestine local dates. The latest recorded resolution counts even for earlier submissions. Reopened reports are excluded until resolved again.',
        )}
      </p>
      <div className="section-switch">
        {['day', 'week', 'month'].map((key, i) => (
          <button
            key={key}
            aria-pressed={unit === key}
            onClick={() => {
              group(key)
              select(undefined)
            }}
          >
            {pick(['يومي', 'أسبوعي', 'شهري'][i], ['Daily', 'Weekly', 'Monthly'][i])}
          </button>
        ))}
      </div>
      <div className="legend">
        <span>{pick('واردة', 'Received')}</span>
        <span>{name('resolved')}</span>
      </div>
      <div className="flow-bars">
        {series.map((b, i) => (
          <button
            key={b.start}
            title={label(b) + ' · ' + counts(b)}
            aria-label={label(b) + ' · ' + counts(b)}
            aria-pressed={b === active}
            onClick={() => select(i)}
            onFocus={() => select(i)}
          >
            <span className="pair">
              <i style={{ height: (100 * b.received) / maximum + '%' }} />
              <i style={{ height: (100 * b.resolved) / maximum + '%' }} />
            </span>
            <bdi dir="ltr">{unit === 'month' ? b.start.slice(0, 7) : b.start.slice(5)}</bdi>
          </button>
        ))}
      </div>
      <p aria-live="polite">
        <bdi>{label(active)}</bdi> · {counts(active)} ·{' '}
        <Link to={queue(filters, { start: active.start, end: active.end })}>
          {pick('عرض الواردة', 'View received reports')}
        </Link>
      </p>
      <details>
        <summary>{pick('عرض جدول الحركة', 'View flow table')}</summary>
        <table>
          <thead>
            <tr>
              <th>{pick('الفترة', 'Period')}</th>
              <th>{name('reports')}</th>
              <th>{name('resolved')}</th>
            </tr>
          </thead>
          <tbody>
            {series.map((row) => (
              <tr key={row.start}>
                <td>
                  <bdi>{label(row)}</bdi>
                </td>
                <td>{row.received}</td>
                <td>{row.resolved}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </section>
  )
}
