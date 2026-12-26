import { useEffect, useRef, useState } from 'react'
import type { PickText } from './client'
import { Icon } from './UI'

// Normalize WebView recordings to bounded mono PCM for identical server validation.
async function wav(blob: Blob) {
  const ctx = new OfflineAudioContext(1, 16000 * 60, 16000)
  const audio = await ctx.decodeAudioData(await blob.arrayBuffer())
  const samples = audio.getChannelData(0).subarray(0, 960000)
  const bytes = samples.length * 2
  const out = new DataView(new ArrayBuffer(44 + bytes))
  function tag(i: number, v: string) {
    for (const c of v) out.setUint8(i++, c.charCodeAt(0))
  }
  tag(0, 'RIFF')
  out.setUint32(4, 36 + bytes, true)
  tag(8, 'WAVEfmt ')
  out.setUint32(16, 16, true)
  out.setUint16(20, 1, true)
  out.setUint16(22, 1, true)
  out.setUint32(24, 16000, true)
  out.setUint32(28, 32000, true)
  out.setUint16(32, 2, true)
  out.setUint16(34, 16, true)
  tag(36, 'data')
  out.setUint32(40, bytes, true)
  samples.forEach((x, i) =>
    out.setInt16(
      44 + i * 2,
      Math.round(32767 * Math.max(-1, Math.min(1, x))),
      true,
    ),
  )
  return new Blob([out], { type: 'audio/wav' })
}
export default function Voice({
  send,
  t,
}: {
  send: (file: Blob) => void
  t: PickText
}) {
  const [seconds, show] = useState(-1),
    [clip, set] = useState<Blob>(),
    [error, fail] = useState(false),
    [src, url] = useState('')
  const active = useRef<MediaRecorder | null>(null),
    alive = useRef(true)
  useEffect(() => {
    if (!clip) return
    const u = URL.createObjectURL(clip)
    url(u)
    return () => URL.revokeObjectURL(u)
  }, [clip])
  useEffect(
    () => () => {
      alive.current = false
      active.current?.stream.getTracks().forEach((x) => x.stop())
    },
    [],
  )
  async function start() {
    fail(false)
    set(undefined)
    show(0)
    let stream: MediaStream | undefined
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1 },
      })
      if (!alive.current) {
        stream.getTracks().forEach((x) => x.stop())
        return
      }
      const rec = new MediaRecorder(stream)
      active.current = rec
      const pieces: BlobPart[] = []
      rec.ondataavailable = (e) => pieces.push(e.data)
      rec.start()
      const begin = Date.now()
      const timer = setInterval(() => {
        const n = Math.floor((Date.now() - begin) / 1000)
        show(n)
        if (n >= 60 && rec.state === 'recording') rec.stop()
      }, 250)
      rec.onstop = () => {
        clearInterval(timer)
        rec.stream.getTracks().forEach((x) => x.stop())
        if (alive.current) {
          show(-1)
          set(new Blob(pieces, { type: rec.mimeType }))
        }
      }
    } catch {
      stream?.getTracks().forEach((x) => x.stop())
      fail(true)
      show(-1)
    }
  }
  return (
    <div className="stack">
      <button
        className="soft"
        onClick={
          seconds < 0
            ? start
            : () => {
                if (active.current?.state === 'recording') active.current.stop()
              }
        }
      >
        <Icon name="mic" />
        {seconds < 0
          ? clip
            ? t('تسجيل جديد', 'Record again')
            : t('سجّل وصفاً صوتياً', 'Record a voice note')
          : t('إيقاف', 'Stop') + ' · ' + seconds + ' / 60'}
      </button>
      {clip && (
        <>
          <audio controls src={src} />
          <button
            className="primary"
            onClick={() =>
              wav(clip)
                .then(send)
                .catch(() => fail(true))
            }
          >
            {t('تحويل التسجيل إلى نص', 'Transcribe recording')}
          </button>
        </>
      )}
      {error && (
        <p role="alert">
          {t(
            'تعذّر التسجيل. اكتب الوصف أو أرسل صوتاً بالبوت عبر /report.',
            'Recording unavailable. Type instead or open /report in the bot.',
          )}
        </p>
      )}
    </div>
  )
}
