let traceRow = null;
function detachGuide() {
  get('guideDock').append(get('guide'));
  get('modal').classList.remove('trace');
  traceRow = null;
  expandGuide(false);
}
get('modal').addEventListener('close', () => {
  if (!get('modal').open && traceRow) detachGuide();
});

function flowCard(parent, label, subtitle, symbol, tone = 'all', badge, topic) {
  const card = topic
    ? button(parent, '', () => showTrace(traceRow, topic), 'flowCard ' + tone)
    : add(parent, 'div', '', 'flowCard ' + tone);
  if (topic) card.title = 'Explain ' + label.toLowerCase();
  const head = add(card, 'span', '', 'group');
  add(head, 'span', '', 'badge').append(icon(symbol));
  const text = add(head, 'span', '', 'flowText');
  add(text, 'strong', label);
  if (subtitle) add(text, 'span', subtitle, 'flowSubtitle');
  if (badge) add(head, 'span', badge, 'tag');
  return card;
}
function fold(parent, label) {
  const section = add(parent, 'details', '');
  add(section, 'summary', label);
  return section;
}
function showTrace(row, focus = 'decision') {
  const box = modal(row.number + ' · Decision trace');
  const dialog = get('modal');
  dialog.classList.add('trace');
  dialog.scrollTop = 0;
  traceRow = row;
  const pane = add(box, 'section', '', 'tracePane');
  const top = add(pane, 'div', '', 'traceTop flex');
  const info = add(top, 'div', '');
  add(info, 'h2', row.vendor + '  ·  ' + money(row.gross));
  add(info, 'p', row.id + '  ·  ' + row.buyer + '  ·  ' + date(row.date));
  usageTrace(info, row);
  tag(top, row.action);
  invoiceLinks(pane, row);
  const tree = add(pane, 'div', '', 'tree');
  const match = stepOf(row, 'three_way_match');
  const screen = stepOf(row, 'screen');
  const guard = stepOf(row, 'payment_guard');
  const files = docs(row);
  if (files.length) {
    const source = flowCard(
      tree,
      'Bill intake',
      files.map((d) => d.source).join(' · '),
      'file-text',
    );
    const fields = fold(source, 'Source fields');
    for (const doc of files) showDocument(fields, doc);
  }
  const matched = flowCard(
    tree,
    'Three-way match',
    row.po || 'No purchase order linked',
    'package-check',
    match.proposal,
    match.proposal === 'PAY' ? 'Matched' : actions[match.proposal],
    'match',
  );
  const trail = fold(pane, 'Procurement · PR → PO → GRN → Bill');
  trail.open = focus === 'purchase' || row.evidence.some((f) => f.reason.startsWith('PR_'));
  purchaseSummary(trail, row);
  pane.insertBefore(trail, tree);
  const signals = screen.flags.map((s) => signalNames[s] || title(s));
  const checked = flowCard(
    tree,
    'Risk screening',
    signals.join(' · ') || 'No screening flags',
    'scan-line',
    signals.length ? 'ASK' : 'PAY',
    signals.length ? signals.length + (signals.length === 1 ? ' flag' : ' flags') : 'Clear',
    'screen',
  );
  const verdict = flowCard(
    tree,
    'Payment guard',
    guard.intercepted ? 'Stopped the proposed payment' : 'Independent policy checks',
    row.action === 'PAY' ? 'shield-check' : 'shield-alert',
    row.action,
    actions[row.action],
    'decision',
  );
  const outcomes = add(tree, 'div', '', 'branches');
  let riskBranch;
  for (const f of row.evidence) {
    const child = add(outcomes, 'div', '', 'branch');
    const card = flowCard(
      child,
      title(f.reason),
      '',
      f.disposition === 'HOLD' ? 'circle-pause' : 'circle-help',
      f.disposition,
    );
    if (!riskBranch && riskCodes.has(f.reason)) riskBranch = card;
    const [actual, expected] = comparisonFor(row, f);
    pair(card, 'Observed', actual);
    pair(card, 'Expected', expected);
    pair(card, 'Source', f.reference);
    add(card, 'p', f.next_step, 'resolution');
  }
  if (row.action === 'PAY') {
    const card = flowCard(
      add(outcomes, 'div', '', 'branch'),
      'Simulated net payment',
      'No funds moved',
      'circle-check',
      'PAY',
      money(row.net),
    );
    for (const a of row.allocations)
      pair(card, 'Line ' + a.line, a.po_id + ' · ' + a.qty + ' units');
  }
  let owner;
  if (row.card) {
    owner = flowCard(
      tree,
      'Review by ' + row.card.owner,
      'Risk tier ' +
        row.card.risk_tier +
        ' · ' +
        (row.card.verified ? 'Explanation verified' : 'Check explanation'),
      'clipboard-list',
      'all',
      null,
      'next',
    );
  }
  const extra = add(pane, 'div', '', 'traceExtra');
  for (const bill of uploads.filter((u) => u.match === row.id))
    button(extra, 'Review upload · ' + bill.name, () => showBill(bill), 'link', 'file-text');
  const links = fold(extra, 'Linked records · ' + guard.context.length);
  for (const [from, relation, to] of guard.context)
    pair(
      links,
      fromKey(from) + ' · ' + title(relation),
      to.startsWith('reason:') ? title(fromKey(to)) : fromKey(to),
    );
  const timings = fold(extra, 'Processing details · ' + row.steps.length + ' steps');
  pair(timings, 'Match proposal', actions[match.proposal]);
  pair(timings, 'Screening proposal', actions[screen.proposal]);
  if (row.card) {
    pair(timings, 'Explanation', title(row.card.route));
    if (row.card.fallback) pair(timings, 'Local fallback', title(row.card.fallback));
  }
  showTimings(timings, row);
  const controls = add(extra, 'div', '', 'group');
  button(controls, 'Invoice map', () => showMap(row), 'outline', 'git-fork');
  if (financeState)
    button(controls, 'Test forced PAY', () => drillDialog(row), 'outline', 'shield-alert');
  box.append(get('guide'));
  say(explainRow(row, focus));
  const target = {
    screen: checked,
    risk: riskBranch || checked,
    match: matched,
    purchase: trail,
    next: owner || verdict,
    decision: verdict,
    vendor: top,
  }[focus];
  if (target) {
    target.classList.add('spotlight');
    const offset = target.getBoundingClientRect().top - pane.getBoundingClientRect().top;
    if (offset + target.offsetHeight > pane.clientHeight)
      pane.scrollTop = offset - Math.max(12, (pane.clientHeight - target.offsetHeight) / 2);
  }
}

