import { useEffect, useRef, useState } from 'react'
import Guidance from './Guidance'
import { direction, pick } from '../i18n'
import { privateResponse, type Attachment } from './api'

function caption(item: Attachment) {
  if (item.media_type === 'EVIDENCE')
    return item.display_order === 1 ? pick('قبل التنفيذ', 'Before work') : pick('بعد التنفيذ', 'After work')
  if (item.media_type === 'AUDIO') return pick('التسجيل الصوتي', 'Recording')
  return pick('صورة المواطن', 'Citizen photo') + ' ' + item.display_order
}

export default function Gallery({ report, attachments }: { report: string; attachments: Attachment[] }) {
  const [current, select] = useState<string>()
  const dialog = useRef<HTMLDialogElement>(null)
  const touch = useRef<number | null>(null)
  const ordered = [...attachments].sort(
    (a, b) =>
      Number(a.media_type === 'EVIDENCE') - Number(b.media_type === 'EVIDENCE') ||
      a.display_order - b.display_order,
  )
  const photos = ordered.filter((item) => item.media_type !== 'AUDIO')
  const index = photos.findIndex((item) => item.id === current)
  const item = photos[index]
  const grid = useRef<HTMLDivElement>(null)
  const [loaded, setLoaded] = useState<Record<string, string>>({})
  const retry = useRef<(id: string) => void>(() => {})
  const manifest = JSON.stringify(attachments.map(({ id, mime_type }) => ({ id, mime_type })))
  useEffect(() => {
    const urls = new Map<string, string>()
    const abort = new AbortController()
    const media: Pick<Attachment, 'id' | 'mime_type'>[] = JSON.parse(manifest)
    const queue = [...media]
    let active = 0
    async function next() {
      if (active >= 2) return
      active++
      while (queue.length && !abort.signal.aborted) {
        const a = queue.shift()!
        let url = ''
        try {
          const response = await privateResponse('/reports/' + report + '/media/' + a.id, {
            signal: abort.signal,
            headers: { Accept: a.mime_type },
          })
          const blob = await response.blob()
          if (abort.signal.aborted) return
          url = URL.createObjectURL(blob)
          urls.set(a.id, url)
        } catch {
          if (abort.signal.aborted) return
        }
        setLoaded((v) => ({ ...v, [a.id]: url }))
      }
      active--
    }
    retry.current = (id) => {
      const target = media.find((a) => a.id === id)
      if (!target) return
      const prior = urls.get(id)
      if (prior) URL.revokeObjectURL(prior)
      urls.delete(id)
      setLoaded((current) => {
        const copy = { ...current }
        delete copy[id]
        return copy
      })
      queue.push(target)
      void next()
    }
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          observer.disconnect()
          void next()
          void next()
        }
      },
      { rootMargin: '120px' },
    )
    observer.observe(grid.current!)
    return () => {
      observer.disconnect()
      abort.abort()
      urls.forEach((url) => URL.revokeObjectURL(url))
    }
  }, [report, manifest])
  const move = (step: number) => select(photos[(index + step + photos.length) % photos.length]?.id)
  useEffect(() => {
    if (current && item) dialog.current?.showModal()
    else dialog.current?.close()
  }, [current, item])
  const forward = direction() === 'rtl' ? -1 : 1
  function placeholder(id: string) {
    return loaded[id] === '' ? (
      <button
        onClick={() => {
          retry.current(id)
        }}
      >
        {pick('تعذّر العرض · إعادة المحاولة', 'Preview unavailable · Retry')}
      </button>
    ) : (
      <span className="loading-line" role="status">
        {pick('تحميل المرفق…', 'Loading attachment…')}
      </span>
    )
  }
  return (
    <div ref={grid}>
      {['IMAGE', 'EVIDENCE', 'AUDIO'].map((kind) => {
        const group = ordered.filter((a) => a.media_type === kind)
        return (
          group.length > 0 && (
            <div key={kind} className="media-grid">
              {group.map((a) => (
                <div className="attachment" id={'attachment-' + a.id} tabIndex={-1} key={a.id}>
                  {!loaded[a.id] ? (
                    placeholder(a.id)
                  ) : kind === 'AUDIO' ? (
                    <audio controls src={loaded[a.id]} onError={() => setLoaded((v) => ({ ...v, [a.id]: '' }))} />
                  ) : (
                    <button type="button" className="thumbnail" onClick={() => select(a.id)}>
                      <img
                        src={loaded[a.id]}
                        alt={caption(a)}
                        decoding="async"
                        onError={() => setLoaded((v) => ({ ...v, [a.id]: '' }))}
                      />
                    </button>
                  )}
                  <strong>{caption(a)}</strong>
                  {a.image_description && (
                    <div className="image-observation">
                      <strong>{pick('ملاحظة آلية · تحقّق من الصورة', 'AI observation · Check the image')}</strong>
                      <Guidance text={a.image_description} />
                    </div>
                  )}
                </div>
              ))}
            </div>
          )
        )
      })}
      <dialog
        className="viewer"
        ref={dialog}
        aria-label={pick('معاينة المرفق', 'Attachment preview')}
        onClose={() => select(undefined)}
        onKeyDown={(e) => {
          if (e.key === 'ArrowRight') move(forward)
          if (e.key === 'ArrowLeft') move(-forward)
        }}
        onTouchStart={(e) => {
          touch.current = e.touches[0].clientX
        }}
        onTouchEnd={(e) => {
          if (touch.current === null) return
          const dx = e.changedTouches[0].clientX - touch.current
          if (Math.abs(dx) > 60) move(-Math.sign(dx) * forward)
          touch.current = null
        }}
      >
        {item && (
          <>
            <div className="viewer-bar">
              <strong aria-live="polite">
                {caption(item)} · {index + 1} / {photos.length}
              </strong>
              <button onClick={() => dialog.current?.close()}>{pick('إغلاق', 'Close')}</button>
            </div>
            {loaded[item.id] ? <img src={loaded[item.id]} alt={caption(item)} /> : placeholder(item.id)}
            {item.image_description && (
              <div className="image-observation" aria-live="polite">
                <strong>{pick('ملاحظة آلية · قارنها بالصورة', 'AI observation · Compare with the photo')}</strong>
                <Guidance text={item.image_description} />
              </div>
            )}
            {photos.length > 1 && (
              <div className="viewer-bar">
                <button onClick={() => move(-1)}>{pick('السابق', 'Previous')}</button>
                <button onClick={() => move(1)}>{pick('التالي', 'Next')}</button>
              </div>
            )}
          </>
        )}
      </dialog>
    </div>
  )
}
