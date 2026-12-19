function drawOrderMap(hub, left, right, inspect) {
  drawMap(hub, left, right, inspect, get('map'), get, renderMap);
}
// The graph is a projection of the same order detail used by the evidence and review panels.
Object.assign(types, {
  store: ['Store', 'store', '#396ede', '#eaf2ff'],
  order: ['Sales order', 'clipboard-list', '#6958dc', '#eeebff'],
  payment: ['Payment', 'receipt-text', '#0c9c80', '#e0f8f2'],
  bank: ['Settlement', 'landmark', '#4867bc', '#e4efff'],
  refund: ['Refund', 'history', '#cb800b', '#fff1d8'],
});
let graph,
  mapSequence = 0;

function metrics(box, rows) {
  box.id = 'sales-metrics';
  for (const [key, status, label, symbol] of [
    ['orders', '', 'All orders', 'files'],
    ['closed', 'CLOSED', 'Closed', 'circle-check'],
    ['pending', 'PENDING', 'Pending evidence', 'history'],
    ['exceptions', 'EXCEPTION', 'Exceptions', 'shield-alert'],
  ]) {
    const b = button(
      box,
      '',
      () => go('orders', { ...params, selected: '', page: '', status }),
      'card metric ' + (statusTone[status] || 'all'),
    );
    b.classList.toggle('filtered', (params.status || '') === status);
    const group = add(b, 'div', '', 'group');
    add(group, 'span', '', 'badge').append(icon(symbol));
    add(group, 'span', label);
    add(b, 'b', fmt(total(rows, key)));
    // Keep weeks aligned across the four series, including weeks with no matching sales.
    const first = Date.parse(rows[0]?.business_date);
    if (rows.length < 2) continue;
    const weeks = Array(
      1 + Math.floor((Date.parse(rows.at(-1).business_date) - first) / 604800000),
    ).fill(0);
    for (const r of rows)
      weeks[Math.floor((Date.parse(r.business_date) - first) / 604800000)] += r[key];
    const chart = svg(b, 'svg', {
      viewBox: '0 0 114 38',
      class: 'spark',
      'aria-label': 'Orders by week',
    });
    const gap = 114 / weeks.length,
      max = Math.max(1, ...weeks);
    weeks.forEach((n, i) => {
      const h = Math.max(1, (36 * n) / max);
      const bar = svg(chart, 'rect', {
        x: i * gap,
        y: 37 - h,
        width: Math.min(9, gap * 0.7),
        height: h,
        rx: 1.2,
        fill: 'currentColor',
        opacity: n ? 0.4 + (0.6 * h) / 36 : 0.1,
      });
      svg(
        bar,
        'title',
        {},
        'Week of ' +
          date(new Date(first + i * 604800000).toISOString().slice(0, 10)) +
          ' · ' +
          fmt(n) +
          ' ' +
          label.toLowerCase(),
      );
    });
  }
}

function mountExplorer(slot, data) {
  slot.replaceWith(get('graphTemplate').content.cloneNode(true));
  for (const el of get('explorer').querySelectorAll('[data-icon]'))
    el.prepend(icon(el.dataset.icon));
  graph = { data, index: 0, detail: null };
  get('scope').onchange = () => {
    graph.networkPage = 0;
    renderMap();
  };
  get('expand').onclick = () => expandMap(!document.body.classList.contains('expanded'));
  const index =
    params.selected === 'last'
      ? data.items.length - 1
      : data.items.findIndex((r) => r.order_id === params.selected);
  return selectOrder(Math.max(0, index), false);
}
function expandMap(open) {
  document.body.classList.toggle('expanded', open);
  const b = get('expand');
  b.title = open ? 'Collapse map' : 'Expand map';
  b.setAttribute('aria-label', b.title);
  b.replaceChildren(icon(open ? 'minimize' : 'maximize'));
  renderMap();
}
document.addEventListener('keydown', (e) => {
  if (
    graph &&
    e.key === 'Escape' &&
    !get('modal').open &&
    document.body.classList.contains('expanded')
  )
    expandMap(false);
});
window.addEventListener('resize', () => {
  if (!graph?.detail) return;
  const narrow = get('map').clientWidth < 560;
  if (graph.narrow !== narrow) renderMap();
});

