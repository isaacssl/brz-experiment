/**
 * Local mock of the Braze Canvas endpoints used by the cost scan.
 * Started from `postman mock generate` (spec: ../../specs/braze-canvas.openapi.yaml),
 * then hand-written so each canvas_id has its own structure and stats.
 *
 * Behaviour (assumed from the Braze docs, not captured from the real API):
 *  - Every request needs `Authorization: Bearer <anything>`, otherwise 401.
 *  - /canvas/list pages 100 at a time; archived canvases only with include_archived=true.
 *  - /canvas/details and /canvas/data_summary need a known canvas_id, otherwise 400.
 *  - /canvas/data_summary needs ending_at and a range of more than 0 and less than 14 days
 *    (seen on the real API), otherwise 400; `sent` scales with the number of days in the
 *    period (starting_at..ending_at, or `length` days), clipped to the canvas's first_entry.
 *  - Non-message steps (delay, decision split) have no `messages` in step_stats.
 *
 * Scenario: send header `x-mock-scenario: many-canvases` to get 250 extra canvases in
 * /canvas/list (to exercise pagination).
 */
const http = require('http');
const PORT = process.env.PORT || 4010;

const DAY = 24 * 60 * 60 * 1000;

// ---------------------------------------------------------------------------
// Seed data. `daily` = messages per day per channel for that step.
// ---------------------------------------------------------------------------
const CANVASES = [
  {
    id: 'canvas-welcome-0001',
    name: 'Welcome Journey',
    tags: ['onboarding'],
    archived: false, draft: false, enabled: true, schedule_type: 'action_based',
    first_entry: '2026-01-11T00:00:00+00:00',
    steps: [
      { id: 'wel-step-1', name: 'Welcome email', type: 'message', next: ['wel-step-2'], daily: { email: 170 } },
      { id: 'wel-step-2', name: 'Wait 2 days', type: 'delay', next: ['wel-step-3'] },
      { id: 'wel-step-3', name: 'Welcome SMS', type: 'message', next: [], daily: { sms: 105 } },
    ],
  },
  {
    id: 'canvas-cart-0002',
    name: 'Cart Abandonment',
    tags: ['ecommerce', 'recovery'],
    archived: false, draft: false, enabled: true, schedule_type: 'action_based',
    first_entry: '2026-03-01T00:00:00+00:00',
    steps: [
      { id: 'cart-step-1', name: 'Wait 1 hour', type: 'delay', next: ['cart-step-2'] },
      { id: 'cart-step-2', name: 'Push reminder', type: 'message', next: ['cart-step-3'], daily: { ios_push: 420, android_push: 610 } },
      { id: 'cart-step-3', name: 'Purchased?', type: 'decision_split', next: ['cart-step-4'] },
      { id: 'cart-step-4', name: 'Discount email', type: 'message', next: [], daily: { email: 380 } },
    ],
  },
  {
    id: 'canvas-winback-0003',
    name: 'Win-back 90 days',
    tags: ['retention'],
    archived: false, draft: false, enabled: true, schedule_type: 'time_based',
    first_entry: '2026-11-15T00:00:00+00:00', // started mid-November: fewer days counted
    steps: [
      { id: 'wb-step-1', name: 'We miss you email', type: 'message', next: ['wb-step-2'], daily: { email: 900 } },
      { id: 'wb-step-2', name: 'CRM webhook', type: 'message', next: [], daily: { webhook: 900 } },
    ],
  },
  {
    id: 'canvas-inapp-0004',
    name: 'In-app Promo Black Friday',
    tags: ['promo'],
    archived: false, draft: false, enabled: true, schedule_type: 'time_based',
    first_entry: '2026-11-20T00:00:00+00:00',
    steps: [
      { id: 'ia-step-1', name: 'Banner', type: 'message', next: ['ia-step-2'], daily: { in_app_message: 2500 } },
      { id: 'ia-step-2', name: 'Content card', type: 'message', next: [], daily: { content_cards: 1200 } },
    ],
  },
  {
    id: 'canvas-draft-0005',
    name: 'Draft - New Loyalty Flow',
    tags: [],
    archived: false, draft: true, enabled: false, schedule_type: 'action_based',
    first_entry: null, // never launched: no stats
    steps: [
      { id: 'dr-step-1', name: 'Loyalty email', type: 'message', next: [], daily: { email: 0 } },
    ],
  },
  {
    id: 'canvas-archived-0006',
    name: 'Summer 2025 (archived)',
    tags: ['promo'],
    archived: true, draft: false, enabled: false, schedule_type: 'time_based',
    first_entry: '2025-06-01T00:00:00+00:00',
    steps: [
      { id: 'ar-step-1', name: 'Summer email', type: 'message', next: [], daily: { email: 5000 } },
    ],
  },
];

