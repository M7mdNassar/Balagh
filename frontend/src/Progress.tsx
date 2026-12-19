import { Component, Suspense, type ReactNode } from 'react'
import { useIsFetching, useIsMutating } from '@tanstack/react-query'
import { direction, pick } from './i18n'

// A delayed, decorative signal for background refreshes. The local status
// text names the action for assistive technology without announcing each poll.
export function NetworkActivity() {
  const reads = useIsFetching()
  const writes = useIsMutating()
  return reads + writes > 0 ? <div className="network-activity" aria-hidden="true" /> : null
}

export function Progress({ children }: { children: ReactNode }) {
  return <div role="status" className="loading-line">{children}</div>
}

export class PageBoundary extends Component<{ children: ReactNode }> {
  state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }

  render() {
    if (this.state.failed) {
      return (
        <section className="staff-card" role="alert" dir={direction()}>
          <p>{pick('تعذّر عرض الصفحة. أعد تحميلها للمحاولة من جديد.', 'This page could not open. Reload to try again.')}</p>
          <button onClick={() => location.reload()}>{pick('إعادة التحميل', 'Reload page')}</button>
        </section>
      )
    }
    return (
      <Suspense fallback={<div dir={direction()}><Progress>{pick('جارٍ تحميل الصفحة…', 'Loading page…')}</Progress></div>}>
        {this.props.children}
      </Suspense>
    )
  }
}
