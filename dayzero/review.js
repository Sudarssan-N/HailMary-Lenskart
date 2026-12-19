// Derive drill-downs from the step log so older saved batches also work on resume.
function usd(value) {
  if (!value) return '$0';
  if (value < 1e-10) return '< $0.0000000001';
  return '$' + value.toFixed(10).replace(/0+$/, '').replace(/\.$/, '');
}
function callCount(n) {
  return fmt(n) + (n === 1 ? ' call' : ' calls');
}
function modelLabel(s) {
  if (s.provider === 'textract') return 'Textract';
  if (s.model === 'amazon.nova-micro-v1:0') return 'Nova Micro';
  if (s.model === 'amazon.nova-lite-v1:0') return 'Nova Lite';
  return s.model || title(s.provider);
}
function invoiceUsage(steps) {
  const remote = steps.filter((s) => s.provider !== 'local');
  const calls = remote.filter((s) => !['cached', 'skipped'].includes(s.status));
  const cached = remote.filter((s) => s.status === 'cached').length;
  const failed = remote.some((s) => !['received', 'cached'].includes(s.status));
  // Older batches included unavailable-call reservations in inference_usd.
  const cost = calls.reduce(
    (n, s) => n + (s.status === 'unavailable' ? 0 : s.inference_usd || 0),
    0,
  );
  const reserved = calls.reduce(
    (n, s) => n + (s.status === 'unavailable' ? (s.reserved_usd ?? s.inference_usd) : 0),
    0,
  );
  const tokens = calls.reduce((n, s) => n + (s.tokens || 0), 0);
  const route = calls.length ? 'calls' : cached ? 'cache' : remote.length ? 'skipped' : 'local';
  const label = {
    calls: cost ? usd(cost) : 'Unavailable',
    cache: 'Cached',
    skipped: 'Skipped',
    local: 'Local',
  }[route];
  return { route, label, cached, cost, reserved, failed, tokens, calls: calls.length };
}
function batchUsage() {
  const box = get('usage');
  const offline = r.providers === 'offline';
  const group = add(box, 'div', '', 'group');
  const totals = { calls: 0, cache: 0, local: 0, skipped: 0, fallback: 0 };
  let tokens = 0,
    reserved = 0;
  for (const row of rows) {
    const u = (row.usage = invoiceUsage(row.steps));
    totals[u.route]++;
    u.fallback =
      u.failed ||
      !!row.card?.fallback ||
      docs(row).some((d) => d.ai_headers?.status === 'unverified');
    if (u.fallback) totals.fallback++;
    tokens += u.tokens;
    reserved += u.reserved;
  }
  const total = Math.max(
    0,
    r.timing.inference_usd - (r.timing.reserved_usd == null ? reserved : 0),
  );
  group.append(icon(offline ? 'shield-check' : 'sparkles'));
  add(
    group,
    'strong',
    offline
      ? 'Offline processing'
      : fmt(r.timing.provider_calls) +
          (r.timing.provider_calls === 1 ? ' provider call' : ' provider calls'),
  );
  add(
    group,
    'span',
    offline
      ? 'Local rules and OCR · No cloud charges'
      : fmt(tokens) +
          ' tokens · ' +
          usd(total) +
          ' estimated · ' +
          usd(total / rows.length) +
          ' per invoice',
  );
  if (
    rows.some((row) => row.steps.some((s) => /ExpiredToken|InvalidClientToken/.test(s.error || '')))
  )
    add(
      group,
      'span',
      'AWS session expired during this run. Refresh with ./scripts/aws-mfa.sh and start a new batch.',
      'error',
    );
  const filters = add(box, 'div', '', 'group');
  if (offline) {
    button(filters, 'How to enable AI', () => get('status').click(), 'link');
  } else {
    for (const [key, label] of Object.entries({
      calls: 'with calls',
      cache: 'cached only',
      local: 'local',
      skipped: 'skipped',
      fallback: 'fallback',
    })) {
      if (!totals[key]) continue;
      const text = fmt(totals[key]) + ' ' + label;
      add(get('action'), 'option', text).value = key;
      button(
        filters,
        text,
        () => {
          get('action').value = get('action').value === key ? 'all' : key;
          get('search').value = '';
          filter();
        },
        'link ' + (key === 'fallback' ? 'error' : ''),
      ).dataset.route = key;
    }
  }
  return { total, reserved, tokens };
}
function usageDetails(box) {
  if (r.providers === 'offline') {
    note(
      box,
      'Offline batch',
      'This batch used deterministic checks. Cloud document analysis was disabled.',
    );
    add(
      box,
      'p',
      'Textract reads scan pages. Nova Micro and Nova Lite check filtered bill text and prioritize complex exceptions. The payment guard stays local.',
    );
    return;
  }
  pair(box, 'Estimated batch cost', usd(batch.total));
  pair(box, 'Average per invoice', usd(batch.total / rows.length));
  if (batch.reserved) pair(box, 'Unconfirmed reservations', usd(batch.reserved));
  for (const [model, usage] of Object.entries(r.timing.provider_usage || {})) {
    const label = modelLabel({ model, provider: model });
    pair(box, label, callCount(usage.attempts) + ' · ' + usd(usage.inference_usd));
    if (usage.tokens_in)
      pair(box, 'Tokens in / out', fmt(usage.tokens_in) + ' / ' + fmt(usage.tokens_out));
  }
  add(
    box,
    'p',
    'Estimates use configured rates. Reused results incur no new charge. Uploads and chat are separate from the batch.',
  );
}
function usageTrace(box, row) {
  const u = row.usage;
  if (u.route === 'local') {
    add(
      box,
      'p',
      r.providers === 'offline'
        ? 'Offline batch · No provider calls'
        : row.card
          ? 'Local explanation · One finding needs no ranking'
          : 'Local checks · No provider calls',
    );
    return;
  }
  const summary = [callCount(u.calls), fmt(u.tokens) + ' tokens', usd(u.cost) + ' estimated'];
  if (u.cached) summary.push(u.cached + ' cached results');
  if (u.reserved) summary.push(usd(u.reserved) + ' reserved');
  add(box, 'p', summary.join(' · '));
  if (u.fallback) add(box, 'p', 'Local fallback used. See processing details.', 'error');
}

