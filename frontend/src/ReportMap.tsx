import { useEffect, useMemo, useRef, useState } from 'react'
import { locale, pick } from './i18n'
import './report-map.css'

type Located = { latitude: number | null; longitude: number | null; reference: string; id?: string }
export type Place = {
  lat: number
  lng: number
  count: number
  reports: { reference: string; href?: string }[]
}

function valid(lat: number, lng: number) {
  return Number.isFinite(lat) && Math.abs(lat) <= 85.05112878 && Number.isFinite(lng) && Math.abs(lng) <= 180
}

function groupPins(reports: Located[], search?: string) {
  const groups = new Map<string, Place>()
  let pins = 0
  for (const { latitude: lat, longitude: lng, reference, id } of reports) {
    if (lat == null || lng == null || !valid(lat, lng)) continue
    const key = lat + ',' + lng
    const group: Place = groups.get(key) ?? { lat, lng, count: 0, reports: [] }
    group.reports.push({
      reference,
      href: id && search !== undefined ? '/staff/reports/' + encodeURIComponent(id) + search : undefined,
    })
    group.count++
    groups.set(key, group)
    pins++
  }
  return { places: [...groups.values()], pins }
}

export function ReportMap({ reports, search }: { reports: Located[] | Located; search?: string }) {
  const { places, pins } = useMemo(
    () => groupPins(Array.isArray(reports) ? reports : [reports], search),
    [reports, search],
  )
  if (!pins)
    return (
      <p className="staff-muted">{pick('لا تتوفر نقاط لعرضها على الخريطة.', 'No map pins available.')}</p>
    )
  const title =
    search === undefined
      ? pick('موقع البلاغ', 'Report location')
      : pick('خريطة هذه الصفحة', 'Map this page') +
        ' · ' +
        pins.toLocaleString(locale()) +
        ' / ' +
        (Array.isArray(reports) ? reports.length : 1).toLocaleString(locale())
  return <MapPanel places={places} title={title} />
}

type GridRow = Record<string, number | string | null>

function gridCells(rows: GridRow[]) {
  const cells: Place[] = []
  for (const { label, reports } of rows) {
    // The existing aggregate contract labels a rounded grid centre, never an individual pin.
    if (typeof label !== 'string' || typeof reports !== 'number' || reports < 3) continue
    const pair = /^(-?\d+\.\d{2}), (-?\d+\.\d{2})$/.exec(label)
    if (!pair) continue
    const lat = Number(pair[1]),
      lng = Number(pair[2])
    if (valid(lat, lng)) cells.push({ lat, lng, count: reports, reports: [] })
  }
  return cells
}

export function HotspotMap({ rows }: { rows: GridRow[] }) {
  const cells = useMemo(() => gridCells(rows), [rows])
  if (!cells.length) return null
  return <MapPanel places={cells} title={pick('خريطة تجمعات البلاغات', 'Report hotspots')} />
}

function MapPanel({ places, title }: { places: Place[]; title: string }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="report-map">
      <div className="map-toolbar">
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? pick('إخفاء الخريطة', 'Hide map') : title}
        </button>
        <small>
          {pick(
            'عند الفتح، يطلب المتصفح خريطة المنطقة المعروضة من OpenStreetMap.',
            'Opening the map requests tiles for the visible area from OpenStreetMap.',
          )}
        </small>
      </div>
      {open && <Canvas title={title} places={places} />}
    </div>
  )
}

function Canvas({ places, title }: { places: Place[]; title: string }) {
  const host = useRef<HTMLDivElement>(null)
  const [failed, setFailed] = useState(false)
  const reset = useRef<() => void>(() => {})
  const language = locale()
  useEffect(() => {
    const element = host.current
    if (!element) return
    let disposed = false
    let remove: (() => void) | undefined
    void import('./drawMap')
      .then(({ drawMap }) => {
        if (disposed) return
        const view = drawMap(element, places, () => setFailed(true))
        reset.current = view.fit
        remove = view.remove
      })
      .catch(() => {
        if (!disposed) setFailed(true)
      })
    return () => {
      disposed = true
      remove?.()
    }
  }, [places, language])
  const hotspots = !places[0].reports.length
  return (
    <>
      <div className="map-toolbar">
        <strong>{title}</strong>
        <button type="button" onClick={() => reset.current()}>
          {pick('إعادة ضبط العرض', 'Reset view')}
        </button>
      </div>
      <div className="map-host" dir="ltr" ref={host} role="region" aria-label={title} />
      {failed && (
        <p role="status">
          {pick(
            'تعذّر تحميل الخريطة بالكامل. ما زالت بيانات الصفحة متاحة.',
            'Some map content is unavailable. The page data remains available.',
          )}
        </p>
      )}
      <small>
        {hotspots
          ? pick(
              'الرقم هو عدد البلاغات المسجلة في كل خلية وفق المرشحات المختارة. لا يثبت مدى انتشار المشكلة فعلياً.',
              'Counts show reports recorded in each filtered cell. They do not measure actual incidence.',
            )
          : pick(
              'اختر نقطة لعرض البلاغات في الموقع. لا تظهر البلاغات ذات الموقع النصي فقط.',
              'Select a pin to see reports at that location. Text-only locations are omitted.',
            )}
      </small>
    </>
  )
}
