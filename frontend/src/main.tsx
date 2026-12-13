import { useLanguage, LanguageSwitch } from './i18n'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { lazy, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Link, Route, Routes } from 'react-router'
import './style.css'
import './staff/staff.css'

const StaffPortal = lazy(() => import('./staff/StaffPortal'))
const CitizenPortal = lazy(() => import('./tracking'))
const client = new QueryClient({
  defaultOptions: { queries: { staleTime: 20_000, gcTime: 120_000, retry: false } },
})

function Landing() {
  useLanguage()
  return <div className="public-shell">
    <header className="public-nav"><LanguageSwitch/>
      <Link className="brand" to="/">بلاغ</Link>
      <Link to="/staff">دخول الموظفين</Link>
    </header>
    <main className="landing">
      <div className="landing-copy">
        <span className="eyebrow">الخدمات البلدية</span>
        <h1>أبلغ عن مشكلة<br />في حيك.</h1>
        <p>أرسل وصف المشكلة وموقعها إلى البلدية، وتابع ما يحدث بعد تسجيل بلاغك.</p>
        <div className="landing-actions">
          <a className="cta" href="https://t.me/BalaghPS_Bot">إرسال بلاغ عبر تيليغرام <span aria-hidden>←</span></a>
          <Link className="secondary-cta" to="/track">متابعة بلاغ</Link>
        </div>
      </div>
      <section className="landing-process" aria-labelledby="process-title">
        <h2 id="process-title">من البلاغ إلى المتابعة</h2>
        <ol>
          <li><strong>صِف المشكلة</strong><span>اختر التصنيف وأضف وصفاً أو صوراً عند الحاجة.</span></li>
          <li><strong>حدّد موقعها</strong><span>أرسل نقطة على الخريطة أو اكتب أقرب معلم.</span></li>
          <li><strong>تابع البلاغ</strong><span>احتفظ برقم المرجع وافتح رابط المتابعة من البوت.</span></li>
        </ol>
      </section>
    </main>
  </div>
}

createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={client}>
    <BrowserRouter>
      <Suspense fallback={<p lang="ar" dir="rtl" role="status">جارٍ تحميل الصفحة…</p>}>
        <Routes>
          <Route path="/staff/*" element={<StaffPortal />} />
          <Route path="/track/*" element={<CitizenPortal />} />
          <Route path="*" element={<Landing />} />
        </Routes>
      </Suspense>
    </BrowserRouter>
  </QueryClientProvider>,
)