const get = (id) => document.getElementById(id);
const {
  rows,
  graph,
  companyNames = {},
  companyAliases = {},
  invoiceReferences = {},
  asOf,
  examples,
  report: r,
  ic,
  checks,
  register,
  netting,
  journals,
  pairs,
  deltas,
  eliminations,
} = JSON.parse(get('payload').textContent);
const names = {
  GSTIN_CHECKSUM_INVALID: 'Invalid GSTIN checksum',
  GSTIN_INACTIVE_OR_UNREGISTERED: 'GSTIN inactive or unmatched',
  GST_RATE_MISMATCH: 'GST rate mismatch',
  PRICE_ABOVE_PO: 'Price above PO',
  PRICE_BELOW_PO: 'Price below PO',
  PR_BUDGET_EXCEEDED: 'PR budget exceeded',
  PR_ALLOCATION_REQUIRED: 'PR split needs review',
  INVOICE_CUTOFF: 'Invoice outside cutoff or undated',
  GRN_CUTOFF: 'Receipt outside cutoff or undated',
  IRP_CUTOFF: 'Tax acknowledgement outside cutoff or undated',
  GRN_REUSED: 'Receipt already billed',
  GRN_MISMATCH: 'Receipt does not match PO',
  GRN_QUANTITY: 'Quantity differs from GRN',
  GRN_REQUIRED: 'GRN reference required',
  GRN_REVIEW: 'Verify receipt acceptance',
  PO_BALANCE_EXHAUSTED: 'PO balance exhausted',
  UOM_UNRESOLVED: 'Unit of measure unclear',
  GRN_PENDING_TIMING: 'Goods receipt pending',
  DUP_EXACT: 'Duplicate invoice',
  DUP_NEAR: 'Possible duplicate',
  QTY_EXCEEDS_RECEIPT: 'Quantity exceeds receipt',
  BANK_CHANGE_UNVERIFIED: 'Unverified bank details',
  APPROVAL_REQUIRED: 'Approval limit reached',
  SPLIT_INVOICE_SUSPECTED: 'Possible split purchase',
  FICTITIOUS_VENDOR_SIGNAL: 'Vendor and employee overlap',
  HSN_MISMATCH: 'HSN code mismatch',
  ITC_IMS_REJECTED_OR_MISSING: 'Check IMS status',
  EINVOICE_30D_IRP_LATE: 'Registration outside 30-day window',
  EINVOICE_IRN_MISSING_OR_INVALID: 'Unverified e-invoice registration',
  TAX_REGIME_POS_MISMATCH: 'Place of supply mismatch',
  ARITHMETIC_TOTAL_MISMATCH: 'Invoice total mismatch',
};
const title = (s) =>
  Object.hasOwn(names, s)
    ? names[s]
    : s.charAt(0).toUpperCase() + s.slice(1).toLowerCase().replaceAll('_', ' ');
function value(reason, raw) {
  if (
    [
      'PR_BUDGET_EXCEEDED',
      'APPROVAL_REQUIRED',
      'SPLIT_INVOICE_SUSPECTED',
      'PRICE_ABOVE_PO',
      'PRICE_BELOW_PO',
      'ARITHMETIC_TOTAL_MISMATCH',
    ].includes(reason)
  )
    return money(Number(raw));
  if (reason === 'GST_RATE_MISMATCH') return Number(raw) / 100 + '%';
  return raw;
}
const actions = {
  all: 'Total invoices',
  PAY: 'Eligible to pay',
  HOLD: 'On hold',
  ASK: 'Needs input',
};
const docs = (row) => row.steps.filter((step) => step.step === 'document_intake');
const byId = new Map(rows.map((row) => [row.id, row]));
const fromKey = (k) => k.slice(k.indexOf(':') + 1);
const linked = (key, prefix) => (graph.links[key] || []).filter((k) => k.startsWith(prefix + ':'));
// Keep exact receipt claims distinct from candidates inferred via a PO.
for (const row of rows) {
  const match = row.steps.find((s) => s.step === 'three_way_match');
  row.budget = match?.budget;
  row.receipt = match?.receipt_id;
  row.paths = linked('invoice:' + row.id, 'po').map((po) => {
    const receipts = linked(po, 'receipt').map(fromKey);
    return {
      po: fromKey(po),
      pr: linked(po, 'pr').map(fromKey)[0],
      receipts: row.receipt ? receipts.filter((id) => id === row.receipt) : receipts,
    };
  });
}
function purchaseSummary(box, row) {
  for (const path of row.paths)
    pair(
      box,
      path.pr || 'PR not supplied',
      path.po + ' → ' + (path.receipts.length ? path.receipts.join(', ') : 'No matching GRN'),
    );
  if (row.budget) {
    const budget = row.budget;
    pair(box, 'Approved budget', money(budget.approved));
    pair(box, 'Available before bill', money(budget.remaining));
    if (row.gross > budget.remaining)
      note(
        box,
        'Over budget by ' + money(row.gross - budget.remaining),
        'Keep the full bill on hold while purchasing verifies the variance.',
        'HOLD',
      );
  }
}
const pageSize = 15;
let active,
  filtered = [],
  guideRows = null,
  page = 0,
  networkPage = 0,
  uploads = [],
  service = null,
  view = 'review';
for (const el of document.querySelectorAll('[data-icon]')) el.prepend(icon(el.dataset.icon));
function tag(parent, action) {
  add(parent, 'span', actions[action], 'tag ' + action);
}
function modal(heading) {
  if (get('modal').classList.contains('trace')) detachGuide();
  get('modal').classList.remove('bill');
  get('modalTitle').textContent = heading;
  const content = get('content');
  content.replaceChildren();
  get('modal').showModal();
  return content;
}
get('dismiss').onclick = () => get('modal').close();
get('footer').textContent = 'Day Zero  ·  Simulation only  ·  No funds moved';
get('status').textContent =
  r.providers === 'aws' ? 'AWS batch' : r.providers === 'offline' ? 'Batch details' : 'Cloud batch';
