import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { locale, pick } from '../i18n'
import { api, write, message, type Identity } from './api'

type Doc = {
  id: string
  number: number
  title: string
  visibility: string
  guidance: boolean
  department_id: string | null
  valid_until: string | null
  state: string
  attempts?: number
  failure?: string | null
}
type Excerpt = Pick<Doc, 'id' | 'title' | 'visibility'> & {
  content: string
  ordinal: number
  quote: string | null
  section: string | null
  guidance: boolean
}
const path = '/staff/library'

export default function Library({ identity }: { identity: Identity }) {
  const [manage, setManage] = useState(false)
  const [request, show] = useState<string>()
  const search = useQuery({
    queryKey: ['staff', 'excerpts', request],
    enabled: !!request,
    queryFn: ({ signal }) =>
      api<{ state: string; hits: Excerpt[]; answer?: string | null }>(path + '/search/' + request, {
        signal,
      }),
    refetchInterval: (q) =>
      q.state.data?.state === 'PENDING' && !q.state.error && q.state.dataUpdateCount < 60 ? 3000 : false,
    gcTime: 0,
    staleTime: 0,
  })
  const hits = !search.error && search.data?.state === 'READY' ? search.data.hits : undefined
  const [error, fail] = useState('')
  const [preview, select] = useState<Doc & { markdown: string }>()
  const [busy, lock] = useState(false)
  const enabled = !!identity.administration_enabled && manage
  const docs = useQuery({ queryKey: ['staff', path], queryFn: () => api<Doc[]>(path), enabled })
  const departments = useQuery({
    queryKey: ['staff', 'admin'],
    queryFn: () => api<{ departments: { id: string; name: string; is_active: boolean }[] }>('/staff/admin'),
    enabled,
  })
  async function perform(work: () => Promise<void>) {
    if (busy) return
    lock(true)
    fail('')
    try {
      await work()
    } catch (e) {
      fail(message(e))
    } finally {
      lock(false)
    }
  }
  function transition(doc: Doc, action: string) {
    void perform(async () => {
      await api(path + '/' + doc.id + '/' + action, write(identity))
      select(undefined)
      show(undefined)
      await docs.refetch()
    })
  }
  const states: Record<string, string> = {
    DRAFT: pick('مسودة', 'Draft'),
    QUEUED: pick('في الانتظار', 'Queued'),
    INDEXING: pick('قيد الفهرسة', 'Indexing'),
    FAILED: pick('فشل', 'Failed'),
    ACTIVE: pick('نشط', 'Active'),
    RETIRED: pick('مسحوب', 'Retired'),
    ARCHIVED: pick('مؤرشف', 'Archived'),
  }
  function scope(doc: Doc) {
    if (doc.guidance)
      return pick('إرشادات غير رسمية لكل موظفي البلدية', 'Unofficial guidance for all municipal staff')
    return doc.visibility === 'PUBLIC'
      ? pick('عام للمواطنين', 'Public to citizens')
      : pick('داخلي', 'Internal') +
          ' · ' +
          (departments.data?.departments.find((x) => x.id === doc.department_id)?.name ?? '—')
  }
  return (
    <section className="staff-card">
      <h1>{pick('مساعد الموظفين', 'Staff assistant')}</h1>
      {identity.administration_enabled && (
        <div className="section-switch">
          <button aria-pressed={!manage} onClick={() => setManage(false)}>
            {pick('طرح سؤال', 'Ask a question')}
          </button>
          <button aria-pressed={manage} onClick={() => setManage(true)}>
            {pick('إدارة الإصدارات', 'Manage editions')}
          </button>
        </div>
      )}
      <div hidden={manage}>
        <p>
          {pick(
            'للاطلاع فقط. قد يُرسَل سؤالك مع مقتطفات من الإرشادات غير الرسمية إلى Groq. لا تكتب بيانات شخصية أو تفاصيل بلاغ.',
            'Read only. Your question and excerpts of unofficial guidance may be sent to Groq. Omit personal information and case details.',
          )}
        </p>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            const question = new FormData(e.currentTarget).get('question')
            show(undefined)
            void perform(async () =>
              show(
                (
                  await api<{ id: string }>(
                    path + '/search',
                    write(identity, { question, locale: locale().startsWith('ar') ? 'ar' : 'en' }),
                  )
                ).id,
              ),
            )
          }}
        >
          <label>
            {pick(
              'ما الذي تريد معرفته عن إجراءات العمل؟',
              'What would you like to know about staff procedures?',
            )}
            <input dir="auto" required name="question" minLength={2} maxLength={400} />
          </label>
          <button disabled={busy}>{pick('اسأل المساعد', 'Ask assistant')}</button>
        </form>
        {error && <p role="alert">{error}</p>}
        {search.data?.state === 'PENDING' && (
          <p role="status">
            {pick('طلبك في انتظار المعالجة المحلية.', 'Waiting for local processing.')}{' '}
            <button onClick={() => void search.refetch()}>{pick('تحديث', 'Refresh')}</button>
          </p>
        )}
        {search.data?.state === 'FAILED' && (
          <p role="alert">{pick('تعذر البحث. حاول مجدداً.', 'Search failed. Please retry.')}</p>
        )}
        {search.error && <p role="alert">{message(search.error)}</p>}
        {hits?.length === 0 && (
          <p role="status">
            {pick(
              'لم أجد في المصادر المتاحة ما يكفي للإجابة. راجع المسؤول المختص.',
              'The available sources are insufficient. Check with your supervisor.',
            )}
          </p>
        )}
        {!!hits?.length && (
          <div aria-live="polite">
            {hits.some((hit) => hit.guidance) && (
              <strong>
                {pick(
                  'إرشادات غير رسمية · راجع المسؤول قبل اتخاذ أي إجراء',
                  'Unofficial guidance · Check with your supervisor before acting',
                )}
              </strong>
            )}
            {search.data?.answer && (
              <p dir="auto" style={{ whiteSpace: 'pre-wrap' }}>
                {search.data.answer}
              </p>
            )}
            <h2>
              {search.data?.answer
                ? pick('المصادر', 'Sources')
                : pick('مقاطع ذات صلة فقط', 'Related excerpts only')}
            </h2>
          </div>
        )}
        {hits?.map((hit) => (
          <blockquote key={hit.id + hit.ordinal}>
            <strong>
              <bdi>{hit.title}</bdi> · <bdi>{hit.section || '§' + (hit.ordinal + 1)}</bdi>
            </strong>
            <p dir="auto" style={{ whiteSpace: 'pre-wrap' }}>
              {hit.quote || hit.content}
            </p>
            {hit.quote && (
              <details>
                <summary>{pick('عرض المقطع الأصلي', 'View source passage')}</summary>
                <p dir="auto" style={{ whiteSpace: 'pre-wrap' }}>
                  {hit.content}
                </p>
              </details>
            )}
          </blockquote>
        ))}
      </div>
      {enabled && (
        <>
          <h2>{pick('إدارة الإصدارات', 'Manage editions')}</h2>
          <button
            onClick={() => {
              select(undefined)
              void docs.refetch()
            }}
          >
            {pick('تحديث القائمة', 'Refresh list')}
          </button>
          {(docs.error || departments.error) && (
            <p role="alert">{message(docs.error || departments.error)}</p>
          )}
          {docs.data?.map((d) => (
            <p key={d.id}>
              <button
                disabled={busy}
                onClick={() =>
                  void perform(async () =>
                    select({ ...d, ...(await api<{ markdown: string }>(path + '/' + d.id)) }),
                  )
                }
              >
                {d.title} · v{d.number}
              </button>{' '}
              {scope(d)} · {states[d.state]}
            </p>
          ))}
          {preview && (
            <article>
              <h3>
                {preview.title} · v{preview.number} · {scope(preview)}
              </h3>
              <p>
                {pick('ينتهي في', 'Expires')} {preview.valid_until ?? '—'}
              </p>
              <blockquote dir="auto" style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
                {preview.markdown}
              </blockquote>
              {preview.state === 'FAILED' && (
                <p role="alert">
                  {pick(
                    'فشلت الفهرسة. راجع النص وحالة نموذج التضمين قبل إعادة المحاولة.',
                    'Indexing failed. Check text and embedding readiness before retrying.',
                  )}{' '}
                  <bdi>
                    {preview.failure} · {preview.attempts}
                  </bdi>
                </p>
              )}
              {['DRAFT', 'FAILED'].includes(preview.state) && (
                <button disabled={busy} onClick={() => transition(preview, 'approve')}>
                  {preview.state === 'FAILED'
                    ? pick('إعادة الفهرسة', 'Retry indexing')
                    : pick('اعتماد وفهرسة', 'Approve and index')}{' '}
                  · {scope(preview)}
                </button>
              )}
              {preview.state === 'ACTIVE' && (
                <button disabled={busy} onClick={() => transition(preview, 'retire')}>
                  {pick('سحب من البحث', 'Retire from search')}
                </button>
              )}
              {preview.state === 'RETIRED' && (
                <button disabled={busy} onClick={() => transition(preview, 'reactivate')}>
                  {pick('إعادة تفعيل آخر إصدار', 'Reactivate latest version')}
                </button>
              )}
              {['DRAFT', 'FAILED', 'RETIRED'].includes(preview.state) && (
                <button
                  disabled={busy}
                  onClick={() => {
                    if (
                      confirm(
                        pick(
                          'حذف من المكتبة مع حفظ سجل التدقيق؟',
                          'Remove from library and retain the audit history?',
                        ),
                      )
                    )
                      transition(preview, 'archive')
                  }}
                >
                  {pick('حذف من المكتبة', 'Remove from library')}
                </button>
              )}
              <button onClick={() => select(undefined)}>{pick('إغلاق', 'Close')}</button>
            </article>
          )}
          {!preview?.guidance && (
            <>
              <h2>{preview ? pick('نسخة جديدة', 'New version') : pick('مسودة جديدة', 'New draft')}</h2>
              <form
                key={preview?.id ?? 'new'}
                onSubmit={(e) => {
                  e.preventDefault()
                  const form = e.currentTarget,
                    fields = new FormData(form)
                  const department_id = preview
                    ? preview.department_id
                    : fields.get('scope') === 'public'
                      ? null
                      : fields.get('scope')
                  void perform(async () => {
                    const doc = await api<{ id: string }>(
                      path,
                      write(identity, {
                        title: fields.get('title'),
                        markdown: fields.get('markdown'),
                        previous: preview?.id,
                        department_id,
                        visibility: department_id ? 'INTERNAL' : 'PUBLIC',
                        valid_until: fields.get('until') || null,
                      }),
                    )
                    form.reset()
                    const list = await docs.refetch()
                    const saved = list.data?.find((d) => d.id === doc.id)
                    if (saved) select({ ...saved, ...(await api<{ markdown: string }>(path + '/' + doc.id)) })
                  })
                }}
              >
                <label>
                  {pick('العنوان', 'Title')}
                  <input name="title" required maxLength={100} defaultValue={preview?.title} />
                </label>
                {!preview && (
                  <label>
                    {pick('نطاق النشر', 'Audience')}
                    <select name="scope" required defaultValue="">
                      <option value="" disabled>
                        {pick('اختر النطاق', 'Choose scope')}
                      </option>
                      {departments.data?.departments
                        .filter((d) => d.is_active)
                        .map((d) => (
                          <option key={d.id} value={d.id}>
                            {d.name}
                          </option>
                        ))}
                      <option value="public">{pick('عام للمواطنين', 'Public to citizens')}</option>
                    </select>
                  </label>
                )}
                <label>
                  {pick('نهاية الصلاحية (اختياري)', 'Expiry (optional)')}
                  <input type="date" name="until" defaultValue={preview?.valid_until ?? ''} />
                </label>
                <label>
                  {pick(
                    'استيراد نص أو PDF · راجع ترتيب الصفحات والنص قبل الاعتماد',
                    'Import Markdown, text or PDF · check text and reading order before approval',
                  )}
                  <input
                    type="file"
                    accept=".md,.txt,.pdf"
                    disabled={busy}
                    onChange={async (event) => {
                      const input = event.currentTarget,
                        file = input.files?.[0],
                        area = input.form?.elements.namedItem('markdown')
                      if (!file || !(area instanceof HTMLTextAreaElement)) return
                      lock(true)
                      try {
                        const pdf = /\.pdf$/i.test(file.name)
                        if (!pdf && (!/\.(txt|md)$/i.test(file.name) || file.size > 128000)) throw Error()
                        const body = pdf
                          ? await (await import('./pdf')).extractPdf(file)
                          : new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer())
                        if (!body.trim() || body.length > 32000 || body.includes('\0')) throw Error()
                        area.value = body
                        fail('')
                      } catch {
                        input.value = ''
                        fail(
                          pick(
                            'تعذر الاستخراج. استخدم PDF نصياً حتى ٥ ميغابايت و٤٠ صفحة أو نصاً مراجعاً حتى ٣٢٠٠٠ حرف. حوّل الصور إلى نص أولاً.',
                            'Use a text PDF (5 MiB, 40 pages) or reviewed UTF-8 text (32,000 characters). OCR scans privately first.',
                          ),
                        )
                      } finally {
                        lock(false)
                      }
                    }}
                  />
                </label>
                <label>
                  {pick('نص المستند', 'Markdown text')}
                  <textarea
                    name="markdown"
                    rows={9}
                    maxLength={32000}
                    required
                    defaultValue={preview?.markdown}
                  />
                </label>
                <button disabled={busy}>{pick('حفظ مسودة للمراجعة', 'Save for review')}</button>
              </form>
            </>
          )}
        </>
      )}
    </section>
  )
}
