import { createRoot } from 'react-dom/client'
import StaffPortal from './staff/StaffPortal'
import './style.css'

function App() {
  if (window.location.pathname === '/staff' || window.location.pathname.startsWith('/staff/')) {
    return <StaffPortal />
  }
  return (
    <main className="mx-auto grid min-h-screen max-w-md content-center gap-5 p-6">
      <h1 className="text-4xl font-semibold">بلاغ</h1>
      <p>أرسل بلاغاً بلدياً عبر بوت بلاغ الرسمي على تيليغرام.</p>
      <a className="w-fit rounded bg-teal-800 px-4 py-2 text-white" href="https://t.me/BalaghPS_Bot">
        افتح بلاغ على تيليغرام
      </a>
      <a className="w-fit underline" href="/staff">دخول الموظفين</a>
    </main>
  )
}

createRoot(document.getElementById('root')!).render(<App />)
