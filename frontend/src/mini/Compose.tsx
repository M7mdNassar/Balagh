import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import {
  api,
  category,
  errorText,
  locate,
  tg,
  upload,
  type Draft,
  type Home,
  type PickText,
  type Point,
} from './client'
import { Icon, Photos } from './UI'
const Voice = lazy(() => import('./Voice'))
const PinMap = lazy(() => import('./Map'))

export async function shrink(file: File) {
  if (!file.type.startsWith('image/') || file.size > 24 * 1024 * 1024)
    throw Error()
  const img = new Image()
  const url = URL.createObjectURL(file)
  try {
    img.src = url
    await img.decode()
    const ratio = Math.min(1, 1920 / Math.max(img.width, img.height))
    const c = document.createElement('canvas')
    c.width = Math.round(img.width * ratio)
    c.height = Math.round(img.height * ratio)
    const ctx = c.getContext('2d')!
    ctx.fillStyle = 'white'
    ctx.fillRect(0, 0, c.width, c.height)
    ctx.drawImage(img, 0, 0, c.width, c.height)
    return await new Promise<Blob>((resolve, reject) =>
      c.toBlob((x) => (x ? resolve(x) : reject()), 'image/jpeg', 0.86),
    )
  } finally {
    URL.revokeObjectURL(url)
  }
}
export function Location({
  t,
  accept,
  children,
}: {
  t: PickText
  accept: (p: Point) => void
  children: React.ReactNode
}) {
  const [point, set] = useState<Point | null>(null),
    [map, show] = useState(false),
    [mapKey, recenter] = useState(0),
    [pending, wait] = useState(false),
    [failed, fail] = useState(false)
  return (
    <div className="stack">
      <p>
        {t(
          'حدّد مكان المشكلة. استخدم موقعك الحالي فقط إذا كنت هناك.',
          'Choose the problem location. Use your current position only if you are there.',
        )}
      </p>
      <div className="split">
        <button
          disabled={pending}
          className="soft"
          onClick={() => {
            wait(true)
            fail(false)
            locate()
              .then((p) => {
                set(p)
                recenter((n) => n + 1)
                show(true)
              })
              .catch(() => fail(true))
              .finally(() => wait(false))
          }}
        >
          <Icon name="pin" />
          {pending ? '…' : t('موقعي الآن', 'Use my location')}
        </button>
        <button className="soft" onClick={() => show(!map)}>
          {map
            ? t('إغلاق الخريطة', 'Hide map')
            : t('اختيار على الخريطة', 'Choose on map')}
        </button>
      </div>
      {failed && (
        <p role="alert">
          {t(
            'تعذّر تحديد موقعك. اختر نقطة أو اكتب العنوان.',
            'Choose a pin or type an address instead.',
          )}
        </p>
      )}
      {map && (
        <>
          <small>
            {t('اضغط على الخريطة لتحديد النقطة', 'Tap the map to place a pin')}
          </small>
          <Suspense fallback={<div className="map pulse" />}>
            <PinMap key={mapKey} t={t} point={point} choose={set} />
          </Suspense>
        </>
      )}
      {point && (
        <>
          <bdi>
            {point.latitude.toFixed(5)}, {point.longitude.toFixed(5)}
          </bdi>
          <button className="primary" onClick={() => accept(point)}>
            {t('اعتماد هذه النقطة', 'Use this pin')}
          </button>
        </>
      )}
      {children}
    </div>
  )
}
export function Compose({
  home,
  draft,
  beforeLeave,
  t,
  update,
  done,
  leave,
}: {
  home: Home
  draft: Draft
  beforeLeave: React.RefObject<null | (() => Promise<boolean>)>
  t: PickText
  update: (d: Draft | null) => void
  done: (receipt: { id: string; reference: string }) => void
  leave: () => void
}) {
  const state = draft.state.replace('AWAITING_', '')
  const [busy, wait] = useState(false),
    [retryFile, retry] = useState<{ blob: Blob; kind: string }>(),
    [error, fail] = useState(''),
    [progress, show] = useState(-1),
    [dirty, mark] = useState(false)
  const [text, set] = useState(
    draft.edit ??
      (state === 'DESCRIPTION' || state === 'VOICE_CONFIRM'
        ? draft.description || ''
        : ''),
  )
  const [voice, openVoice] = useState(false),
    [cancel, confirm] = useState(false)
  const latest = useRef(draft),
    save = useRef(Promise.resolve()),
    timer = useRef<number>(0),
    lastInput = useRef(text),
    savedText = useRef(text)
  const step =
    state === 'CATEGORY'
      ? 0
      : state === 'LOCATION'
        ? 2
        : state === 'CONFIRM'
          ? 3
          : 1
  const steps = [
    t('الخدمة', 'Service'),
    t('المشكلة', 'Problem'),
    t('الموقع', 'Location'),
    t('التأكيد', 'Review'),
  ]
  const saveDraft = (value: string) => {
    save.current = save.current.then(async () => {
      if (value !== lastInput.current || savedText.current === value) {
        if (savedText.current === lastInput.current) mark(false)
        return
      }
      try {
        const d = await api<Draft>('/draft', 'PATCH', {
          action: 'save',
          nonce: latest.current.nonce,
          text: value,
        })
        savedText.current = value
        latest.current = d
        update(d)
        if (lastInput.current === value) {
          mark(false)
          fail('')
        }
      } catch (e) {
        fail(errorText(e, t))
      }
    })
  }
  function typing(value: string) {
    set(value)
    lastInput.current = value
    mark(true)
    clearTimeout(timer.current)
    timer.current = window.setTimeout(() => saveDraft(value), 550)
  }
  useEffect(() => {
    const flush = () => {
      if (!dirty || busy) return
      clearTimeout(timer.current)
      saveDraft(lastInput.current)
    }
    beforeLeave.current = async () => {
      if (busy) return false
      flush()
      await save.current
      return !dirty || savedText.current === lastInput.current
    }
    const hide = () => {
      if (document.hidden) flush()
    }
    document.addEventListener('visibilitychange', hide)
    window.addEventListener('online', flush)
    if (dirty || busy) tg?.enableClosingConfirmation?.()
    else tg?.disableClosingConfirmation?.()
    return () => {
      beforeLeave.current = null
      document.removeEventListener('visibilitychange', hide)
      window.removeEventListener('online', flush)
      tg?.disableClosingConfirmation?.()
    }
  }, [dirty, busy])
  useEffect(
    () => () => {
      clearTimeout(timer.current)
    },
    [],
  )
  async function run(fn: (nonce: string) => Promise<void>) {
    if (busy) return
    clearTimeout(timer.current)
    wait(true)
    fail('')
    try {
      await save.current
      await fn(latest.current.nonce)
    } catch (e) {
      fail(errorText(e, t))
    } finally {
      wait(false)
      show(-1)
    }
  }
  function apply(d: Draft) {
    latest.current = d
    retry(undefined)
    update(d)
    mark(false)
    lastInput.current = savedText.current = ''
    set('')
    window.scrollTo(0, 0)
    openVoice(false)
  }
  function next(action: string, more: object = {}) {
    return run(async (nonce) =>
      apply(await api<Draft>('/draft', 'PATCH', { action, nonce, ...more })),
    )
  }
  function uploadFile(blob: Blob, kind: string) {
    run(async (nonce) => {
      retry({ blob, kind })
      show(0)
      const file = blob instanceof File ? await shrink(blob) : blob
      apply(
        await upload<Draft>('/draft/' + kind + '?nonce=' + nonce, file, show),
      )
    })
  }
  const entry = (
    title: string,
    placeholder: string,
    action: string,
    cta = t('متابعة', 'Continue'),
  ) => (
    <>
      <label>
        {title}
        <textarea
          autoFocus={false}
          dir="auto"
          placeholder={placeholder}
          maxLength={state === 'LOCATION' ? 300 : 3000}
          value={text}
          onChange={(e) => typing(e.target.value)}
        />
      </label>
      <button
        className="primary"
        disabled={!text.trim()}
        onClick={() => next(action, { text })}
      >
        {cta}
      </button>
    </>
  )
  const c = home.categories.find((c) => c.id === draft.category_id)
  const edit = (action: string) => (
    <button className="link" onClick={() => next(action)}>
      {t('تعديل', 'Edit')}
    </button>
  )
  return (
    <>
      <div className="progress">
        {steps.map((s, i) => (
          <span
            key={s}
            className={i <= step ? 'reached' : ''}
            aria-current={i === step ? 'step' : undefined}
          >
            {s}
          </span>
        ))}
      </div>
      <fieldset className="stack panel" disabled={busy}>
        {state === 'CATEGORY' && (
          <>
            <h2>{t('ما نوع المشكلة؟', 'What needs attention?')}</h2>
            <div className="categories">
              {home.categories.map((item) => (
                <button
                  key={item.id}
                  onClick={() => next('category', { category: item.id })}
                >
                  <span className="symbol">
                    <Icon name={item.slug} />
                  </span>
                  {category(item, t)}
                </button>
              ))}
            </div>
            {!home.categories.length && (
              <p>{t('لا توجد خدمات متاحة حالياً', 'No services available')}</p>
            )}
          </>
        )}
        {state === 'DESCRIPTION' && (
          <>
            {entry(
              t('شو المشكلة؟', 'What happened?'),
              t(
                'مثلاً، حفرة في الشارع تعيق مرور المشاة',
                'For example, a pothole blocks the crossing',
              ),
              'describe',
            )}
            {home.speech &&
              (voice ? (
                <Suspense fallback="…">
                  <Voice
                    t={t}
                    send={(file) => uploadFile(file, 'transcribe')}
                  />
                </Suspense>
              ) : (
                <button className="soft" onClick={() => openVoice(true)}>
                  <Icon name="mic" />
                  {t('أو سجّل صوتاً بالعربية', 'Or record in Arabic')}
                </button>
              ))}
          </>
        )}
        {state === 'CLARIFICATION' && (
          <>
            <p>{draft.description}</p>
            {entry(
              t('هل يمكنك وصف المشكلة أكثر؟', 'Can you add a detail?'),
              t('من يتأثر؟', 'Who is affected?'),
              'describe',
            )}
            <button onClick={() => next('skipdetail')}>
              {t('يكفي الوصف الحالي', 'Keep current description')}
            </button>
          </>
        )}
        {state === 'VOICE_CONFIRM' &&
          entry(
            t(
              'راجع نص التسجيل وعدّله إذا لزم',
              'Review and edit the transcript',
            ),
            '',
            'voice',
            t('تأكيد النص', 'Confirm transcript'),
          )}
        {state === 'MEDIA' && (
          <>
            <h2>
              {t('صور المشكلة', 'Photos')} · {draft.photos.length}/3
            </h2>
            <small>
              {t(
                'اختياري. تجنّب تصوير الوجوه والمعلومات الخاصة.',
                'Optional. Avoid faces and personal details.',
              )}
            </small>
            <Photos
              ids={draft.photos}
              t={t}
              remove={(id) =>
                run(async (nonce) =>
                  apply(
                    await api<Draft>(
                      '/draft/photos/' + id + '?nonce=' + nonce,
                      'DELETE',
                    ),
                  ),
                )
              }
            />
            {draft.photos.length < 3 && (
              <label className="file">
                <Icon name="camera" />
                {t('التقاط أو اختيار صورة', 'Take or choose a photo')}
                <input
                  type="file"
                  accept="image/*"
                  onChange={(e) => {
                    const file = e.target.files?.[0]
                    e.target.value = ''
                    if (file) uploadFile(file, 'photos')
                  }}
                />
              </label>
            )}
            <button className="primary" onClick={() => next('photos')}>
              {draft.photos.length
                ? t('متابعة بالصور', 'Continue with photos')
                : t('متابعة بدون صور', 'Skip photos')}
            </button>
          </>
        )}
        {state === 'LOCATION' && (
          <Location t={t} accept={(point) => next('location', { point })}>
            {draft.location_clarified && (
              <div className="warn">
                {draft.location_text}
                <p>
                  {t(
                    'أي شارع أو معلم بالتحديد؟ أضف الاسم أو أرسل نقطة.',
                    'Which street or landmark? Add a name or a pin.',
                  )}
                </p>
              </div>
            )}
            {entry(
              t('أو اكتب الموقع', 'Or type the address'),
              t(
                'مثلاً، شارع حيفا قرب مدرسة الكرامة',
                'Street and nearest landmark',
              ),
              'location',
            )}
          </Location>
        )}
        {state === 'CONFIRM' && (
          <>
            <h2>{t('راجع بلاغك قبل الإرسال', 'Review before sending')}</h2>
            <div className="review">
              <b>{category(c, t)}</b>
              {edit('editcategory')}
            </div>
            <div className="review">
              <p dir="auto">{draft.description}</p>
              {edit('edittext')}
            </div>
            <div className="review">
              {t('الصور', 'Photos')} · {draft.photos.length}
              {edit('editphotos')}
            </div>
            <Photos ids={draft.photos} t={t} />
            <div className="review">
              <bdi>
                {draft.latitude != null
                  ? draft.latitude.toFixed(5) +
                    ', ' +
                    draft.longitude?.toFixed(5)
                  : draft.location_text}
              </bdi>
              {edit('editloc')}
            </div>
            {draft.latitude == null && (
              <small className="warn">
                {draft.conflict
                  ? t(
                      'اتجاه المدخل مختلف بين الموقع والوصف. راجع الاثنين.',
                      'Entrance directions disagree. Check both fields.',
                    )
                  : draft.area
                    ? t(
                        'الموقع تقريبي. تأكد من الاسم.',
                        'Approximate location. Check the name.',
                      )
                    : t(
                        'الموقع غير واضح. سيُحفظ البلاغ بانتظار معلومات.',
                        'Location unclear. This report will need more information.',
                      )}
              </small>
            )}
            <button
              className="primary"
              disabled={!c}
              onClick={() =>
                run(async (nonce) =>
                  done(await api('/draft/submit', 'POST', { nonce })),
                )
              }
            >
              <Icon name="check" />
              {t('تأكيد الإرسال', 'Confirm submission')}
            </button>
            {!c && (
              <p role="alert">
                {t('اختر خدمة متاحة', 'Select an available service')}
              </p>
            )}
          </>
        )}
        {progress >= 0 && (
          <progress aria-label="upload" max={100} value={progress} />
        )}
      </fieldset>
      <small className="saved" role="status">
        {busy
          ? progress === 100
            ? t('جارٍ المعالجة…', 'Processing…')
            : t('جارٍ التنفيذ…', 'Working…')
          : dirty
            ? t('لم يُحفظ بعد', 'Not saved yet')
            : t(
                'تم الحفظ · تنتهي المسودة بعد ٣٠ دقيقة من عدم النشاط',
                'Saved · Expires after 30 minutes of inactivity',
              )}
      </small>
      {error && (
        <p role="alert">
          {error} <button onClick={leave}>{t('تحديث', 'Refresh')}</button>
        </p>
      )}
      {!busy && (
        <div className="split">
          {step > 0 && (
            <button
              className="link"
              onClick={() =>
                next(
                  state === 'CONFIRM'
                    ? 'editloc'
                    : state === 'LOCATION'
                      ? 'editphotos'
                      : state === 'DESCRIPTION'
                        ? 'editcategory'
                        : 'edittext',
                )
              }
            >
              {t('السابق', 'Previous')}
            </button>
          )}
          <button className="link danger" onClick={() => confirm(true)}>
            {t('حذف المسودة', 'Discard draft')}
          </button>
        </div>
      )}
      {error && retryFile && !busy && (
        <button
          className="soft"
          onClick={() => uploadFile(retryFile.blob, retryFile.kind)}
        >
          {t('إعادة محاولة الرفع', 'Retry upload')}
        </button>
      )}
      {cancel && (
        <div className="panel stack">
          <b>{t('حذف المسودة والصور؟', 'Discard the draft and photos?')}</b>
          <button
            className="danger"
            onClick={() =>
              run(async (nonce) => {
                await api('/draft?nonce=' + nonce, 'DELETE')
                update(null)
                leave()
              })
            }
          >
            {t('نعم، احذف', 'Yes, discard')}
          </button>
          <button onClick={() => confirm(false)}>
            {t('احتفظ بها', 'Keep draft')}
          </button>
        </div>
      )}
    </>
  )
}
