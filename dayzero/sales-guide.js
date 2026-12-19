// Amounts come from the snapshot in paise. A settlement total belongs to the whole batch.
function legText(l) {
  let text =
    storeName(l.provider) +
    ' · ' +
    title(l.leg) +
    ' · ' +
    amount(l.expected_amount) +
    ' expected, ' +
    (l.observed_amount == null ? 'no observed amount' : amount(l.observed_amount) + ' observed');
  if (
    l.expected_amount != null &&
    l.observed_amount != null &&
    l.expected_amount !== l.observed_amount
  )
    text +=
      ' (' +
      amount(Math.abs(l.observed_amount - l.expected_amount)) +
      (l.observed_amount < l.expected_amount ? ' short' : ' over') +
      ')';
  return text + '.';
}
function paymentText(d) {
  return (
    d.legs.map(legText).join(' ') ||
    {
      INTERNAL_BULK: 'Internal bulk order. No external payment is expected.',
      FRANCHISE_WALLET: 'Franchise wallet. Check the wallet entries in the evidence.',
      RTO: 'The order returned to origin.',
      ZERO_VALUE: 'Zero-value sale.',
    }[d.order.evidence_type] ||
    'No payment leg is linked in the snapshot.'
  );
}
function refundText(d) {
  return (
    d.refunds
      .map(
        (r) =>
          amount(r.requested) +
          ' requested · ' +
          (r.refund_event_type ? title(r.refund_event_type) : 'Pending') +
          '.',
      )
      .join(' ') || 'No refund record is linked to this order.'
  );
}
function batchText(b) {
  return (
    resultLabels[b.result] +
    ' · ' +
    fmt(b.orders) +
    ' orders. Expected net ' +
    amount(b.expected_net) +
    '. ' +
    (b.bank_net == null
      ? 'No bank entry linked.'
      : 'Bank net ' + amount(b.bank_net) + ' on ' + date(b.bank_date) + '.') +
    (b.difference
      ? ' Difference ' + amount(b.difference) + (b.orders > 1 ? ' across the entire batch.' : '.')
      : '')
  );
}
function nextStep(d) {
  const o = d.order;
  if (o.status === 'CLOSED') return 'No open findings in this snapshot.';
  if (o.errors) {
    if (/REFUND/.test(o.errors)) return 'Check the refund event and settlement before closing.';
    if (/DUPLICATE/.test(o.errors))
      return 'Compare the remittance references before confirming the duplicate.';
    if (/AMOUNT/.test(o.errors)) return 'Compare the expected and observed payments in Finance.';
    if (/COST/.test(o.errors)) return 'Check the product cost against the invoice lines.';
    return 'Review the source records and confirm or escalate in Finance.';
  }
  if (/BANK/.test(o.gaps)) return 'Check the full settlement batch against the bank statement.';
  if (/REFUND/.test(o.gaps)) return 'Follow up on the refund and its settlement.';
  if (/COST/.test(o.gaps)) return 'Check for missing product cost evidence.';
  return 'Collect the missing evidence and rerun the close.';
}
function explain(d, topic) {
  const o = d.order;
  const intro = 'Order ' + o.order_id + ' · ' + storeName(o.store) + ' · ';
  const bank = d.settlements.map(batchText).join(' ') || 'No bank batch is linked to this order.';
  const decision = [title(o.status), findings(o) || title(o.evidence_type)].join(' · ') + '.';
  const why = [
    ...d.legs.filter((l) => l.errors || l.gaps).map(legText),
    ...d.settlements.filter((b) => b.result.startsWith('BANK_')).map(batchText),
  ];
  if (/REFUND/.test(o.errors + o.gaps)) why.push(refundText(d));
  if (o.status === 'CLOSED') why.push(d.settlements.length ? bank : paymentText(d));
  return (
    intro +
    ({
      decision: [decision, ...why, nextStep(d)].join(' '),
      sale:
        o.invoices.split(';').join(', ') +
        ' on ' +
        date(o.business_date) +
        '. Invoice due ' +
        amount(o.due) +
        ', order system total ' +
        amount(o.oms_total) +
        '.',
      payment: paymentText(d),
      bank,
      refund: refundText(d),
      next:
        nextStep(d) +
        (o.status === 'EXCEPTION' ? ' Finance review · ' + reviewLabel(o.order_id) + '.' : ''),
    }[topic] || decision)
  );
}

