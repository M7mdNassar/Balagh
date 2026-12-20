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
type Options = { departments: Option[]; categories: Option[]; suggestions: boolean }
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

function Scope({ filters, options, head }: { filters: Filter; options?: Options; head: boolean }) {
  const department = options?.departments.find((x) => x.id === filters.department) ??
    (head && !filters.department ? options?.departments[0] : undefined)
  const category = options?.categories.find((x) => x.id === filters.category)
  return <p className="metric-scope">
    <bdi dir="ltr">{filters.start} – {filters.end}</bdi>
    <bdi>{department?.name ?? (head || filters.department
      ? pick('القسم المحدد', 'Selected department') : pick('كل الأقسام', 'All departments'))}</bdi>
    <bdi>{category ? catalogName(category.name) : filters.category
      ? pick('التصنيف المحدد', 'Selected category') : pick('كل التصنيفات', 'All categories')}</bdi>
  </p>
}

export default function Analytics({ identity }: { identity: Identity }) {
  const [filters, apply] = useState<Filter>({
    start: asDate(29),
    end: asDate(0),
    department: null,
    category: null,
    question: '',
    period: null,
  })
  const [draft, setDraft] = useState(filters)
  const [aiMode, setAI] = useState(false)
  const [selected, setSelected] = useState<string[]>([])
  const options = useQuery({
    queryKey: ['staff', 'metrics-filters'],
    queryFn: ({ signal }) => api<Options>('/staff/analytics/filters', { signal }),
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
    onSuccess: (result) => setSelected(result.tools),
  })
  const usingAI = aiMode && !!options.data?.suggestions
  const busy = dashboard.isFetching || proposal.isPending || !question.trim()
  function changeQuestion(value: string) {
    setQuestion(value)
    setSelected([])
    proposal.reset()
  }
  const editing = question.trim() !== filters.question || (Boolean(filters.question) && (
    Boolean(filters.selected?.length) !== usingAI ||
    (usingAI && selected.join() !== filters.selected?.join()) ||
    (['start', 'end', 'category', 'department'] as const).some((key) => draft[key] !== filters[key])))
  const data = dashboard.error || editing || dashboard.isFetching && filters.question ? undefined : dashboard.data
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
    pick('كم استغرقنا لبدء مراجعة البلاغات؟', 'How long did reports wait for review?'),
  ]
  const examples = usingAI ? [
    pick('هل زادت البلاغات وهل تحسن وقت المراجعة؟', 'Did reports increase and did review get faster?'),
    pick('قارن عبء الأقسام والتأخر والتقييمات', 'Compare department workload, delays and ratings'),
  ] : [questions[9], questions[1], questions[5], questions[8]]
  return (
    <div className="metrics">
      <section className="staff-card">
        <h1>{pick('إحصاءات الخدمة', 'Service analytics')}</h1>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            const action = (e.nativeEvent as SubmitEvent).submitter?.getAttribute('value')
            if (!action || dashboard.isFetching || proposal.isPending) return
            if (action === 'confirmed' && (!usingAI || !proposal.data || !selected.length)) return
            if (action === 'answer' && (usingAI || !question.trim())) return
            const period = action === 'week' || action === 'month' ? action : null
            const text = period || action === 'overview' ? '' : question.trim()
            const next: Filter = {
              ...draft,
              period,
              question: text,
              selected: action === 'confirmed' ? selected : undefined,
            }
            if (!text) changeQuestion('')
            if (JSON.stringify(next) === JSON.stringify(filters)) void dashboard.refetch()
            else apply(next)
          }}
        >
          <label>
            {pick('من', 'From')}
            <input type="date" required name="start" value={draft.start} onChange={(e) => setDraft({ ...draft, start: e.target.value })} />
          </label>
          <label>
            {pick('إلى', 'To')}
            <input type="date" required name="end" value={draft.end} min={draft.start} onChange={(e) => setDraft({ ...draft, end: e.target.value })} />
          </label>
          <label>
            {pick('القسم', 'Department')}
            <select name="department" value={draft.department ?? ''} onChange={(e) => setDraft({ ...draft, department: e.target.value || null })}>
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
            <select name="category" value={draft.category ?? ''} onChange={(e) => setDraft({ ...draft, category: e.target.value || null })}>
              <option value="">{pick('الكل', 'All')}</option>
              {options.data?.categories.map((o) => (
                <option key={o.id} value={o.id}>
                  {catalogName(o.name)}
                </option>
              ))}
            </select>
          </label>
          <div className="metric-actions">
            <button value="overview" disabled={dashboard.isFetching || proposal.isPending}>
              {pick('عرض كل المؤشرات', 'Show all metrics')}
            </button>
            <button disabled={dashboard.isFetching || proposal.isPending} value="week">
              {pick('آخر ٧ أيام مكتملة', 'Last 7 complete days')}
            </button>
            <button disabled={dashboard.isFetching || proposal.isPending} value="month">
              {pick('الشهر السابق', 'Previous month')}
            </button>
          </div>
          <small>{pick(
            'التقريران الأسبوعي والشهري يستخدمان القسم والتصنيف فقط ويستبعدان أسماء الموظفين.',
            'Weekly and monthly reports use only department and category filters and omit staff names.',
          )}</small>
          <section className="metric-ask" aria-labelledby="ask-heading">
            <div className="ask-header">
              <h2 id="ask-heading">{pick('اسأل عن أداء الخدمة', 'Ask about service performance')}</h2>
              {options.data?.suggestions && (
                <div className="ask-mode" role="group" aria-label={pick('طريقة السؤال', 'Question mode')}>
                  {[false, true].map((mode) => (
                    <button type="button" key={String(mode)} aria-pressed={usingAI === mode}
                      disabled={proposal.isPending || dashboard.isFetching}
                      onClick={() => { setAI(mode); changeQuestion(question) }}>
                      {mode ? pick('مساعد المؤشرات بالذكاء الاصطناعي', 'AI metric assistant') : pick('إجابة مباشرة', 'Direct answer')}
                    </button>
                  ))}
                </div>
              )}
            </div>
            <p>{usingAI
              ? pick('اطرح سؤالاً مركّباً. يقترح المساعد حتى ثلاثة مؤشرات، ثم تختار ما تريد حسابه.',
                'Ask a multi-part question. Review up to three suggested metrics and choose which to calculate.')
              : pick('اختر مثالاً أو اكتب سؤالاً عن مؤشر واحد. تُحسب الإجابة من سجلات البلدية مباشرة.',
                'Choose an example or ask about one metric. The answer comes directly from municipal records.')}</p>
            <div className="metric-actions examples">
              {examples.map((q) => (
                <button key={q} type="button" disabled={proposal.isPending || dashboard.isFetching}
                  onClick={() => { changeQuestion(q); document.getElementById('metric-question')?.focus() }}>{q}</button>
              ))}
            </div>
            <div className="metric-actions ask-entry">
              <label className="metrics-question">
                {pick('سؤالك', 'Your question')}
                <input id="metric-question" dir="auto" name="question" list={usingAI ? undefined : 'tools'}
                  autoComplete="off" maxLength={160} disabled={proposal.isPending}
                  value={question} onChange={(e) => changeQuestion(e.target.value)}
                  placeholder={examples[0]}
                  aria-describedby="question-privacy"
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                      e.preventDefault()
                      if (!usingAI) e.currentTarget.form?.querySelector<HTMLButtonElement>('[value="answer"]')?.click()
                    }
                  }} />
              </label>
              <datalist id="tools">
                {questions.map((q) => <option value={q} key={q} />)}
              </datalist>
              {usingAI ? (
                <button className="staff-primary" type="button" aria-busy={proposal.isPending}
                  disabled={busy || Boolean(proposal.data)}
                  onClick={() => proposal.mutate(question.trim())}>
                  {proposal.isPending ? pick('جارٍ اختيار المؤشرات…', 'Finding metrics…') :
                    pick('اقتراح المؤشرات', 'Suggest metrics')}
                </button>
              ) : (
                <button className="staff-primary" value="answer" disabled={busy}>
                  {pick('عرض الإجابة', 'Show answer')}
                </button>
              )}
            </div>
            <small id="question-privacy">
              {usingAI
                ? pick('عند طلب الاقتراح يُرسل نص السؤال فقط إلى Groq. حدّد المدة والقسم والتصنيف في المرشحات أعلاه.',
                  'Suggest metrics sends only your question to Groq. Set dates, department and category in the filters above.')
                : pick('الفترة المذكورة في السؤال تحل محل التاريخين. لا يُرسل السؤال إلى نموذج خارجي.',
                  'A named period overrides the dates. This mode uses no external model.')}
              {' '}{pick('تُسجَّل الأسئلة للتدقيق. تجنّب المعلومات الشخصية.', 'Questions are logged for audit. Omit personal data.')}
            </small>
            {usingAI && proposal.isError && <p role="alert" className="staff-error">{pick(
              'تعذّر اقتراح المؤشرات. أعد المحاولة أو اختر الإجابة المباشرة.',
              'Suggestions unavailable. Retry or switch to Direct answer.',
            )}</p>}
            {usingAI && proposal.data && (proposal.data.tools.length ? (
              <div className="metric-plan">
                <fieldset>
                  <legend>{pick('اختر المؤشرات التي تريد حسابها', 'Choose the metrics to calculate')}</legend>
                  {proposal.data.tools.map((tool) => (
                    <label key={tool}>
                      <input type="checkbox" checked={selected.includes(tool)}
                        onChange={(event) => setSelected(event.target.checked
                          ? proposal.data.tools.filter((key) => key === tool || selected.includes(key))
                          : selected.filter((key) => key !== tool))} />
                      {name(tool)}
                    </label>
                  ))}
                </fieldset>
                <strong>{pick('نطاق الحساب الفعلي', 'Scope for this calculation')}</strong>
                <Scope filters={draft} options={options.data} head={identity.staff.role === 'HEAD'} />
                <small>{pick('تُستخدم هذه المرشحات حتى لو ذكرت نطاقاً مختلفاً في سؤالك.',
                  'These filters apply even if your question mentions a different scope.')}</small>
                <button value="confirmed" className="staff-primary" disabled={busy || !selected.length}>
                  {pick('تأكيد وحساب', 'Confirm and calculate')} ({selected.length})
                </button>
              </div>
            ) : <p role="status">{pick('لا يوجد مؤشر مناسب. جرّب سؤالاً آخر.', 'No matching metric. Try another question.')}</p>)}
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
            <h2>{data.filters.selected?.length ? pick('المؤشرات المختارة', 'Selected metrics')
              : data.filters.question ? <bdi>{data.filters.question}</bdi> : pick('النتائج', 'Results')}</h2>
            <Scope filters={data.filters} options={options.data} head={identity.staff.role === 'HEAD'} />
            {data.filters.question && (
              <div className="metric-answers" role="status">
                {Object.entries(data.results).map(([tool, rows]) => (
                  <a href={'#metric-' + tool} key={tool}>
                    <span>{name(tool)}</span>
                    <strong>{summary(tool, rows)}</strong>
                    {rows[0] && <Comparison tool={tool} row={rows[0]} />}
                    <small>{pick('عرض الأرقام', 'See figures')} ↓</small>
                  </a>
                ))}
              </div>
            )}
            {data.filters.question && data.results.overdue_reports?.length > 0 && (
              <Link to={queue(data.filters, { view: 'overdue' })}>
                {pick('فتح البلاغات المتأخرة ضمن هذا النطاق', 'Open overdue reports in this scope')}
              </Link>
            )}
            {data.filters.selected?.length ? <p>{pick(
              'حُسبت المؤشرات حسب المرشحات المعروضة. لا تثبت الأرقام سبب التغيّر.',
              'Calculated with the displayed filters. These figures cannot establish causes.',
            )}</p> : null}
            {data.filters.question && ['category_distribution', 'date_range_comparison', 'response_comparison', 'category_growth']
              .some((tool) => tool in data.results) && <p>
              {pick('الفترة السابقة', 'Previous period')} · <bdi dir="ltr">{previousRange(data.filters)}</bdi>
            </p>}
            <details>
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
            <section key={tool} id={'metric-' + tool} tabIndex={-1} className="staff-card">
              <h2>{name(tool)}</h2>
              {tool === 'geographic_aggregation' && <HotspotMap rows={rows} />}
              {rows.length === 0 ? (
                <p>{data.filters.question ? summary(tool, rows) : tool === 'geographic_aggregation'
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

function Comparison({ tool, row }: { tool: string; row: Row }) {
  const speed = tool === 'response_comparison'
  if (!speed && tool !== 'date_range_comparison') return null
  const values = speed ? [row.previous_review_h, row.review_mean_h] : [row.previous, row.reports]
  if (values.some((v) => v == null)) return null
  const max = Math.max(1, ...values.map(Number))
  return (
    <span className="change-bars">
      {values.map((v, index) => (
        <span key={index}>
          {index ? pick('الحالية', 'Current') : pick('السابقة', 'Previous')}
          <span aria-hidden="true"><span style={{ width: (100 * Number(v)) / max + '%' }} /></span>
          <bdi>{Number(v).toLocaleString(locale())}{speed && pick(' س', ' h')}</bdi>
        </span>
      ))}
    </span>
  )
}

function summary(tool: string, rows: Row[]) {
  const r = rows[0]
  const missing = pick('لا توجد بيانات كافية', 'Insufficient data')
  const fmt = (value: Value) => Number(value).toLocaleString(locale(), { maximumFractionDigits: 2 })
  if (tool === 'report_statistics' || tool === 'overdue_reports') {
    return name(tool === 'overdue_reports' ? 'overdue' : 'reports') + ' · ' +
      fmt(rows.reduce((n, v) => n + Number(v.reports), 0))
  }
  if (!r) {
    if (tool === 'geographic_aggregation') return pick(
      'لا توجد خلية تضم ثلاثة بلاغات محددة الموقع على الأقل.', 'No cell has at least three geolocated reports.')
    if (tool === 'category_growth') return pick('لم يرتفع عدد البلاغات في أي تصنيف.', 'No category increased.')
    if (tool === 'department_overdue') return pick('لا توجد بلاغات متأخرة مسندة لأقسام.', 'No overdue reports assigned to departments.')
    return missing
  }
  if (tool === 'response_comparison') {
    if (r.review_mean_h == null || r.previous_review_h == null) {
      return pick('لا تكفي المراجعات للمقارنة بين الفترتين.', 'Both periods need completed reviews to compare.')
    }
    const delta = Number(r.review_mean_h) - Number(r.previous_review_h)
    const change = Math.abs(delta).toLocaleString(locale(), { maximumFractionDigits: 1 })
    const detail = pick(
      `عدد المراجعات سابقاً ${fmt(r.previous_reviewed)} وحالياً ${fmt(r.reviewed)}`,
      `Reviews counted · ${fmt(r.previous_reviewed)} previous, ${fmt(r.reviewed)} current`,
    )
    return (delta === 0 ? pick('نفس المتوسط', 'Same average') : delta < 0
      ? pick(`أسرع بمقدار ${change} س`, `${change} h faster`)
      : pick(`أبطأ بمقدار ${change} س`, `${change} h slower`)) + ' · ' + detail
  }
  if (tool === 'category_growth') {
    const tied = rows.filter((row) => row.increase === r.increase)
    return pick('أكبر زيادة', 'Largest increase') + ' · +' + fmt(r.increase) + ' · ' +
      tied.map((row) => name(String(row.label))).join(pick('، ', ', '))
  }
  if (tool === 'timing') {
    const times = [
      [r.review_mean_h, r.reviewed, pick('أول مراجعة', 'First review')],
      [r.resolution_mean_h, r.resolved, pick('الحل', 'Resolution')],
    ] as const
    return times.map(([hours, count, title]) => title + '  ·  ' + (hours == null
      ? pick('لا توجد حالات مكتملة', 'No completed cases')
      : pick(`${fmt(hours)} س في المتوسط (عدد البلاغات ${fmt(count)})`,
        `${fmt(hours)} h on average (${fmt(count)} ${Number(count) === 1 ? 'report' : 'reports'})`))).join(' / ')
  }
  if (tool === 'feedback_analysis')
    return r.ratings ? fmt(r.mean_rating) + ' / 5 · ' + name('ratings') + ' ' + fmt(r.ratings)
      : pick('لم تصل تقييمات لهذه البلاغات.', 'No ratings for these reports.')
  if (tool === 'date_range_comparison') {
    const delta = Number(r.reports) - Number(r.previous)
    const amount = Math.abs(delta).toLocaleString(locale())
    const change = !delta ? pick('دون تغيير', 'Unchanged')
      : delta > 0 ? pick(`زيادة بمقدار ${amount}`, `${amount} more reports`)
        : pick(`انخفاض بمقدار ${amount}`, `${amount} fewer reports`)
    return change
  }
  if (!r.reports) return pick('لا توجد بلاغات في الفترة المختارة.', 'No reports in this period.')
  const tied = rows.filter((row) => row.reports === r.reports)
  const top = tied.map((row) => row.label ? name(String(row.label)) : pick('غير مسند', 'Unassigned'))
  if (tool === 'department_workload' && tied.length === 1) {
    return top[0] + ' · ' + pick(
      `الأكثر وروداً (${fmt(r.reports)})، منها ${fmt(r.active)} مفتوحة و${fmt(r.overdue)} متأخرة`,
      `Most received (${fmt(r.reports)}), ${fmt(r.active)} open and ${fmt(r.overdue)} overdue`,
    )
  }
  return pick('أعلى عدد', 'Highest count') + ' · ' + fmt(r.reports) + ' · ' +
    (top.length <= 3 ? top.join(pick('، ', ', ')) : pick('عدة مجموعات متساوية', 'Multiple groups tied'))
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
