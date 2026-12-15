'use strict'
const assert = require('node:assert/strict')
const path = require('node:path')
const root = path.resolve(process.argv[2] || 'bnu-courses', 'scripts')
const { chromium } = require(path.join(root, 'vendor/playwright-core'))
const { collect } = require(path.join(root, 'browser.cjs'))

const payload = n => ({
  success: 1, error: 0, code: 200,
  data: { kclist: [{ kcdm: 'C' + n, kcmc: 'Course' + n, jxjhid: 'p' + n, pkid: 'id' + n, skbh: '01', skbjdm: 'C' + n + '-01', cdmc: '1周' }] }
})

function cellFor(kind, idx) {
  if (kind === 'valid') return '<button type="button">选 择</button>'
  if (kind === 'inactive') return '<button type="button" disabled>选择</button>'
  if (kind === 'no_button') return ''
  if (kind === 'unrecognized_button') return '<button type="button">确认选择</button>'
  if (kind === 'action_not_button') return '<a href="#">选择</a>'
  if (kind === 'ambiguous_action') return '<button type="button">选择</button><button type="button">查看教学班</button>'
  if (kind === 'unsafe_action') return '<button type="submit">选择</button>'
  throw new Error('unknown kind: ' + kind)
}

async function runCase(browser, rowKinds, options = {}) {
  const ctx = await browser.newContext({ offline: true, serviceWorkers: 'block' })
  try {
    const p = await ctx.newPage()
    p.setDefaultTimeout(3500)
    await ctx.route('**/*', r => r.fulfill({ contentType: 'text/html', body: '<body></body>' }), { times: 1 })
    await p.goto('https://fixture.invalid')
    const cellsHtml = rowKinds.map((k, i) => cellFor(k, i))
    await p.evaluate(({ count, cellsHtml, badMode }) => {
      window.clicks = []
      const table = (cl, values) => '<div class="' + cl + '"><table class="el-table__body"><tbody>' +
        values.map(a => '<tr>' + Array.from({ length: 14 }, (_, i) => '<td>' + (a[i] || '') + '</td>').join('') + '</tr>').join('') +
        '</tbody></table></div>'
      const range = Array.from({ length: count }, (_, i) => i)
      document.body.innerHTML = '<span>选择收藏课程</span><span>收藏学年学期：2026年第二学期</span><div class="jxrwlist">' +
        table('el-table__fixed', range.map(i => [i + 1, '[C' + i + ']Course' + i])) +
        table('el-table__body-wrapper', range.map(i => ['', '', '', 2, '', '', '', '', '', '', i === 0 ? 'C0-01' : ''])) +
        table('el-table__fixed-right', cellsHtml.map(html => [...Array(13), html])) + '</div>'
      document.querySelectorAll('.el-table__fixed-right td:last-child button').forEach((btn, idx) => {
        const row = btn.closest('tr').rowIndex
        btn.onclick = async () => {
          window.clicks.push(row)
          if (badMode === 'row_index_changed' && row === 1) {
            document.querySelector('.el-table__fixed tr:nth-child(2) td:first-child').textContent = '99'
          }
          await (await fetch('/www/zy/xsxk/xk_xklist_xq?jxjhid=p' + row)).json()
          const box = document.createElement('div')
          box.className = 'el-dialog__wrapper'
          box.innerHTML = '<span class="el-dialog__title">Course' + row + '</span>' +
            table('el-table__body-wrapper', [['', 'C' + row, '', '01']]) +
            (badMode === 'paginated' ? '<div class="el-pagination">2</div>' : '') +
            '<button type="button" class="el-dialog__headerbtn" aria-label="Close">X</button>'
          box.querySelector('button').onclick = () => box.remove()
          document.body.append(box)
        }
      })
    }, { count: rowKinds.length, cellsHtml, badMode: options.badMode || '' })

    const intercept = ctx.route.bind(ctx)
    const requests = []
    ctx.route = (glob, fn) => intercept(glob, r => {
      const n = Number(new URL(r.request().url()).searchParams.get('jxjhid').slice(1))
      const deliver = r.fulfill.bind(r)
      r.fetch = async () => {
        requests.push(n)
        return { status: () => (options.httpStatus || 200), dispose: async () => {} }
      }
      r.fulfill = () => deliver({ json: options.wrongCourse ? payload(n + 1) : payload(n) })
      return fn(r)
    })
    const res = await collect(p.mainFrame(), () => {}, 'batch', () => true)
    const clicks = await p.evaluate(() => window.clicks)
    return { res, requests, clicks }
  } finally {
    await ctx.close()
  }
}

async function main() {
  const b = await chromium.launch({ channel: 'msedge', headless: true })
  try {
    // 1. All 6 skip reasons with 0 valid rows -> zero-detail partial
    const allSix = ['inactive', 'no_button', 'unrecognized_button', 'action_not_button', 'ambiguous_action', 'unsafe_action']
    const r1 = await runCase(b, allSix)
    assert.deepEqual(r1.clicks, [])
    assert.deepEqual(r1.requests, [])
    assert.equal(r1.res.status, 'partial')
    assert.equal(r1.res.details, 0)
    assert.equal(r1.res.reason, 'unrecognized_button')
    assert.deepEqual(r1.res.skipped, {
      inactive: 1, no_button: 1, unrecognized_button: 1,
      action_not_button: 1, ambiguous_action: 1, unsafe_action: 1
    })
    assert(r1.res.message.includes('未识别教学班入口'))
    assert(r1.res.message.includes('详情为零'))

    // 2. Inactive majority + unrecognized_button minority with 0 details -> still mentions unrecognized_button
    const r2 = await runCase(b, ['inactive', 'inactive', 'unrecognized_button'])
    assert.equal(r2.res.details, 0)
    assert.equal(r2.res.reason, 'inactive')
    assert(r2.res.message.includes('未识别教学班入口'))
    assert(r2.res.message.includes('暂无法排课'))

    // 3. No unrecognized_button (only inactive + no_button) -> omits unrecognized phrase, keeps zero-detail stop message
    const r3 = await runCase(b, ['inactive', 'no_button'])
    assert.equal(r3.res.details, 0)
    assert.equal(r3.res.reason, 'no_button')
    assert(!r3.res.message.includes('未识别教学班入口'))
    assert(r3.res.message.includes('详情为零'))

    // 4. Partial success (1 valid + 5 skipped)
    const r4 = await runCase(b, ['inactive', 'no_button', 'valid', 'action_not_button', 'ambiguous_action', 'unsafe_action'])
    assert.deepEqual(r4.clicks, [2])
    assert.deepEqual(r4.requests, [2])
    assert.equal(r4.res.status, 'partial')
    assert.equal(r4.res.details, 1)
    assert(r4.res.message.includes('部分获取完成'))

    // 5. Abnormal aborts: HTTP 429, wrong_course, paginated
    const r5 = await runCase(b, ['valid'], { httpStatus: 429 })
    assert.equal(r5.res.details, 0)
    assert.equal(r5.res.reason, 'detail_request_failed')
    assert(r5.res.message.includes('详情为零'))

    const r6 = await runCase(b, ['valid'], { wrongCourse: true })
    assert.equal(r6.res.details, 0)
    assert.equal(r6.res.reason, 'wrong_course')

    const r7 = await runCase(b, ['valid'], { badMode: 'paginated' })
    assert.equal(r7.res.details, 0)
    assert.equal(r7.res.reason, 'paginated')

    console.log('skip057 regression suite OK (7 scenarios)')
  } finally {
    await b.close()
  }
}

main().catch(e => { console.error(e); process.exitCode = 1 })