get('status').append(icon('chevron-down'));
get('status').onclick = () => {
  const box = modal('Batch details');
  pair(box, 'Source', title(r.source));
  if (r.source === 'synthetic')
    add(
      box,
      'p',
      'AP scores compare generated bills with the generator’s own labels. They measure regression performance only.',
    );
  pair(
    box,
    'Audit entries',
    fmt(r.control_checks.decisions) + (r.control_checks.verified ? ' verified' : ''),
  );
  pair(box, 'Context edges', fmt(r.control_checks.edges));
  pair(box, 'Processing time', r.timing.batch_seconds + ' s');
  pair(box, 'Wrong payments', r.evaluation ? fmt(r.evaluation.wrong_payments) : 'Unscored');
  pair(box, 'Providers', r.providers === 'aws' ? 'AWS · us-east-1' : title(r.providers));
  for (const [key, n] of Object.entries(r.provider_events)) pair(box, title(key), n);
  usageDetails(box);
  disclosure(box, 'Batch report', r);
};
function metrics() {
  get('metrics').replaceChildren();
  const scope = companyRows();
  for (const [key, symbol] of Object.entries({
    all: 'files',
    PAY: 'circle-check',
    HOLD: 'circle-pause',
    ASK: 'circle-help',
  })) {
    const subset = scope.filter((row) => key === 'all' || row.action === key);
    const b = button(
      get('metrics'),
      '',
      () => {
        get('action').value = key;
        get('search').value = '';
        filter();
      },
      'card metric ' + key,
    );
    b.dataset.action = key;
    b.title =
      actions[key] +
      ' · ' +
      money(subset.reduce((sum, row) => sum + row.gross, 0)) +
      ' gross. Bars show gross value by entity.';
    const label = add(b, 'div', '', 'group');
    add(label, 'span', '', 'badge').append(icon(symbol));
    add(label, 'span', actions[key]);
    add(b, 'b', fmt(subset.length));
    if (company) {
      b.title = actions[key] + ' · ' + companyName(company);
      add(b, 'small', money(subset.reduce((v, row) => v + row.gross, 0)) + ' gross');
      continue;
    }
    // Each bar is gross invoice value for one buying entity, ordered by entity ID.
    const totals = new Map([...new Set(rows.map((row) => row.buyer))].sort().map((id) => [id, 0]));
    for (const row of subset) totals.set(row.buyer, totals.get(row.buyer) + row.gross);
    const values = [...totals];
    const max = Math.max(1, ...totals.values()),
      gap = 114 / values.length;
    const chart = svg(b, 'svg', {
      viewBox: '0 0 114 38',
      class: 'spark',
      'aria-label': 'Gross value by entity',
    });
    values.forEach(([id, n], i) => {
      const height = Math.max(1, (36 * n) / max);
      const rect = svg(chart, 'rect', {
        x: i * gap,
        y: 37 - height,
        width: Math.min(8, gap * 0.69),
        height,
        rx: 1.2,
        fill: 'currentColor',
        opacity: 0.36 + (0.64 * height) / 36,
      });
      svg(rect, 'title', {}, id + ' · ' + money(n) + ' gross');
    });
  }
}
function showDocument(box, doc) {
  add(box, 'h3', doc.source);
  add(box, 'p', (doc.methods || ['unreadable']).map(methodName).join(' + '));
  if (doc.intent) note(box, title(doc.intent));
  if (doc.ai_headers) {
    pair(box, 'AI header check', title(doc.ai_headers.status));
    for (const [key, test] of Object.entries(doc.ai_headers.checks || {}))
      pair(
        box,
        { number: 'Invoice', po: 'PO', gross: 'Total' }[key] + ' · Page ' + test.page,
        test.matches ? 'Matches record' : 'Differs from record',
      );
  }
  for (const span of doc.spans) {
    const val = span.field === 'gross' && span.value != null ? money(span.value) : span.value;
    pair(
      box,
      'Page ' + span.page + ' · ' + title(span.field),
      (val ?? 'Unreadable') +
        (span.confidence_pct == null ? '' : ' · ' + span.confidence_pct + '%'),
    );
  }
}
function details(row) {
  const box = get('detail');
  box.replaceChildren();
  box.scrollTop = 0;
  get('detailHeading').textContent = 'Invoice details';
  const head = add(box, 'div', '', 'flex');
  add(head, 'h3', row.number);
  tag(head, row.action);
  invoiceLinks(box, row);
  const info = add(box, 'div', '', 'kv');
  pair(info, 'Invoice date', date(row.date));
  pair(info, 'Due date', date(row.due));
  pair(info, 'Gross amount', money(row.gross));
  if (row.card) pair(info, 'Assigned to', row.card.owner);
  else pair(info, 'Net amount', money(row.net));
  pair(info, 'AI estimate', row.usage.label + (row.usage.fallback ? ' · Fallback' : ''));
  const mismatch = docs(row)
    .flatMap((doc) => doc.spans)
    .find((span) => span.field === 'gross' && span.value != null && span.value !== row.gross);
  const first = row.evidence[0];
  if (mismatch)
    note(
      box,
      'Amount mismatch',
      'The bill shows ' +
        money(mismatch.value) +
        ' against a recorded total of ' +
        money(row.gross) +
        '.',
      'HOLD',
    );
  else if (first)
    note(
      box,
      title(first.reason),
      (first.reason === 'PR_BUDGET_EXCEEDED' ? findingSummary(row, first) + ' ' : '') +
        first.next_step,
      row.action,
    );
  else note(box, 'Checks passed', 'Approved for simulation only.', 'PAY');
  const extra = uploads.filter((b) => b.match === row.id);
  if (extra.length)
    button(
      box,
      'Review uploaded bill · ' + extra[0].name,
      () => showBill(extra[0]),
      'link',
      'file-up',
    );
  if (row.evidence.length > 1)
    add(box, 'small', '+' + (row.evidence.length - 1) + ' more findings in trace');
  button(box, 'View decision trace', () => showTrace(row), 'outline full', 'list-tree');
}
function inspectNode(item) {
  if (item.row) {
    selectRow(item.row);
    return;
  }
  if (item.upload) {
    showBill(item.upload);
    return;
  }
  if (item.kind === 'invoice') {
    details(active);
    return;
  }
  if (['action', 'HOLD', 'ASK'].includes(item.kind)) {
    showTrace(active);
    return;
  }
  const box = get('detail');
  box.replaceChildren();
  box.scrollTop = 0;
  get('detailHeading').textContent = types[item.kind][0] + ' details';
  const record = graph.records[item.key] || {};
  if (item.kind === 'file') showDocument(box, item.doc);
  else add(box, 'h3', fromKey(item.key));
  if (item.kind === 'entity') {
    invoiceLinks(box, active);
    button(box, 'All company bills', () => navigate('review', active.buyer), 'link', 'files');
  }
  if (item.kind === 'pr') {
    pair(box, 'Buyer', companyName(record.buyer));
    pair(box, 'Approved budget', money(record.approved));
    if (active.budget?.id === fromKey(item.key)) {
      pair(box, 'Already committed', money(active.budget.spent));
      pair(box, 'Available before bill', money(active.budget.remaining));
    }
  }
  if (item.kind === 'po') {
    if (record.qty) {
      pair(box, 'Item', record.item);
      pair(box, 'Ordered', record.qty + ' ' + record.unit);
      pair(box, 'Unit price', money(record.price));
    } else note(box, 'Order missing', 'This reference has no order record.', 'HOLD');
    for (const a of active.allocations.filter((a) => a.po_id === fromKey(item.key)))
      pair(box, 'Allocated · Line ' + a.line, a.qty);
  }
  if (item.kind === 'history')
    add(box, 'p', 'Historical payment recorded for ' + active.vendor + '.');
  if (item.kind === 'receipt') {
    pair(box, 'Link', active.receipt ? 'Explicit GRN claim' : 'Via PO · pooled quantity');
    pair(box, 'Accepted', record.accepted);
    pair(box, 'Pending', record.pending ? 'Yes' : 'No');
    pair(box, 'Received', date(record.date));
  }
  if (record.invoices) {
    const connected = record.invoices.map((id) => byId.get(id)).filter(inCompany);
    pair(box, 'Linked invoices', fmt(connected.length));
    pair(box, 'Combined gross', money(connected.reduce((sum, row) => sum + row.gross, 0)));
    if (item.kind === 'vendor')
      button(
        box,
        'Explore vendor network',
        () => {
          get('scope').value = 'vendor';
          networkPage = 0;
          renderMap();
        },
        'link',
        'network',
      );
    connected
      .filter((row) => row !== active)
      .slice(0, 4)
      .forEach((row) =>
        button(
          box,
          row.number + ' · ' + money(row.gross),
          () => openRow(row),
          'link',
          'arrow-up-right',
        ),
      );
  }
  button(
    box,
    'Back to invoice',
    () => {
      details(active);
      renderMap();
    },
    'link',
    'arrow-left',
  );
}
function renderMap() {
  if (!active || view !== 'review') return;
  const row = active,
    key = 'invoice:' + row.id,
    vendor = 'vendor:' + row.vendor;
  const orders = linked(key, 'po'),
    attachments = docs(row);
  const sources = [
    ...uploads
      .filter((u) => u.match === row.id)
      .map((u) => ({
        kind: 'file',
        key: 'upload:' + u.id,
        value: u.name,
        upload: u,
        edge: 'uploaded',
      })),
    ...attachments.map((doc) => ({
      kind: 'file',
      key: 'file:' + doc.source,
      value: doc.source,
      doc,
      edge: 'source',
    })),
  ];
  let root = { kind: 'invoice', value: row.number, caption: money(row.gross) },
    left = [],
    right = [],
    pages = 1;
  if (get('scope').value === 'vendor') {
    const invoices = graph.records[vendor].invoices.map((id) => byId.get(id)).filter(inCompany);
    root = {
      kind: 'vendor',
      key: vendor,
      value: row.vendor,
      caption: fmt(invoices.length) + ' invoice' + (invoices.length === 1 ? '' : 's'),
    };
    pages = Math.ceil(invoices.length / 6);
    const peers = invoices.slice(networkPage * 6, networkPage * 6 + 6).map((r) => ({
      kind: 'invoice',
      row: r,
      value: r.number,
      label: money(r.gross),
      edge: actions[r.action],
      alert: r.action === 'HOLD',
    }));
    left = peers.slice(0, 3);
    right = peers.slice(3);
  } else {
    left = [
      { kind: 'vendor', key: vendor, value: row.vendor, edge: 'issued by' },
      { kind: 'entity', key: 'entity:' + row.buyer, value: row.buyer, edge: 'billed to' },
    ];
    const groups = orders.flatMap((order) => {
      const receipts = linked(order, 'receipt').filter(
        (key) => !row.receipt || fromKey(key) === row.receipt,
      );
      return (receipts.length ? receipts : [null]).map((receipt) => ({ order, receipt }));
    });
    const history = linked(vendor, 'history');
    pages = Math.max(1, groups.length, sources.length || history.length);
    if (sources.length) left.unshift(sources[networkPage % sources.length]);
    else if (history.length) {
      const k = history[networkPage % history.length];
      left.push({ kind: 'history', key: k, value: fromKey(k), parent: vendor });
    }
    if (groups.length) {
      const { order, receipt } = groups[networkPage % groups.length];
      const pr = linked(order, 'pr')[0];
      right.push({ kind: 'po', key: order, value: fromKey(order), edge: 'references' });
      if (pr) right.push({ kind: 'pr', key: pr, value: fromKey(pr), parent: order });
      if (receipt)
        right.push({
          kind: 'receipt',
          key: receipt,
          label: row.receipt ? 'Claimed GRN' : 'GRN via PO',
          value: fromKey(receipt),
          parent: order,
        });
    }
    if (right.length === 3) {
      // Put the PO between its PR and GRN, leaving both edges attached to the PO.
      [right[0], right[1]] = [right[1], right[0]];
    }
    if (right.length < 3 || left.length < 3)
      (right.length < 3 ? right : left).push({
        kind: row.action === 'PAY' ? 'action' : row.action,
        value: actions[row.action],
        edge: 'decision',
        alert: row.action === 'HOLD',
      });
  }
  pageButtons(get('paging'), networkPage, pages, (index) => {
    networkPage = index;
    details(active);
    renderMap();
  });
  drawMap(root, left, right, inspectNode);
}
function selectRow(row) {
  active = row;
  if (view === 'review' && inCompany(row) && sales) {
    remember('bill/' + company, row.id);
    const [page, query] = location.hash.split('?');
    if (page === '#review') {
      const params = new URLSearchParams(query);
      params.set('invoice', row.id);
      history.replaceState(null, '', page + '?' + params);
    }
  }
  get('scope').value = 'invoice';
  networkPage = 0;
  const index = filtered.indexOf(row);
  if (index < 0) {
    openRow(row);
    return;
  }
  page = Math.floor(index / pageSize);
  get('prev').disabled = index === 0;
  get('next').disabled = index >= filtered.length - 1;
  details(row);
  renderMap();
  renderList();
}
function openRow(row) {
  get('action').value = 'all';
  get('search').value = '';
  navigate('review', company ? row.buyer : '', { invoice: row.id });
  get('explorer').scrollIntoView({ block: 'nearest' });
}
function renderList() {
  const list = get('list');
  list.replaceChildren();
  get('count').textContent = fmt(filtered.length);
  for (const row of filtered.slice(page * pageSize, (page + 1) * pageSize)) {
    const line = add(list, 'tr', '', active === row ? 'active' : '');
    line.onclick = () => {
      selectRow(row);
      get('explorer').scrollIntoView({ block: 'nearest' });
    };
    button(add(line, 'td', ''), row.number, null);
    for (const text of [row.vendor, companyName(row.buyer), row.po, money(row.gross)])
      add(line, 'td', text).title = text;
    tag(add(line, 'td', ''), row.action);
    add(line, 'td', row.evidence.length ? title(row.evidence[0].reason) : 'Checks passed');
    add(line, 'td', row.usage.label, row.usage.fallback ? 'error' : '');
    add(line, 'td', '').append(icon('chevron-right'));
  }
  pageButtons(get('pages'), page, Math.ceil(filtered.length / pageSize), (n) => {
    page = n;
    renderList();
    get('queue').scrollIntoView();
  });
}
function filter(preferred, matches = null) {
  guideRows = matches;
  get('guideFilter').hidden = !matches;
  const action = get('action').value;
  const query = get('search').value.trim().toLowerCase().replaceAll(' ', '_');
  filtered = (guideRows || companyRows()).filter(
    (row) =>
      (action === 'all' ||
        action === row.action ||
        action === row.usage.route ||
        (action === 'fallback' && row.usage.fallback) ||
        (action === 'docs' && (docs(row).length || uploads.some((u) => u.match === row.id)))) &&
      (!query ||
        [
          row.number,
          row.vendor,
          row.po,
          ...row.paths.flatMap((p) => [p.pr || '', ...p.receipts]),
          row.id,
          companyName(row.buyer),
          ...docs(row).map((d) => d.source),
          ...uploads.filter((u) => u.match === row.id).map((u) => u.name),
          ...row.evidence.flatMap((f) => [f.reason, title(f.reason)]),
        ].some((s) => s.toLowerCase().replaceAll(' ', '_').includes(query))),
  );
  if (!query) filtered.sort((a, b) => Number(!!docs(b).length) - Number(!!docs(a).length));
  for (const b of get('usage').querySelectorAll('[data-route]'))
    b.setAttribute('aria-pressed', action === b.dataset.route ? 'true' : 'false');
  for (const b of get('metrics').children)
    b.classList.toggle('filtered', action !== 'all' && action === b.dataset.action);
  if (filtered.length) {
    const first =
      (filtered.includes(preferred) && preferred) ||
      filtered.find((row) => row.evidence.some((f) => f.reason === 'DOCUMENT_MISMATCH')) ||
      filtered[0];
    const index = filtered.indexOf(first);
    if (index > 0) filtered.unshift(...filtered.splice(index, 1));
    selectRow(first);
  } else {
    active = null;
    page = 0;
    renderList();
    get('detail').textContent =
      company && !companyRows().length
        ? 'This company has no vendor invoices in the batch.'
        : 'No matching invoices. Try another filter.';
    get('detailHeading').textContent = 'Invoice details';
    get('prev').disabled = get('next').disabled = true;
    get('map').replaceChildren();
    get('paging').replaceChildren();
  }
}
get('guideFilter').onclick = () => filter();
get('search').oninput = () => filter(null, guideRows);
get('action').onchange = () => filter(null, guideRows);
get('scope').onchange = () => {
  networkPage = 0;
  renderMap();
  if (active) details(active);
};
get('next').onclick = () => selectRow(filtered[filtered.indexOf(active) + 1]);
get('prev').onclick = () => selectRow(filtered[filtered.indexOf(active) - 1]);
get('expand').onclick = () => {
  const big = document.body.classList.toggle('expanded');
  get('expand').replaceChildren(icon(big ? 'minimize' : 'maximize'));
  get('expand').title = big ? 'Collapse map' : 'Expand map';
  get('expand').setAttribute('aria-label', get('expand').title);
  renderMap();
};
document.addEventListener('keydown', (e) => {
  if (
    view !== 'sales' &&
    e.key === 'Escape' &&
    !get('modal').open &&
    document.body.classList.contains('expanded')
  )
    get('expand').click();
});
new ResizeObserver(() => {
  if (get('map').clientWidth) renderMap();
}).observe(get('map'));
const balanced = r.ic_balanced && checks.scope && checks.transactions && checks.balances && (!r.evaluation || r.evaluation.close_verified);
const methodName = (method) =>
  ({ ocr: 'Tesseract', textract: 'AWS Textract', text: 'PDF text', email: 'Email' })[method] ||
  method;
