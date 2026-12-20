import assert from 'node:assert/strict'
import test from 'node:test'
import { affectedByReportChange } from '../src/staff/reportRefresh.ts'

const report = '/staff/reports/a'
const affects = (action, path) => affectedByReportChange(['staff', path], 'a', action)

test('a human-approved AI change updates the version used for the next workflow action', () => {
  for (const path of [report, report + '/workflow', '/staff/reports?view=priority_review', 'metrics']) {
    assert.ok(affects('apply', path))
  }
  assert.equal(affects('dismiss', report + '/workflow'), false)
  assert.equal(affects('apply', '/staff/reports/b/workflow'), false)
  assert.equal(affectedByReportChange(['citizen', report], 'a', 'apply'), false)
})

test('transitions refresh permissions and source scope without a second workflow request', () => {
  assert.ok(affects('workflow', report + '/suggestions?version=3'))
  assert.ok(affects('workflow', report + '/analysis'))
  assert.equal(affects('workflow', report + '/workflow'), false)
  assert.equal(affects('workflow', '/staff/reports/ab/suggestions?version=3'), false)
})

test('a duplicate relationship invalidates the match lists and the current workflow', () => {
  for (const path of [report + '/duplicates', '/staff/reports/b/duplicates', report + '/workflow']) {
    assert.ok(affects('duplicate', path))
  }
  assert.equal(affects('duplicate', report + '/analysis'), false)
})

test('manual priority refreshes the official value and stale suggestions without polling AI', () => {
  for (const path of [report, report + '/suggestions?version=2', '/staff/reports?view=critical', 'metrics']) {
    assert.ok(affects('priority', path))
  }
  for (const path of [report + '/analysis', report + '/workflow', '/staff/reports/b/suggestions?version=2']) {
    assert.equal(affects('priority', path), false)
  }
  for (const path of [report, report + '/workflow', report + '/analysis']) {
    assert.ok(affects('conflict', path))
  }
})