let traceDetail = null,
  assistantOrder = null;
function detachGuide() {
  if (!traceDetail) return;
  get('guideDock').append(get('guide'));
  get('modal').classList.remove('trace');
  traceDetail = null;
  expandGuide(false);
}
function orderDialog(d, focus = 'decision') {
  const o = d.order;
  const box = modal(o.order_id + ' · Decision trace');
  get('modal').classList.add('trace');
  traceDetail = d;
  const pane = add(box, 'section', '', 'tracePane');
  const top = add(pane, 'div', '', 'traceTop flex');
  const info = add(top, 'div', '');
  add(info, 'h2', storeName(o.store) + ' · ' + amount(o.due));
  add(info, 'p', [o.store, date(o.business_date), o.channel].join(' · '));
  statusBadge(top, o.status);
  const links = add(info, 'div', '', 'group');
  button(
    links,
    'Order map',
    () => {
      if (graph?.detail === d) {
        get('modal').close();
        get('scope').value = 'invoice';
        renderMap();
        get('explorer').scrollIntoView({ block: 'center' });
      } else go('orders', { search: o.order_id });
    },
    'link',
    'git-fork',
  );
  button(
    links,
    'Store matrix',
    () => go('stores', { store: o.store, from: o.order_id }),
    'link',
    'store',
  );
  if (o.status === 'EXCEPTION')
    button(
      links,
      'Finance review',
      () => review.scrollIntoView({ block: 'center' }),
      'link',
      'shield-check',
    );
  const tree = add(pane, 'div', '', 'tree');
  function step(parent, label, subtitle, symbol, tone, badge, topic) {
    const card = button(
      parent,
      '',
      () => {
        tree.querySelectorAll('.spotlight').forEach((el) => el.classList.remove('spotlight'));
        card.classList.add('spotlight');
        say(explain(d, topic));
      },
      'flowCard ' + tone,
    );
    const head = add(card, 'span', '', 'group');
    add(head, 'span', '', 'badge').append(icon(symbol));
    const text = add(head, 'span', '', 'flowText');
    add(text, 'strong', label);
    add(text, 'span', subtitle, 'flowSubtitle');
    if (badge) add(head, 'span', badge, 'tag');
    return card;
  }
  step(
    tree,
    'ERP invoice & order',
    o.invoices.split(';').join(' · ') +
      ' · ' +
      amount(o.due) +
      ' due · ' +
      amount(o.oms_total) +
      ' in OMS',
    'receipt-text',
    'all',
    o.due === o.oms_total && o.due != null ? 'Same total' : 'Check totals',
    'sale',
  );
  step(
    tree,
    'Payment record',
    title(o.rail) + ' · ' + title(o.evidence_type),
    'clipboard-list',
    'all',
    amount(o.paid),
    'payment',
  );
  if (d.legs.length) {
    const branches = add(tree, 'div', '', 'branches');
    for (const l of d.legs) {
      const branch = add(branches, 'div', '', 'branch');
      step(
        branch,
        title(l.leg),
        legText(l) + (l.batch ? ' Batch ' + l.batch : ''),
        'receipt-text',
        l.errors ? 'HOLD' : l.gaps ? 'ASK' : 'all',
        null,
        'payment',
      );
    }
  } else step(tree, 'Collection route', paymentText(d), 'files', 'all', null, 'payment');
  if (d.refunds.length)
    step(
      tree,
      'Returns & refunds',
      refundText(d),
      'history',
      /REFUND/.test(o.errors) ? 'HOLD' : /REFUND/.test(o.gaps) ? 'ASK' : 'all',
      null,
      'refund',
    );
  for (const b of d.settlements) {
    step(
      tree,
      storeName(b.provider) + ' · ' + b.batch,
      batchText(b),
      'landmark',
      b.result === 'MATCHED' ? 'PAY' : b.result === 'NET_ZERO' ? 'all' : 'ASK',
      null,
      'bank',
    );
  }
  step(
    tree,
    'Close decision',
    findings(o) || 'No outstanding findings in the snapshot.',
    o.status === 'EXCEPTION' ? 'shield-alert' : 'shield-check',
    statusTone[o.status],
    title(o.status),
    'decision',
  ).classList.add('spotlight');
  step(
    tree,
    'Next step',
    nextStep(d),
    'clipboard-list',
    'all',
    o.status === 'EXCEPTION' ? reviewLabel(o.order_id) : null,
    'next',
  );
  const extra = add(pane, 'div', '', 'traceExtra');
  for (const b of d.settlements) {
    const group = add(extra, 'div', '', 'group');
    add(group, 'strong', storeName(b.provider));
    batchLinks(group, b, o.order_id);
  }
  const review = add(extra, 'div', '', 'trail');
  if (o.status === 'EXCEPTION') financeActions(review, o);
  const docs = add(extra, 'details', '');
  add(docs, 'summary', 'Invoice lines, payments & source records');
  evidence(docs, d);
  box.append(get('guide'));
  say(explain(d, 'decision'));
  if (focus === 'evidence') {
    docs.open = true;
    docs.scrollIntoView({ block: 'start' });
  }
  if (focus === 'review') review.scrollIntoView({ block: 'center' });
}
function usageText() {
  const a = finance.activity;
  return (
    fmt(a.tokens) +
    ' tokens · $' +
    (a.estimated_usd ? a.estimated_usd.toFixed(6) : '0') +
    ' estimated'
  );
}
function displayUsage(box) {
  add(box, 'h3', usageText());
  add(
    box,
    'p',
    fmt(finance.activity.cloud_questions) +
      ' cloud questions this session. ZIP reconciliation runs locally. The archive has no AI billing history.',
  );
  if (finance.activity.reserved_usd)
    add(
      box,
      'p',
      '$' + finance.activity.reserved_usd.toFixed(6) + ' reserved for unconfirmed requests.',
    );
  button(box, 'Ask Day Zero', () => get('ask').focus(), 'link', 'sparkles');
}

