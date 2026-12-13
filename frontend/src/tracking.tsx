import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useMatch, useNavigate } from 'react-router'
import { api, ApiError, message } from './staff/api'

type Summary = { id: string; reference: string; status: string; category: string; received_at: string }
type Tracking = Omit<Summary, 'category'> & {
  history: { new_status: string; created_at: string }[]
  resolution: string | null; information_prompt: string | null
  rating: number | null; can_feedback: boolean; can_reopen: boolean; reopen_status: string | null
}

const labels: Record<string, string> = {
  SUBMITTED: 'استلمنا البلاغ', UNDER_REVIEW: 'قيد المراجعة', NEEDS_INFORMATION: 'بحاجة لمعلومات',
  ACCEPTED: 'تم قبول البلاغ', IN_PROGRESS: 'العمل جارٍ', RESOLVED: 'بانتظار التحقق', CLOSED: 'مغلق',
  REJECTED: 'لم يُقبل البلاغ', PENDING: 'بانتظار مراجعة البلدية',
  APPROVED: 'تمت الموافقة', DECLINED: 'لم تتم الموافقة',
}
const status = (value: string) => labels[value] || value
const date = (value: string) => new Intl.DateTimeFormat('ar-PS', { dateStyle: 'medium' }).format(new Date(value))
const json = (value: object) => ({
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(value),
})

function Report({ reportId }: { reportId: string }) {
  const client = useQueryClient()
  const queryKey = ['citizen', 'report', reportId]
  const path = `/citizen/reports/${reportId}`
  const query = useQuery({ queryKey, queryFn: ({ signal }) => api<Tracking>(path, { signal }) })
  const update = useMutation({
    mutationFn: ({ action, values }: { action: 'feedback' | 'reopen'; values: object }) =>
      api(`${path}/${action}`, json(values)),
    onSuccess: () => client.invalidateQueries({ queryKey }),
  })

  function submit(event: FormEvent<HTMLFormElement>, action: 'feedback' | 'reopen') {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    update.mutate({
      action, values: action === 'feedback'
        ? { rating: Number(form.get('rating')), comment: String(form.get('comment') ?? '').trim() || null }
        : { reason: form.get('reason') },
    })
  }

  return <>
    <Link to="/track">العودة إلى بلاغاتي</Link>
    {query.isPending && <p role="status">جارٍ تحميل حالة البلاغ…</p>}
    {query.error && <p role="alert" className="staff-error">{message(query.error)}</p>}
    {!query.error && query.data && <section className="staff-card tracking-card">
      <h1>{status(query.data.status)}</h1>
      <p><bdi>{query.data.reference}</bdi></p>
      {query.data.information_prompt && <aside className="tracking-notice">
        <h2>تحتاج البلدية إلى معلومات</h2><p>{query.data.information_prompt}</p>
        <p>تابع في تيليغرام عبر إرسال <code dir="ltr">/info {query.data.reference}</code></p>
      </aside>}
      {query.data.resolution && <section><h2>نتيجة المعالجة</h2><p>{query.data.resolution}</p></section>}
      <h2>سجل الحالة</h2>
      <ol className="tracking-timeline">
        {query.data.history.map((item, index) => <li key={`${item.created_at}-${index}`}>
          <strong>{status(item.new_status)}</strong><time dateTime={item.created_at}>{date(item.created_at)}</time>
        </li>)}
      </ol>
      {query.data.rating && <p>تقييمك {query.data.rating} من ٥.</p>}
      {query.data.reopen_status && <p>طلب إعادة الفتح · {status(query.data.reopen_status)}</p>}
      {update.error && <p role="alert" className="staff-error">{message(update.error)}</p>}
      {query.data.can_feedback && <form className="staff-reason" onSubmit={(e) => submit(e, 'feedback')}>
        <h2>كيف كانت معالجة بلاغك؟</h2>
        <label>التقييم <select name="rating" defaultValue="" required>
          <option value="">اختر من ١ إلى ٥</option>
          {[1,2,3,4,5].map((rating) => <option value={rating} key={rating}>{rating}</option>)}
        </select></label>
        <label>ملاحظاتك (اختياري)<textarea maxLength={600} name="comment" /></label>
        <button className="staff-primary" disabled={update.isPending}>إرسال التقييم</button>
      </form>}
      {query.data.can_reopen && <form className="staff-reason" onSubmit={(e) => submit(e, 'reopen')}>
        <h2>هل ما زالت المشكلة قائمة؟</h2>
        <label>سبب طلب إعادة الفتح<textarea name="reason" required maxLength={600} /></label>
        <button disabled={update.isPending}>طلب إعادة الفتح</button>
      </form>}
    </section>}
  </>
}

