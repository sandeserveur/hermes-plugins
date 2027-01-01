import { Tip, usePluginI18n, useQuery } from '@hermes/plugin-sdk'
import { jsx, jsxs } from 'react/jsx-runtime'

const ID = 'quotas'
let rest = null

const STRINGS = {
  en: {
    window: { '5h': '5h', '7d': '7d' },
    used: n => `${n}% used`,
    projected: n => `on pace for ~${n}% at reset`,
    resets: d => `resets in ${d}`,
    unavailable: list => `Unavailable: ${list}`,
    day: 'd'
  },
  fr: {
    window: { '5h': '5h', '7d': '7j' },
    used: n => `${n} % utilisé`,
    projected: n => `à ce rythme ~${n} % à la recharge`,
    resets: d => `recharge dans ${d}`,
    unavailable: list => `Indisponible : ${list}`,
    day: 'j'
  }
}

const CSS = `
.qt-bar{display:inline-flex;height:100%;align-items:center;gap:.625rem;padding:0 .375rem;font-size:.6875rem;
  color:var(--ui-text-tertiary);font-variant-numeric:tabular-nums;cursor:default}
.qt-item{display:inline-flex;align-items:center;gap:.25rem}
.qt-item+.qt-item{margin-left:.125rem}
.qt-name{color:var(--ui-text-secondary)}
.qt-gauge{position:relative;width:1.75rem;height:.25rem;border-radius:999px;overflow:hidden;
  background:color-mix(in srgb,var(--ui-text-quaternary) 35%,transparent)}
.qt-fill{position:absolute;inset:0 auto 0 0;border-radius:999px;transition:width .4s}
.qt-tip{display:grid;grid-template-columns:auto auto auto auto;gap:.125rem .75rem;font-variant-numeric:tabular-nums}
.qt-tip b{grid-column:1/-1;margin-top:.25rem;font-weight:600}
.qt-tip b:first-child{margin-top:0}
`

function color(used) {
  if (used >= 85) return 'var(--ui-error, #e5484d)'
  if (used >= 65) return 'var(--ui-warning, #e0a526)'
  return 'var(--ui-success, #3fb950)'
}

function until(iso, dayUnit, now = Date.now()) {
  const at = iso ? new Date(iso).getTime() : NaN
  if (!Number.isFinite(at)) return '—'
  const m = Math.max(0, Math.round((at - now) / 60000))
  if (m < 60) return `${m} min`
  if (m < 1440) return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')}`
  const h = Math.round(m / 60)
  return `${Math.floor(h / 24)} ${dayUnit} ${h % 24} h`
}

function Gauge({ w }) {
  const t = usePluginI18n(ID)
  return jsxs('span', {
    className: 'qt-item',
    children: [
      jsx('span', { style: { opacity: 0.6 }, children: t(`window.${w.window}`) }),
      jsx('span', { className: 'qt-gauge', children: jsx('span', { className: 'qt-fill', style: { width: `${w.used}%`, background: color(w.used) } }) }),
      jsx('span', { style: { color: w.used >= 65 ? color(w.used) : undefined }, children: `${w.used}%` })
    ]
  })
}

function Details({ d }) {
  const t = usePluginI18n(ID)
  const rows = []
  for (const g of d.groups) {
    rows.push(jsx('b', { children: g.subscription }, g.id))
    for (const w of g.windows) {
      const pace = Number.isFinite(w.projected) ? w.projected : null
      rows.push(
        jsx('span', { children: t(`window.${w.window}`) }, `${g.id}${w.window}l`),
        jsx('span', { children: t('used', w.used) }, `${g.id}${w.window}u`),
        jsx('span', {
          style: pace >= 100 ? { color: color(pace) } : { opacity: 0.7 },
          children: pace === null ? '' : t('projected', pace)
        }, `${g.id}${w.window}p`),
        jsx('span', { style: { opacity: 0.7 }, children: t('resets', until(w.resets_at, t('day'))) }, `${g.id}${w.window}r`)
      )
    }
  }
  if (d.errors?.length) rows.push(jsx('b', { children: t('unavailable', d.errors.join(', ')) }, 'errors'))
  return jsx('div', { className: 'qt-tip', children: rows })
}

function Bar() {
  const q = useQuery({
    queryKey: ['quotas'],
    queryFn: () => rest('/quotas', { timeoutMs: 90000 }),
    refetchInterval: 120000
  })
  const d = q.data
  if (!Array.isArray(d?.groups)) return null
  const shown = d.groups.filter(g => g.id === 'claude' || g.id === 'gemini')
  return jsx(Tip, {
    label: jsx(Details, { d }),
    children: jsxs('span', {
      className: 'qt-bar',
      children: [
        jsx('style', { children: CSS }),
        ...shown.map(g =>
          jsxs('span', {
            className: 'qt-item',
            children: [jsx('span', { className: 'qt-name', children: g.name }), ...g.windows.map(w => jsx(Gauge, { w }, w.window))]
          }, g.id)
        )
      ]
    })
  })
}

export default {
  id: ID,
  name: 'Quotas',
  register(ctx) {
    rest = ctx.rest
    ctx.i18n.register(STRINGS)
    ctx.register({ id: 'bar', area: 'statusBar.right', order: 5, render: () => jsx(Bar, {}) })
  }
}
