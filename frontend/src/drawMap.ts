import * as L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { locale, pick } from './i18n'
import type { Place } from './ReportMap'

export function drawMap(host: HTMLElement, places: Place[], unavailable: () => void) {
  const map = L.map(host, { scrollWheelZoom: false, zoomControl: false, maxZoom: 19, minZoom: 2 })
  L.control
    .zoom({
      zoomInTitle: pick('تكبير', 'Zoom in'),
      zoomOutTitle: pick('تصغير', 'Zoom out'),
    })
    .addTo(map)
  const tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    referrerPolicy: 'origin',
    maxZoom: 19,
    noWrap: true,
  })
    .on('tileerror', unavailable)
    .addTo(map)
  const bounds = L.latLngBounds([])
  const maximum = Math.max(...places.map((p) => p.count))
  for (const { lat, lng, count, reports } of places) {
    const point = L.latLng(lat, lng)
    bounds.extend(point)
    const popup = document.createElement('div')
    popup.dir = locale().startsWith('ar') ? 'rtl' : 'ltr'
    popup.className = 'report-map-list'
    const number = count.toLocaleString(locale())
    const title = pick('عدد البلاغات', 'Reports') + ' · ' + number
    if (!reports.length) {
      const cell = L.latLngBounds([lat - 0.005, lng - 0.005], [lat + 0.005, lng + 0.005])
      bounds.extend(cell)
      L.rectangle(cell, {
        color: '#9a4312',
        weight: 2,
        fillColor: '#ee791b',
        fillOpacity: 0.18 + (0.54 * count) / maximum,
        interactive: false,
      }).addTo(map)
      popup.textContent = title + ' · ' + lat.toFixed(2) + ', ' + lng.toFixed(2)
    }
    for (const { reference, href } of reports) {
      const item = document.createElement(href ? 'a' : 'span')
      if (href && item instanceof HTMLAnchorElement) item.href = href
      item.dir = 'ltr'
      item.textContent = reference
      popup.append(item)
    }
    const badge = document.createElement('span')
    badge.textContent = number
    const icon = L.divIcon({
      html: badge,
      className: reports.length ? 'report-pin' : 'report-pin grid-count',
      iconSize: [34, 34],
    })
    L.marker(point, { icon, title }).addTo(map).bindPopup(popup, { maxWidth: 220 })
  }
  const fit = () => map.fitBounds(bounds, { padding: [32, 32], maxZoom: 16, animate: false })
  fit()
  const observer = new ResizeObserver(() => map.invalidateSize())
  observer.observe(host)
  return {
    fit,
    remove: () => {
      observer.disconnect()
      tiles.off('tileerror', unavailable)
      map.remove()
    },
  }
}