function showMap(row, network = false) {
  leaveTrace();
  openRow(row);
  if (network) {
    get('scope').value = 'vendor';
    renderMap();
  }
  get('explorer').scrollIntoView({ block: 'center' });
  expandGuide(false);
}
function inspect(row, focus) {
  if (view === 'review' && filtered.includes(row)) selectRow(row);
  else openRow(row);
  showTrace(row, focus);
}
function leaveTrace() {
  if (traceRow) {
    detachGuide();
    get('modal').close();
  }
  if (document.body.classList.contains('expanded')) get('expand').click();
}
function showList(found) {
  leaveTrace();
  navigate('review', company);
  get('action').value = 'all';
  get('search').value = '';
  filter(found[0], found);
  get('queue').scrollIntoView({ block: 'start' });
}
let lastListFocus = 'all';
function listMatches(matches, focus) {
  lastListFocus = focus;
  const found = matches.filter(inCompany).filter(selectors[focus]);
  if (!found.length) {
    showList([]);
    return say('No matching invoices in ' + (company ? companyName(company) : 'this batch') + '.');
  }
  const vendors = new Set(found.map((r) => r.vendor));
  const label =
    (vendors.size === 1 ? ' for ' + found[0].vendor : '') +
    (company ? ' · ' + companyName(company) : ' · All companies');
  const net = found.filter(selectors.PAY).reduce((total, row) => total + row.net, 0);
  const counts = ['HOLD', 'ASK', 'PAY'].map(
    (k) => fmt(found.filter(selectors[k]).length) + ' ' + actions[k].toLowerCase(),
  );
  showList(found);
  const msg = say(
    fmt(found.length) +
      (found.length === 1 ? ' invoice' : ' invoices') +
      label +
      '. ' +
      counts.join(' · ') +
      '.\n' +
      (['risk', 'bank', 'duplicate'].includes(focus)
        ? 'These are review signals, not proof of fraud. '
        : '') +
      'Simulated net payments total ' +
      money(net) +
      '. Pick a bill to trace it.',
  );
  if (focus === 'summary') {
    const exceptions = found.filter(selectors.unpaid);
    pair(msg, 'Gross in review', money(grossOf(exceptions)));
    pair(msg, 'Budget overruns', fmt(found.filter(selectors.budget).length));
    if (financeState)
      pair(
        msg,
        'Disputed bills',
        fmt(exceptions.filter((r) => openDisputes(financeState, r.id).size).length),
      );
    const reasons = new Map();
    for (const row of exceptions)
      for (const reason of new Set(row.evidence.map((f) => f.reason)))
        reasons.set(reason, (reasons.get(reason) || 0) + 1);
    for (const [code, n] of [...reasons].sort((a, b) => b[1] - a[1]).slice(0, 3))
      button(
        msg,
        title(code) + ' · ' + fmt(n),
        () => {
          showList(exceptions.filter((r) => r.evidence.some((f) => f.reason === code)));
          expandGuide(false);
        },
        'link',
      );
  }
  for (const row of found.slice(0, 4)) {
    const item = button(msg, '', () => inspect(row, focus === 'risk' ? 'risk' : 'decision'), 'hit');
    const info = add(item, 'div', '');
    add(info, 'strong', row.number + ' · ' + row.vendor);
    add(info, 'small', row.id + ' · ' + money(row.gross));
    tag(item, row.action);
  }
  button(
    msg,
    'View all ' + fmt(found.length) + ' in the table',
    () => {
      showList(found);
      expandGuide(false);
    },
    'link',
    'list-filter',
  );
  scrollChat();
}
function runTool(plan, resolved, row) {
  const { matches, specific, intent } = resolved;
  if (!plan)
    return say(
      'Ask about an invoice number, vendor ID, purchase order or decision. I can also open Finance, Uploads or the invoice map.',
    );
  const { tool, focus } = plan;
  if (tool === 'open_view' && !['map', 'network'].includes(focus)) {
    const tab = document.querySelector('nav button[data-view="' + focus + '"]');
    if (!tab || tab.hidden) return say('That workspace is unavailable in this session.');
    leaveTrace();
    navigate(focus);
    window.scrollTo(0, 0);
    say('Opened ' + get('heading').textContent + '.');
    return;
  }
  const previous = /\b(those|these|them|ones|results)\b/.test(intent) && guideRows;
  const sameVendor = /\b(this|same|that|its) (vendor|supplier)\b/.test(intent);
  if (tool === 'find_invoices' && !specific) {
    if (sameVendor && !row && !matches) return say('Select an invoice or enter a vendor ID.');
    const pool =
      matches ||
      (sameVendor && row
        ? companyRows().filter((r) => r.vendor === row.vendor)
        : previous || companyRows());
    return listMatches(pool, focus);
  }
  if (
    matches &&
    matches.length !== 1 &&
    !(focus === 'network' && matches.length && matches.every((r) => r.vendor === matches[0].vendor))
  )
    return listMatches(matches, 'all');
  const chosen = matches ? matches[0] : row;
  if (!inCompany(chosen)) return say('Select an invoice or include a bill number or vendor ID.');
  if (tool === 'open_view') {
    say(
      'Opened the ' +
        (focus === 'network'
          ? 'vendor network for ' + chosen.vendor
          : 'invoice map for ' + chosen.number) +
        '.',
    );
    return showMap(chosen, focus === 'network');
  }
  inspect(chosen, tool === 'inspect_invoice' ? focus : 'decision');
}