function localPlan(q) {
  const inspect = (focus) => ({ tool: 'inspect_order', focus });
  const find = (focus) => ({ tool: 'find_orders', focus });
  const open = (focus) => ({ tool: 'open_view', focus });
  if (/token|spend|usage|ai cost/.test(q)) return open('usage');
  if (/leadership|overview|performance/.test(q)) return open('leadership');
  if (/^settlements$|open settlements/.test(q)) return open('settlements');
  if (/matrix|list stores|all stores/.test(q)) return open('stores');
  if (/finance|sign.off|approval/.test(q)) return open('finance');
  if (/decision tree|trace/.test(q)) return open('trace');
  if (/map|graph/.test(q)) return open('map');
  if (/next|what should/.test(q)) return inspect('next');
  if (/share|orders in .*batch|batch orders/.test(q)) return find('batch');
  if (/why|decision|explain|wrong|issue|problem/.test(q)) return inspect('decision');
  if (/(this|the) (order|invoice)|\d{9,}/.test(q) && /exception|pending|closed/.test(q))
    return inspect('decision');
  if (/pending|missing evidence/.test(q)) return find('pending');
  if (/exception|discrepanc/.test(q)) return find('exceptions');
  if (/closed|reconciled/.test(q)) return find('closed');
  if (/refund|return/.test(q)) return inspect('refund');
  if (/bank|batch|settle/.test(q)) return inspect('bank');
  if (/payment|paid|capture|collect|gateway/.test(q)) return inspect('payment');
  if (/orders|invoices|store|\bhk\w+/.test(q)) return find('all');
  if (/invoice|sale|due/.test(q)) return inspect('sale');
  if (/order|status|\d{6}/.test(q)) return inspect('decision');
  return null;
}
async function answer(query, plan, target) {
  const q = query.toLowerCase();
  let session = version;
  const { term, store: code } = target;
  const context = traceDetail || assistantOrder || graph?.detail;
  try {
    if (code && !stores.has(code))
      return say('Unknown store code ' + code + '. Check the store matrix.');
    let d = context;
    if (term && !(context?.order.order_id === term && !code)) {
      const rows = await api('orders?search=' + encodeURIComponent(term));
      if (session !== version) return;
      if (rows.total > 1) return say('Several orders match. Enter the full order number.');
      if (!rows.total) {
        assistantOrder = null;
        return say('No order or invoice matches ' + term + ' in this ZIP.');
      }
      const id = rows.items[0].order_id;
      if (code && code !== rows.items[0].store)
        return say('That order does not belong to ' + code + '.');
      if (context?.order.order_id !== id || !graph?.detail) {
        const next = version + 1;
        await go('orders', { search: term });
        if (next !== version) return;
        session = version;
        d = graph?.detail;
        if (!d || d.order.order_id !== id) return say('Could not open that order. Try again.');
      }
    }
    if (session !== version) return;
    if (!plan)
      return say(
        'Try an order number, an invoice reference, or a question such as “Show pending orders for HKC918”.',
      );
    if (term && !traceDetail) {
      assistantOrder = d;
    }
    const { tool, focus } = plan;
    const link = (parent, label, fn) => button(parent, label, fn, 'link', 'arrow-up-right');
    const store = code || (/this store|same store/.test(q) ? d?.order.store : params.store);
    if (tool === 'find_orders' && focus !== 'batch') {
      if (/this store|same store/.test(q) && !store)
        return say('Select an order or enter a store code first.');
      const s = stores.get(store) || summary.totals;
      const key = focus === 'all' ? 'orders' : focus;
      const status = { exceptions: 'EXCEPTION', pending: 'PENDING', closed: 'CLOSED' }[focus];
      if (!traceDetail && (code || !d || /orders|exceptions|pending|closed/.test(q))) {
        const next = version + 1;
        await go(focus === 'exceptions' ? 'finance' : 'orders', { store, status });
        if (version !== next) return;
      }
      const msg = say(
        (store ? storeName(store) : 'All stores') +
          ' · ' +
          fmt(s[key]) +
          ' ' +
          (focus === 'all' ? 'orders' : focus) +
          '. ' +
          pct(s.closed, s.orders) +
          ' closed across the snapshot.',
      );
      link(msg, 'View ' + (focus === 'all' ? 'orders' : focus), () =>
        go(focus === 'exceptions' ? 'finance' : 'orders', { store, status }),
      );
      return;
    }
    if (tool === 'open_view' && focus === 'usage')
      return say(usageText() + ' for this session. The ZIP has no historical AI billing data.');
    if (tool === 'open_view' && Object.hasOwn(headings, focus)) {
      const msg = say(
        focus === 'leadership'
          ? fmt(summary.totals.orders) +
              ' orders · ' +
              pct(summary.totals.closed, summary.totals.orders) +
              ' closed · ' +
              fmt(summary.totals.exceptions) +
              ' exceptions.'
          : 'Open ' + headings[focus] + ' in this snapshot.',
      );
      link(msg, headings[focus], () =>
        go(focus, ['finance', 'orders', 'stores'].includes(focus) ? { store } : {}),
      );
      return;
    }
    if (!d || (code && d.order.store !== code))
      return say(
        'Select an order or include its full order or invoice number so I can check the evidence.',
      );
    if (focus === 'trace') return orderDialog(d);
    const msg = say(explain(d, focus === 'batch' ? 'bank' : focus));
    link(msg, 'Order map', () => go('orders', { search: d.order.order_id }));
    if (traceDetail !== d) link(msg, 'Decision trace', () => orderDialog(d));
    if (focus === 'bank' || focus === 'batch')
      for (const b of d.settlements) batchLinks(msg, b, d.order.order_id);
    if (d.order.status === 'EXCEPTION')
      link(msg, 'Finance review', () => go('finance', { search: d.order.order_id }));
  } catch {
    if (view === 'sales')
      say('Could not read the snapshot. Check the local connection and try again.');
  }
}
