// All totals and drill-downs in this workspace come from one published ZIP snapshot.
const get = (id) => document.getElementById(id);
const root = get('workspace');
const title = (value) =>
  value ? value[0].toUpperCase() + value.slice(1).toLowerCase().replaceAll('_', ' ') : '—';
const pct = (n, d) => (d ? ((100 * n) / d).toFixed(1) + '%' : '—');
const total = (rows, key) => rows.reduce((n, row) => n + (row[key] || 0), 0);
const monthName = (month) =>
  new Date(month + '-01T00:00:00').toLocaleString('en-GB', { month: 'short', year: 'numeric' });
const resultLabels = {
  BANK_DIFFERENCE: 'Bank difference',
  BANK_MISSING: 'Bank entry missing',
  MATCHED: 'Matched',
  NET_ZERO: 'Net zero',
};
const headings = {
  leadership: 'Lenskart overview',
  stores: 'Store matrix',
  orders: 'Sales invoices',
  settlements: 'Bank settlements',
  finance: 'Finance review',
};
const labels = { confirm: 'Confirmed', escalate: 'Escalated', open: 'Unreviewed' };
let summary,
  daily,
  stores,
  finance,
  batchHead,
  reviewer = '',
  route,
  params,
  version = 0;
const storeName = (code) => stores.get(code)?.store_name || code;
const reviewFor = (id) => finance.reviews.find((r) => r.invoice_id === id);
const reviewLabel = (id) => labels[reviewFor(id)?.action || 'open'];
const owner = () => summary.owners.map((x) => x.legal_owner).join(', ');
for (const el of document.querySelectorAll('[data-icon]')) el.prepend(icon(el.dataset.icon));
function modal(heading) {
  get('modalTitle').textContent = heading;
  get('content').replaceChildren();
  get('modal').showModal();
  get('modal').scrollTop = 0;
  return get('content');
}
get('dismiss').onclick = () => get('modal').close();
function go(page, filters = {}) {
  const args = new URLSearchParams(
    Object.entries(filters).filter(([, v]) => v != null && v !== ''),
  );
  const hash = '#' + page + (args.size ? '?' + args : '');
  if (location.hash !== hash) history.pushState(null, '', hash);
  render();
}
function selectFilter(box, label, options, key) {
  const sel = choice(box, label, options, params[key] || '');
  sel.onchange = () =>
    go(route, {
      ...params,
      [key]: sel.value,
      page: 0,
      ...(key === 'month' ? { business_date: '' } : {}),
    });
  return sel;
}
function statusBadge(box, status) {
  add(
    box,
    'span',
    resultLabels[status] || title(status),
    'tag ' +
      (statusTone[status] ||
        { MATCHED: 'PAY', BANK_MISSING: 'ASK', BANK_DIFFERENCE: 'HOLD' }[status] ||
        'all'),
  );
}
function toolsCard(titleText) {
  const card = add(root, 'section', '', 'card sheet');
  const top = add(card, 'div', '', 'flex toolbar');
  const count = add(add(top, 'h2', titleText), 'span', '', 'count');
  const filters = add(top, 'div', '', 'group');
  return { card, count, filters };
}
function linkCell(tr, text, fn) {
  return button(add(tr, 'td', ''), text, (e) => {
    e.stopPropagation();
    fn();
  });
}
function storeLink(tr, store) {
  const cell = add(tr, 'td', '');
  button(cell, storeName(store), (e) => {
    e.stopPropagation();
    go('orders', { store });
  });
  add(cell, 'small', store + ' · ' + stores.get(store)?.city);
}
function storeTable(parent, sorted, compact = false) {
  const body = tableBody(
    parent,
    compact
      ? ['Store', 'Orders', 'Closed', 'Pending', 'Exceptions', 'Order value']
      : [
          'Store / city',
          'Region',
          'Channel',
          'Orders',
          'Closed',
          'Pending',
          'Exceptions',
          'Order value',
          'Matched bank net',
        ],
  );
  for (const s of sorted) {
    const tr = add(body, 'tr', '');
    tr.onclick = () => go('orders', { store: s.store });
    storeLink(tr, s.store);
    if (!compact) cells(tr, s.region, s.franchise_channel.replace(/Bulk$/, ''));
    cells(tr, fmt(s.orders), pct(s.closed, s.orders));
    linkCell(tr, fmt(s.pending), () => go('orders', { store: s.store, status: 'PENDING' }));
    linkCell(tr, fmt(s.exceptions), () => go('finance', { store: s.store }));
    cells(tr, amount(s.due));
    if (!compact) cells(tr, amount(s.matched_batch_net));
  }
  if (!sorted.length) add(add(body, 'tr', ''), 'td', 'No matching stores.').colSpan = 9;
}
function storeMatrix() {
  const { card, count, filters } = toolsCard('Stores & franchises');
  const search = field(filters, 'Find a store', 'Store, code, city or region');
  search.type = 'search';
  const mode = choice(filters, 'Ownership', {
    '': 'All stores',
    COCO: 'Company owned',
    FOFO: 'Franchise',
  });
  const sort = choice(filters, 'Sort stores', {
    exceptions: 'Most exceptions',
    pending: 'Most pending',
    due: 'Highest order value',
    store: 'Store code',
  });
  const list = add(card, 'div', '');
  function display() {
    const query = search.value.toLowerCase().trim();
    const records = summary.stores.filter(
      (s) =>
        s.franchise_channel.startsWith(mode.value) &&
        [s.store, s.store_name, s.region, s.city].some((v) => v?.toLowerCase().includes(query)),
    );
    records.sort((a, b) =>
      sort.value === 'store' ? a.store.localeCompare(b.store) : b[sort.value] - a[sort.value],
    );
    list.replaceChildren();
    count.textContent = fmt(records.length);
    storeTable(list, records);
  }
  search.oninput = mode.onchange = sort.onchange = display;
  display();
}
function leadership() {
  const t = summary.totals;
  const tiles = add(root, 'div', '', 'consoleTiles');
  tile(
    tiles,
    'Sales orders',
    fmt(t.orders),
    amount(t.gross) + ' gross sales',
    'all',
    'receipt-text',
    () => go('orders'),
  );
  tile(
    tiles,
    'Closed',
    pct(t.closed, t.orders),
    fmt(t.closed) + ' orders reconciled',
    'PAY',
    'circle-check',
    () => go('orders', { status: 'CLOSED' }),
  );
  tile(
    tiles,
    'Pending evidence',
    fmt(t.pending),
    amount(total(daily, 'pending_order_value')) + ' order value',
    'ASK',
    'history',
    () => go('orders', { status: 'PENDING' }),
  );
  tile(
    tiles,
    'Exceptions',
    fmt(t.exceptions),
    amount(total(daily, 'exception_order_value')) + ' order value',
    'HOLD',
    'triangle-alert',
    () => go('finance'),
  );
  const board = add(root, 'div', '', 'dashboard');
  const months = panel(board, 'Monthly close', 'Sales invoices', () => go('orders'));
  add(months, 'p', 'Select a month to inspect its orders at the snapshot date.');
  const row = add(months, 'div', '', 'monthRow monthLabels');
  for (const label of ['Month', 'Orders', 'Closed', 'Pending', 'Issues']) add(row, 'span', label);
  for (const month of new Set(daily.map((d) => d.business_date.slice(0, 7)))) {
    const days = daily.filter((x) => x.business_date.startsWith(month));
    const line = button(months, '', () => go('orders', { month }), 'monthRow');
    add(line, 'b', monthName(month));
    add(line, 'span', fmt(total(days, 'orders')));
    add(line, 'span', pct(total(days, 'closed'), total(days, 'orders')), 'good');
    add(line, 'span', fmt(total(days, 'pending')));
    add(line, 'span', fmt(total(days, 'exceptions')), 'error');
  }
  const issues = panel(board, 'What needs attention', 'All findings', () =>
    go('orders', { status: 'OPEN' }),
  );
  add(issues, 'p', 'Orders can have several findings. Select a reason to see the evidence.');
  const max = summary.reasons[0]?.orders || 1;
  for (const item of summary.reasons.slice(0, 6)) {
    const line = button(issues, '', () => go('orders', { reason: item.reason }), 'reasonRow');
    add(line, 'span', orderReasons[item.reason] || title(item.reason));
    const track = add(line, 'span', '', 'track');
    add(track, 'span', '').style.width = (100 * item.orders) / max + '%';
    add(line, 'b', fmt(item.orders));
  }
  const activity = add(root, 'div', '', 'dashboard activities');
  const bank = panel(activity, 'Bank reconciliation', 'Batches', () => go('settlements'));
  add(bank, 'h3', amount(t.matched_batch_net));
  add(bank, 'p', 'Matched net across ' + fmt(summary.statement_count) + ' bank statements');
  for (const b of summary.batches.filter((b) => b.result.startsWith('BANK_')))
    button(
      bank,
      fmt(b.batches) +
        ' · ' +
        resultLabels[b.result] +
        (b.difference ? ' · ' + amount(b.difference) : ''),
      () => go('settlements', { result: b.result }),
      'link',
    );
  const reviews = panel(activity, 'Finance sign-off', 'Review queue', () => go('finance'));
  add(
    reviews,
    'h3',
    finance.signed
      ? 'Signed by ' + finance.signed.reviewer
      : fmt(t.exceptions - finance.reviews.length) + ' awaiting review',
  );
  const n = finance.reviews.filter((x) => x.action === 'escalate').length;
  stack(reviews, [
    [finance.reviews.length - n, 'PAY', 'Confirmed'],
    [n, 'ASK', 'Escalated'],
    [t.exceptions - finance.reviews.length, 'pending', 'Unreviewed'],
  ]);
  add(reviews, 'p', fmt(finance.reviews.length - n) + ' confirmed · ' + fmt(n) + ' escalated');
  const usage = panel(activity, 'Processing & AI', 'Source files', source);
  add(usage, 'h3', '0 tokens · $0');
  add(usage, 'p', 'Local SQL checks used no model calls. The ZIP contains no AI billing history.');
  add(
    usage,
    'p',
    summary.checks_passed.length +
      ' checks passed · ' +
      fmt(total(summary.feeds, 'files')) +
      ' data files',
  );
  const card = add(root, 'div', '', 'card sheet');
  const top = add(card, 'div', '', 'flex toolbar');
  add(top, 'h2', 'Stores with the most exceptions');
  button(top, 'All ' + stores.size + ' stores', () => go('stores'), 'link', 'arrow-up-right');
  storeTable(
    card,
    [...summary.stores].sort((a, b) => b.exceptions - a.exceptions).slice(0, 6),
    true,
  );
  const channels = add(root, 'div', '', 'card sheet');
  const head = add(channels, 'div', '', 'flex toolbar');
  add(head, 'h2', 'Sales by channel');
  add(head, 'p', 'Select a channel or exception count to open the orders.');
  const body = tableBody(channels, [
    'Channel',
    'Orders',
    'Closed',
    'Pending',
    'Exceptions',
    'Order value',
  ]);
  for (const channel of new Set(summary.by_channel.map((x) => x.channel))) {
    const group = summary.by_channel.filter((x) => x.channel === channel);
    const count = (status) => group.find((x) => x.status === status)?.orders || 0;
    const tr = add(body, 'tr', '');
    tr.onclick = () => go('orders', { channel });
    linkCell(tr, channel, tr.onclick);
    cells(tr, fmt(total(group, 'orders')), pct(count('CLOSED'), total(group, 'orders')));
    linkCell(tr, fmt(count('PENDING')), () => go('orders', { channel, status: 'PENDING' }));
    linkCell(tr, fmt(count('EXCEPTION')), () => go('finance', { channel }));
    cells(tr, amount(total(group, 'due')));
  }
}
function source() {
  const box = modal('Lenskart source files');
  add(box, 'h2', summary.archive);
  add(
    box,
    'p',
    'The ZIP describes a synthetic sales and collections exercise. Names, invoice numbers and store codes come directly from its files.',
  );
  pair(box, 'ERP legal owner', owner());
  pair(box, 'Sales invoices', fmt(total(summary.owners, 'invoices')));
  pair(box, 'Store master', fmt(stores.size) + ' locations');
  pair(box, 'Evidence through', date(summary.snapshot));
  note(
    box,
    'How the records connect',
    'The order facility identifies the selling store. The order ID connects its invoice lines, payments and refunds. Settlement references connect collections to bank entries. One credit can cover many orders.',
  );
  add(
    box,
    'p',
    'COCO means company owned. FOFO means franchise owned. Web orders use the order facility from the sales feed. No reciprocal intercompany journals or reviewer sign-offs are supplied.',
  );
  disclosure(box, 'Archive SHA-256', summary.archive_sha256);
  disclosure(box, 'Reconciliation checks', summary.checks_passed);
  const body = tableBody(box, ['Feed', 'Files', 'Records'], 'feedTable');
  for (const feed of summary.feeds)
    cells(add(body, 'tr', ''), feed.feed, fmt(feed.files), fmt(feed.records));
}
function reviewStrip() {
  const strip = add(root, 'div', '', 'card cases');
  const info = add(strip, 'div', ''),
    n = finance.reviews.length,
    total = summary.totals.exceptions;
  add(info, 'h2', fmt(n) + ' of ' + fmt(total) + ' exceptions reviewed across all stores');
  const bar = add(info, 'progress', '');
  bar.max = total || 1;
  bar.value = n;
  add(
    info,
    'p',
    finance.signed
      ? 'Signed by ' + finance.signed.reviewer + ' · ' + finance.signed.recorded + ' UTC'
      : 'Confirm or escalate each discrepancy to sign off the list. Reviews are local and leave the sales and bank records unchanged.',
  );
  if (!finance.signed)
    button(
      strip,
      'Sign off list',
      () => reviewControls(modal('Sign off all exceptions'), null),
      'outline',
      'check',
    ).disabled = !total || n !== total;
}
function reviewControls(box, id) {
  if (id) {
    const record = reviewFor(id);
    if (record)
      add(
        box,
        'p',
        labels[record.action] + ' by ' + record.reviewer + ' · ' + record.recorded + ' UTC',
      );
  } else {
    const n = finance.reviews.filter((x) => x.action === 'escalate').length;
    pair(box, 'Escalated', fmt(n));
    pair(box, 'Confirmed', fmt(finance.reviews.length - n));
    add(box, 'p', 'Signing locks the whole exception list. Escalations remain open for follow-up.');
  }
  if (finance.signed) return add(box, 'p', 'List locked by ' + finance.signed.reviewer);
  const line = add(box, 'div', '', 'group controls');
  const name = field(line, 'Reviewer name', 'Reviewer name');
  name.value = reviewer;
  name.maxLength = 60;
  const feedback = add(box, 'p', '', 'error');
  async function submit(action) {
    reviewer = name.value.trim();
    if (!reviewer) {
      feedback.textContent = 'Enter a reviewer name.';
      return;
    }
    const buttons = line.querySelectorAll('button');
    buttons.forEach((b) => (b.disabled = true));
    try {
      finance = await api('reviews', { invoice_id: id, action, reviewer });
      if (line.isConnected) get('modal').close();
      render(false);
    } catch (e) {
      feedback.textContent = e.message;
      buttons.forEach((b) => (b.disabled = false));
    }
  }
  if (id) {
    button(line, 'Escalate', () => submit('escalate'), 'outline');
    button(line, 'Confirm finding', () => submit('confirm'), 'primary');
  } else button(line, 'Sign and lock list', () => submit('sign'), 'primary');
}

