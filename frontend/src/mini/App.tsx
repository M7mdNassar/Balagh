import { useState, useEffect, useRef, lazy, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClientProvider, useQuery } from '@tanstack/react-query'
import {
  api,
  cache,
  errorText,
  launch,
  tg,
  category,
  type Home,
  type Draft,
  type PickText,
} from './client'
import { Icon, Town, Row } from './UI'
import './mini.css'
const Compose = lazy(() =>
  import('./Compose').then((m) => ({ default: m.Compose })),
)
const List = lazy(() => import('./Reports').then((m) => ({ default: m.List })))
const ReportPage = lazy(() =>
  import('./Reports').then((m) => ({ default: m.ReportPage })),
)
const Ask = lazy(() => import('./Reports').then((m) => ({ default: m.Ask })))
const root = document.documentElement
const theme = () => {
  root.dataset.theme = tg?.colorScheme || 'light'
}
theme()
tg?.onEvent?.('themeChanged', theme)
tg?.ready()
tg?.expand()
const report = new URLSearchParams(location.search).get('report')
type Screen = 'home' | 'new' | 'list' | 'detail' | 'ask' | 'help' | 'receipt'
const refresh = () => {
  void cache.invalidateQueries({ queryKey: ['list'] })
  void cache.invalidateQueries({ queryKey: ['home'] })
}
let started = false
function App() {
  const [screen, go] = useState<Screen>(
    report && /^[0-9A-F]{32}$/i.test(report) ? 'detail' : 'home',
  )
  const [id, setId] = useState(report || ''),
    [reference, receipt] = useState(''),
    [copied, copy] = useState(false),
    [error, fail] = useState(''),
    [busy, wait] = useState(false)
  const beforeLeave = useRef<null | (() => Promise<boolean>)>(null)
  const info = useQuery({
    queryKey: ['home'],
    queryFn: async () => {
      if (started) return api<Home>('/home')
      const data = await launch()
      started = true
      return data
    },
    staleTime: 30000,
    refetchOnReconnect: screen !== 'new',
    refetchOnWindowFocus: screen !== 'new',
  })
  const h = info.data
  const ar = h?.locale !== 'en'
  const t: PickText = (a, b) => (ar ? a : b)
  async function navigate(s: Screen) {
    if (
      screen === 'new' &&
      (s === 'help' || s === 'home') &&
      beforeLeave.current &&
      !(await beforeLeave.current())
    )
      return
    go(s)
    fail('')
    window.scrollTo(0, 0)
  }
  function back() {
    navigate(screen === 'detail' ? 'list' : 'home')
  }
  useEffect(() => {
    root.lang = ar ? 'ar' : 'en'
    root.dir = ar ? 'rtl' : 'ltr'
  }, [ar])
  useEffect(() => {
    const button = tg?.BackButton
    if (!button) return
    if (screen === 'home') button.hide()
    else button.show()
    button.onClick(back)
    return () => button.offClick(back)
  })
  useEffect(() => {
    const listener = () =>
      fail(
        t(
          'الاتصال مقطوع. انتظر عودته قبل الإرسال.',
          'Offline. Reconnect before sending.',
        ),
      )
    const online = () => fail('')
    window.addEventListener('offline', listener)
    window.addEventListener('online', online)
    return () => {
      window.removeEventListener('offline', listener)
      window.removeEventListener('online', online)
    }
  })
  function open(key: string) {
    setId(key)
    navigate('detail')
  }
  function patch(data: Partial<Home>) {
    void cache.cancelQueries({ queryKey: ['home'] })
    cache.setQueryData<Home>(['home'], (old) =>
      old ? { ...old, ...data } : old,
    )
  }
  async function change(action: string, text?: string) {
    wait(true)
    try {
      const d = await api<Draft | null>('/draft', 'PATCH', { action, text })
      if (action === 'language') patch({ locale: text })
      else if (action === 'cancelreply') patch({ reply: null })
      else {
        patch({ draft: d, expired: false })
        navigate('new')
      }
    } catch (e) {
      fail(errorText(e, t))
    } finally {
      wait(false)
    }
  }
  const titles = {
    home: t('الرئيسية', 'Home'),
    new: t('بلاغ جديد', 'New report'),
    ask: t('اسأل البلدية', 'Ask'),
    list: t('بلاغاتي', 'My reports'),
    help: t('المساعدة والإعدادات', 'Help & settings'),
    detail: t('تفاصيل البلاغ', 'Report details'),
    receipt: t('تأكيد الإرسال', 'Confirmation'),
  }
  const tabs: (keyof typeof titles)[] = h?.questions
    ? ['home', 'list', 'ask']
    : ['home', 'list', 'help']
  const d = h?.draft
  const attention = h?.recent.find((r) => r.status === 'NEEDS_INFORMATION')
  return (
    <>
      <header>
        <div>
          {screen === 'home' ? (
            <strong className="brand">
              <span>
                <Icon name="pin" />
              </span>
              {t('بلاغ', 'Balagh')}
            </strong>
          ) : (
            <>
              <button
                className="back"
                aria-label={t('رجوع', 'Back')}
                onClick={back}
              >
                <Icon name="arrow" />
              </button>
              <strong className="grow">{titles[screen]}</strong>
            </>
          )}
          {h && (
            <button
              className="lang"
              disabled={busy}
              onClick={() => change('language', ar ? 'en' : 'ar')}
            >
              {ar ? 'EN' : 'عربي'}
            </button>
          )}
          {h && screen !== 'help' && (
            <button aria-label={titles.help} onClick={() => navigate('help')}>
              <Icon name="help" />
            </button>
          )}
        </div>
      </header>
      <main>
        {info.isPending && (
          <>
            <div className="pulse hero" />
            <div className="pulse" />
            <p role="status">{t('جارٍ فتح بلاغ…', 'Opening Balagh…')}</p>
          </>
        )}
        {(error || info.error) && (
          <div role="alert">
            {error || errorText(info.error, t)}
            <button
              onClick={() => {
                fail('')
                info.refetch()
              }}
            >
              {t('تحديث', 'Refresh')}
            </button>
            <button onClick={() => tg?.close()}>
              {t('العودة للمحادثة', 'Return to chat')}
            </button>
          </div>
        )}
        {h && (
          <Suspense
            fallback={
              <div className="pulse" role="status">
                …
              </div>
            }
          >
            {screen === 'home' && (
              <>
                <div className="hero">
                  <Town />
                  <div>
                    <small>{t('الخدمات البلدية', 'Municipal services')}</small>
                    <h1>{t('شو المشكلة في حيّك؟', 'What needs fixing?')}</h1>
                    <button
                      disabled={busy || !!h.reply}
                      onClick={() => (d ? navigate('new') : change('start'))}
                    >
                      <Icon name={d ? 'list' : 'plus'} />
                      {d
                        ? t('متابعة المسودة', 'Resume draft')
                        : t('تقديم بلاغ جديد', 'New report')}
                    </button>
                  </div>
                </div>
                {h.expired && (
                  <p className="warn">
                    {t(
                      'انتهت المسودة السابقة بعد ٣٠ دقيقة من عدم النشاط.',
                      'Previous draft expired after 30 minutes.',
                    )}
                  </p>
                )}
                {h.reply && (
                  <section className="panel stack">
                    <button className="soft" onClick={() => open(h.reply!)}>
                      {t(
                        'متابعة الرد على طلب المعلومات',
                        'Continue your reply',
                      )}
                    </button>
                    <button onClick={() => change('cancelreply')}>
                      {t('الخروج من وضع الرد', 'Leave reply mode')}
                    </button>
                  </section>
                )}
                {attention && (
                  <button
                    className="warn between"
                    onClick={() => open(attention.id)}
                  >
                    <span>
                      <b>
                        {t(
                          'البلدية بانتظار ردك',
                          'The municipality needs your reply',
                        )}
                      </b>
                      <small>
                        {category(attention, t)} ·{' '}
                        <bdi>#{attention.reference.slice(-6)}</bdi>
                      </small>
                    </span>
                    <Icon name="arrow" />
                  </button>
                )}
                <div className="stats">
                  <div>
                    <span className="symbol">
                      <Icon name="clock" />
                    </span>
                    <span>
                      <b>{h.active}</b>
                      <small>{t('قيد المتابعة', 'Active')}</small>
                    </span>
                  </div>
                  <div>
                    <span className="symbol">
                      <Icon name="check" />
                    </span>
                    <span>
                      <b>{h.resolved}</b>
                      <small>{t('تم حلها', 'Resolved')}</small>
                    </span>
                  </div>
                </div>
                <div className="between">
                  <h2>{t('آخر البلاغات', 'Recent reports')}</h2>
                  <button className="link" onClick={() => navigate('list')}>
                    {t('عرض الكل', 'View all')}
                    <Icon name="arrow" />
                  </button>
                </div>
                {h.recent.length ? (
                  <div className="panel rows">
                    {h.recent.map((r) => (
                      <Row r={r} t={t} key={r.id} open={open} />
                    ))}
                  </div>
                ) : (
                  <section className="panel empty">
                    <Icon name="list" />
                    <b>{t('لا توجد بلاغات بعد', 'No reports yet')}</b>
                    <small>
                      {t(
                        'تابع هنا أي بلاغ ترسله للبلدية.',
                        'Track reports here after submitting.',
                      )}
                    </small>
                  </section>
                )}
                {h.questions && (
                  <button className="soft row" onClick={() => navigate('ask')}>
                    <Icon name="chat" />
                    <span className="grow">
                      {t('عندك سؤال عن خدمة؟', 'Question about a service?')}
                    </span>
                    <Icon name="arrow" />
                  </button>
                )}
              </>
            )}
            {screen === 'list' && <List t={t} open={open} />}
            {screen === 'detail' && (
              <ReportPage id={id} key={id} t={t} refresh={refresh} />
            )}
            {screen === 'ask' && h.questions && <Ask t={t} />}
            {screen === 'new' &&
              (d ? (
                <Compose
                  key={d.state}
                  beforeLeave={beforeLeave}
                  draft={d}
                  t={t}
                  home={h}
                  update={(draft) => patch({ draft })}
                  leave={() => {
                    go('home')
                    refresh()
                  }}
                  done={(r) => {
                    patch({ draft: null })
                    setId(r.id)
                    receipt(r.reference)
                    copy(false)
                    navigate('receipt')
                    refresh()
                  }}
                />
              ) : (
                <button onClick={() => navigate('home')}>
                  {t('العودة للرئيسية', 'Home')}
                </button>
              ))}
            {screen === 'receipt' && (
              <section className="panel stack empty">
                <span className="symbol">
                  <Icon name="check" />
                </span>
                <h1>{t('وصل بلاغك للبلدية', 'Report received')}</h1>
                <p>
                  {t(
                    'احتفظ بالرقم المرجعي. ستصلك التحديثات عبر تيليغرام.',
                    'Keep this reference. Updates will arrive in Telegram.',
                  )}
                </p>
                <bdi className="ref">{reference}</bdi>
                <button
                  className="soft"
                  onClick={() =>
                    navigator.clipboard
                      ?.writeText(reference)
                      .then(() => copy(true))
                      .catch(() => copy(false))
                  }
                >
                  {copied
                    ? t('تم النسخ', 'Copied')
                    : t('نسخ الرقم', 'Copy reference')}
                </button>
                <button className="primary" onClick={() => open(id)}>
                  {t('متابعة البلاغ', 'Track report')}
                </button>
              </section>
            )}
            {screen === 'help' && (
              <section className="panel stack">
                <h2>{t('كيف أقدّم بلاغ؟', 'How do I report a problem?')}</h2>
                <p>
                  {t(
                    'اختر الخدمة، صف المشكلة، أضف حتى ثلاث صور وحدّد الموقع. راجع البلاغ قبل الإرسال. ستصلك التحديثات في المحادثة.',
                    'Pick a service, describe the issue, attach up to three photos and give a location. Review and submit. Updates arrive in chat.',
                  )}
                </p>
                <h2>{t('خصوصيتك', 'Privacy')}</h2>
                <p>
                  {t(
                    'نستخدم حساب تيليغرام لمتابعة بلاغاتك. مشاركة الموقع والميكروفون اختيارية. تجنب البيانات الشخصية في الصور والأسئلة.',
                    'Your Telegram account identifies your reports. Microphone and location access are optional. Avoid personal details in photos or questions.',
                  )}
                </p>
                <h2>{t('تفضّل المحادثة؟', 'Prefer chat?')}</h2>
                <p>
                  {t(
                    'أرسل /report لاستئناف البلاغ أو /track للمتابعة أو /ask للاستفسار.',
                    'Use /report to resume, /track to follow reports, or /ask for questions.',
                  )}
                </p>
                <button className="soft" onClick={() => tg?.close()}>
                  {t('العودة إلى البوت', 'Return to bot')}
                </button>
                <a href="/" target="_blank" rel="noreferrer">
                  {t('فتح موقع بلاغ', 'Open Balagh website')}
                </a>
              </section>
            )}
          </Suspense>
        )}
      </main>
      {h && ['home', 'list', 'ask', 'help'].includes(screen) && (
        <nav>
          {tabs.map((s) => (
            <button
              key={s}
              aria-current={s === screen ? 'page' : undefined}
              onClick={() => (s === screen ? refresh() : navigate(s))}
            >
              <Icon name={s === 'ask' ? 'chat' : s} />
              {titles[s]}
            </button>
          ))}
        </nav>
      )}
    </>
  )
}
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={cache}>
    <App />
  </QueryClientProvider>,
)
