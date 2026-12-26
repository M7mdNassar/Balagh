import { useEffect, useRef, useState } from 'react'
import * as L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import type { Point, PickText } from './client'
export default function PinMap({
  point,
  choose,
  t,
}: {
  point: Point | null
  choose?: (p: Point) => void
  t: PickText
}) {
  const [failed, fail] = useState(false)
  const host = useRef<HTMLDivElement>(null)
  const pick = useRef(choose)
  pick.current = choose
  const start = useRef(point)
  useEffect(() => {
    const p = start.current
    const map = L.map(host.current!, { scrollWheelZoom: false }).setView(
      p ? [p.latitude, p.longitude] : [32.46, 35.3],
      p ? 17 : 13,
    )
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      attribution:
        '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
      referrerPolicy: 'origin',
    })
      .on('tileerror', () => fail(true))
      .on('tileload', () => fail(false))
      .addTo(map)
    const mark = L.circleMarker([0, 0], {
      color: '#fff',
      weight: 3,
      radius: 10,
      fillOpacity: 1,
      fillColor: '#087166',
    })
    if (p) mark.setLatLng([p.latitude, p.longitude]).addTo(map)
    map.on('click', (e) => {
      if (pick.current) {
        mark.setLatLng(e.latlng).addTo(map)
        pick.current({ latitude: e.latlng.lat, longitude: e.latlng.lng })
      }
    })
    return () => {
      map.remove()
    }
  }, [])
  return (
    <>
      {failed && (
        <p role="alert">
          {t(
            'تعذّر تحميل الخريطة. تأكد من الاتصال أو اكتب العنوان.',
            'Map unavailable. Check the connection or enter the address.',
          )}
        </p>
      )}
      <div
        className="map"
        role="region"
        aria-label={t('خريطة الموقع', 'Location map')}
        ref={host}
      />
    </>
  )
}