function scopedStore(s) {
  const strip = add(root, 'div', '', 'card cases');
  const text = add(strip, 'div', '');
  add(text, 'h2', s.store_name);
  add(text, 'p', [s.store, s.city, s.region, 'Franchise ID ' + s.franchise_id].join(' · '));
  const links = add(strip, 'div', '', 'group');
  button(links, fmt(s.orders) + ' orders', () => go('orders', { store: s.store }), 'outline');
  button(
    links,
    fmt(s.pending) + ' pending',
    () => go('orders', { store: s.store, status: 'PENDING' }),
    'outline',
  );
  button(
    links,
    fmt(s.exceptions) + ' exceptions',
    () => go('finance', { store: s.store }),
    'outline',
  );
  button(links, 'Store matrix', () => go('stores'), 'link', 'store');
}
function renderOrder(body, o) {
  const tr = add(body, 'tr', '');
  tr.onclick = () => orderDialog(o.order_id);
  const cell = add(tr, 'td', '');
  button(cell, o.order_id, null);
  for (const invoice of o.invoices?.split(';') || []) add(cell, 'small', invoice);
  storeLink(tr, o.store);
  cells(tr, date(o.business_date), o.channel, amount(o.due));
  statusBadge(add(tr, 'td', ''), o.status);
  const finding = add(tr, 'td', findings(o) || title(o.evidence_type));
  finding.title = finding.textContent;
  if (o.status === 'EXCEPTION') add(finding, 'small', reviewLabel(o.order_id));
  add(tr, 'td', '').append(icon('chevron-right'));
}
function renderBatch(body, b) {
  const tr = add(body, 'tr', '');
  tr.onclick = () => go('orders', { batch: b.batch });
  const cell = add(tr, 'td', '');
  button(cell, b.batch, null).title = b.batch;
  add(cell, 'small', storeName(b.provider));
  cells(
    tr,
    fmt(b.orders),
    amount(b.expected_net),
    amount(b.bank_net),
    amount(b.difference),
    date(b.bank_date),
  );
  statusBadge(add(tr, 'td', ''), b.result);
  add(tr, 'td', '').append(icon('chevron-right'));
}
function settlementSummary() {
  const grid = add(root, 'div', '', 'consoleTiles');
  for (const b of summary.batches) {
    const t = tile(
      grid,
      resultLabels[b.result],
      fmt(b.batches),
      b.result === 'BANK_MISSING'
        ? amount(b.expected_net) + ' expected'
        : b.result === 'BANK_DIFFERENCE'
          ? amount(b.difference) + ' across all batches'
          : b.result === 'NET_ZERO'
            ? 'No bank credit needed'
            : amount(b.bank_net) + ' net',
      { BANK_DIFFERENCE: 'HOLD', BANK_MISSING: 'ASK', MATCHED: 'PAY' }[b.result] || 'all',
      'landmark',
      () => go('settlements', { result: params.result === b.result ? '' : b.result }),
    );
    t.classList.toggle('filtered', params.result === b.result);
  }
}
async function queue(ticket) {
  const banking = route === 'settlements',
    review = route === 'finance';
  if (banking) settlementSummary();
  if (stores.has(params.store)) scopedStore(stores.get(params.store));
  if (review) reviewStrip();
  if (!banking && params.batch) {
    const batch = (await api('orders?view=settlements&batch=' + encodeURIComponent(params.batch)))
      .items[0];
    if (ticket !== version) return;
    if (batch) {
      const card = add(root, 'div', '', 'card cases');
      const info = add(card, 'div', '');
      add(info, 'h2', batch.batch + ' · ' + resultLabels[batch.result]);
      add(
        info,
        'p',
        amount(batch.expected_net) +
          ' expected · ' +
          amount(batch.bank_net) +
          ' at bank · ' +
          amount(batch.difference) +
          ' difference across ' +
          fmt(batch.orders) +
          ' orders',
      );
      add(info, 'small', batch.bank_sources || 'No bank entry');
      button(
        card,
        'Provider batches',
        () => go('settlements', { provider: batch.provider }),
        'link',
        'landmark',
      );
    }
  }
  const { card, count, filters } = toolsCard(
    banking ? 'Batches' : review ? 'Exceptions' : 'Orders',
  );
  if (banking) {
    selectFilter(
      filters,
      'Provider',
      {
        '': 'All providers',
        ...Object.fromEntries(summary.providers.map((p) => [p.provider, storeName(p.provider)])),
      },
      'provider',
    );
    selectFilter(filters, 'Bank result', { '': 'All results', ...resultLabels }, 'result');
  } else {
    selectFilter(
      filters,
      'Store',
      {
        '': 'All stores',
        ...Object.fromEntries(summary.stores.map((s) => [s.store, s.store_name + ' · ' + s.store])),
      },
      'store',
    );
    if (review) selectFilter(filters, 'Review state', { '': 'All reviews', ...labels }, 'review');
    else
      selectFilter(
        filters,
        'Order status',
        {
          '': 'All statuses',
          OPEN: 'Pending or exception',
          CLOSED: 'Closed',
          PENDING: 'Pending',
          EXCEPTION: 'Exception',
        },
        'status',
      );
    selectFilter(
      filters,
      'Sale month',
      {
        '': 'All months',
        ...Object.fromEntries(
          daily.map((d) => [d.business_date.slice(0, 7), monthName(d.business_date.slice(0, 7))]),
        ),
      },
      'month',
    );
    selectFilter(
      filters,
      'Sale date',
      {
        '': 'All sale dates',
        ...Object.fromEntries(
          daily
            .filter((d) => !params.month || d.business_date.startsWith(params.month))
            .map((d) => [d.business_date, date(d.business_date)]),
        ),
      },
      'business_date',
    );
    selectFilter(
      filters,
      'Sales channel',
      listOptions(
        summary.by_channel.map((x) => x.channel),
        'All channels',
      ),
      'channel',
    );
    selectFilter(
      filters,
      'Finding',
      {
        '': 'All findings',
        ...Object.fromEntries(
          summary.reasons.map((x) => [x.reason, orderReasons[x.reason] || title(x.reason)]),
        ),
      },
      'reason',
    );
    selectFilter(
      filters,
      'Evidence',
      {
        '': 'All evidence',
        ...Object.fromEntries(
          summary.by_evidence.map((x) => [x.evidence_type, title(x.evidence_type)]),
        ),
      },
      'evidence_type',
    );
  }
  button(filters, 'Reset', () => go(route), 'outline', 'x');
  const headers = banking
    ? [
        'Batch / provider',
        'Orders',
        'Expected net',
        'Bank net',
        'Difference',
        'Bank date',
        'Result',
        '',
      ]
    : [
        'Order / invoice',
        'Store',
        'Sale date',
        'Channel',
        'Due',
        'Close',
        'Finding / evidence',
        '',
      ];
  const body = tableBody(card, headers);
  const bottom = add(card, 'div', '', 'flex footline');
  const hint = add(bottom, 'span', 'Loading…');
  const pages = add(bottom, 'div', '', 'group');
  const args = new URLSearchParams(params);
  if (banking) args.set('view', 'settlements');
  if (review) args.set('status', 'EXCEPTION');
  const data = await api('orders?' + args);
  if (ticket !== version) return;
  count.textContent = fmt(data.total);
  if (!data.items.length)
    add(
      add(body, 'tr', ''),
      'td',
      'No matches. Reset filters or check the full reference.',
    ).colSpan = headers.length;
  for (const row of data.items) (banking ? renderBatch : renderOrder)(body, row);
  const page = Number(params.page || 0);
  hint.textContent = banking
    ? 'Open a batch to see all orders behind that bank entry.'
    : 'Open an order to trace its invoice, payment and settlement evidence.';
  pageButtons(pages, page, Math.ceil(data.total / data.size), (n) =>
    go(route, { ...params, page: n }),
  );
}
async function orderDialog(id) {
  const box = modal('Order ' + id);
  const section = add(box, 'div', 'Loading…');
  try {
    const d = await api('orders?detail=' + encodeURIComponent(id));
    if (!section.isConnected) return;
    const o = d.order;
    section.replaceChildren();
    const header = add(section, 'div', '', 'flex');
    button(header, storeName(o.store), () => go('orders', { store: o.store }), 'link', 'store');
    statusBadge(header, o.status);
    add(
      section,
      'p',
      [date(o.business_date), o.store, o.channel, title(o.evidence_type)].join(' · '),
    );
    if (findings(o)) note(section, findings(o), '', statusTone[o.status]);
    const trail = add(section, 'div', '', 'trail');
    const sales = add(trail, 'section', '');
    add(sales, 'h3', '1. ERP sales invoice');
    for (const invoice of o.invoices.split(';')) {
      const lines = d.lines.filter((x) => x.invoice_no === invoice);
      add(sales, 'p', invoice + ' · ' + lines[0].remark + ' · ' + lines[0].company);
      for (const line of lines)
        pair(sales, line.product_name + ' · ' + line.brand, amount(line.gross));
    }
    pair(sales, 'Shipping / store credit', amount(o.shipping) + ' / ' + amount(o.store_credit));
    comparison(
      sales,
      ['Invoice amount due', amount(o.due)],
      ['Order system total', amount(o.oms_total)],
    );
    pair(
      sales,
      'Net sales / verified cost',
      amount(o.revenue) +
        ' / ' +
        (o.verified_cost == null ? 'Unverified' : amount(o.verified_cost)),
    );
    add(sales, 'small', d.lines.find((line) => line.remark === 'Sale')?.evidence || '');
    const payment = add(trail, 'section', '');
    add(payment, 'h3', '2. Payments & refunds');
    pair(payment, 'Recorded payment', amount(o.paid));
    for (const leg of d.legs) {
      add(payment, 'h3', storeName(leg.provider) + ' · ' + title(leg.leg));
      comparison(
        payment,
        ['Expected', amount(leg.expected_amount)],
        ['Observed', amount(leg.observed_amount)],
      );
      if (leg.expected_amount != null && leg.observed_amount != null)
        pair(payment, 'Observed less expected', amount(leg.observed_amount - leg.expected_amount));
      pair(payment, 'Reported net', amount(leg.net));
      add(payment, 'small', leg.evidence || 'Evidence pending');
    }
    for (const r of d.refunds) {
      pair(
        payment,
        r.refund_event_type ? title(r.refund_event_type) : 'Refund pending',
        amount(r.requested),
      );
      if (findings(r)) add(payment, 'p', findings(r));
    }
    for (const insurance of d.insurance) {
      pair(payment, insurance.vendor + ' · terms estimate', amount(insurance.terms_estimate));
      add(payment, 'small', insurance.policy_source || insurance.evidence);
    }
    for (const w of d.wallet_checks) {
      for (const k of [
        'jit',
        'bulk_debit',
        'collection',
        'reimbursement',
        'customer_return',
        'margin_estimate',
      ])
        if (w[k] != null) pair(payment, title(k), amount(w[k]));
    }
    const bank = add(trail, 'section', '');
    add(bank, 'h3', '3. Settlement & bank');
    if (!d.settlements.length)
      add(
        bank,
        'p',
        {
          INTERNAL_BULK: 'Internal bulk order. No external payment expected.',
          FRANCHISE_WALLET: 'Franchise wallet settlement. See the wallet records below.',
          RTO: 'Returned to origin.',
          ZERO_VALUE: 'Zero-value sale.',
        }[o.evidence_type] || 'No settlement batch linked.',
      );
    for (const b of d.settlements) {
      button(
        bank,
        b.batch + ' · ' + fmt(b.orders) + ' orders',
        () => go('orders', { batch: b.batch }),
        'link',
        'landmark',
      );
      statusBadge(bank, b.result);
      comparison(
        bank,
        ['Expected batch net', amount(b.expected_net)],
        ['Bank entry', amount(b.bank_net)],
      );
      pair(bank, 'Batch difference', amount(b.difference));
      if (b.orders > 1)
        add(
          bank,
          'p',
          'This amount covers the shared batch. A difference cannot be assigned to this order alone.',
        );
      add(bank, 'small', b.bank_sources || 'No bank entry');
    }
    if (o.status === 'EXCEPTION') {
      const review = add(trail, 'section', '');
      add(review, 'h3', '4. Finance review');
      add(review, 'p', 'Local acknowledgement only. The order remains an exception.');
      reviewControls(review, id);
      button(
        review,
        'Store exception queue',
        () => go('finance', { store: o.store }),
        'link',
        'clipboard-list',
      );
    }
    disclosure(section, 'Source records · amounts in paise', d);
  } catch (e) {
    section.textContent = e.message;
  }
}
async function render(scroll = true) {
  const ticket = ++version;
  if (get('modal').open) get('modal').close();
  const [key, query] = location.hash.slice(1).split('?');
  route = Object.hasOwn(headings, key)
    ? key
    : key === 'close'
      ? 'stores'
      : key === 'review'
        ? 'orders'
        : 'leadership';
  params = Object.fromEntries(new URLSearchParams(query));
  if (key !== route || params.company) params = {};
  for (const b of document.querySelectorAll('nav button'))
    b.setAttribute('aria-current', b.dataset.page === route ? 'page' : 'false');
  get('heading').textContent = headings[route];
  document.title = headings[route] + ' · Day Zero';
  get('term').value = params.search || '';
  get('subtitle').textContent = {
    leadership:
      owner() +
      ' · ' +
      fmt(stores.size) +
      ' stores · ' +
      date(summary.totals.first_sale) +
      ' – ' +
      date(summary.totals.last_sale) +
      ' · Evidence through ' +
      date(summary.snapshot),
    stores:
      owner() +
      ' is the ERP legal owner. Select a selling store to see its invoices, or a count to open the corresponding queue.',
    orders: 'ERP sales and returns linked to payments and bank evidence · ' + owner(),
    settlements: 'One row per settlement batch. The same bank credit can cover multiple orders.',
    finance: 'Review order discrepancies and sign off the full exception list · ' + owner(),
  }[route];
  root.replaceChildren();
  if (scroll) window.scrollTo(0, 0);
  try {
    if (route === 'leadership') leadership();
    else if (route === 'stores') storeMatrix();
    else await queue(ticket);
  } catch (e) {
    if (ticket === version) note(root, 'Could not load records', e.message, 'HOLD');
  }
}
async function start() {
  const snapshot = await api('orders/summary');
  summary = snapshot.summary;
  daily = snapshot.daily;
  stores = new Map(summary.stores.map((s) => [s.store, s]));
  batchHead = summary.archive_sha256;
  finance = await api('finance');
  if (finance.head !== batchHead) throw Error('The sales snapshot changed. Reload this page.');
  for (const b of document.querySelectorAll('nav button'))
    b.onclick = () => {
      const target = b.dataset.page;
      go(
        target,
        params.store && ['finance', 'orders'].includes(target) ? { store: params.store } : {},
      );
    };
  get('lookup').onsubmit = (e) => {
    e.preventDefault();
    go('orders', { search: get('term').value.trim().toUpperCase() });
  };
  get('source').onclick = source;
  window.addEventListener('hashchange', () => render());
  window.addEventListener('focus', async () => {
    if (get('modal').open) return;
    try {
      const state = await api('finance');
      if (state.head === batchHead && JSON.stringify(state) !== JSON.stringify(finance)) {
        finance = state;
        render(false);
      }
    } catch {
      /* Keep the loaded snapshot visible while the server reconnects. */
    }
  });
  render();
}
start().catch((e) => (root.textContent = e.message));
