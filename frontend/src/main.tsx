import { pick, useLanguage, LanguageSwitch } from './i18n'
import { useQuery, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { NetworkActivity, PageBoundary, Progress } from './Progress'
import { lazy } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Link, Route, Routes } from 'react-router'
import '@fontsource/ibm-plex-sans-arabic/arabic-400.css'
import '@fontsource/ibm-plex-sans-arabic/arabic-600.css'
import '@fontsource/ibm-plex-sans-arabic/arabic-700.css'
import './style.css'
import './staff/staff.css'

const StaffPortal = lazy(() => import('./staff/StaffPortal'))
const CitizenPortal = lazy(() => import('./tracking'))
const client = new QueryClient({
  defaultOptions: { queries: { staleTime: 20_000, gcTime: 120_000, retry: false } },
})

function Neighbourhood() {
  return (
    <svg viewBox="0 0 480 418" aria-hidden="true" className="district">
      <defs>
        <linearGradient id="sky" x2=".4" y2="1">
          <stop stopColor="#c3ebe1" />
          <stop offset="1" stopColor="#eff9ed" />
        </linearGradient>
        <clipPath id="arch">
          <path d="M28 394V226a212 212 0 0 1 424 0v168Z" />
        </clipPath>
      </defs>
      <g clipPath="url(#arch)">
        <rect width="480" height="410" fill="url(#sky)" />
        <circle cx="322" cy="129" r="49" fill="#fff8d9" />
        <path fill="#99cec2" d="M0 233Q136 106 255 203T480 150V410H0Z" />
        <path fill="#5fa99a" d="M0 185Q151 287 325 185T480 147V410H0Z" />
        {[0, 1, 2].map((row) => (
          <g key={row} transform={`translate(${-row * 29} ${203 + row * 56})`}>
            {Array.from({ length: 9 }, (_, i) => (
              <g key={i} transform={`translate(${i * 70} ${Math.sin(i + row) * 18})`}>
                <path d="M0 75V5L36 -5L66 6V75Z" fill={row === 2 ? '#ffeecd' : '#fff9e6'} />
                <path d="M36 -5L66 6V75H36Z" fill="#cfb991" />
                <path d="M-2 6L36 -5L68 6" stroke="#12635d" strokeWidth="4" fill="none" />
                <path d="M9 32V18H16V32ZM22 32V18H29V32ZM12 74V54Q18 41 24 54V74Z" fill="#20645d" />
                {i % 3 === 1 && <ellipse cx="60" cy="24" rx="10" ry="47" fill="#084f45" />}
              </g>
            ))}
          </g>
        ))}
        <path d="M0 335Q162 432 480 300V440H0Z" fill="#0c625d" />
        <path d="M100 420Q172 388 351 365T450 331" fill="none" stroke="#a1d9bc" strokeWidth="8" />
      </g>
      <g transform="translate(194 87)" fill="#064e49" stroke="white" strokeWidth="5">
        <path d="M0 46a46 46 0 1 1 92 0Q92 81 46 126Q0 81 0 46Z" />
        <circle cx="46" cy="46" r="15" fill="#b5efd5" />
      </g>
    </svg>
  )
}

function Landing() {
  useLanguage()
  const { data, error, refetch, isFetching } = useQuery<{ questions: boolean; tracking: boolean }>({
    queryKey: ['services'],
    queryFn: async ({ signal }) => {
      const r = await fetch('/api/v1/services', { signal })
      if (!r.ok) throw Error()
      return r.json()
    },
  })
  return (
    <div className="public-shell">
      <header className="public-nav">
        <Link className="brand" to="/">
          {pick('بلاغ', 'Balagh')} <small>{pick('بلدية جنين', 'Jenin Municipality')}</small>
        </Link>
        <Link to="/staff">{pick('دخول الموظفين', 'Staff sign-in')}</Link>
        <LanguageSwitch />
      </header>
      <main className="landing">
        <div className="landing-copy">
          <span className="eyebrow">{pick('خدمات بلدية جنين', 'Jenin municipal services')}</span>
          <h1>
            {pick('أبلغ عن مشكلة', 'Report an issue')}
            <br />
            {pick('في حيّك.', 'in your area.')}
          </h1>
          <p>
            {pick(
              'صف المشكلة وحدّد موقعها على تيليغرام. يصلك رقم مرجعي عند تسجيل البلاغ لدى البلدية.',
              'Describe the issue and share its location in Telegram. You’ll receive a reference when the municipality records your report.',
            )}
          </p>
          <div className="landing-actions">
            <a className="cta" href="https://t.me/BalaghPS_Bot?start=report">
              {pick('تقديم بلاغ عبر تيليغرام', 'Report via Telegram')} ↗
            </a>
            {data?.tracking && (
              <Link className="secondary-cta" to="/track">
                {pick('متابعة بلاغ', 'Track a report')}
              </Link>
            )}
          </div>
          {isFetching && !data && <Progress>{pick('جارٍ تحميل خدمات البلدية…', 'Loading municipal services…')}</Progress>}
          {error && (
            <p role="alert">
              {pick('تعذّر تحميل روابط الخدمات الأخرى.', 'Could not load the other service links.')} {' '}
              <button type="button" disabled={isFetching} onClick={() => void refetch()}>
                {pick('إعادة المحاولة', 'Retry')}
              </button>
            </p>
          )}
          {data?.questions && (
            <p>
              <a className="question-link" href="https://t.me/BalaghPS_Bot?start=ask">
                {pick('اسأل البلدية عن الخدمات والإجراءات', 'Ask the Municipality about services')} ↗
              </a>
            </p>
          )}
        </div>
        <Neighbourhood />
        <ol className="steps">
          {[
            [
              pick('صِف المشكلة', 'Describe the issue'),
              pick('اختر التصنيف وأضف حتى ثلاث صور.', 'Choose a category and add up to three photos.'),
            ],
            [
              pick('حدّد الموقع', 'Mark the location'),
              pick('أرسل نقطة على الخريطة أو اكتب معلماً قريباً.', 'Send a map pin or a nearby landmark.'),
            ],
            [
              pick('تابع بلاغك', 'Follow your report'),
              pick(
                'احتفظ بالرقم وتابع إشعارات تيليغرام.',
                'Keep your reference and check Telegram for updates.',
              ),
            ],
          ].map(([title, text], i) => (
            <li key={i}>
              <strong>
                0{i + 1} · {title}
              </strong>
              <p>{text}</p>
            </li>
          ))}
        </ol>
      </main>
    </div>
  )
}

createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={client}>
    <BrowserRouter>
      <NetworkActivity />
      <PageBoundary>
        <Routes>
          <Route path="/staff/*" element={<StaffPortal />} />
          <Route path="/track/*" element={<CitizenPortal />} />
          <Route path="*" element={<Landing />} />
        </Routes>
      </PageBoundary>
    </BrowserRouter>
  </QueryClientProvider>,
)