async function selectOrder(index, remember = true, trace = false) {
  const state = graph;
  const { items, size, total } = state.data;
  const page = Number(params.page || 0);
  if (index < 0 || index >= items.length)
    return go(route, {
      ...params,
      page: page + (index < 0 ? -1 : 1),
      selected: index < 0 ? 'last' : '',
    });
  const id = items[index].order_id;
  if (remember || params.selected === 'last') {
    params.selected = id;
    rememberSales(true);
  }
  assistantOrder = null;
  state.index = index;
  state.networkPage = 0;
  state.detail = null;
  const ticket = ++mapSequence;
  for (const tr of root.querySelectorAll('[data-order]'))
    tr.classList.toggle('selected', tr.dataset.order === id);
  get('prev').disabled = page === 0 && index === 0;
  get('next').disabled = page * size + index + 1 >= total;
  get('prev').onclick = () => selectOrder(index - 1);
  get('next').onclick = () => selectOrder(index + 1);
  get('detailHeading').textContent = 'Order ' + fmt(page * size + index + 1) + ' of ' + fmt(total);
  get('detail').textContent = 'Loading ' + id + '…';
  get('map').replaceChildren();
  get('paging').replaceChildren();
  const scope = get('scope');
  scope.disabled = true;
  scope.length = 2;
  scope.value = 'invoice';
  try {
    const d = await api('orders?detail=' + encodeURIComponent(id));
    if (graph !== state || ticket !== mapSequence) return;
    state.detail = d;
    d.settlements.forEach((b, i) =>
      scope.add(
        new Option(
          d.settlements.length === 1 ? 'Batch network' : storeName(b.provider) + ' · ' + (i + 1),
          String(i),
        ),
      ),
    );
    scope.disabled = false;
    renderMap();
    if (trace) orderDialog(d);
  } catch (e) {
    if (state === graph && ticket === mapSequence) get('detail').textContent = e.message;
  }
}

function batchLinks(box, b, id) {
  button(
    box,
    fmt(b.orders) + ' orders in batch',
    () => go('orders', { batch: b.batch, from: id }),
    'link',
    'git-fork',
  );
  button(
    box,
    'Bank settlement',
    () => go('settlements', { batch: b.batch, from: id }),
    'link',
    'landmark',
  );
}
function orderPanel(d, topic = 'order') {
  const o = d.order,
    box = get('detail');
  box.replaceChildren();
  const header = add(box, 'div', '', 'flex');
  add(header, 'h3', o.order_id);
  statusBadge(header, o.status);
  if (topic === 'order' || topic === 'decision') {
    button(
      box,
      storeName(o.store),
      () => go('orders', { store: o.store, from: o.order_id }),
      'link',
      'store',
    );
    pair(box, 'Sale date', date(o.business_date));
    pair(box, 'Invoice due', amount(o.due));
    const mismatch = d.legs.find(
      (l) =>
        l.expected_amount != null &&
        l.observed_amount != null &&
        l.expected_amount !== l.observed_amount,
    );
    note(
      box,
      findings(o) || title(o.evidence_type),
      mismatch ? legText(mismatch) : nextStep(d),
      statusTone[o.status],
    );
  } else if (topic === 'store') {
    const s = stores.get(o.store);
    add(box, 'h3', storeName(o.store));
    pair(box, o.store, s.city + ' · ' + s.region);
    pair(box, 'Orders', fmt(s.orders));
    button(box, 'All store orders', () => go('orders', { store: o.store }), 'link', 'receipt-text');
    button(
      box,
      'Store matrix',
      () => go('stores', { store: o.store, from: o.order_id }),
      'link',
      'store',
    );
  } else if (topic === 'sale') {
    for (const inv of o.invoices.split(';')) {
      const lines = d.lines.filter((x) => x.invoice_no === inv);
      button(box, inv, () => go('orders', { search: inv }), 'link', 'receipt-text');
      for (const line of lines)
        pair(box, line.remark + ' · ' + line.product_name, amount(line.gross));
    }
    pair(box, 'Order system total', amount(o.oms_total));
  } else if (topic === 'payment') {
    pair(box, 'Recorded payment', amount(o.paid));
    add(box, 'p', paymentText(d));
    for (const leg of d.legs) pair(box, storeName(leg.provider) + ' net', amount(leg.net));
  } else if (topic === 'refund') {
    add(box, 'p', refundText(d));
  } else if (topic === 'bank') {
    for (const b of d.settlements) {
      add(box, 'p', b.batch);
      add(box, 'p', batchText(b));
      batchLinks(box, b, o.order_id);
    }
  }
  if (reviewFor(o.order_id)) pair(box, 'Finance review', reviewLabel(o.order_id));
  const actions = add(box, 'div', '', 'orderActions');
  button(actions, 'Decision trace', () => orderDialog(d), 'primary', 'git-fork');
  button(actions, 'Evidence', () => orderDialog(d, 'evidence'), 'outline', 'files');
  if (o.status === 'EXCEPTION')
    button(
      box,
      route === 'finance' ? 'Review finding' : 'Finance review',
      () =>
        route === 'finance' ? orderDialog(d, 'review') : go('finance', { search: o.order_id }),
      'link',
      'shield-check',
    );
  box.scrollTop = 0;
}

