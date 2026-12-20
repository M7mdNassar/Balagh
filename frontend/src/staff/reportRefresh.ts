export type ReportChange = 'workflow' | 'priority' | 'conflict' | 'apply' | 'dismiss' | 'reanalyze' | 'duplicate'

// The submitting section handles its own refresh. Keep other views consistent
// with report versions, current review permissions and analytics.
export function affectedByReportChange(
  queryKey: readonly unknown[],
  reportId: string,
  change: ReportChange,
): boolean {
  const [scope, path] = queryKey
  if (scope !== 'staff' || typeof path !== 'string') return false
  if (path === 'metrics' || path.startsWith('/staff/reports?') || path === '/staff/reports/overview') return true
  const base = '/staff/reports/' + reportId
  if (change === 'conflict') return path === base || path === base + '/workflow' || path === base + '/analysis'
  if (change === 'priority') return path === base || path.startsWith(base + '/suggestions?')
  if (path.endsWith('/duplicates')) return change !== 'dismiss'
  if (path === base) return change === 'workflow' || change === 'apply' || change === 'duplicate'
  if (path === base + '/workflow') return change === 'apply' || change === 'duplicate'
  if (path === base + '/analysis') return change === 'workflow'
  return path.startsWith(base + '/suggestions?') && (change === 'workflow' || change === 'reanalyze')
}
