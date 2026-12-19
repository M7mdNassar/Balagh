import { Progress } from '../Progress'
import AiControls from './AiControls'
import Operations from './Operations'
import { t, pick, locale } from '../i18n'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { api, ApiError, message, write, type Identity } from './api'

type Department = { id: string; name: string; is_active: boolean }
type Account = {
  id: string
  role: string
  department_id: string | null
  full_name: string
  username: string
  is_active: boolean
}
type Catalogue = { departments: Department[]; accounts: Account[] }

export default function Admin({ identity, onExpired }: { identity: Identity; onExpired: () => void }) {
  const client = useQueryClient()
  const [tab, choose] = useState('staff')
  const sections = [
    ['staff', t('حسابات الموظفين')],
    ['departments', t('الأقسام')],
    ['categories', pick('التصنيفات والأهداف', 'Categories and targets')],
    ['ai', pick('الذكاء الاصطناعي', 'AI controls')],
    ['ops', pick('التشغيل والتدقيق', 'Operations and audit')],
  ]
  const key = ['staff', 'admin']
  const admin = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => api<Catalogue>('/staff/admin', { signal }),
  })
  const [filter, search] = useState('')
  const accounts = admin.data?.accounts.filter((a) =>
    (a.full_name + ' ' + a.username).toLowerCase().includes(filter.trim().toLowerCase()),
  )
  const [selected, select] = useState<Account>()
  const [notice, setNotice] = useState('')
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState('')
  async function submit(event: FormEvent<HTMLFormElement>, type: 'department' | 'account') {
    event.preventDefault()
    if (saving) return
    setSaving(true)
    setSaveError('')
    setNotice('')
    const node = event.currentTarget
    const form = new FormData(node)
    const fields = Object.fromEntries(form.entries())
    const path = type === 'department' ? '/departments' : selected ? `/accounts/${selected.id}` : '/accounts'
    const values = type === 'department' ? fields : { ...fields, is_active: form.get('is_active') === 'on' }
    try {
      await api(`/staff/admin${path}`, {
        ...write(identity, values),
        method: type === 'account' && selected ? 'PATCH' : 'POST',
      })
      node.reset()
      setNotice(t('تم حفظ التغييرات.'))
      select(undefined)
      await client.invalidateQueries({ queryKey: key })
      if (type === 'department') void client.invalidateQueries({ queryKey: ['staff', 'metrics-filters'] })
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) onExpired()
      else if (selected && type === 'account' && error instanceof ApiError && error.status === 409)
        setSaveError(pick('أعد إسناد البلاغات النشطة أولاً، بما فيها التي تنتظر رد المواطن.', 'Reassign active reports first, including reports awaiting a citizen reply.'))
      else setSaveError(message(error))
    } finally {
      setSaving(false)
    }
  }
  return (
    <section className="staff-card">
      <h1>{t('إدارة البلدية')}</h1>
      <div className="section-switch">
        {sections.map(([key, label]) => (
          <button key={key} aria-pressed={tab === key} onClick={() => choose(key)}>
            {label}
          </button>
        ))}
      </div>
      {admin.isPending && <Progress>{t('جارٍ تحميل الأقسام والحسابات…')}</Progress>}
      {saving && <Progress>{pick('جارٍ حفظ التغييرات…', 'Saving changes…')}</Progress>}
      {admin.error instanceof ApiError && admin.error.status === 401 && (
        <button onClick={onExpired}>{t('تسجيل الدخول مجدداً')}</button>
      )}
      {admin.error && (
        <p role="alert" className="staff-error">
          {message(admin.error)}{' '}
          <button disabled={admin.isFetching} onClick={() => void admin.refetch()}>{t('إعادة المحاولة')}</button>
        </p>
      )}
      {notice && <p role="status">{notice}</p>}
      {saveError && (
        <p role="alert" className="staff-error">
          {saveError}
        </p>
      )}
      {admin.data && !admin.error && (
        <div className="admin-sections">
          <section hidden={tab !== 'departments'}>
            <h2>{t('الأقسام')}</h2>
            {!admin.data.departments.length && (
              <p role="status">{pick('لا توجد أقسام بعد.', 'No departments yet.')}</p>
            )}
            <ul className="admin-list">
              {admin.data.departments.map((d) => (
                <li key={d.id}>{d.name}</li>
              ))}
            </ul>
            <form className="staff-reason" onSubmit={(event) => submit(event, 'department')}>
              <label>
                {t('اسم القسم الجديد')}
                <input name="name" maxLength={120} required />
              </label>
              <button className="staff-primary" disabled={saving}>
                {t('إضافة قسم')}
              </button>
            </form>
          </section>
          <section hidden={tab !== 'staff'}>
            <h2>{t('حسابات الموظفين')}</h2>
            <input
              type="search"
              dir="auto"
              aria-label={pick('بحث في حسابات الموظفين', 'Search staff accounts')}
              placeholder={pick('الاسم أو اسم المستخدم', 'Name or username')}
              value={filter}
              onChange={(e) => search(e.target.value)}
            />
            {accounts?.length === 0 && (
              <p role="status">{pick('لا توجد حسابات مطابقة.', 'No matching accounts.')}</p>
            )}
            <ul className="admin-list">
              {accounts?.map((account) => (
                <li key={account.id}>
                  <span>
                    <bdi>{account.full_name}</bdi>
                    <small>
                      <bdi>{account.username}</bdi> · {account.is_active ? t('نشط') : t('موقوف')}
                    </small>
                  </span>
                  {account.role !== 'ADMIN' && <button onClick={() => select(account)}>{t('تعديل')}</button>}
                </li>
              ))}
            </ul>
            <form
              key={selected?.id ?? 'new'}
              className="staff-reason"
              onSubmit={(event) => submit(event, 'account')}
            >
              <h3>{selected ? t('تعديل بيانات الموظف') : t('حساب موظف جديد')}</h3>
              <label>
                {t('الاسم')}
                <input name="full_name" required maxLength={120} defaultValue={selected?.full_name} />
              </label>
              {!selected && (
                <>
                  <label>
                    {t('اسم المستخدم')}
                    <input
                      name="username"
                      dir="ltr"
                      required
                      pattern="[A-Za-z0-9_.\-]+"
                      maxLength={128}
                      autoComplete="off"
                    />
                  </label>
                  <label>
                    {t('كلمة المرور')}
                    <input
                      name="password"
                      type="password"
                      dir="ltr"
                      required
                      minLength={12}
                      maxLength={256}
                      autoComplete="new-password"
                    />
                  </label>
                </>
              )}
              <label>
                {t('الصلاحية')}
                <select defaultValue={selected?.role ?? 'EMPLOYEE'} name="role">
                  <option value="EMPLOYEE">{t('موظف')}</option>
                  <option value="HEAD">{t('رئيس القسم')}</option>
                </select>
              </label>
              <label>
                {t('القسم')}
                <select name="department_id" defaultValue={selected?.department_id ?? ''} required>
                  <option value="">{t('اختر القسم')}</option>
                  {admin.data.departments
                    .filter((d) => d.is_active)
                    .map((d) => (
                      <option value={d.id} key={d.id}>
                        {d.name}
                      </option>
                    ))}
                </select>
              </label>
              <label className="check-label">
                <input name="is_active" type="checkbox" defaultChecked={selected?.is_active ?? true} />
                {t('الحساب نشط')}
              </label>
              <div className="staff-actions">
                <button className="staff-primary" disabled={saving}>
                  {selected ? t('حفظ الحساب') : t('إنشاء الحساب')}
                </button>
                {selected && (
                  <button type="button" onClick={() => select(undefined)}>
                    {t('إلغاء التعديل')}
                  </button>
                )}
              </div>
            </form>
          </section>
        </div>
      )}
      {tab === 'ai' && <AiControls identity={identity} />}
      {tab === 'ops' && <Operations identity={identity} />}
      {admin.data && tab !== 'staff' && (
        <Controls tab={tab} identity={identity} departments={admin.data.departments} />
      )}
    </section>
  )
}