function showBill(bill) {
  const intake = bill.intake || 'ASK';
  const body = modal('Bill review');
  get('modal').classList.add('bill');
  const canvas = svg(add(body, 'div', '', 'canvas'), 'svg', {
    id: 'billMap',
    role: 'group',
    'aria-label': 'Bill evidence graph',
  });
  const box = add(body, 'div', '', 'padded');
  box.id = 'billFields';
  const targets = { file: add(box, 'h2', bill.name) };
  add(
    box,
    'p',
    bill.pages +
      ' page' +
      (bill.pages === 1 ? '' : 's') +
      ' · ' +
      bill.methods.map(methodName).join(' + '),
  );
  for (const [key, label] of Object.entries({
    number: 'Invoice number',
    vendor: 'Vendor',
    date: 'Invoice date',
    po: 'Purchase order',
    pr: 'Purchase request',
    grn: 'Goods receipt',
    gross: 'Bill total',
  })) {
    const field = bill.fields[key];
    if (!field && !['number', 'gross'].includes(key)) continue;
    const line = (targets[key] = add(box, 'div', '', 'field'));
    pair(line, label, !field ? 'Not found' : key === 'gross' ? money(field.value) : field.value);
    if (field)
      add(
        line,
        'small',
        'Page ' +
          field.page +
          ' · ' +
          methodName(field.method) +
          ' · ' +
          field.origin +
          (field.confidence == null ? '' : ' · ' + field.confidence + '% OCR confidence'),
      );
  }
  const row = byId.get(bill.match);
  if (row) pair(box, 'Recorded total', money(row.gross));
  const fields = bill.fields;
  const root = {
    kind: 'invoice',
    field: 'number',
    value: fields.number?.value || 'Unnumbered',
    caption: fields.gross ? money(fields.gross.value) : 'Unverified',
  };
  const left = [{ kind: 'file', value: bill.name, field: 'file', edge: 'source' }],
    right = [];
  if (fields.vendor)
    left.push({ kind: 'vendor', value: fields.vendor.value, field: 'vendor', edge: 'issued by' });
  if (fields.date)
    left.push({ kind: 'date', value: fields.date.value, field: 'date', edge: 'dated' });
  if (fields.po)
    right.push({ kind: 'po', value: fields.po.value, field: 'po', edge: 'references' });
  right.push({
    kind: 'gross',
    value: root.caption,
    field: 'gross',
    edge: 'total',
    alert: row && row.gross !== fields.gross?.value,
  });
  if (row)
    right.push({ kind: 'invoice', value: row.number, label: 'Batch record', row, edge: 'linked' });
  function highlight(item) {
    if (item.row) {
      get('modal').close();
      openRow(row);
      return;
    }
    for (const [key, target] of Object.entries(targets))
      target.classList.toggle('focus', key === item.field);
    targets[item.field].scrollIntoView({ block: 'nearest' });
  }
  const resize = new ResizeObserver(() => drawMap(root, left, right, highlight, canvas));
  resize.observe(canvas.parentElement);
  get('modal').addEventListener('close', () => resize.disconnect(), { once: true });
  note(
    box,
    'Intake · ' + intake,
    intake === 'HOLD'
      ? 'Check conflicts and obtain corrected evidence before intake.'
      : 'Verify supplier, lines, receipts and tax against the original before intake.',
    intake,
  );
  if (bill.order) {
    pair(box, 'PO buyer', companyName(bill.order.buyer));
    pair(box, 'PO vendor', bill.order.vendor);
    pair(box, 'Receipts on PO', bill.order.receipts.join(', ') || 'None');
    if (bill.order.pr)
      pair(box, 'PR available after batch', bill.order.pr + ' · ' + money(bill.order.remaining));
    const related = companyRows().filter((r) =>
      r.paths.some((path) => path.po === fields.po.value),
    );
    if (related.length)
      button(
        box,
        'View ' + counted(related.length, 'bill') + ' on this PO',
        () => showList(related),
        'link',
      );
  }
  for (const warning of bill.warnings) note(box, warning, '', 'ASK');
  if (bill.steps.length) {
    add(box, 'h3', 'AWS processing');
    for (const s of bill.steps)
      pair(
        box,
        modelLabel(s) + (s.page ? ' · Page ' + s.page : ''),
        (s.error || title(s.status)) +
          (s.tokens ? ' · ' + s.tokens + ' tokens' : '') +
          (s.inference_usd ? ' · ' + usd(s.inference_usd) : ''),
      );
    if (bill.steps.some((s) => /ExpiredToken|InvalidClientToken/.test(s.error || ''))) {
      note(
        box,
        'AWS session expired',
        'Run ./scripts/aws-mfa.sh in a terminal, then try this upload again.',
        'ASK',
      );
    }
    const usage = invoiceUsage(bill.steps);
    pair(box, 'Estimated upload cost', usd(usage.cost));
    if (usage.reserved) pair(box, 'Unconfirmed reservation', usd(usage.reserved));
  }
  const fieldsInfo = add(box, 'details', '');
  add(fieldsInfo, 'summary', 'Field locations on the bill');
  for (const [key, field] of Object.entries(bill.fields))
    pair(fieldsInfo, title(key) + ' · Page ' + field.page, field.bbox.map(Math.round).join(', '));
  if (row)
    button(box, 'View existing decision trace', () => showTrace(row), 'outline full', 'list-tree');
  add(box, 'p', 'Review only. Uploads never change payment decisions.');
  if (row)
    button(
      box,
      'View linked invoice',
      () => {
        get('modal').close();
        openRow(row);
      },
      'primary full',
      'git-fork',
    );
  else
    button(
      box,
      'Back to uploads',
      () => {
        get('modal').close();
        navigate('uploads');
      },
      'outline full',
    );
}
function showUploads() {
  const box = get('uploads');
  box.replaceChildren();
  const visible = uploads.filter((u) => !company || u.company === company);
  get('uploadCount').hidden = !visible.length;
  get('uploadCount').textContent = visible.length;
  if (!visible.length) {
    const block = add(box, 'div', '', 'card empty');
    block.append(icon('file-up'));
    add(block, 'h2', 'No bills uploaded');
    add(
      block,
      'p',
      'Upload a PDF or image to extract bill details and check for a matching invoice.',
    );
    button(block, 'Upload bill', uploadDialog, 'outline', 'upload');
  }
  for (const bill of visible) {
    const row = button(box, '', () => showBill(bill), 'card padded');
    const left = add(row, 'div', '');
    add(left, 'b', bill.name);
    add(
      left,
      'p',
      (bill.fields.number?.value || 'No invoice number') +
        ' · ' +
        bill.methods.map(methodName).join(' + '),
    );
    const right = add(row, 'div', '');
    add(right, 'b', bill.fields.gross ? money(bill.fields.gross.value) : '—');
    add(
      right,
      'p',
      (bill.intake || 'ASK') + ' · ' + (bill.match ? 'Linked · ' + bill.match : 'Unmatched'),
    );
    row.append(icon('chevron-right'));
  }
}
function refreshUploads() {
  showUploads();
  renderMap();
  if (active) details(active);
}
async function connect() {
  if (!/^https?:$/.test(location.protocol)) return;
  try {
    const res = await fetch('/api/uploads');
    if (!res.ok) return;
    const result = await res.json();
    if (!Array.isArray(result.uploads)) return;
    service = result;
    get('importZip').hidden = result.identity === 'controller';
    if (result.identity) get('importZip').title = 'Signed in as ' + result.identity;
    get('cloudOption').hidden = !result.guide;
    uploads = result.uploads;
    refreshUploads();
  } catch {
    service = null;
  }
}
let reading = false;
async function uploadDialog() {
  if (!service) await connect();
  const box = modal('Upload bill');
  if (!service) {
    note(
      box,
      'Start the local upload service',
      'The saved report is read-only. Run this command in the project directory and open the local URL it prints.',
    );
    add(box, 'pre', './run.sh --serve --aws');
    add(box, 'p', 'Omit --aws for offline processing.');
    return;
  }
  if (service.identity !== 'controller')
    button(box, 'Import a complete sales ZIP', importArchive, 'outline full', 'files');
  const target = add(box, 'label', '', 'drop');
  target.append(icon('file-up'));
  const label = add(target, 'b', 'Drop a bill here or browse files');
  add(target, 'small', 'PDF, PNG or JPEG · Up to 8 MiB and 8 pages');
  const input = add(target, 'input', '');
  input.type = 'file';
  input.accept = '.pdf,.jpeg,.jpg,.png';
  if (Object.keys(examples).length) {
    const samples = add(box, 'div', '', 'group samples');
    add(samples, 'small', 'Try a sample');
    for (const [name, encoded] of Object.entries(examples)) {
      const pdf = name.endsWith('.pdf');
      button(
        samples,
        pdf ? 'PDF' : 'Scan',
        () => {
          if (reading) return;
          const bytes = Uint8Array.from(atob(encoded), (char) => char.charCodeAt(0));
          choose(new File([bytes], name, { type: pdf ? 'application/pdf' : 'image/png' }));
        },
        'outline',
        pdf ? 'file-text' : 'scan-line',
      );
    }
  }
  const method = add(box, 'select', '', 'full');
  method.setAttribute('aria-label', 'Processing method');
  add(method, 'option', 'Local · PDF text and Tesseract').value = 'local';
  if (service.aws) add(method, 'option', 'AWS · Textract and Bedrock').value = 'aws';
  const hint = add(box, 'p', '');
  method.onchange = () => {
    hint.textContent =
      method.value === 'aws'
        ? 'Scan pages go to Textract and extracted text goes to Bedrock in us-east-1. Use approved synthetic bills only.'
        : 'Processed by the app server. Use synthetic bills only.';
  };
  method.onchange();
  add(
    box,
    'p',
    'Only review results stay in memory until the server stops. No payment is created.',
  );
  const feedback = add(box, 'p', '', 'error');
  feedback.setAttribute('role', 'status');
  let file;
  function choose(f) {
    file = f;
    label.textContent = file?.name || 'Drop a bill here or browse files';
    feedback.textContent =
      file && (!file.size || file.size > 8388608) ? 'Choose a non-empty file up to 8 MiB.' : '';
    submit.disabled = !file || !!feedback.textContent;
  }
  input.onchange = () => choose(input.files[0]);
  target.ondragover = (e) => {
    e.preventDefault();
    target.classList.add('over');
  };
  target.ondragleave = () => target.classList.remove('over');
  target.ondrop = (e) => {
    e.preventDefault();
    target.classList.remove('over');
    if (!reading) choose(e.dataTransfer.files[0]);
  };
  const submit = button(
    box,
    'Read bill',
    async () => {
      if (reading || !file) return;
      reading = true;
      submit.disabled = method.disabled = input.disabled = get('dismiss').disabled = true;
      feedback.textContent = '';
      submit.textContent = method.value === 'aws' ? 'Reading bill with AWS…' : 'Reading bill…';
      const loader = icon('loader-circle');
      loader.classList.add('spinner');
      submit.prepend(loader);
      try {
        const res = await fetch('/api/uploads', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/octet-stream',
            'X-Filename': encodeURIComponent(file.name),
            'X-Processing': method.value,
            'X-Company': encodeURIComponent(company),
          },
          body: file,
        });
        const bill = await res.json();
        if (!res.ok) {
          feedback.textContent = bill.error || 'Upload failed.';
          return;
        }
        uploads = [bill, ...uploads.filter((u) => u.id !== bill.id)].slice(0, 100);
        refreshUploads();
        showBill(bill);
      } catch {
        feedback.textContent =
          'Could not reach the upload service. Check that the local server is running.';
      } finally {
        reading = false;
        submit.disabled = method.disabled = input.disabled = get('dismiss').disabled = false;
        submit.textContent = 'Read bill';
      }
    },
    'primary full',
  );
  submit.disabled = true;
}
get('modal').oncancel = (e) => {
  if (reading) e.preventDefault();
};
get('upload').onclick = uploadDialog;
const batch = batchUsage();

