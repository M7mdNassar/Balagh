import { t } from '../i18n'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { api, ApiError, message, write, type Identity } from './api'

type Department = { id: string; name: string; is_active: boolean }
type Account = { id: string; role: string; department_id: string | null; full_name: string; username: string; is_active: boolean }
type Catalogue = { departments: Department[]; accounts: Account[] }

export default function Admin({ identity, onExpired }: { identity: Identity; onExpired: () => void }) {
  const client = useQueryClient()
  const key = ['staff','admin']
  const admin = useQuery({ queryKey: key, queryFn: ({ signal }) => api<Catalogue>('/staff/admin', { signal }) })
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
      await api(`/staff/admin${path}`, { ...write(identity, values), method: type === 'account' && selected ? 'PATCH' : 'POST' })
      node.reset()
      setNotice(t("تم حفظ التغييرات."))
      select(undefined)
      await client.invalidateQueries({ queryKey: key })
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) onExpired()
      else setSaveError(message(error))
    } finally {
      setSaving(false)
    }
  }
  return <section className="staff-card">
    <h1>{t("إدارة البلدية")}</h1>
    {admin.isPending && <p role="status">{t("جارٍ تحميل الأقسام والحسابات…")}</p>}
    {admin.error instanceof ApiError && admin.error.status === 401 &&
      <button onClick={onExpired}>{t("تسجيل الدخول مجدداً")}</button>}
    {admin.error && <p role="alert" className="staff-error">{message(admin.error)}</p>}
    {notice && <p role="status">{notice}</p>}
    {saveError && <p role="alert" className="staff-error">{saveError}</p>}
    {admin.data && !admin.error && <div className="admin-grid">
      <section>
        <h2>{t("الأقسام")}</h2>
        <ul className="admin-list">{admin.data.departments.map((d) => <li key={d.id}>{d.name}</li>)}</ul>
        <form className="staff-reason" onSubmit={(event) => submit(event,'department')}>
          <label>{t("اسم القسم الجديد")}<input name="name" maxLength={120} required /></label>
          <button className="staff-primary" disabled={saving}>{t("إضافة قسم")}</button>
        </form>
      </section>
      <section>
        <h2>{t("حسابات الموظفين")}</h2>
        <ul className="admin-list">{admin.data.accounts.map((account) => <li key={account.id}>
          <span>{account.full_name} <small><bdi>{account.username}</bdi> · {account.is_active ? t("نشط") : t("موقوف")}</small></span>
          {account.role !== 'ADMIN' && <button onClick={() => select(account)}>{t("تعديل")}</button>}
        </li>)}</ul>
        <form key={selected?.id ?? 'new'} className="staff-reason" onSubmit={(event) => submit(event,'account')}>
          <h3>{selected ? t("تعديل بيانات الموظف") : t("حساب موظف جديد")}</h3>
          <label>{t("الاسم")}<input name="full_name" required maxLength={120} defaultValue={selected?.full_name} /></label>
          {!selected && <>
            <label>{t("اسم المستخدم")}<input name="username" dir="ltr" required pattern="[A-Za-z0-9_.\-]+" maxLength={128} autoComplete="off" /></label>
            <label>{t("كلمة المرور")}<input name="password" type="password" dir="ltr" required minLength={12} maxLength={256} autoComplete="new-password" /></label>
            <label>{t("الصلاحية")}<select name="role"><option value="EMPLOYEE">{t("موظف")}</option><option value="HEAD">{t("رئيس القسم")}</option></select></label>
          </>}
          <label>{t("القسم")}<select name="department_id" defaultValue={selected?.department_id ?? ''} required>
            <option value="">{t("اختر القسم")}</option>
            {admin.data.departments.filter((d) => d.is_active).map((d) => <option value={d.id} key={d.id}>{d.name}</option>)}
          </select></label>
          <label className="check-label"><input name="is_active" type="checkbox" defaultChecked={selected?.is_active ?? true} />{t("الحساب نشط")}</label>
          <div className="staff-actions">
            <button className="staff-primary" disabled={saving}>{selected ? t("حفظ الحساب") : t("إنشاء الحساب")}</button>
            {selected && <button type="button" onClick={() => select(undefined)}>{t("إلغاء التعديل")}</button>}
          </div>
        </form>
      </section>
    </div>}
  </section>
}
