import { useState, lazy, Suspense } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  api,
  category,
  date,
  label,
  errorText,
  states,
  upload,
  type Detail,
  type Report,
  type Point,
  type PickText,
} from './client'
import { Photos, Row } from './UI'
import { Location, shrink } from './Compose'
const PinMap = lazy(() => import('./Map'))

export function List({ t, open }: { t: PickText; open: (id: string) => void }) {
  const [offset, page] = useState(0),
    [q, search] = useState(''),
    [status, filter] = useState('')
  const result = useQuery({
    queryKey: ['list', offset, q, status],
    queryFn: () =>
      api<Report[]>(
        '/reports?offset=' +
          offset +
          '&q=' +
          encodeURIComponent(q) +
          '&status=' +
          status,
      ),
  })
  return (
    <>
      <form
        className="panel stack"
        onSubmit={(e) => {
          e.preventDefault()
          page(0)
          search(String(new FormData(e.currentTarget).get('ref')).trim())
        }}
      >
        <div className="split">
          <input
            name="ref"
            type="search"
            maxLength={40}
            placeholder={t('الرقم المرجعي', 'Reference number')}
            aria-label={t('الرقم المرجعي', 'Reference number')}
          />
          <button className="soft">{t('بحث', 'Search')}</button>
        </div>
        <select
          aria-label={t('الحالة', 'Status')}
          value={status}
          onChange={(e) => {
            page(0)
            filter(e.target.value)
          }}
        >
          <option value="">{t('كل الحالات', 'All statuses')}</option>
          {Object.keys(states).map((s) => (
            <option key={s} value={s}>
              {label(s, t)}
            </option>
          ))}
        </select>
      </form>
      {result.isPending ? (
        <div className="pulse" />
      ) : result.error ? (
        <button onClick={() => result.refetch()}>
          {errorText(result.error, t)}
        </button>
      ) : result.data.length ? (
        <div className="panel rows">
          {result.data.slice(0, 20).map((r) => (
            <Row r={r} key={r.id} t={t} open={open} />
          ))}
        </div>
      ) : (
        <p>{t('لا توجد بلاغات مطابقة.', 'No matching reports.')}</p>
      )}
      <div className="split">
        {offset > 0 && (
          <button onClick={() => page(offset - 20)}>
            {t('السابق', 'Previous')}
          </button>
        )}
        {result.data?.length === 21 && (
          <button onClick={() => page(offset + 20)}>
            {t('التالي', 'Next')}
          </button>
        )}
      </div>
    </>
  )
}