const BY_ID = new Map(CANVASES.map((c) => [c.id, c]));

function manyCanvases() {
  const extra = [];
  for (let i = 1; i <= 250; i++) {
    const n = String(i).padStart(4, '0');
    extra.push({ id: `canvas-bulk-${n}`, name: `Bulk canvas ${n}`, tags: ['bulk'], archived: false });
  }
  return extra;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------
function send(res, status, body) {
  res.writeHead(status, { 'Content-Type': 'application/json' });
  res.end(JSON.stringify(body));
}

function channelStats(channel, sent) {
  switch (channel) {
    case 'email':
      return { sent, delivered: Math.round(sent * 0.99), opens: Math.round(sent * 0.42), unique_opens: Math.round(sent * 0.36), clicks: Math.round(sent * 0.08), unique_clicks: Math.round(sent * 0.07), unsubscribes: Math.round(sent * 0.002), bounces: Math.round(sent * 0.01), reported_spam: 0 };
    case 'sms':
      return { sent, delivered: Math.round(sent * 0.98), undelivered: Math.round(sent * 0.02), delivery_failed: 0 };
    case 'ios_push':
    case 'android_push':
      return { sent, direct_opens: Math.round(sent * 0.05), total_opens: Math.round(sent * 0.07), bounces: Math.round(sent * 0.01) };
    case 'webhook':
      return { sent, errors: 0 };
    case 'in_app_message':
      return { impressions: sent, clicks: Math.round(sent * 0.04), first_button_clicks: Math.round(sent * 0.02) };
    case 'content_cards':
      return { sent, total_impressions: Math.round(sent * 0.6), unique_impressions: Math.round(sent * 0.5), total_clicks: Math.round(sent * 0.03) };
    default:
      return { sent };
  }
}

/** Number of days the canvas was live inside [start, end]. */
function activeDays(canvas, start, end) {
  if (!canvas.first_entry) return 0;
  const from = Math.max(start.getTime(), new Date(canvas.first_entry).getTime());
  const ms = end.getTime() - from;
  return ms <= 0 ? 0 : Math.ceil(ms / DAY);
}

function parseDate(value) {
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? null : d;
}

// ---------------------------------------------------------------------------
// Handlers
// ---------------------------------------------------------------------------
function listCanvases(q, req, res) {
  const page = Number(q.get('page') || 0);
  const includeArchived = q.get('include_archived') === 'true';
  let all = CANVASES.filter((c) => includeArchived || !c.archived);
  if (req.headers['x-mock-scenario'] === 'many-canvases') all = all.concat(manyCanvases());
  if (q.get('sort_direction') === 'desc') all = all.slice().reverse();

  const pageItems = all.slice(page * 100, page * 100 + 100).map((c) => ({
    id: c.id,
    name: c.name,
    last_edited: '2026-10-20T14:03:11+00:00',
    tags: c.tags,
  }));
  return send(res, 200, { canvases: pageItems, message: 'success' });
}

function canvasDetails(canvas, res) {
  const channels = [...new Set(canvas.steps.flatMap((s) => Object.keys(s.daily || {})))];
  return send(res, 200, {
    created_at: '2026-01-10T12:00:00+00:00',
    updated_at: '2026-10-20T14:03:11+00:00',
    name: canvas.name,
    description: '',
    archived: canvas.archived,
    draft: canvas.draft,
    enabled: canvas.enabled,
    schedule_type: canvas.schedule_type,
    first_entry: canvas.first_entry,
    last_entry: canvas.first_entry ? '2026-11-30T22:10:00+00:00' : null,
    channels,
    tags: canvas.tags,
    teams: [],
    variants: [{ name: 'Variant 1', id: `${canvas.id}-var-1`, first_step_ids: [canvas.steps[0].id] }],
    steps: canvas.steps.map((s) => {
      const stepChannels = Object.keys(s.daily || {});
      const messages = {};
      stepChannels.forEach((ch, i) => { messages[`${s.id}-msg-${i + 1}`] = { channel: ch }; });
      return { id: s.id, name: s.name, type: s.type, next_step_ids: s.next, channels: stepChannels, messages };
    }),
    message: 'success',
  });
}

function canvasDataSummary(canvas, q, res) {
  const endingAt = q.get('ending_at');
  if (!endingAt) return send(res, 400, { message: 'ending_at is required' });
  const end = parseDate(endingAt);
  if (!end) return send(res, 400, { message: 'Invalid ending_at' });

  let start;
  if (q.get('starting_at')) {
    start = parseDate(q.get('starting_at'));
    if (!start) return send(res, 400, { message: 'Invalid starting_at' });
  } else if (q.get('length')) {
    const len = Number(q.get('length'));
    if (!Number.isInteger(len)) return send(res, 400, { message: 'Invalid length' });
    start = new Date(end.getTime() - len * DAY);
  } else {
    return send(res, 400, { message: 'Either starting_at or length is required' });
  }
  // Real API: "400 series range must be greater than 0 and less than 14" (days).
  const spanDays = (end.getTime() - start.getTime()) / DAY;
  if (!(spanDays > 0 && spanDays < 14)) {
    return send(res, 400, { message: 'series range must be greater than 0 and less than 14' });
  }

  const days = activeDays(canvas, start, end);
  const withSteps = q.get('include_step_breakdown') === 'true';

  const stepStats = {};
  let totalSent = 0;
  for (const s of canvas.steps) {
    const stat = { name: s.name, revenue: 0, conversions: 0, conversions_by_entry_time: 0 };
    if (s.daily) {
      stat.messages = {};
      for (const [ch, perDay] of Object.entries(s.daily)) {
        const sent = perDay * days;
        totalSent += sent;
        stat.messages[ch] = [channelStats(ch, sent)];
      }
    }
    stepStats[s.id] = stat;
  }

  const data = {
    name: canvas.name,
    total_stats: {
      revenue: 0,
      conversions: Math.round(totalSent * 0.01),
      conversions_by_entry_time: Math.round(totalSent * 0.0095),
      entries: Math.round(totalSent * 0.6),
    },
  };
  if (withSteps) data.step_stats = stepStats;
  return send(res, 200, { data, message: 'success' });
}

// ---------------------------------------------------------------------------
// Server
// ---------------------------------------------------------------------------
const server = http.createServer((req, res) => {
  const url = new URL(req.url || '', 'http://localhost');
  const q = url.searchParams;
  const pathname = url.pathname;

  const auth = req.headers['authorization'] || '';
  if (!/^Bearer\s+\S+/.test(auth)) {
    return send(res, 401, { message: 'Invalid API key: ' });
  }

  if (req.method !== 'GET') return send(res, 404, { message: 'Endpoint not defined' });

  if (pathname === '/canvas/list') return listCanvases(q, req, res);

  if (pathname === '/canvas/details' || pathname === '/canvas/data_summary') {
    const canvasId = q.get('canvas_id');
    if (!canvasId) return send(res, 400, { message: 'canvas_id is required' });
    const canvas = BY_ID.get(canvasId);
    if (!canvas) return send(res, 400, { message: 'Invalid canvas_id' });
    return pathname === '/canvas/details'
      ? canvasDetails(canvas, res)
      : canvasDataSummary(canvas, q, res);
  }

  return send(res, 404, { message: 'Endpoint not defined' });
});

server.listen(PORT);