export default function CitizenPortal() {
  const navigate = useNavigate()
  const client = useQueryClient()
  const report = useMatch('/track/:reportId')?.params.reportId
  const [expired, setExpired] = useState(false)
  useEffect(() => {
    function expire() {
      setExpired(true)
      void client.cancelQueries({queryKey:['citizen']})
      client.removeQueries({queryKey:['citizen']})
      void navigate('/track',{replace:true})
    }
    window.addEventListener('citizen-expired',expire)
    return () => window.removeEventListener('citizen-expired',expire)
  },[client,navigate])
  const initial = useRef(false)
  const [exchanging, setExchanging] = useState(() => new URLSearchParams(location.hash.slice(1)).has('t'))
  const [notice, setNotice] = useState('')
  useEffect(() => {
    if (initial.current) return
    initial.current = true
    const token = new URLSearchParams(location.hash.slice(1)).get('t')
    if (!token) {
      setExchanging(false)
      return
    }
    history.replaceState(history.state, '', location.pathname + location.search)
    client.removeQueries({ queryKey: ['citizen'] })
    void api('/citizen/exchange', json({ token }))
      .catch(() => setNotice('انتهت صلاحية الرابط أو تعذّر تفعيله. اطلب رابطاً جديداً من البوت.'))
      .finally(() => setExchanging(false))
  }, [client])

  const query = useQuery({
    queryKey: ['citizen','reports'], enabled: !expired && !exchanging && !report,
    queryFn: ({ signal }) => api<Summary[]>('/citizen/reports', { signal }),
  })
  const logout = useMutation({
    mutationFn: () => api('/citizen/logout', json({})),
    onSuccess: async () => {
      await client.cancelQueries({ queryKey: ['citizen'] })
      client.removeQueries({ queryKey: ['citizen'] })
      await navigate('/track', { replace: true })
      setNotice('تم تسجيل الخروج. يمكنك فتح رابط جديد من تيليغرام.')
      await client.invalidateQueries({ queryKey: ['citizen'] })
    },
  })
  const needsLink = expired || (query.error instanceof ApiError && [401, 404].includes(query.error.status))
  return <div className="public-shell" dir="rtl" lang="ar">
    <header className="public-nav">
      <Link to="/" className="brand">بلاغ</Link>
      {query.isSuccess && !needsLink && <button onClick={() => logout.mutate()} disabled={logout.isPending}>تسجيل الخروج</button>}
    </header>
    <main className="tracking-main">
      {notice && <p role="status">{notice}</p>}
      {logout.error && <p role="alert" className="staff-error">{message(logout.error)}</p>}
      {exchanging ? <p role="status">جارٍ التحقق من الرابط…</p> : report ?
        <Report key={report} reportId={report} /> :
        <section className="staff-card tracking-card">
          <h1>بلاغاتي</h1>
          {!expired && query.isPending && <p role="status">جارٍ تحميل البلاغات…</p>}
          {needsLink && <><p>اطلب رابط متابعة خاصاً من البوت باستخدام <bdi>/track</bdi>.</p>
            <a href="https://t.me/BalaghPS_Bot" className="cta">افتح البوت</a></>}
          {query.error && !needsLink && <><p role="alert" className="staff-error">{message(query.error)}</p>
            <button onClick={() => void query.refetch()}>إعادة المحاولة</button></>}
          {!query.error && query.data?.length === 0 && <p>ليس لديك بلاغات مسجّلة بعد.</p>}
          {!expired && !!query.data?.length && !query.error && <ul className="tracking-list">
            {query.data.map((entry) => <li key={entry.id}><Link to={`/track/${entry.id}`}>
              <span><strong>{entry.category}</strong><small>{date(entry.received_at)}</small></span>
              <span><strong>{status(entry.status)}</strong><small><bdi>{entry.reference}</bdi></small></span>
            </Link></li>)}
          </ul>}
        </section>}
    </main>
  </div>
}