async function renderMap() {
  const d = graph?.detail;
  if (!d) return;
  const ticket = ++mapSequence;
  graph.narrow = get('map').clientWidth < 560;
  const scope = get('scope').value;
  const o = d.order;
  get('paging').replaceChildren();
  get('detailHeading').textContent =
    'Order ' +
    fmt(Number(params.page || 0) * graph.data.size + graph.index + 1) +
    ' of ' +
    fmt(graph.data.total);
  if (scope === 'invoice') {
    const left = [
      { kind: 'store', value: o.store, edge: 'sold by', topic: 'store' },
      {
        kind: 'invoice',
        value: o.invoices.split(';')[0],
        label: o.invoices.includes(';') ? 'ERP documents' : 'ERP invoice',
        edge: 'billed on',
        topic: 'sale',
      },
      d.refunds.length
        ? { kind: 'refund', value: amount(o.refunded), edge: 'refund', topic: 'refund' }
        : {
            kind: 'gross',
            label: 'Order system',
            value: amount(o.oms_total),
            edge: 'recorded',
            topic: 'sale',
          },
    ];
    const single = d.legs.length === 1 ? d.legs[0] : null;
    const right = [
      {
        kind: 'payment',
        label: single
          ? storeName(single.provider)
          : d.legs.length > 1
            ? d.legs.length + ' payment legs'
            : title(o.evidence_type),
        value: single
          ? single.observed_amount == null
            ? 'No amount'
            : amount(single.observed_amount)
          : amount(o.paid),
        edge: single ? 'observed' : 'recorded',
        topic: 'payment',
        key: 'payment',
        alert: d.legs.some((x) => findings(x)),
      },
    ];
    if (d.settlements.length)
      right.push({
        kind: 'bank',
        label: d.settlements.length === 1 ? 'Bank batch' : d.settlements.length + ' batches',
        value: d.settlements.length === 1 ? resultLabels[d.settlements[0].result] : 'View batches',
        parent: 'payment',
        topic: 'bank',
        alert: d.settlements.some((b) => b.result.startsWith('BANK_')),
      });
    right.push({
      kind: o.status === 'CLOSED' ? 'action' : statusTone[o.status],
      value: title(o.status),
      edge: 'close',
      alert: o.status !== 'CLOSED',
      topic: 'decision',
    });
    drawOrderMap({ kind: 'order', value: o.order_id, caption: amount(o.due) }, left, right, (n) =>
      n.topic === 'decision' ? orderDialog(d) : orderPanel(d, n.topic),
    );
    orderPanel(d);
    return;
  }
  const batch = scope === 'store' ? null : d.settlements[Number(scope)];
  const filter = batch ? { batch: batch.batch } : { store: o.store };
  const page = graph.networkPage;
  get('detailHeading').textContent = 'From ' + o.order_id;
  // The API returns 20 orders per page. Show four at a time to keep the labels legible.
  get('map').replaceChildren();
  get('detail').textContent = 'Loading linked orders…';
  try {
    const data = await api(
      'orders?' + new URLSearchParams({ ...filter, page: Math.floor(page / 5) }),
    );
    if (ticket !== mapSequence || graph?.detail !== d) return;
    const start = (page % 5) * 4;
    const links = data.items.slice(start, start + 4).map((r) => ({
      kind: 'order',
      value: r.order_id,
      label: title(r.status) + ' · ' + amount(r.due),
      edge: batch ? 'included' : 'sold',
      alert: r.status === 'EXCEPTION',
    }));
    const hub = {
      kind: batch ? 'bank' : 'store',
      value: batch ? storeName(batch.provider) : o.store,
      caption: fmt(data.total) + ' orders',
    };
    drawOrderMap(hub, links.slice(0, 2), links.slice(2), (n) =>
      n === hub ? go('orders', filter) : go('orders', { search: n.value }),
    );
    pageButtons(get('paging'), page, Math.ceil(data.total / 4), (n) => {
      graph.networkPage = n;
      renderMap();
    });
    const box = get('detail');
    box.replaceChildren();
    add(box, 'h3', batch ? batch.batch : storeName(o.store));
    add(box, 'p', batch ? batchText(batch) : 'All sales at ' + o.store + ' across the snapshot.');
    add(box, 'p', 'Select any order on the map to follow its evidence.');
    button(
      box,
      'View all ' + fmt(data.total) + ' orders',
      () => go('orders', filter),
      'link',
      'receipt-text',
    );
    button(
      box,
      'Return to ' + o.order_id,
      () => {
        get('scope').value = 'invoice';
        renderMap();
      },
      'outline',
    );
  } catch (e) {
    if (ticket === mapSequence && graph?.detail === d) get('detail').textContent = e.message;
  }
}