// One company filter follows the user across the three finance workspaces.
let company = '',
  returnReference;
const counted = (n, noun) => fmt(n) + ' ' + noun + (n === 1 ? '' : 's');
const companyIds = [...new Set([...Object.keys(deltas), ...rows.map((x) => x.buyer)])].sort();
function companyName(id) {
  if (Object.hasOwn(companyNames, id)) return companyNames[id] + ' · ' + id;
  return r.source === 'synthetic' && /^E\d+$/.test(id) ? 'Company ' + id.slice(1) + ' · ' + id : id;
}
const inCompany = (row) => !!row && (!company || row.buyer === company);
const companyRows = () => (company ? rows.filter(inCompany) : rows);
const grossOf = (bills) => bills.reduce((n, x) => n + x.gross, 0);
const percent = (value, total) => (total ? ((100 * value) / total).toFixed(1) + '%' : '—');
const reviewed = (id) => financeState?.reviews.find((x) => x.invoice_id === id);
const companySelect = get('company');
add(companySelect, 'option', 'All companies').value = '';
for (const id of companyIds) add(companySelect, 'option', companyName(id)).value = id;
companySelect.onchange = () => navigate(view, companySelect.value);

function invoiceLinks(box, row, inDialog = false) {
  const links = add(box, 'div', '', 'group invoiceLinks');
  const ref = Object.hasOwn(invoiceReferences, row.id) && invoiceReferences[row.id];
  button(
    links,
    ref ? row.buyer + ' · ' + ref : companyName(row.buyer),
    () => navigate('close', row.buyer, ref ? { ref } : {}),
    'link',
    'building-2',
  ).title = ref ? 'Open linked journal' : 'View company relationships';
  if (row.action !== 'PAY' && !inDialog) {
    const label = labels[reviewed(row.id)?.action] || 'Finance review';
    button(
      links,
      label,
      () => {
        navigate('finance', row.buyer, { invoice: row.id });
        reviewDialog(row);
      },
      'link',
      'clipboard-list',
    );
  }
  if (inDialog)
    button(links, 'Finance queue', () => navigate('finance', row.buyer), 'link', 'list-tree');
}

