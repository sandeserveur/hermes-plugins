import { AgentOrb, COMPOSER_AREAS, host, Tip, usePluginI18n, useQuery } from '@hermes/plugin-sdk'
import { jsx, jsxs } from 'react/jsx-runtime'

const ID = 'team'
let rest = null

const STRINGS = {
  en: {
    state: { working: 'working', blocked: 'waiting for you', queued: 'queued', idle: 'idle' },
    starting: title => `starting · ${title}`,
    queuedCount: n => `${n} task(s) queued`,
    doneAgo: (ago, title) => `✓ ${ago} ago · ${title}`,
    task: title => `Task: ${title}`,
    since: (d, model) => `For ${d}${model ? ' · ' + model : ''}`,
    now: action => `Right now: ${action}`,
    waiting: title => `Waiting for your OK: ${title}`,
    reason: text => `Why: ${text}`,
    lastTask: title => `Last task: ${title}`,
    day: 'd'
  },
  fr: {
    state: { working: 'au travail', blocked: 'attend ton accord', queued: 'en file', idle: 'au repos' },
    starting: title => `démarre · ${title}`,
    queuedCount: n => `${n} tâche(s) en file`,
    doneAgo: (ago, title) => `✓ il y a ${ago} · ${title}`,
    task: title => `Tâche : ${title}`,
    since: (d, model) => `Depuis ${d}${model ? ' · ' + model : ''}`,
    now: action => `En ce moment : ${action}`,
    waiting: title => `Attend ton accord : ${title}`,
    reason: text => `Pourquoi : ${text}`,
    lastTask: title => `Dernière tâche : ${title}`,
    day: 'j'
  }
}

const DOT = {
  working: 'var(--ui-accent)',
  blocked: 'var(--ui-warning, #e0a526)',
  queued: 'var(--ui-text-secondary)',
  idle: 'var(--ui-text-quaternary)'
}

const CSS = `
.tm-row{display:flex;gap:.375rem;padding:.25rem .125rem .125rem;overflow-x:auto;scrollbar-width:none}
.tm-row::-webkit-scrollbar{display:none}
.tm-card{position:relative;display:flex;align-items:center;gap:.5rem;flex:1 1 0;min-width:9.5rem;max-width:15rem;
  padding:.3125rem .625rem .3125rem .3125rem;border-radius:var(--portal-radius-surface,.625rem);
  border:1px solid var(--ui-stroke-tertiary,var(--ui-stroke-secondary));background:transparent;
  text-align:start;cursor:pointer;transition:background-color .15s,border-color .15s}
.tm-card:hover{background-color:var(--portal-nav-fill-hover,color-mix(in srgb,var(--ui-text-primary,currentColor) 5%,transparent))}
.tm-card.is-working{border-color:color-mix(in srgb,var(--ui-accent) 55%,transparent);
  background:color-mix(in srgb,var(--ui-accent) 9%,transparent)}
.tm-card.is-blocked{border-color:color-mix(in srgb,var(--ui-warning,#e0a526) 50%,transparent)}
.tm-card.is-idle .tm-orb{opacity:.55;filter:saturate(.6)}
.tm-orb{position:relative;flex-shrink:0;display:grid;transition:opacity .2s,filter .2s}
.tm-dot{position:absolute;right:-1px;bottom:-1px;width:.5625rem;height:.5625rem;border-radius:999px;
  box-shadow:0 0 0 2px var(--ui-editor-background,var(--background,#111))}
.is-working .tm-dot{animation:tm-pulse 1.4s ease-in-out infinite}
.is-working .tm-orb::after{content:"";position:absolute;inset:-3px;border-radius:999px;
  border:1.5px solid var(--ui-accent);opacity:.6;animation:tm-ring 1.8s ease-out infinite}
@keyframes tm-pulse{0%,100%{opacity:1}50%{opacity:.35}}
@keyframes tm-ring{0%{transform:scale(.9);opacity:.7}100%{transform:scale(1.25);opacity:0}}
.tm-copy{display:flex;min-width:0;flex-direction:column}
.tm-name{overflow:hidden;color:var(--portal-nav-ink-active,var(--ui-text-primary));font-size:.75rem;line-height:1.3;
  text-overflow:ellipsis;white-space:nowrap}
.tm-meta{overflow:hidden;color:var(--portal-nav-ink,var(--ui-text-tertiary));font-size:.6875rem;line-height:1.3;
  text-overflow:ellipsis;white-space:nowrap}
.is-working .tm-meta{color:var(--ui-text-secondary)}
`

function duration(s, dayUnit) {
  s = Number.isFinite(s) ? Math.max(0, Math.floor(s)) : 0
  if (s < 60) return `${s} s`
  if (s < 3600) return `${Math.floor(s / 60)} min`
  if (s < 86400) return `${Math.floor(s / 3600)} h`
  return `${Math.floor(s / 86400)} ${dayUnit}`
}

function subtitle(r, t) {
  if (r.task) return r.action || t('starting', r.task.title)
  if (r.blocked) return `⏸ ${r.blocked.title}`
  if (r.queued) return t('queuedCount', r.queued)
  if (r.last) return t('doneAgo', duration(r.last.ago, t('day')), r.last.title)
  return t(`state.${r.state}`)
}

function tooltip(r, t) {
  const lines = [`${r.emoji} ${r.label} — ${t(`state.${r.state}`)}`]
  if (r.task) lines.push(t('task', r.task.title), t('since', duration(r.task.elapsed, t('day')), r.model))
  if (r.action) lines.push(t('now', r.action))
  if (r.blocked) lines.push(t('waiting', r.blocked.title), r.blocked.reason && t('reason', r.blocked.reason))
  if (!r.task && r.last) lines.push(t('lastTask', r.last.title), r.last.summary)
  return lines.filter(Boolean).join('\n')
}

function Card({ r }) {
  const t = usePluginI18n(ID)
  return jsx(Tip, {
    label: jsx('div', { style: { whiteSpace: 'pre-line', maxWidth: '22rem' }, children: tooltip(r, t) }),
    children: jsxs('button', {
      type: 'button',
      className: `tm-card is-${r.state}`,
      onClick: () => host.navigate('/kanban'),
      children: [
        jsxs('span', {
          className: 'tm-orb',
          children: [
            jsx(AgentOrb, { profile: r.profile, size: 28 }),
            jsx('span', { className: 'tm-dot', style: { background: DOT[r.state] || DOT.idle } })
          ]
        }),
        jsxs('span', {
          className: 'tm-copy',
          children: [
            jsx('span', { className: 'tm-name', children: r.label }),
            jsx('span', { className: 'tm-meta', children: subtitle(r, t) })
          ]
        })
      ]
    })
  })
}

function Strip() {
  const q = useQuery({
    queryKey: ['team-status'],
    queryFn: () => rest('/status', { timeoutMs: 8000 }),
    refetchInterval: 4000
  })
  const roles = q.data?.roles
  if (!roles?.length) return null
  return jsxs('div', {
    className: 'tm-row',
    onWheel: e => {
      if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) e.currentTarget.scrollLeft += e.deltaY
    },
    children: [jsx('style', { children: CSS }), ...roles.map(r => jsx(Card, { r }, r.profile))]
  })
}

export default {
  id: ID,
  name: 'Team',
  register(ctx) {
    rest = ctx.rest
    ctx.i18n.register(STRINGS)
    ctx.register({ id: 'strip', area: COMPOSER_AREAS.underside, order: 10, render: () => jsx(Strip, {}) })
  }
}