export function ReportPage({
  id,
  t,
  refresh,
}: {
  id: string
  t: PickText
  refresh: () => void
}) {
  const [offset, page] = useState(0),
    [note, set] = useState(''),
    [rating, rate] = useState(0),
    [action, select] = useState(''),
    [error, fail] = useState(''),
    [busy, wait] = useState(false),
    [progress, show] = useState(-1),
    [map, showMap] = useState(false)
  const path = '/reports/' + id
  const result = useQuery({
    queryKey: ['report', id, offset],
    queryFn: () => api<Detail>(path + '?offset=' + offset),
    staleTime: 0,
  })
  if (result.error)
    return (
      <button onClick={() => result.refetch()}>
        {errorText(result.error, t)}
      </button>
    )
  if (!result.data) return <div className="pulse" />
  const r = result.data
  const reply = path + '/information?version=' + r.version
  async function send(task: () => Promise<unknown>, keep = false) {
    wait(true)
    fail('')
    try {
      await task()
      if (!keep) {
        set('')
        select('')
      }
      refresh()
      await result.refetch()
    } catch (e) {
      fail(errorText(e, t))
    } finally {
      show(-1)
      wait(false)
    }
  }
  function respond(point?: Point) {
    send(() => api(reply, 'POST', point ? { point } : { text: note }))
  }
  return (
    <>
      <div className="panel stack">
        <div className="between">
          <h2>{category(r, t)}</h2>
          <span className={'badge ' + r.status}>{label(r.status, t)}</span>
        </div>
        <bdi className="ref">{r.reference}</bdi>
        <p dir="auto">{r.description}</p>
        <Photos ids={r.photos} t={t} />
        {r.latitude != null && r.longitude != null ? (
          <>
            <button className="soft" onClick={() => showMap(!map)}>
              {t('موقع المشكلة', 'Problem location')}
            </button>
            {map && (
              <Suspense fallback="…">
                <PinMap
                  t={t}
                  point={{ latitude: r.latitude, longitude: r.longitude }}
                />
              </Suspense>
            )}
          </>
        ) : (
          <small>{r.location_text}</small>
        )}
        {r.resolution && <p className="soft">{r.resolution}</p>}
        {r.information_prompt && <p className="warn">{r.information_prompt}</p>}
      </div>
      {r.waiting && (
        <fieldset className="panel stack" disabled={busy}>
          <h2>{t('استكمال المعلومات', 'Provide details')}</h2>
          {r.photos.length < 3 && (
            <label className="file">
              {t('إرفاق صورة مباشرة بالبلاغ', 'Attach a photo to this report')}{' '}
              · {r.photos.length}/3
              <input
                type="file"
                accept="image/*"
                onChange={(e) => {
                  const file = e.target.files?.[0]
                  e.target.value = ''
                  if (file)
                    send(async () => {
                      const blob = await shrink(file)
                      await api(reply, 'POST', {})
                      await upload(path + '/photos?nonce=' + id, blob, show)
                    }, true)
                }}
              />
            </label>
          )}
          {progress >= 0 && <progress value={progress} max="100" />}
          <Location t={t} accept={respond}>
            <label>
              {t('أو اكتب ردك', 'Or type your reply')}
              <textarea
                maxLength={600}
                value={note}
                onChange={(e) => set(e.target.value)}
              />
            </label>
            <button
              className="primary"
              disabled={!note.trim()}
              onClick={() => respond()}
            >
              {t('إرسال الرد', 'Send reply')}
            </button>
          </Location>
        </fieldset>
      )}
      <section className="panel stack">
        <h2>{t('مسار البلاغ', 'Report timeline')}</h2>
        {r.history.map((h, i) => (
          <div key={i} className="event">
            <b>{label(h.new_status, t)}</b>
            <small>{date(h.created_at, t)}</small>
          </div>
        ))}
        {r.older_history && (
          <button onClick={() => page(offset + 50)}>
            {t('الأقدم', 'Older')}
          </button>
        )}
        {offset > 0 && (
          <button onClick={() => page(offset - 50)}>
            {t('الأحدث', 'Newer')}
          </button>
        )}
      </section>
      <fieldset className="stack" disabled={busy}>
        {r.rating && (
          <p>
            {t('تقييمك', 'Your rating')} · {r.rating}/5
          </p>
        )}
        {r.reopen_status && (
          <p>
            {t('طلب إعادة الفتح', 'Reopening request')} · {r.reopen_status}
          </p>
        )}
        {!action && r.can_feedback && (
          <button className="primary" onClick={() => select('feedback')}>
            {t('تقييم الخدمة', 'Rate service')}
          </button>
        )}
        {!action && r.can_reopen && (
          <button className="soft" onClick={() => select('reopen')}>
            {t('طلب إعادة الفتح', 'Request reopening')}
          </button>
        )}
        {action && (
          <div className="panel stack">
            {action === 'feedback' && (
              <div className="stars" dir="ltr">
                {[1, 2, 3, 4, 5].map((n) => (
                  <button
                    key={n}
                    aria-label={n + '/5'}
                    onClick={() => rate(n)}
                    className={rating >= n ? 'gold' : ''}
                  >
                    ★
                  </button>
                ))}
              </div>
            )}
            <label>
              {action === 'feedback'
                ? t('تعليق اختياري', 'Optional comment')
                : t('لماذا تحتاج إعادة الفتح؟', 'Why should we reopen this?')}
              <textarea
                maxLength={600}
                value={note}
                onChange={(e) => set(e.target.value)}
              />
            </label>
            <button
              className="primary"
              disabled={action === 'feedback' ? !rating : !note.trim()}
              onClick={() =>
                send(() =>
                  api(
                    '/citizen' + path + '/' + action,
                    'POST',
                    action === 'feedback'
                      ? { rating, comment: note.trim() || null }
                      : { reason: note.trim() },
                  ),
                )
              }
            >
              {t('تأكيد', 'Confirm')}
            </button>
            <button
              onClick={() => {
                select('')
                set('')
              }}
            >
              {t('إلغاء', 'Cancel')}
            </button>
          </div>
        )}
      </fieldset>
      {error && <p role="alert">{error}</p>}
    </>
  )
}