function companyContext() {
  const bar = get('companyBar');
  bar.replaceChildren();
  bar.hidden = !company || !['review', 'close', 'finance'].includes(view);
  if (bar.hidden) return;
  const c = companyStats(company);
  const head = add(bar, 'div', '', 'companyHeading');
  add(head, 'h2', companyName(company)).prepend(icon('building-2'));
  add(head, 'p', 'Matched net · ' + netLabel(c.net));
  if (returnReference)
    button(
      head,
      'Back to ' + returnReference,
      () => navigate('close', company, { ref: returnReference }),
      'link',
      'arrow-left',
    );
  const links = add(bar, 'div', '', 'group');
  for (const [key, label] of [
    ['close', counted(c.matches.length, 'matched transaction')],
    ['review', counted(c.bills.length, 'bill')],
    [
      'finance',
      counted(c.exceptions.length, 'exception') +
        (financeState ? ' · ' + c.reviewed + ' reviewed' : ''),
    ],
  ]) {
    const b = button(
      links,
      label,
      () => navigate(key, company, key === 'review' ? { decision: 'all' } : {}),
      'outline',
    );
    b.setAttribute('aria-pressed', view === key);
  }
  button(links, 'All companies', () => navigate(view, ''), 'link', 'x');
}

function navigate(id, selected = company, options = {}, restore = false) {
  if (view === 'sales') sales.leave();
  if (traceRow) detachGuide();
  if (get('modal').open) get('modal').close();
  if (document.body.classList.contains('expanded')) get('expand').click();
  const scoped = ['review', 'close', 'finance'].includes(id);
  const next = companyIds.includes(selected) ? selected : '';
  const changed = next !== company;
  // A return link records navigation only. It never implies a bill belongs to that trade.
  const via =
    options.via ||
    (!changed && !restore && (view === 'close' ? currentTrade?.reference : returnReference));
  returnReference =
    company &&
    ['review', 'finance'].includes(id) &&
    via &&
    transactions.some((tx) => tx.reference === via && parties(tx).includes(company))
      ? via
      : null;
  company = next;
  if (changed) {
    lastListFocus = 'all';
    guideRows = null;
    input.value = '';
  }

  companySelect.hidden = !scoped && id !== 'uploads';
  companySelect.value = company;
  const params = new URLSearchParams(options);
  if (company) params.set('company', company);
  if (returnReference) params.set('via', returnReference);
  const key = sales && ['leadership', 'finance'].includes(id) ? 'ap-' + id : id;
  const hash = '#' + key + (params.size ? '?' + params : '');
  if (!restore && location.hash !== hash && /^https?:$/.test(location.protocol))
    history.pushState(null, '', hash);
  view = id;
  setWorkspace('procurement');
  for (const tab of document.querySelectorAll('#buyerNav button')) {
    const current = tab.dataset.view === id;
    get(tab.dataset.view).hidden = !current;
    tab.setAttribute('aria-current', current ? 'page' : 'false');
  }
  const scope = companyRows();
  const simulation =
    (r.source === 'external' ? 'Procurement' : title(r.source)) +
    ' simulation' +
    (asOf ? ' · ' + date(asOf) : '');
  const headings = {
    leadership: [
      'Procurement summary',
      simulation +
        ' · ' +
        r.entities +
        ' companies · ' +
        fmt(new Set(rows.map((x) => x.vendor)).size) +
        ' active vendors',
    ],
    review: [
      'Invoice review',
      counted(scope.length, 'invoice') +
        ' ' +
        (company ? 'for ' + company : 'across ' + r.entities + ' companies') +
        ' · ' +
        simulation,
    ],
    finance: [
      'Finance review',
      'Review invoice exceptions and sign off the batch · Simulation only',
    ],
    close: [
      'Intercompany close',
      'One reference connects the seller’s receivable to the buyer’s payable.',
    ],
    uploads: [
      'Uploaded bills',
      'Intake review only · Uploads cannot create payables or authorize payments',
    ],
  };
  [get('heading').textContent, get('subtitle').textContent] = headings[id];
  document.title = 'Day Zero · ' + headings[id][0];
  get('upload').hidden = !['review', 'uploads'].includes(id);
  get('guideDock').hidden = false;
  get('guideDock').classList.toggle('compact', ['close', 'finance'].includes(id));
  get('usage').hidden = !!company;
  if (changed || id === 'finance')
    Object.assign(queueFilters, {
      query: '',
      team: '',
      tier: '',
      state: '',
      page: 0,
      focus: options.invoice || '',
    });
  if (
    changed ||
    (id === 'review' && options.invoice && active?.id !== options.invoice) ||
    options.decision ||
    !filtered.length ||
    restore
  ) {
    get('action').value = options.decision || 'all';
    if (!get('action').value) get('action').value = 'all';
    get('search').value = '';
    metrics();
    filter(id === 'review' ? byId.get(options.invoice) : null);
  }
  companyContext();
  if (id === 'review') renderMap();
  if (!get('conversation').hidden) suggest();
  if (changed || id === 'uploads') showUploads();
  if (id === 'finance') showFinance();
  if (id === 'close') showClose(options);
  if (id === 'leadership') {
    showLeadership();
    if (financeState) loadFinance();
  }
  window.scrollTo(0, 0);
}

