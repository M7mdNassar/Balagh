import { Progress } from '../Progress'
import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import Guidance from './Guidance'
import { locale, pick } from '../i18n'
import { api, ApiError, write, message, type Identity } from './api'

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
  const [editing, setEditing] = useState(false)
  const [imported, setImported] = useState('')
  const heading = useRef<HTMLHeadingElement>(null)
  const [notice, notify] = useState('')
  const input = useRef<HTMLInputElement>(null)
  const [submitted, setSubmitted] = useState('')
  const [request, show] = useState<string>()
  const [offset, page] = useState(0)
  const search = useQuery({
    queryKey: ['staff', 'excerpts', request],
    enabled: !!request && !manage,
    queryFn: ({ signal }) =>
      api<{ state: string; hits: Excerpt[]; answer?: string | null; delayed?: boolean; unavailable?: boolean }>(path + '/search/' + request, {
        signal,
      }),
    refetchInterval: (q) =>
      q.state.data?.state === 'PENDING' && !q.state.error
        ? q.state.data.delayed || q.state.dataUpdateCount >= 10 ? 15000 : 3000
        : false,
    gcTime: 0,
    staleTime: 0,
  })
  const waiting = !!request && !search.error && (!search.data || search.data.state === 'PENDING')
  const expired = search.error instanceof ApiError && search.error.status === 404
  const hits = !search.error && search.data?.state === 'READY' ? search.data.hits : undefined
  const [error, fail] = useState('')
  const [preview, select] = useState<Doc & { markdown: string }>()
  useEffect(() => {
    heading.current?.focus()
  }, [editing, preview])
  function editDraft(open: boolean) {
    fail('')
    notify('')
    setImported('')
    setEditing(open)
  }
  const [busy, lock] = useState(false)
  const submitting = useRef(false)
  const enabled = !!identity.administration_enabled && manage
  const client = useQueryClient()
  const catalog = (start: number) => ({
    queryKey: ['staff', path, start],
    queryFn: ({ signal }: { signal: AbortSignal }) => api<Doc[]>(path + '?offset=' + start + '&limit=51', { signal }),
    staleTime: 1000,
  })
  const docs = useQuery({ ...catalog(offset), enabled })
  const departments = useQuery({
    queryKey: ['staff', 'admin'],
    queryFn: () => api<{ departments: { id: string; name: string; is_active: boolean }[] }>('/staff/admin'),
    enabled,
  })
  async function perform(work: () => Promise<void>) {
    if (submitting.current) return
    submitting.current = true
    lock(true)
    fail('')
    notify('')
    try {
      await work()
    } catch (e) {
      fail(message(e))
    } finally {
      submitting.current = false
      lock(false)
    }
  }
  function transition(doc: Doc, action: string) {
    void perform(async () => {
      await api(path + '/' + doc.id + '/' + action, write(identity))
      select(undefined)
      show(undefined)
      client.removeQueries({ queryKey: ['staff', 'excerpts'] })
      notify(pick('تم تحديث الإصدار.', 'Edition updated.'))
      if (offset) page(0)
      else await docs.refetch()
    })
  }
  const states: Record<string, string> = {
    DRAFT: pick('مسودة', 'Draft'),
    QUEUED: pick('في الانتظار', 'Queued'),
    INDEXING: pick('قيد التجهيز', 'Preparing'),
    FAILED: pick('تعذّر التجهيز', 'Preparation failed'),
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
    <section className="staff-card library">
      <h1>{pick('مساعد الموظفين', 'Staff assistant')}</h1>
      {identity.administration_enabled && (
        <div className="section-switch">
          <button
            aria-pressed={!manage}
            disabled={busy}
            onClick={() => {
              fail('')
              setManage(false)
            }}
          >
            {pick('طرح سؤال', 'Ask a question')}
          </button>
          <button
            aria-pressed={manage}
            disabled={busy}
            onClick={() => {
              fail('')
              setManage(true)
            }}
          >
            {pick('إدارة الإصدارات', 'Manage editions')}
          </button>
        </div>
      )}
      <div hidden={enabled} className="assistant">
        <p className="staff-muted">
          {pick(
            'اسأل عن إجراءات العمل وراجع الإجابة مع مصادرها من الأدلة المتاحة لك. الإجابات للاسترشاد فقط.',
            'Ask about work procedures and check the answer against the guides available to you. Answers are for guidance only.',
          )}
        </p>
        <div className="assistant-examples">
          {[
            pick('ما الذي يجب توثيقه عند المعاينة الميدانية؟', 'What should I document during a site inspection?'),
            pick('كيف أتابع بلاغاً محالاً إلى قسمي؟', 'How do I follow up on a report referred to my department?'),
            pick('ماذا أراجع قبل إغلاق البلاغ؟', 'What should I check before closing a report?'),
          ].map((example) => (
            <button type="button" key={example} disabled={busy || waiting} onClick={() => {
              if (input.current) {
                input.current.value = example
                input.current.focus()
              }
            }}>{example}</button>
          ))}
        </div>
        <form
          className="assistant-form"
          onSubmit={(e) => {
            e.preventDefault()
            const question = input.current?.value.trim()
            if (!question || waiting || busy) return
            setSubmitted(question)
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
            {pick('سؤالك', 'Your question')}
            <input
              dir="auto"
              required
              name="question"
              ref={input}
              minLength={2}
              maxLength={400}
              aria-describedby="question-privacy"
              placeholder={pick(
                'مثلاً، كيف أتابع طلباً محالاً إلى قسمي؟',
                'How do I follow up on a request assigned to my department?',
              )}
            />
          </label>
          <button className="staff-primary" disabled={busy || waiting} aria-busy={busy && !manage}>
            {pick('اسأل المساعد', 'Ask assistant')}
          </button>
        </form>
        <p className="privacy-hint" id="question-privacy">
          {pick(
            'لا تكتب بيانات شخصية أو تفاصيل بلاغات.',
            'Leave out personal information and report details.',
          )}
        </p>
        <details>
          <summary>
            {pick('خصوصية السؤال ومشاركته مع جهة خارجية', 'Question privacy and external sharing')}
          </summary>
          <p>
            {pick(
              'لإعداد الإجابة، قد نرسل سؤالك ومقتطفات من الإرشادات غير الرسمية إلى جهة خارجية تعالجها بالذكاء الاصطناعي.',
              'To prepare an answer, we may send your question and excerpts from unofficial guidance to an external AI service.',
            )}
          </p>
        </details>
        {error && <p role="alert">{error}</p>}
        {busy && !manage && <Progress>{pick('جارٍ إرسال سؤالك…', 'Sending your question…')}</Progress>}
        {request && !search.error && <p className="asked-question"><strong>{pick('السؤال المرسل', 'Submitted question')}</strong> · <bdi>{submitted}</bdi></p>}
        {waiting && (
          <div className="assistant-wait">
            <Progress>{search.data?.delayed
              ? pick('قد يتأخر الرد. يبقى السؤال متاحاً لعشر دقائق من وقت إرساله.', 'Processing is delayed. Questions expire ten minutes after submission.')
              : pick('جارٍ البحث في الأدلة المصرّح بها وإعداد الإجابة…', 'Searching permitted guides and preparing an answer…')}</Progress>
            <button disabled={search.isFetching} onClick={() => void search.refetch({ cancelRefetch: false })}>
              {pick('تحديث', 'Refresh')}
            </button>
          </div>
        )}
        {!search.error && search.data?.state === 'FAILED' && (
          <p role="alert">{pick('تعذر البحث. حاول مجدداً.', 'Search failed. Please retry.')}</p>
        )}
        {search.error && (
          <p role="alert">
            {expired ? pick('انتهت صلاحية السؤال أو استُبدل. أرسل سؤالك من جديد.', 'Question expired or replaced. Submit again.') : message(search.error)}
            {!expired && <button onClick={() => void search.refetch()}>{pick('تحديث', 'Refresh')}</button>}
          </p>
        )}
        {!search.error && search.data?.unavailable && (
          <p role="status">{pick('تعذّر إعداد الإجابة الآن. راجع المقاطع المتاحة أو حاول لاحقاً.', 'Answer generation is unavailable. Check available excerpts or try later.')}</p>
        )}
        {hits?.length === 0 && !search.data?.unavailable && (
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
            {!search.data?.answer && !search.data?.unavailable && (
              <p>{pick(
                'لم يتم التحقق من إجابة آلية. راجع المقاطع بنفسك قبل أي إجراء.',
                'No generated answer was verified. Check the excerpts before acting.',
              )}</p>
            )}
            {search.data?.answer && (
              <section className="answer-panel">
                <h3>{pick('إرشادات للعمل', 'Work guidance')}</h3>
                <Guidance text={search.data.answer} />
                <nav className="evidence-links" aria-label={pick('مراجع الإجابة', 'Answer sources')}>
                  {hits.map((hit, i) => (
                    <a key={i} href={'#excerpt-' + i}>
                      {i + 1} · <bdi>{hit.section || hit.title}</bdi>
                    </a>
                  ))}
                </nav>
              </section>
            )}
            <h2>
              {search.data?.answer
                ? pick('المصادر', 'Sources')
                : pick('مقاطع ذات صلة فقط', 'Related excerpts only')}
            </h2>
          </div>
        )}
        {hits?.map((hit, position) => (
          <blockquote id={'excerpt-' + position} tabIndex={-1} key={hit.id + ':' + hit.ordinal + ':' + position}>
            <strong>
              {position + 1} · <bdi>{hit.title}</bdi> · <bdi>{hit.section || '§' + (hit.ordinal + 1)}</bdi>
            </strong>
            <Guidance text={hit.quote || hit.content} />
            {hit.quote && hit.content && (
              <details>
                <summary>{pick('عرض المقطع الأصلي', 'View source passage')}</summary>
                <Guidance text={hit.content} />
              </details>
            )}
          </blockquote>
        ))}
      </div>
      {identity.administration_enabled && (
        <div hidden={!enabled} aria-busy={busy}>
          {notice && (
            <p className="scope-note" role="status">
              {notice}
            </p>
          )}
          {!editing && error && <p role="alert">{error}</p>}
          {(docs.error || departments.error) && (
            <p role="alert">{message(docs.error || departments.error)}</p>
          )}
          {!preview && !editing && (
            <>
              <div className="staff-heading">
                <h2>
                  {pick('إصدارات المستندات', 'Document editions')}{' '}
                  {docs.data && <span>({Math.min(50, docs.data.length)})</span>}
                </h2>
                <div className="staff-actions">
                  <button
                    disabled={busy || docs.isFetching}
                    onClick={() => {
                      fail('')
                      notify('')
                      void docs.refetch()
                      if (departments.error) void departments.refetch()
                    }}
                  >
                    {pick('تحديث القائمة', 'Refresh list')}
                  </button>
                  <button className="staff-primary" disabled={busy} onClick={() => editDraft(true)}>
                    {pick('مسودة جديدة', 'New draft')}
                  </button>
                </div>
              </div>
              {(busy || docs.isFetching) && <Progress>{pick('جارٍ التحميل…', 'Loading…')}</Progress>}
              {docs.data?.length === 0 && (
                <p className="staff-muted">
                  {pick(
                    'لم تُضف مستندات بعد. ابدأ بمسودة جديدة.',
                    'No documents yet. Start with a new draft.',
                  )}
                </p>
              )}
              <ul className="edition-list">
                {docs.data?.slice(0, 50).map((d) => (
                  <li key={d.id}>
                    <div>
                      <h3>
                        <bdi>{d.title}</bdi>
                      </h3>
                      <p>{scope(d)}</p>
                    </div>
                    <span>
                      {pick('الإصدار', 'Version')} {d.number}
                    </span>
                    <strong data-state={d.state}>{states[d.state]}</strong>
                    <button
                      disabled={busy}
                      aria-label={pick('معاينة', 'Preview') + ' ' + d.title + ' · ' + d.number}
                      onClick={() =>
                        void perform(async () =>
                          select({ ...d, ...(await api<{ markdown: string }>(path + '/' + d.id)) }),
                        )
                      }
                    >
                      {pick('معاينة', 'Preview')}
                    </button>
                  </li>
                ))}
              </ul>
              {(offset > 0 || (docs.data?.length ?? 0) > 50) && (
                <div className="staff-actions">
                  <button disabled={!offset || busy} onClick={() => page(offset - 50)}>{pick('السابق', 'Previous')}</button>
                  <span aria-live="polite">{pick('الصفحة', 'Page')} {offset / 50 + 1}</span>
                  <button disabled={(docs.data?.length ?? 0) <= 50 || busy} onClick={() => page(offset + 50)}>{pick('التالي', 'Next')}</button>
                </div>
              )}
            </>
          )}
          {preview && !editing && (
            <article>
              <div className="staff-heading">
                <h2 ref={heading} tabIndex={-1}>
                  <bdi>{preview.title}</bdi>
                </h2>
                <button
                  disabled={busy}
                  onClick={() => {
                    fail('')
                    notify('')
                    select(undefined)
                  }}
                >
                  {pick('العودة للقائمة', 'Back to list')}
                </button>
              </div>
              <p>
                {pick('الإصدار', 'Version')} {preview.number} · {states[preview.state]} · {scope(preview)}
              </p>
              {preview.valid_until && (
                <p>
                  {pick('ينتهي في', 'Expires')} <bdi>{preview.valid_until}</bdi>
                </p>
              )}
              <blockquote dir="auto" className="edition-content" tabIndex={0}>
                {preview.markdown}
              </blockquote>
              {preview.state === 'FAILED' && (
                <p role="alert">
                  {pick(
                    'تعذّر تجهيز المستند. راجع النص قبل إعادة المحاولة.',
                    'The document could not be prepared. Review the text before retrying.',
                  )}{' '}
                  {pick('عدد المحاولات', 'Attempts')} {preview.attempts}
                </p>
              )}
              <div className="staff-actions">
                {['DRAFT', 'FAILED'].includes(preview.state) && (
                  <button
                    className="staff-primary"
                    disabled={busy}
                    onClick={() => transition(preview, 'approve')}
                  >
                    {preview.state === 'FAILED'
                      ? pick('إعادة المحاولة', 'Retry')
                      : pick('اعتماد للنشر', 'Approve for publication')}{' '}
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
                {!preview.guidance && (
                  <button disabled={busy} onClick={() => editDraft(true)}>
                    {pick('إنشاء إصدار جديد', 'Create new version')}
                  </button>
                )}
              </div>
            </article>
          )}
          {editing && !preview?.guidance && (
            <>
              <h2 ref={heading} tabIndex={-1}>
                {preview ? pick('إصدار جديد', 'New version') : pick('مسودة جديدة', 'New draft')}
              </h2>
              <p className="staff-muted">
                {pick(
                  'تُحفظ المسودة للمراجعة ولا تُنشر إلا بعد الاعتماد.',
                  'Drafts are saved for review and require approval before publication.',
                )}
              </p>
              <form
                className="edition-form"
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
                    setEditing(false)
                    select(undefined)
                    notify(pick('حُفظت المسودة للمراجعة.', 'Draft saved for review.'))
                    const latest = await client.fetchQuery({ ...catalog(0), staleTime: 0 })
                    page(0)
                    const saved = latest.find((d) => d.id === doc.id)
                    if (saved) select({ ...saved, ...(await api<{ markdown: string }>(path + '/' + doc.id)) })
                  })
                }}
              >
                <label>
                  {pick('العنوان', 'Title')}
                  <input dir="auto" name="title" required maxLength={100} defaultValue={preview?.title} />
                </label>
                {preview ? (
                  <div>
                    {pick('نطاق النشر', 'Audience')}
                    <p>{scope(preview)}</p>
                  </div>
                ) : (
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
                <label className="edition-import">
                  {pick('استيراد من ملف (اختياري)', 'Import a file (optional)')}
                  <small id="import-help">
                    {pick(
                      'اختر ملف TXT أو MD أو PDF نصياً. سيحلّ النص المستورد محلّ المحتوى أدناه. راجع ترتيب الصفحات قبل الحفظ.',
                      'Choose a TXT, MD or text PDF. Imported text replaces the content below. Check the reading order before saving.',
                    )}
                  </small>
                  <input
                    type="file"
                    aria-label={pick('اختيار ملف', 'Choose file')}
                    aria-describedby="import-help"
                    accept=".md,.txt,.pdf"
                    disabled={busy}
                    onChange={async (event) => {
                      const input = event.currentTarget,
                        file = input.files?.[0],
                        area = input.form?.elements.namedItem('markdown')
                      if (!file || !(area instanceof HTMLTextAreaElement)) return
                      if (
                        area.value.trim() &&
                        !confirm(
                          pick(
                            'استبدال النص الحالي بمحتوى الملف؟',
                            'Replace the current text with the file content?',
                          ),
                        )
                      ) {
                        input.value = ''
                        return
                      }
                      setImported('')
                      lock(true)
                      try {
                        const pdf = /\.pdf$/i.test(file.name)
                        if (!pdf && (!/\.(txt|md)$/i.test(file.name) || file.size > 128000)) throw Error()
                        const body = pdf
                          ? await (await import('./pdf')).extractPdf(file)
                          : new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer())
                        if (!body.trim() || body.length > 32000 || body.includes('\0')) throw Error()
                        area.value = body
                        setImported(file.name)
                        fail('')
                      } catch {
                        input.value = ''
                        fail(
                          pick(
                            'تعذر الاستخراج. استخدم PDF نصياً حتى ٥ ميغابايت و٤٠ صفحة أو نصاً مراجعاً حتى ٣٢٠٠٠ حرف. حوّل الصور إلى نص أولاً.',
                            'Use a text PDF (5 MiB, 40 pages) or text up to 32,000 characters. Convert scanned pages to text privately first.',
                          ),
                        )
                      } finally {
                        lock(false)
                      }
                    }}
                  />
                  <span className="choose-file">{pick('اختيار ملف', 'Choose file')}</span>
                  {imported && (
                    <small role="status">
                      {pick('تم استيراد النص من', 'Imported text from')} <bdi>{imported}</bdi>
                    </small>
                  )}
                </label>
                {error && <p role="alert">{error}</p>}
                <label className="edition-body">
                  {pick('محتوى المستند', 'Document content')}
                  <textarea
                    dir="auto"
                    readOnly={busy}
                    name="markdown"
                    rows={9}
                    maxLength={32000}
                    required
                    defaultValue={preview?.markdown}
                  />
                </label>
                <div className="staff-actions">
                  <button className="staff-primary" disabled={busy}>
                    {pick('حفظ المسودة', 'Save draft')}
                  </button>
                  <button type="button" disabled={busy} onClick={() => editDraft(false)}>
                    {pick('إلغاء', 'Cancel')}
                  </button>
                  {busy && <Progress>{pick('جارٍ تجهيز المستند…', 'Preparing document…')}</Progress>}
                </div>
              </form>
            </>
          )}
        </div>
      )}
    </section>
  )
}