export function Ask({ t }: { t: PickText }) {
  const [text, set] = useState(''),
    [current, start] = useState<{ key: string; question: string }>(),
    [error, fail] = useState(''),
    [busy, wait] = useState(false)
  const reply = useQuery({
    queryKey: ['answer', current?.key],
    queryFn: () =>
      api<{ state: string; answer?: string }>('/questions/' + current!.key),
    enabled: !!current,
    refetchInterval: (q) =>
      q.state.error ||
      q.state.data?.state !== 'waiting' ||
      q.state.dataUpdateCount > 10
        ? false
        : Math.min(8000, 1200 * q.state.dataUpdateCount),
    gcTime: 0,
  })
  async function ask() {
    wait(true)
    fail('')
    const key = crypto.randomUUID()
    try {
      await api('/questions', 'POST', { key, text })
      start({ key, question: text })
      set('')
    } catch (e) {
      fail(errorText(e, t))
    } finally {
      wait(false)
    }
  }
  return (
    <section className="stack panel">
      <h2>{t('كيف نساعدك؟', 'How can we help?')}</h2>
      <p>
        {t(
          'اسأل عن خدمات البلدية. نبحث في المصادر الرسمية المنشورة فقط.',
          'Ask about services. Answers use published municipal sources.',
        )}
      </p>
      {current ? (
        <>
          <p className="soft" dir="auto">
            {current.question}
          </p>
          <div aria-live="polite" className="answer">
            {reply.error || reply.data?.state === 'unavailable'
              ? t(
                  'تعذّر عرض إجابة موثقة. راجع محادثة البوت.',
                  'No verified answer available here. Check the bot chat.',
                )
              : reply.data?.answer ||
                t(
                  'نبحث عن الإجابة. يمكنك المغادرة وسنرسلها عبر تيليغرام.',
                  'Searching. You can leave and receive the answer in Telegram.',
                )}
          </div>
          {reply.data?.state === 'waiting' && (
            <button onClick={() => reply.refetch()}>
              {t('تحديث', 'Refresh')}
            </button>
          )}
          <button onClick={() => start(undefined)}>
            {t('سؤال آخر', 'Another question')}
          </button>
        </>
      ) : (
        <>
          {[
            t('ما هي أوقات الدوام؟', 'What are the opening hours?'),
            t('كيف أطلب رخصة بناء؟', 'How do I request a building permit?'),
          ].map((s) => (
            <button className="soft" key={s} onClick={() => set(s)}>
              {s}
            </button>
          ))}
          <label>
            {t('سؤالك', 'Question')}
            <textarea
              maxLength={400}
              value={text}
              onChange={(e) => set(e.target.value)}
            />
          </label>
          <button
            className="primary"
            disabled={busy || !text.trim()}
            onClick={ask}
          >
            {t('إرسال السؤال', 'Ask the municipality')}
          </button>
          {error && <p role="alert">{error}</p>}
        </>
      )}
    </section>
  )
}
