import { createRoot } from 'react-dom/client'
import './style.css'

function App() {
  return (
    <main className="grid min-h-screen place-items-center">
      <h1 className="text-4xl font-semibold">بلاغ <span lang="en">(Balagh)</span></h1>
    </main>
  )
}

createRoot(document.getElementById('root')!).render(<App />)