function refreshReviewStatus() {
  companyContext();
  if (view === 'finance') showFinance();
  if (view === 'leadership') showLeadership();
  if (active && get('detailHeading').textContent === 'Invoice details') details(active);
  if (view === 'close' && get('close').querySelector('.matrix')) showClose({ tab: 'matrix' });
}

function performance(root) {
  const box = panel(root, 'Invoice decisions', 'Open bills', () =>
    navigate('review', '', { decision: 'all' }),
  );
  const mix = ['PAY', 'HOLD', 'ASK'].map((key) => [r.actions[key] || 0, key, actions[key]]);
  stack(box, mix);
  for (const [n, key, label] of mix) {
    const line = button(box, '', () => navigate('review', '', { decision: key }), 'mixRow ' + key);
    add(line, 'span', label, 'dot');
    add(line, 'b', fmt(n));
    add(line, 'span', percent(n, rows.length));
    add(line, 'span', money(grossOf(rows.filter((x) => x.action === key))));
  }
  const evals = r.evaluation;
  if (r.source === 'synthetic') add(box, 'p', 'Regression results on generated AP labels only.');
  const info = add(box, 'div', '', 'summaryBottom');
  pair(
    info,
    'Eligible bills processed automatically',
    evals?.safe_stp != null ? percent(evals.safe_stp, 1) : 'Unscored',
  );
  pair(info, 'Wrong simulated payments', evals ? fmt(evals.wrong_payments) : 'Unscored');
  pair(info, 'Batch time', fmt(r.timing.batch_seconds) + ' s');
}
function economics(root) {
  const box = panel(root, 'AI usage & cost', 'Batch details', () => get('status').click());
  const split = add(box, 'div', '', 'economics');
  const calls = rows.filter((x) => x.usage.calls).length;
  const cached = rows.filter((x) => x.usage.route === 'cache').length;
  const models = Object.entries(r.timing.provider_usage || {}).sort(
    (a, b) => b[1].inference_usd - a[1].inference_usd,
  );
  for (const [label, n] of [
    ['Tokens', fmt(batch.tokens)],
    ['Provider calls', fmt(r.timing.provider_calls)],
    ['USD per 1,000 bills', usd((batch.total * 1000) / rows.length)],
  ]) {
    const block = add(split, 'div', '');
    add(block, 'small', label);
    add(block, 'b', n);
  }
  if (models.length) {
    const tones = ['all', 'PAY', 'ASK', 'HOLD'];
    stack(
      box,
      models.map(([name, u], i) => [
        u.inference_usd,
        tones[i % 4],
        modelLabel({ model: name, provider: name }) + ' · ' + usd(u.inference_usd),
      ]),
    );
    const list = add(box, 'div', '', 'serviceList');
    for (const [i, [model, u]] of models.entries()) {
      add(list, 'span', modelLabel({ model, provider: model }), 'dot ' + tones[i % 4]);
      add(
        list,
        'span',
        model === 'textract'
          ? callCount(u.attempts) + ' for OCR'
          : fmt(u.tokens_in) + ' in · ' + fmt(u.tokens_out) + ' out',
      );
      add(list, 'b', usd(u.inference_usd));
    }
  } else
    add(
      box,
      'p',
      r.providers === 'offline'
        ? 'Local rules and OCR handled this batch. No cloud calls or token charges.'
        : 'This report has no service breakdown. See the invoice traces.',
    );
  const foot = add(box, 'div', '', 'summaryBottom');
  add(
    foot,
    'p',
    fmt(calls) +
      ' bills with provider calls · ' +
      fmt(cached) +
      ' cached only · ' +
      fmt(rows.filter((x) => x.usage.fallback).length) +
      ' with fallback',
  );
  if (batch.reserved)
    add(foot, 'p', usd(batch.reserved) + ' unconfirmed reservations excluded.', 'error');
  add(
    foot,
    'small',
    'Estimates use configured rates and include OCR. Uploads and chat are separate.',
  );
}
function engagement(root) {
  const box = panel(root, 'Finance sign-off', 'Queue', () => navigate('finance', ''));
  const reviews = financeState?.reviews;
  const count = exceptionRows.length;
  const signed = financeState?.signed;
  add(
    box,
    'h3',
    !count
      ? 'No exceptions'
      : !reviews
        ? 'Review status unavailable'
        : signed
          ? 'Signed by ' + signed.reviewer
          : reviews.length === count
            ? 'Ready to sign'
            : fmt(count - reviews.length) + ' awaiting review',
  );
  if (reviews && count) {
    const escalated = reviews.filter((x) => x.action === 'escalate').length;
    stack(box, [
      [reviews.length - escalated, 'PAY', 'Confirmed'],
      [escalated, 'ASK', 'Escalated'],
      [count - reviews.length, 'pending', 'Awaiting review'],
    ]);
    add(
      box,
      'p',
      fmt(reviews.length - escalated) +
        ' confirmed · ' +
        fmt(escalated) +
        ' escalated · ' +
        fmt(new Set(reviews.map((x) => x.reviewer)).size) +
        ' reviewers',
    );
  } else add(box, 'p', fmt(count) + ' invoice exceptions in this batch.');
  const close = panel(root, 'Intercompany', 'Explore', () => navigate('close', ''));
  add(close, 'h3', balanced ? 'Balanced' : 'Settlement blocked', balanced ? 'good' : 'error');
  add(close, 'p', fmt(pairs.length) + ' matched transactions · ' + fmt(ic.length) + ' issues');
  add(
    close,
    'p',
    balanced && netting
      ? fmt(netting.transfers.length) + ' proposed transfers'
      : 'Review the balance checks before settlement.',
  );
  if (sales) {
    const orders = panel(root, 'Order close', 'Orders', () => sales.resume());
    const status = add(orders, 'h3', 'Loading…');
    (orderData ? Promise.resolve(orderData) : api('orders/summary'))
      .then((data) => {
        orderData = data;
        const t = data.summary.totals;
        status.textContent = percent(t.closed, t.orders) + ' closed';
        add(orders, 'p', fmt(t.exceptions) + ' exceptions · ' + fmt(t.pending) + ' pending');
        add(orders, 'p', fmt(t.orders) + ' orders · ' + date(data.summary.snapshot));
      })
      .catch(() => (status.textContent = 'Snapshot unavailable'));
  }
}
function showLeadership() {
  const root = get('leadership');
  root.replaceChildren();
  const tiles = add(root, 'div', '', 'consoleTiles');
  tile(
    tiles,
    'Invoices processed',
    fmt(rows.length),
    money(grossOf(rows)) + ' gross',
    'all',
    'files',
    () => navigate('review', '', { decision: 'all' }),
  );
  tile(
    tiles,
    'Eligible to pay',
    money(rows.reduce((n, x) => n + (x.net || 0), 0)),
    fmt(r.actions.PAY || 0) + ' bills · Net simulated amount',
    'PAY',
    'circle-check',
    () => navigate('review', '', { decision: 'PAY' }),
  );
  tile(
    tiles,
    'Gross in review',
    money(grossOf(exceptionRows)),
    fmt(r.priority_reviews) + ' due soon or overdue',
    'ASK',
    'circle-pause',
    () => navigate('finance', ''),
  );
  tile(
    tiles,
    'Estimated AI spend',
    usd(batch.total),
    usd(batch.total / rows.length) + ' per invoice',
    'all',
    'sparkles',
    () => get('status').click(),
  );
  const charts = add(root, 'div', '', 'dashboard');
  performance(charts);
  economics(charts);
  engagement(add(root, 'div', '', 'dashboard activities'));
  const activity = financeState?.activity;
  if (activity) {
    const line = add(root, 'div', '', 'sessionLine');
    add(line, 'strong', 'Server session');
    add(
      line,
      'span',
      fmt(activity.uploads) +
        ' upload attempts · ' +
        fmt(activity.cloud_questions) +
        ' cloud questions · ' +
        fmt(activity.tokens) +
        ' tokens · ' +
        usd(activity.estimated_usd) +
        ' estimated' +
        (activity.reserved_usd ? ' · ' + usd(activity.reserved_usd) + ' reserved' : ''),
    );
  }
  companyMatrix(root, true);
}
