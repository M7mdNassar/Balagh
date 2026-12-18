import { useState, useLayoutEffect } from 'react'
import { messages } from './messages'

type Locale = 'ar' | 'en'
const key = 'balagh.language'
function initial(): Locale {
  try {
    return localStorage.getItem(key) === 'en' ? 'en' : 'ar'
  } catch {
    return 'ar'
  }
}
let selected = initial()
export const direction = () => (selected === 'ar' ? 'rtl' : 'ltr')
export function useLanguage() {
  const [current, set] = useState<Locale>(selected)
  useLayoutEffect(() => {
    const change = () => set(selected)
    window.addEventListener('languagechange-balagh', change)
    document.documentElement.lang = current
    // Keep off-screen elements outside the app from extending an RTL viewport to the left.
    document.getElementById('root')!.dir = direction()
    document.title = pick('بلاغ · بلدية جنين', 'Balagh · Jenin Municipality')
    return () => window.removeEventListener('languagechange-balagh', change)
  }, [current])
  return current
}
export const locale = () => (selected === 'ar' ? 'ar-PS' : 'en-GB')
export const pick = (ar: string, en: string) => (selected === 'ar' ? ar : en)
export const t = (ar: string) => pick(ar, messages[ar] ?? ar)
export function catalogName(name: string) {
  const values = [
    ['الطرق', 'Roads'],
    ['المياه', 'Water'],
    ['النفايات', 'Waste'],
    ['إنارة الشوارع', 'Street Lighting'],
  ]
  const pair = values.find((p) => p.includes(name))
  return pair ? pick(pair[0], pair[1]) : name
}
export function LanguageSwitch() {
  function change() {
    selected = selected === 'ar' ? 'en' : 'ar'
    try {
      localStorage.setItem(key, selected)
    } catch {
      /* in-memory preference */
    }
    window.dispatchEvent(new Event('languagechange-balagh'))
  }
  return (
    <button type="button" className="language" onClick={change} lang={pick('en', 'ar')}>
      {pick('English', 'العربية')}
    </button>
  )
}