const chat = get('guide'),
  input = get('ask'),
  messages = get('messages');
function scrollChat() {
  messages.scrollTop = messages.scrollHeight;
}
function tracing() {
  return !!traceRow || sales?.tracing();
}
function suggest() {
  const box = get('suggestions');
  box.replaceChildren();
  const row = traceRow || active;
  const prompts =
    view === 'sales'
      ? sales.context()
        ? ['Why this decision?', 'Bank evidence', 'Back to procurement']
        : ['Close summary', 'Show supplier bills', 'Pending orders']
      : traceRow
        ? [
            'Fraud risk?',
            row.action === 'PAY' ? 'How did it match?' : 'What next?',
            'Vendor network',
          ]
        : [
            row && 'Explain ' + row.number,
            'Company summary',
            sales ? 'Order close' : company ? 'All companies' : 'Show fraud flags',
          ];
  for (const prompt of prompts.filter(Boolean))
    button(box, prompt, () => ask(prompt, true), 'outline');
}
function expandGuide(open) {
  get('conversation').hidden = !open;
  input.setAttribute('aria-expanded', String(open));
  if (!open) {
    get('useMicro').checked = false;
    input.blur();
    return;
  }
  get('hideGuide').hidden = tracing();
  if (!messages.childElementCount && !traceRow)
    add(
      messages,
      'div',
      sales
        ? 'Ask about an order or supplier bill. Say “order close” or “back to procurement” to switch. I’ll remember your buyer. Chat is read-only.'
        : 'Ask for a company by name or ID, then follow up about its bills, budget or GRNs. Say “all companies” to reset. This simulation is read-only.',
      'reply',
    );
  suggest();
  scrollChat();
}
function say(text, fromUser = false) {
  expandGuide(true);
  const msg = add(messages, 'div', text, fromUser ? 'question' : 'reply');
  msg.dataset.scope = messages.dataset.scope;
  while (messages.childElementCount > 30) messages.firstChild.remove();
  scrollChat();
  return msg;
}
let waiting = false;
async function ask(text, shortcut = false) {
  text = text.trim();
  if (!text || waiting) return;
  const useModel = !shortcut && service?.guide && get('useMicro').checked;
  get('useMicro').checked = false;
  input.value = '';
  waiting = true;
  input.disabled = true;
  try {
    await answerQuestion(text, useModel);
  } finally {
    waiting = false;
    input.disabled = false;
    scrollChat();
    if (!get('conversation').hidden && !shortcut && !matchMedia('(pointer: coarse)').matches)
      input.focus({ preventScroll: true });
  }
}
async function answerQuestion(text, useModel) {
  const previousFocus = lastListFocus;
  const prompt = say(text, true);
  if (
    /\b(approve|release|send money|transfer|delete|mark as paid|override|sign off|escalate|confirm|mark as false positive)\b/i.test(
      text,
    ) ||
    /^pay\b/i.test(text)
  )
    return say(
      'I can only read records. Review actions require a reviewer in Finance. I cannot approve or pay a bill.',
    );
  if (
    sales &&
    /^(?:(?:show|give) (?:me )?(?:a |the )?)?(?:close summary|close overview|what needs attention|summary across both|summarize both)$/i.test(
      words(text).join(' '),
    )
  ) {
    const totals = orderData.summary.totals;
    const bills = companyRows();
    const msg = say('Close summary');
    pair(
      msg,
      'Order close · ' + sales.owner(),
      fmt(totals.exceptions) + ' exceptions · ' + fmt(totals.pending) + ' pending',
    );
    pair(
      msg,
      'Procurement · ' + buyerLabel(),
      fmt(bills.filter(selectors.HOLD).length) +
        ' on hold · ' +
        fmt(bills.filter(selectors.ASK).length) +
        ' needing input',
    );
    button(msg, 'Review order exceptions', () => sales.open('finance'), 'link', 'landmark');
    button(
      msg,
      'Review supplier bills',
      () => navigate('finance', company),
      'link',
      'clipboard-list',
    );
    return;
  }
  let resolved = resolveQuery(text, company);
  const questionWords = ' ' + words(text).join(' ') + ' ';
  const files = uploads.filter(
    (u) =>
      (!company || u.company === company) &&
      questionWords.includes(' ' + words(u.name).join(' ') + ' '),
  );
  const target =
    sales && !files.length ? questionWorkspace(text, resolved, view, sales.owner()) : {};
  if (target.error) return say(target.error);
  if (target.change) {
    if (target.orders) {
      await sales.resume();
      if (view !== 'sales' || !prompt.isConnected) return;
      const row = sales.context()?.order;
      return say(
        'Order close · ' +
          sales.owner() +
          (row ? ' · ' + row.order_id : '') +
          '. Procurement remains set to ' +
          buyerLabel() +
          '.',
      );
    }
    resumeBuyer();
    return say('Procurement · ' + buyerLabel() + (active ? ' · ' + active.number : '') + '.');
  }
  if (target.orders) {
    if (view !== 'sales') {
      // A named order opens its own map. Otherwise restore the last order and store.
      if (target.term) await sales.open('orders', { search: target.term });
      else await sales.resume();
      if (view !== 'sales' || !prompt.isConnected) return;
    }
  } else {
    if (files.length) {
      if (company && files.some((u) => !inCompany(byId.get(u.match))))
        return say('This upload has no unique link in the selected company.');
      const links = new Set(files.map((u) => u.match));
      if (links.size !== 1 || !byId.has(files[0].match)) {
        if (view === 'sales') navigate('uploads');
        const msg = say(
          'I found an upload without a unique batch link. It has no payment decision of its own.',
        );
        for (const bill of files) button(msg, bill.name, () => showBill(bill), 'link', 'file-text');
        return;
      }
      const linkedRow = byId.get(files[0].match);
      const rest = questionWords.replace(' ' + words(files[0].name).join(' ') + ' ', ' ');
      resolved = resolveQuery(rest, company);
      resolved.matches =
        !resolved.matches || resolved.matches.includes(linkedRow) ? [linkedRow] : [];
      resolved.specific = true;
      if (resolved.scope && linkedRow.buyer !== resolved.scope) resolved.matches = [];
    }
    if (resolved.ambiguous) return say('Select one company by ID. The current scope is unchanged.');
    if (resolved.unknown || resolved.matches?.length === 0)
      return say(
        'No matching reference in scope. Use a company ID to switch, or say “all companies”.',
      );
    if (resolved.scope !== company) navigate('review', resolved.scope);
    else if (view === 'sales') resumeBuyer();
  }
  const row = target.orders ? sales.context() : traceRow || active;
  const startHash = location.hash;
  let plan, expired;
  if (useModel && !files.length) {
    const progress = say('Choosing a view with Nova Micro…');
    try {
      const res = await fetch('/api/guide', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query: text, workspace: target.orders ? 'orders' : 'procurement' }),
        signal: AbortSignal.timeout(18000),
      });
      if (res.ok) {
        const data = await res.json();
        plan = data.plan;
        expired = data.session_expired;
        get('chatCost').textContent =
          '≈ ' +
          usd(data.session_usd) +
          ' used' +
          (data.reserved_usd ? ' · ' + usd(data.reserved_usd) + ' reserved' : '');
      }
    } catch {
      // Local plans are available even without credentials.
    } finally {
      progress.remove();
    }
    if (
      !prompt.isConnected ||
      get('conversation').hidden ||
      (get('modal').open && !tracing()) ||
      location.hash !== startHash ||
      (target.orders ? sales.context() : traceRow || active) !== row
    )
      return;
    if (expired) say('AWS session expired. Using local search.');
    else if (!plan) say('No verified Nova Micro selection. Using local search.');
  }
  let chosen;
  if (target.orders) {
    const local = sales.localPlan(text.toLowerCase());
    chosen =
      target.term && local?.tool !== 'inspect_order' && local?.tool !== 'open_view'
        ? { tool: 'inspect_order', focus: 'decision' }
        : plan || local;
  } else chosen = scopedPlan(resolved, plan, previousFocus);
  if (chosen) {
    const route =
      chosen.tool === plan?.tool && chosen.focus === plan.focus ? 'Nova Micro' : 'Local';
    add(
      messages,
      'small',
      [
        route,
        title(chosen.tool),
        title(chosen.focus),
        target.orders ? sales.owner() : company || 'All companies',
      ].join(' · '),
      'toolCall',
    );
  }
  if (target.orders) return sales.answer(text, chosen, target);
  runTool(chosen, resolved, row);
}
input.onfocus = () => expandGuide(true);
get('askForm').onsubmit = (e) => {
  e.preventDefault();
  if (input.value.trim()) ask(input.value);
  else input.focus();
};
get('hideGuide').onclick = () => expandGuide(false);
get('clearGuide').onclick = () => {
  messages.replaceChildren();
  sales?.clear();
  lastListFocus = 'all';
  if (guideRows && view === 'review' && !traceRow) filter(active);
  input.value = '';
  if (traceRow) say(explainRow(traceRow, 'decision'));
  else expandGuide(true);
  input.focus();
};
document.addEventListener('pointerdown', (e) => {
  if (!tracing() && !chat.contains(e.target) && !get('workflows').contains(e.target))
    expandGuide(false);
});
document.addEventListener('keydown', (e) => {
  if (
    (e.metaKey || e.ctrlKey) &&
    e.key.toLowerCase() === 'k' &&
    (!get('modal').open || tracing())
  ) {
    e.preventDefault();
    input.focus();
  }
  if (e.key === 'Escape' && !get('modal').open) expandGuide(false);
});