type Category = Department & {
  slug: string
  review_target_hours: number
  resolution_target_hours: number
  requires_evidence: boolean
  departments: string[]
}
type ControlsData = {
  categories: Category[]
  analysis: boolean
  events: { created_at: string; action: string }[]
  worker: {
    fresh: boolean
    sampled_at: string
    due_notifications: number
    dead_notifications: number
    pending_questions: number
    failed_questions: number
    failed_jobs: number
    workflow: boolean
  } | null
}

function Controls({
  tab,
  identity,
  departments,
}: {
  tab: string
  identity: Identity
  departments: Department[]
}) {
  const client = useQueryClient()
  const [notice, set] = useState('')
  const [busy, saving] = useState(false)
  const query = useQuery({
    queryKey: ['staff', 'controls'],
    queryFn: ({ signal }) => api<ControlsData>('/staff/admin/controls', { signal }),
  })
  async function save(path: string, values: object, method = 'PUT') {
    saving(true)
    set('')
    try {
      await api('/staff/admin/' + path, { ...write(identity, values), method })
      await Promise.all(
        ['controls', 'admin', 'metrics-filters'].map((key) =>
          client.invalidateQueries({ queryKey: ['staff', key] }),
        ),
      )
      set(t('تم حفظ التغييرات.'))
    } catch (e) {
      set(message(e))
    } finally {
      saving(false)
    }
  }
  if (query.error)
    return (
      <p role="alert">
        {message(query.error)} <button onClick={() => void query.refetch()}>{t('إعادة المحاولة')}</button>
      </p>
    )
  if (!query.data)
    return (
      <Progress>
        {pick('تحميل الإعدادات…', 'Loading settings…')}
      </Progress>
    )
  const { categories, analysis, worker, events } = query.data
  return (
    <section className="controls">
      {tab === 'categories' && <h2>{pick('إعدادات الخدمات', 'Service settings')}</h2>}
      {busy && <Progress>{pick('جارٍ حفظ الإعدادات…', 'Saving settings…')}</Progress>}
      <p role="status">{notice}</p>
      <details hidden={tab !== 'departments'}>
        <summary>{pick('تعديل الأقسام', 'Edit departments')}</summary>
        {departments.map((d) => (
          <form
            className="staff-actions"
            key={d.id}
            onSubmit={(e) => {
              e.preventDefault()
              const form = new FormData(e.currentTarget)
              void save(
                'departments/' + d.id,
                { name: form.get('name'), is_active: form.has('active') },
                'PATCH',
              )
            }}
          >
            <input aria-label={t('الاسم')} name="name" required maxLength={120} defaultValue={d.name} />
            <label>
              <input type="checkbox" name="active" defaultChecked={d.is_active} />
              {t('نشط')}
            </label>
            <button disabled={busy}>{t('تعديل')}</button>
          </form>
        ))}
      </details>
      {tab === 'categories' &&
        [...categories, undefined].map((c) => (
          <details key={c?.id || 'new'}>
            <summary>{c?.name || pick('إضافة تصنيف', 'Add category')}</summary>
            <form
              className="staff-reason"
              onSubmit={(e) => {
                e.preventDefault()
                const form = new FormData(e.currentTarget)
                void save('categories', {
                  id: c?.id,
                  ...Object.fromEntries(form),
                  departments: form.getAll('departments'),
                  is_active: form.has('is_active'),
                  requires_evidence: form.has('requires_evidence'),
                })
              }}
            >
              <label>
                {t('الاسم')}
                <input name="name" defaultValue={c?.name} required />
              </label>
              <label>
                {pick('الرمز', 'Slug')}
                <input
                  name="slug"
                  defaultValue={c?.slug}
                  readOnly={!!c}
                  required
                  pattern="[a-z][a-z0-9\-]{1,59}"
                />
              </label>
              <label>
                {pick('ساعات المراجعة', 'Review hours')}
                <input
                  type="number"
                  min="1"
                  max="8760"
                  required
                  name="review_target_hours"
                  defaultValue={c?.review_target_hours}
                />
              </label>
              <label>
                {pick('ساعات الحل', 'Resolution hours')}
                <input
                  type="number"
                  min="1"
                  max="8760"
                  required
                  name="resolution_target_hours"
                  defaultValue={c?.resolution_target_hours}
                />
              </label>
              {departments
                .filter((d) => d.is_active)
                .map((d) => (
                  <label key={d.id}>
                    <input
                      type="checkbox"
                      name="departments"
                      value={d.id}
                      defaultChecked={c?.departments.includes(d.id)}
                    />
                    {d.name}
                  </label>
                ))}
              <label>
                <input type="checkbox" name="is_active" defaultChecked={c?.is_active ?? true} />
                {t('نشط')}
              </label>
              <label>
                <input type="checkbox" name="requires_evidence" defaultChecked={c?.requires_evidence} />
                {pick('توثيق قبل وبعد', 'Require before and after evidence')}
              </label>
              <button disabled={busy}>{pick('حفظ التصنيف', 'Save category')}</button>
            </form>
          </details>
        ))}
      <details hidden={tab !== 'ai' && tab !== 'ops'} open>
        <summary>{pick('حالة المعالجة', 'Processing status')}</summary>
        <button disabled={query.isFetching || busy} onClick={() => void query.refetch()}>{pick('تحديث', 'Refresh')}</button>
        <p>
          {worker?.fresh
            ? pick('اتصال حديث', 'Recent check-in')
            : pick('لا يوجد اتصال حديث', 'No recent check-in')}
        </p>
        {worker && (
          <>
            <p>{new Date(worker.sampled_at).toLocaleString(locale())}</p>
            <p>
              {pick('إشعارات مستحقة / متوقفة', 'Notifications due / dead')} · {worker.due_notifications} /{' '}
              {worker.dead_notifications}
            </p>
            <p>
              {pick('أسئلة قيد الانتظار / متعثرة', 'Questions pending / failed')} · {worker.pending_questions}{' '}
              / {worker.failed_questions}
            </p>
            <p>
              {pick('مهام تحليل متعثرة', 'Failed AI jobs')} · {worker.failed_jobs}
            </p>
          </>
        )}
        <button
          hidden={tab !== 'ai'}
          disabled={busy}
          onClick={() => {
            if (confirm(pick('تغيير حالة تحليل البلاغات؟', 'Change municipal analysis settings?')))
              void save('analysis', { enabled: !analysis })
          }}
        >
          {analysis ? pick('إيقاف التحليل', 'Disable analysis') : pick('تفعيل التحليل', 'Enable analysis')}
        </button>
      </details>
      <details hidden={tab !== 'ops'}>
        <summary>{pick('سجل العمليات', 'Audit events')}</summary>
        {events.map((item, i) => (
          <p key={i}>
            {new Date(item.created_at).toLocaleString(locale())} · <bdi>{item.action}</bdi>
          </p>
        ))}
      </details>
    </section>
  )
}
