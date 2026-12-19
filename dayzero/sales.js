// All totals and drill-downs in this workspace come from one published ZIP snapshot.
const get = (id) => document.getElementById('sales-' + id) || document.getElementById(id);
const root = get('workspace');
const title = (value) =>
  value ? value[0].toUpperCase() + value.slice(1).toLowerCase().replaceAll('_', ' ') : '—';
const pct = (n, d) => (d ? ((100 * n) / d).toFixed(2) + '%' : '—');
const total = (rows, key) => rows.reduce((n, row) => n + (row[key] || 0), 0);
const monthName = (month) =>
  new Date(month + '-01T00:00:00').toLocaleString('en-GB', { month: 'short', year: 'numeric' });
const resultLabels = {
  BANK_DIFFERENCE: 'Bank difference',
  BANK_MISSING: 'Bank entry missing',
  UNALLOCATED_BANK: 'Unallocated bank entry',
  AMBIGUOUS_BANK: 'Multiple bank entries',
  BATCH_INCOMPLETE: 'Incomplete batch',
  MATCHED: 'Matched',
  NET_ZERO: 'Net zero',
};
const headings = {
  leadership: 'Close overview',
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
  route,
  params,
  version = 0;
const storeName = (code) => stores.get(code)?.store_name || code;
const reviewFor = (id) => finance.reviews.find((r) => r.invoice_id === id);
const reviewLabel = (id) =>
  labels[reviewFor(id)?.action || 'open'] +
  (openDisputes(finance, id).size ? ' · FP reported' : '');
const owner = () => summary.owners.map((x) => x.legal_owner).join(', ');
function modal(heading) {
  detachGuide();
  get('modal').classList.remove('bill');
  get('modalTitle').textContent = heading;
  get('content').replaceChildren();
  get('modal').showModal();
  get('modal').scrollTop = 0;
  return get('content');
}
let lastOrderPage;
function rememberSales(replace = false) {
  const query = new URLSearchParams(params);
  const hash = '#' + route + (query.size ? '?' + query : '');
  if (route !== 'leadership') {
    lastOrderPage = { route, params: { ...params } };
    remember('orders/' + batchHead, hash);
  }
  if (location.hash !== hash) history[replace ? 'replaceState' : 'pushState'](null, '', hash);
}
function leave() {
  ++version;
  graph = null;
  assistantOrder = null;
  detachGuide();
  document.body.classList.remove('expanded');
  root.replaceChildren();
}
function resume() {
  if (!lastOrderPage) {
    const saved = remember('orders/' + batchHead) || '#orders';
    const [page, query] = saved.slice(1).split('?');
    if (orderPages.includes(page))
      lastOrderPage = { route: page, params: Object.fromEntries(new URLSearchParams(query)) };
  }
  return open(lastOrderPage?.route || 'orders', lastOrderPage?.params);
}
function go(page, filters = {}) {
  return open(page, filters);
}
function open(page, filters = {}, restore = false) {
  if (view !== 'sales') leaveTrace();
  view = 'sales';
  route = page;
  params = Object.fromEntries(Object.entries(filters).filter(([, v]) => v != null && v !== ''));
  if (page !== 'leadership' || !restore) rememberSales(restore);
  setWorkspace(page === 'leadership' ? 'overview' : 'orders');
  return render();
}
function selectFilter(box, label, options, key) {
  const sel = choice(box, label, options, params[key] || '');
  sel.onchange = () =>
    go(route, {
      ...params,
      [key]: sel.value,
      selected: '',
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
  search.value = params.store || '';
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
  procurementOverview(root);
  const section = add(root, 'div', '', 'flex orderSummary');
  add(section, 'h2', 'Order close · ' + owner()).prepend(icon('landmark'));
  button(section, 'Review orders', resume, 'link', 'arrow-right');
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
  sampleCard(root, summary.source_sample, (id) => go('orders', { search: id }));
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
  usage.id = 'sales-usage';
  displayUsage(usage);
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
  if (summary.snapshot === '2027-01-01')
    note(box, 'Historical replay', 'This view uses source event dates and cash export timestamps. Actual file arrival times are unavailable for most feeds. The file counts below describe the full archive.');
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
  const supported = ['store', 'reason', 'page', 'review', 'selected', 'from'];
  if (
    Object.keys(params).every((k) => supported.includes(k)) &&
    (!params.review || params.review === 'open')
  )
    confirmGroups(
      strip,
      finance,
      (m, g) =>
        (!params.store || params.store === m.scope) &&
        (!params.reason || params.reason === g.reason),
      (key) => orderReasons[key] || title(key),
      (updated) => {
        Object.assign(finance, updated);
        render(false);
      },
      'orders/reviews',
    );
  if (!finance.signed && finance.identity === 'reviewer')
    add(strip, 'small', 'Controller signs after review');
  else if (!finance.signed)
    button(
      strip,
      'Sign off list',
      () => reviewControls(modal('Sign off all exceptions'), null),
      'outline',
      'check',
    ).disabled = !total || n !== total;
}
function reviewControls(box, id, codes = []) {
  if (id) {
    feedbackControls(box, finance, id, codes, (code) => orderReasons[code] || title(code), submit);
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
  if (id && finance.identity === 'controller')
    return add(box, 'p', 'The reviewer records dispositions. The controller signs the complete list.');
  const line = add(box, 'div', '', 'group controls');
  const name = field(line, 'Reviewer name', 'Reviewer name');
  name.value = finance.identity || reviewer;
  name.readOnly = !!finance.identity;
  name.maxLength = 60;
  const feedback = add(box, 'p', '', 'error');
  async function submit(action, fields = {}) {
    reviewer = name.value.trim();
    if (!reviewer) {
      feedback.textContent = 'Enter a reviewer name.';
      name.focus();
      return;
    }
    const buttons = box.querySelectorAll('button');
    buttons.forEach((b) => (b.disabled = true));
    try {
      await api('orders/reviews', { invoice_id: id, action, reviewer, ...fields }, batchHead);
      finance = await api('orders/finance');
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
  tr.dataset.order = o.order_id;
  tr.onclick = () => selectOrder(graph.data.items.indexOf(o), true, true);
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
  tr.onclick = () => {
    if (b.orders) return go('orders', { batch: b.batch, from: params.from });
    const box = modal('Unallocated bank entry');
    pair(box, 'Bank reference', b.batch);
    pair(box, 'Bank date', date(b.bank_date));
    pair(box, 'Net credit', amount(b.bank_net));
    add(box, 'p', 'No corresponding settlement report is available at this cutoff. Keep this amount unallocated.');
    add(box, 'small', b.bank_sources);
  };
  const cell = add(tr, 'td', '');
  button(cell, b.batch, null).title = b.batch;
  add(cell, 'small', storeName(b.provider) || 'No linked settlement');
  cells(
    tr,
    fmt(b.orders || 0),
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
  if (banking && params.accrual === 'draft') {
    const draft = add(root, 'section', '', 'card cases');
    const copy = add(draft, 'div', '');
    add(copy, 'h2', 'Draft accruals · ' + amount(summary.accruals.net) + ' net awaiting bank evidence');
    add(copy, 'p', 'Each row is one fully supported net settlement. Open a batch for its orders and proposed entry. No amounts have been posted.');
    const actions = add(draft, 'div', '', 'group');
    const download = button(actions, 'Download all drafts', async () => {
      download.disabled = true;
      try {
        const journal = await api('orders?view=drafts');
        const file = new Blob([JSON.stringify(journal, null, 2)], { type: 'application/json' });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(file);
        a.download = 'draft-accruals-' + journal.as_of + '.json';
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 10000);
      } catch (error) {
        add(copy, 'p', error.message, 'error');
      } finally {
        download.disabled = false;
      }
    }, 'outline');
    button(actions, 'All settlements', () => go('settlements'), 'outline');
  }

  if (review && (params.store || params.channel)) {
    button(root, 'All finance exceptions', () => go('finance'), 'link', 'clipboard-list');
  }
  if (banking && params.batch)
    button(root, 'All settlements', () => go('settlements'), 'link', 'landmark');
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
          fmt(batch.orders || 0) +
          ' orders',
      );
      add(info, 'small', batch.bank_sources || 'No bank entry');
      if (batch.debit_account) {
        add(info, 'p', 'Draft only · Debit ' + title(batch.debit_account) + ' / Credit ' +
          title(batch.credit_account) + ' · ' + amount(Math.abs(batch.expected_net)));
      }
      button(
        card,
        'Provider batches',
        () => go('settlements', { provider: batch.provider }),
        'link',
        'landmark',
      );
    }
  }
  const trends = route === 'orders' ? add(root, 'div', '') : null;
  const slot = !banking ? add(root, 'div', 'Loading relationship map…') : null;
  const { card, count, filters } = toolsCard(
    banking ? 'Batches' : review ? 'Exceptions' : 'Orders',
  );
  if (banking) {
    selectFilter(
      filters,
      'Provider',
      {
        '': 'All providers',
        ...Object.fromEntries(summary.providers.filter((p) => p.provider).map((p) => [p.provider, storeName(p.provider)])),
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
  args.delete('selected');
  args.delete('from');
  if (banking) args.set('view', 'settlements');
  if (review) args.set('status', 'EXCEPTION');
  const scope = new URLSearchParams(args);
  scope.delete('status');
  scope.delete('page');
  const [data, series] = await Promise.all([
    api('orders?' + args),
    trends && scope.size ? api('orders?view=trend&' + scope) : daily,
  ]);
  if (ticket !== version) return;
  count.textContent = fmt(data.total);
  if (!data.items.length)
    add(
      add(body, 'tr', ''),
      'td',
      'No matches. Reset filters or check the full reference.',
    ).colSpan = headers.length;
  for (const row of data.items) (banking ? renderBatch : renderOrder)(body, row);
  if (trends) metrics(trends, series);
  if (slot) {
    if (data.items.length) await mountExplorer(slot, data);
    else slot.remove();
    if (ticket !== version) return;
  }
  const page = Number(params.page || 0);
  hint.textContent = banking
    ? 'Open a batch to see all orders behind that bank entry.'
    : 'Open an order to trace its invoice, payment and settlement evidence.';
  pageButtons(pages, page, Math.ceil(data.total / data.size), (n) =>
    go(route, { ...params, selected: '', page: n }),
  );
}
function evidence(section, d) {
  const o = d.order;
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
    amount(o.revenue) + ' / ' + (o.verified_cost == null ? 'Unverified' : amount(o.verified_cost)),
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
  disclosure(section, 'Source records · amounts in paise', d);
}
function financeActions(review, o) {
  const id = o.order_id;
  add(review, 'h3', '4. Finance review');
  add(review, 'p', 'Local acknowledgement only. The order remains an exception.');
  reviewControls(review, id, o.errors.split('|'));
  button(
    review,
    'Store exception queue',
    () => go('finance', { store: o.store }),
    'link',
    'clipboard-list',
  );
  button(review, 'All exceptions & sign-off', () => go('finance'), 'link', 'shield-check');
}
async function render(scroll = true) {
  if (view !== 'sales') return;
  const ticket = ++version;
  graph = null;
  assistantOrder = null;
  document.body.classList.remove('expanded');
  detachGuide();
  if (get('modal').open) get('modal').close();
  for (const b of document.querySelectorAll('#salesNav button'))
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
    if (params.from && /^\d+$/.test(params.from))
      button(
        root,
        'Back to order ' + params.from,
        () => go('orders', { search: params.from }),
        'link',
        'receipt-text',
      );
    if (params.search)
      button(
        root,
        route === 'finance' ? 'Clear order filter' : 'Clear search',
        () => go(route, { ...params, selected: '', page: '', search: '' }),
        'link',
        'x',
      );
    if (route === 'leadership') leadership();
    else if (route === 'stores') storeMatrix();
    else await queue(ticket);
    if (version === ticket && !get('conversation').hidden) suggest();
  } catch (e) {
    if (ticket === version) note(root, 'Could not load records', e.message, 'HOLD');
  }
}
function renderCutoff(views) {
  const bar = get('cutoffBar');
  if (!views || views.length < 2) return;
  const first = summary.snapshot === '2027-01-01';
  const line = add(bar, 'div', '', 'cutoffSwitch');
  add(line, 'strong', 'Sales evidence');
  for (const [value, text] of [['2027-01-01', 'Day one · 1 Jan'], ['', 'Snapshot · 31 Jan']]) {
    const b = button(line, text, () => changeCutoff(value));
    b.setAttribute('aria-pressed', String(Boolean(value) === first));
    if (Boolean(value) === first) b.disabled = true;
  }
  const copy = add(bar, 'div', '', 'cutoffCopy');
  if (first) {
    const q = summary.quarter;
    add(copy, 'b', 'Oct–Dec · ' + fmt(q.closed) + ' of ' + fmt(q.orders) + ' closed');
    add(copy, 'small', 'Uses dated events and available export dates. Later evidence is excluded.');
    button(bar, fmt(summary.accruals.batches) + ' draft accruals',
      () => go('settlements', { accrual: 'draft' }), 'outline', 'arrow-right');
  } else {
    const q = summary.quarter;
    add(copy, 'b', 'Oct–Dec · ' + fmt(q.closed) + ' of ' + fmt(q.orders) + ' closed');
    add(copy, 'small', 'Select Day one to see what the dated records supported on 1 January 2027.');
  }
}
async function start() {
  const snapshot = await api('orders/summary');
  summary = snapshot.summary;
  daily = snapshot.daily;
  stores = new Map(summary.stores.map((s) => [s.store, s]));
  salesDigest = summary.archive_sha256;
  batchHead = summary.review_head || salesDigest;
  renderCutoff(snapshot.views);
  finance = await api('orders/finance');
  orderData = snapshot;
  if (finance.head !== batchHead) throw Error('The sales snapshot changed. Reload this page.');
  for (const b of document.querySelectorAll('#salesNav button'))
    b.onclick = () => {
      const target = b.dataset.page;
      const d = graph?.detail;
      if (target === 'orders' && route === 'finance' && d)
        return go('orders', { search: d.order.order_id });
      if (target === 'orders' && route === 'settlements' && params.batch)
        return go('orders', { batch: params.batch, from: params.from });
      if (target === 'settlements' && d?.settlements.length === 1)
        return go(target, { batch: d.settlements[0].batch, from: d.order.order_id });
      if (target === 'finance' && route === 'orders' && d?.order.status === 'EXCEPTION')
        return go(target, { search: d.order.order_id });
      go(
        target,
        params.store && ['finance', 'orders'].includes(target) ? { store: params.store } : {},
      );
    };
  get('lookup').onsubmit = (e) => {
    e.preventDefault();
    const term = get('term').value.trim();
    const match = resolveQuery(term, company);
    if (match.matches || /^(?:bill|pr|po|grn|v)-/i.test(term)) return ask(term, true);
    go('orders', { search: term.toUpperCase() });
  };
  get('source').onclick = source;
  get('modal').addEventListener('close', () => {
    if (!get('modal').open) detachGuide();
  });
  window.addEventListener('focus', async () => {
    if (get('modal').open || view !== 'sales') return;
    try {
      const state = await api('orders/finance');
      if (state.head === batchHead && JSON.stringify(state) !== JSON.stringify(finance)) {
        finance = state;
        render(false);
      }
    } catch {
      /* Keep the loaded snapshot visible while the server reconnects. */
    }
  });
}
