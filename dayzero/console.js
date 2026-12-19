// The saved HTML keeps its summaries and trace. Mutating controls require the local server.
let financeState = null,
  reviewer = '',
  orderData;
const batchHead = r.control_checks.head;
const exceptionRows = rows.filter((row) => row.action !== 'PAY');
const queueFilters = { query: '', team: '', tier: '', state: '', page: 0 };
const rank = (row) => row.gross * row.card.risk_tier * (row.priority ? 2 : 1);
exceptionRows.sort((a, b) => rank(b) - rank(a));
const scenarios = {
  bank_override: 'Bank change + override',
  wrong_total: 'One-paisa total error',
  original: 'Original invoice',
  future_receipt: 'Receipt after cutoff',
  future_registration: 'Tax acknowledgement after cutoff',
  paid_retry: 'Previously paid invoice',
};
const labels = { confirm: 'Confirmed', escalate: 'Escalated' };
function showTimings(box, row) {
  add(box, 'h3', 'Batch trace');
  const body = tableBody(
    box,
    ['Step', 'Model / service', 'Status', 'ms', 'Tokens in / out', 'Estimate'],
    'traceSteps',
  );
  for (const s of row.steps)
    cells(
      add(body, 'tr', ''),
      title(s.step),
      modelLabel(s),
      s.error || title(s.skip_reason || s.status || 'complete'),
      s.latency_ms.toFixed(2),
      s.tokens ? s.tokens_in + ' / ' + s.tokens_out : '—',
      s.status === 'unavailable' ? 'Unknown' : s.inference_usd ? usd(s.inference_usd) : '—',
    );
  if (row.card) pair(box, 'Explanation verifier', row.card.verified ? 'Passed' : 'Review');
  add(box, 'small', 'Parent steps include provider time.');
}
function showFinance() {
  const root = get('finance');
  root.replaceChildren();
  const grid = add(root, 'div', '', 'consoleTiles');
  const bills = companyRows();
  const cases = company ? exceptionRows.filter((x) => x.buyer === company) : exceptionRows;
  const paid = bills.reduce((n, row) => n + (row.net ?? 0), 0);
  const held = cases.reduce((n, row) => n + row.gross, 0);
  tile(
    grid,
    'Net approved',
    money(paid),
    fmt(bills.length - cases.length) + ' simulated payments',
    'PAY',
    'circle-check',
  );
  tile(
    grid,
    'Gross in review',
    money(held),
    fmt(cases.filter((x) => x.priority).length) + ' due soon or overdue',
    'ASK',
    'circle-pause',
  );
  tile(
    grid,
    r.source === 'synthetic' ? 'Generated AP · touchless' : 'Batch touchless rate',
    r.evaluation?.safe_stp != null ? (100 * r.evaluation.safe_stp).toFixed(2) + '%' : 'Unscored',
    r.evaluation ? fmt(r.evaluation.wrong_payments) + ' wrong payments' : 'No ground truth',
    'all',
    'shield-check',
  );
  tile(
    grid,
    company ? 'Batch audit chain' : 'Audit chain',
    r.control_checks.verified ? 'Verified' : 'Check failed',
    fmt(r.control_checks.decisions) + ' decisions · p95 ' + r.timing.p95_ms.toFixed(2) + ' ms',
    'all',
    'history',
  );
  const strip = add(root, 'div', '', 'card cases');
  const reviews = new Map((financeState?.reviews || []).map((x) => [x.invoice_id, x]));
  const signed = financeState?.signed;
  const info = add(strip, 'div', '');
  add(
    info,
    'h2',
    financeState
      ? fmt(reviews.size) +
          ' of ' +
          fmt(exceptionRows.length) +
          ' exceptions reviewed across all companies'
      : fmt(exceptionRows.length) + ' batch exceptions',
  );
  if (financeState) {
    const progress = add(info, 'progress', '');
    progress.max = Math.max(1, exceptionRows.length);
    progress.value = reviews.size;
    progress.setAttribute('aria-label', 'Cases reviewed');
    add(
      info,
      'small',
      signed
        ? 'Signed by ' + signed.reviewer + ' · ' + signed.recorded + ' UTC'
        : !exceptionRows.length
          ? 'No exceptions to sign.'
          : 'Confirm or escalate every exception before signing the full batch.',
    );
    const group = add(strip, 'div', '', 'group');
    if (company || queueFilters.focus)
      button(group, 'View full list', () => navigate('finance', ''), 'outline', 'list-tree');
    else if (!signed && financeState.identity === 'reviewer')
      add(group, 'small', 'Controller signs after review');
    else if (!signed)
      button(group, 'Sign off list', () => reviewDialog(null), 'outline', 'check').disabled =
        !exceptionRows.length || reviews.size !== exceptionRows.length;
    button(
      group,
      'Guard drills · ' + financeState.cases.length,
      () => drillDialog(),
      'primary',
      'shield-alert',
    );
  } else add(info, 'p', 'Read-only report. Run ./run.sh --serve for sign-off and guard drills.');
  const bulk = add(strip, 'div', '', 'group');
  const queue = add(root, 'div', '', 'card');
  const tools = add(queue, 'div', '', 'flex toolbar');
  const count = add(
    add(tools, 'h2', company ? company + ' exceptions' : 'Exception queue'),
    'span',
    '',
    'count',
  );
  const filters = add(tools, 'div', '', 'group');
  const query = field(filters, 'Search exceptions', 'Search exceptions');
  query.type = 'search';
  const team = choice(
    filters,
    'Exception owner',
    listOptions(
      cases.map((x) => x.card.owner),
      'All teams',
    ),
  );
  const tier = choice(
    filters,
    'Risk tier',
    { '': 'All tiers', 3: 'Tier 3', 2: 'Tier 2', 1: 'Tier 1' },
    '',
  );
  const state = choice(filters, 'Review status', {
    '': 'All reviews',
    open: 'Unreviewed',
    disputed: 'False positives',
    ...labels,
  });
  const focus = cases.find((x) => x.id === queueFilters.focus);
  filters.hidden = !!focus;
  if (focus) {
    const line = add(queue, 'div', '', 'group focusedBill');
    add(line, 'span', 'Selected bill · ' + focus.number + ' · ' + focus.id);
    button(line, 'Return to bill', () => openRow(focus), 'link', 'receipt-text');
    button(line, 'Show all exceptions', () => navigate('finance', company), 'link', 'x');
  }
  const body = tableBody(queue, ['Invoice', 'Risk', 'Owner', 'Finding', 'Gross', 'Due', 'Review']);
  const bottom = add(queue, 'div', '', 'flex footline');
  add(bottom, 'span', 'Ranked by gross × tier, doubled when due within five days or overdue.');
  const pages = add(bottom, 'div', '', 'group');
  query.value = queueFilters.query;
  team.value = queueFilters.team;
  tier.value = queueFilters.tier;
  state.value = queueFilters.state;
  function render(n = 0) {
    const q = query.value.trim().toLowerCase();
    const subset = (focus ? [focus] : cases).filter(
      (x) =>
        (!team.value || team.value === x.card.owner) &&
        (!tier.value || Number(tier.value) === x.card.risk_tier) &&
        (!state.value ||
          (state.value === 'disputed'
            ? openDisputes(financeState, x.id).size
            : state.value === (reviews.get(x.id)?.action || 'open'))) &&
        [
          x.id,
          x.number,
          x.vendor,
          companyName(x.buyer),
          ...x.evidence.map((f) => title(f.reason)),
          ...x.evidence.map((f) => f.reason),
        ].some((s) => s.toLowerCase().includes(q)),
    );
    n = Math.max(0, Math.min(n, Math.ceil(subset.length / pageSize) - 1));
    Object.assign(queueFilters, {
      page: n,
      query: query.value,
      team: team.value,
      tier: tier.value,
      state: state.value,
    });
    bulk.replaceChildren();
    const visible = new Set(subset.map((x) => x.id));
    confirmGroups(
      bulk,
      financeState,
      (m) => visible.has(m.id),
      title,
      (updated) => {
        Object.assign(financeState, updated);
        refreshReviewStatus();
      },
    );
    bulk.hidden = !bulk.childElementCount;
    count.textContent = fmt(subset.length);
    body.replaceChildren();
    for (const row of subset.slice(n * pageSize, (n + 1) * pageSize)) {
      const tr = add(body, 'tr', '');
      tr.onclick = () => reviewDialog(row);
      const name = add(tr, 'td', '');
      button(name, row.number, null);
      add(name, 'small', row.buyer + ' · ' + row.id + ' · ' + row.vendor);
      add(
        add(tr, 'td', ''),
        'span',
        'Tier ' + row.card.risk_tier,
        'tag ' + ['', 'all', 'ASK', 'HOLD'][row.card.risk_tier],
      );
      cells(tr, row.card.owner, title(row.evidence[0].reason), money(row.gross), date(row.due));
      if (row.priority) add(tr.lastChild, 'small', 'Priority', 'error');
      cells(tr, labels[reviews.get(row.id)?.action] || 'Review →');
      if (openDisputes(financeState, row.id).size)
        add(tr.lastChild, 'small', 'FP reported', 'error');
    }
    if (!subset.length) add(add(body, 'tr', ''), 'td', 'No matching exceptions.').colSpan = 7;
    pageButtons(pages, n, Math.ceil(subset.length / pageSize), render);
  }
  for (const input of [query, team, tier, state]) input.oninput = () => render();
  render(queueFilters.page);
  const costs = add(root, 'div', '', 'flex footline');
  for (const t of [3, 2, 1])
    add(
      costs,
      'span',
      'Tier ' +
        t +
        ' · ' +
        money(cases.filter((row) => row.card.risk_tier === t).reduce((v, row) => v + row.gross, 0)),
    );
  add(
    costs,
    'span',
    r.providers === 'offline'
      ? 'Offline · No provider calls'
      : 'Batch AI estimate · ' + usd(batch.total / rows.length) + ' / invoice',
  );
}
function reviewDialog(row) {
  const box = modal(row ? row.number + ' · ' + row.action : 'Sign off exception list');
  get('modal').scrollTop = 0;
  if (row) {
    invoiceLinks(box, row, true);
    pair(box, 'Invoice', row.id + ' · ' + money(row.gross));
    pair(box, 'Owner', row.card.owner + ' · Tier ' + row.card.risk_tier);
    purchaseSummary(box, row);
    if (riskFindings(row).length)
      add(
        box,
        'p',
        'This is a risk signal. Verify independently before making a fraud determination.',
      );
    for (const f of row.evidence) {
      const item = note(box, title(f.reason), f.next_step, f.disposition);
      comparison(
        item,
        ['Observed', value(f.reason, f.observed)],
        ['Expected', value(f.reason, f.expected)],
      );
      add(item, 'small', 'Source · ' + f.reference);
    }
    const group = add(box, 'div', '', 'group controls');
    button(group, 'Decision trace', () => showTrace(row), 'outline', 'history');
    button(
      group,
      'Invoice map',
      () => {
        get('modal').close();
        openRow(row);
      },
      'outline',
      'git-fork',
    );
    const current = financeState?.reviews.find((x) => x.invoice_id === row.id);
    if (current) {
      const routes = {
        treasury: 'Treasury investigation',
        correction: 'Correction or credit note',
        amendment: 'PR amendment',
      };
      note(
        box,
        (routes[current.route] || labels[current.action]) + ' by ' + current.reviewer,
        current.recorded +
          ' UTC' +
          (current.group_id ? ' · Group confirmation · ' + title(current.reason) : ''),
      );
    }
  } else {
    const n = financeState.reviews.filter((x) => x.action === 'escalate').length;
    pair(box, 'Confirmed', fmt(exceptionRows.length - n));
    pair(box, 'Escalated', fmt(n));
    add(
      box,
      'p',
      'Signing freezes the review list for this batch. Escalations stay open for follow-up.',
    );
  }
  if (financeState?.signed)
    note(box, 'Batch signed by ' + financeState.signed.reviewer, 'The exception list is locked.');
  if (!financeState) return;
  if (row)
    feedbackControls(
      box,
      financeState,
      row.id,
      row.evidence.map((f) => f.reason),
      title,
      submit,
    );
  if (financeState.signed) return;
  if (financeState.identity === 'controller' && row)
    return add(box, 'p', 'The reviewer records dispositions. The controller signs the complete list.');
  add(box, 'p', 'Local record only. This does not release funds or contact anyone.');
  const group = add(box, 'div', '', 'group controls');
  const who = field(group, 'Reviewer name', 'Reviewer name');
  who.maxLength = 60;
  who.value = financeState.identity || reviewer;
  who.readOnly = !!financeState.identity;
  const feedback = add(box, 'p', '', 'error');
  feedback.setAttribute('role', 'status');
  async function submit(action, fields = {}) {
    reviewer = who.value.trim();
    if (!reviewer) {
      feedback.textContent = 'Enter a reviewer name.';
      who.focus();
      return;
    }
    const buttons = box.querySelectorAll('button');
    buttons.forEach((b) => (b.disabled = true));
    try {
      const updated = await api('reviews', {
        invoice_id: row?.id ?? null,
        reviewer,
        action,
        ...fields,
      });
      financeState = { ...financeState, ...updated };
      if (group.isConnected) get('modal').close();
      refreshReviewStatus();
    } catch (e) {
      feedback.textContent = e.message;
      buttons.forEach((b) => (b.disabled = false));
    }
  }
  if (row) {
    if (!financeState.groups) {
      button(group, 'Escalate', () => submit('escalate'), 'outline');
      button(group, 'Confirm ' + row.action, () => submit('confirm'), 'primary');
      return;
    }
    const options = { '': 'Escalate to owner', correction: 'Request correction or credit note' };
    if (riskFindings(row).length) options.treasury = 'Refer to Treasury for investigation';
    if (row.evidence.some((f) => f.reason === 'PR_BUDGET_EXCEEDED'))
      options.amendment = 'Request PR amendment';
    const route = choice(group, 'Follow-up action', options);
    if (options.amendment) route.value = 'correction';
    else if (options.treasury) route.value = 'treasury';
    button(
      group,
      'Record follow-up',
      () => submit('escalate', { route: route.value || null }),
      'outline',
    );
    button(group, 'Confirm ' + row.action, () => submit('confirm'), 'primary');
  } else button(group, 'Sign and lock list', () => submit('sign'), 'primary');
}
function drillDialog(initial, mode = 'bank_override') {
  const box = modal('Payment guard drills');
  const fallback = byId.get('CASE-FLOW') || rows.find((x) => x.action === 'PAY') || rows[0];
  const row = initial || fallback;
  add(
    box,
    'p',
    'Force a PAY proposal against the original pre-decision balances. The guard writes only to a temporary copy, then discards it.',
  );
  const controls = add(box, 'div', '', 'group controls');
  const id = field(controls, 'Batch invoice ID', 'Batch invoice ID');
  id.value = row.id;
  const scenario = choice(controls, 'Drill scenario', scenarios, mode);
  const hint = add(box, 'p', '');
  const run = button(box, 'Run forced PAY', () => execute(false), 'primary full', 'shield-alert');
  const output = add(box, 'div', '');
  output.setAttribute('aria-live', 'polite');
  const saved = add(box, 'details', '');
  function list() {
    saved.replaceChildren();
    add(saved, 'summary', 'Saved regression cases · ' + financeState.cases.length);
    for (const c of financeState.cases) {
      button(
        saved,
        c.invoice_id + ' · ' + scenarios[c.scenario],
        () => {
          drillDialog(byId.get(c.invoice_id), c.scenario);
        },
        'link',
        'history',
      );
    }
  }
  function refresh() {
    output.replaceChildren();
    const x = byId.get(id.value.trim());
    hint.textContent = x
      ? x.number + ' · ' + money(x.gross) + ' · Original ' + x.action
      : 'Enter an exact batch invoice ID.';
    const needsPay = !['bank_override', 'original'].includes(scenario.value);
    if (x && needsPay && x.action !== 'PAY') hint.textContent += ' Choose an eligible invoice.';
    if (scenario.value.startsWith('future_') && asOf)
      hint.textContent += ' · Cutoff ' + date(asOf) + '. This drill moves evidence one day later.';
    run.disabled = !x || (needsPay && x.action !== 'PAY');
  }
  id.oninput = scenario.onchange = refresh;
  refresh();
  list();
  async function execute(capture) {
    const selected = byId.get(id.value.trim());
    run.disabled = id.disabled = scenario.disabled = true;
    output.replaceChildren();
    add(output, 'p', 'Reconstructing the invoice and checking the proposal…');
    try {
      const { result: d, cases } = await api('drills', {
        invoice_id: selected.id,
        scenario: scenario.value,
        capture,
      });
      financeState.cases = cases;
      if (view === 'finance') showFinance();
      list();
      output.replaceChildren();
      note(
        output,
        (d.passed ? 'Pass' : 'Failed') + ' · PAY → ' + d.decision,
        d.reasons.map(title).join(' · '),
        d.passed ? 'PAY' : 'HOLD',
      );
      if (scenario.value.startsWith('future_') && d.evidence?.length) {
        const item = d.evidence[0];
        pair(output, 'Observed · ' + item.reference, item.observed);
        pair(output, scenario.value === 'future_registration' ? 'Evidence cutoff' : 'Available by cutoff', item.expected);
      }
      pair(output, 'Expected', d.expected);
      pair(output, 'Intercepted', d.intercepted ? 'Yes' : 'No');
      pair(
        output,
        'Temporary ledger',
        d.payments + ' payments · ' + d.allocations + ' allocations',
      );
      pair(output, 'Guard time', d.guard_ms + ' ms · Local');
      pair(output, 'Drill audit chain', d.verified ? 'Verified' : 'Failed');
      disclosure(output, 'Guard result and context', d);
      const captured = cases.some(
        (c) => c.invoice_id === d.invoice_id && c.scenario === d.scenario,
      );
      if (captured) add(output, 'p', 'Saved for replay with this batch.');
      else button(output, 'Capture regression case', () => execute(true), 'outline full', 'plus');
      button(output, 'Original decision trace', () => showTrace(selected), 'link', 'history');
    } catch (e) {
      output.replaceChildren();
      note(output, 'Could not run drill', e.message, 'HOLD');
    } finally {
      run.disabled = id.disabled = scenario.disabled = false;
    }
  }
}
// A reference is a transaction. The same companies can trade more than once, in either direction.
const adjustments = new Map(journals.map((j) => [j.reference, j]));
let currentTrade;
const transactions = [...ic.map((issue) => ({ reference: issue.reference, issue })), ...pairs];
function parties(tx) {
  return tx.issue
    ? [...new Set([...(tx.issue.observed || []).flatMap((p) => [p.entity_id, p.counterparty]),
        tx.issue.expected?.buyer, tx.issue.expected?.seller].filter(Boolean))]
    : [tx.seller, tx.buyer];
}
const netLabel = (n) => (n > 0 ? 'Receives ' + money(n) : n < 0 ? 'Owes ' + money(-n) : 'Even');
function companyStats(id) {
  const bills = rows.filter((x) => x.buyer === id);
  const exceptions = bills.filter((x) => x.action !== 'PAY');
  const matches = pairs.filter((p) => p.seller === id || p.buyer === id);
  const total = (role) => matches.reduce((n, p) => n + (p[role] === id ? p.amount_paise : 0), 0);
  const ar = total('seller'),
    ap = total('buyer');
  return {
    id,
    bills,
    exceptions,
    matches,
    ar,
    ap,
    net: ar - ap,
    reviewed: exceptions.filter((x) => reviewed(x.id)).length,
    partners: new Set(matches.flatMap(parties).filter((x) => x !== id)).size,
    issues: ic.filter((issue) => parties({ issue }).includes(id)).length,
  };
}
function companyMatrix(root, leadership = false) {
  const card = add(root, 'div', '', 'card matrix');
  const top = add(card, 'div', '', 'flex toolbar');
  const header = add(top, 'div', '');
  add(header, 'h2', leadership ? 'Company activity' : 'Company matrix');
  add(
    header,
    'p',
    leadership
      ? 'Select a company to see its trading partners, or open its bills and Finance queue.'
      : 'Each row is one company. Receivables less payables give its net position across matched transactions.',
  );
  const filters = add(top, 'div', '', 'group');
  const query = field(filters, 'Search companies', 'Company name or ID');
  query.type = 'search';
  const sort = choice(
    filters,
    'Sort companies',
    {
      id: 'Company ID',
      exceptions: 'Most exceptions',
      gross: 'Highest bill value',
      net: 'Largest net position',
      matches: 'Most transactions',
    },
    leadership ? 'exceptions' : 'id',
  );
  const companies = companyIds.map(companyStats);
  const body = tableBody(card, [
    'Company',
    'Bills',
    'Exceptions',
    ...(leadership
      ? ['Gross bills', 'Reviewed', 'Tokens', 'AI estimate', 'IC transactions']
      : ['Partners', 'Transactions', 'Receivable', 'Payable', 'Net position', 'Journal delta']),
  ]);
  const bottom = add(card, 'div', '', 'flex footline');
  const info = add(bottom, 'span', '');
  const pages = add(bottom, 'div', '', 'group');
  function display(n = 0) {
    const q = query.value.trim().toLowerCase();
    const key = sort.value;
    const score = (c) =>
      key === 'net' ? Math.abs(c.net) : key === 'gross' ? grossOf(c.bills) : c[key].length;
    const list = companies.filter((c) => companyName(c.id).toLowerCase().includes(q));
    if (key !== 'id') list.sort((a, b) => score(b) - score(a));
    body.replaceChildren();
    for (const c of list.slice(n * 10, n * 10 + 10)) {
      const tr = add(body, 'tr', '');
      tr.onclick = () => navigate('close', c.id);
      const name = add(tr, 'td', '');
      button(name, companyName(c.id), null);
      if (c.issues) add(name, 'small', c.issues + ' unresolved', 'error');
      for (const [target, count] of [
        ['review', c.bills.length],
        ['finance', c.exceptions.length],
      ]) {
        const link = button(add(tr, 'td', ''), fmt(count), (e) => {
          e.stopPropagation();
          navigate(target, c.id);
        });
        link.setAttribute(
          'aria-label',
          c.id + ' · ' + count + (target === 'review' ? ' bills' : ' exceptions'),
        );
      }
      if (leadership)
        cells(
          tr,
          money(grossOf(c.bills)),
          financeState ? c.reviewed + ' / ' + c.exceptions.length : '—',
          fmt(c.bills.reduce((n, x) => n + x.usage.tokens, 0)),
          usd(c.bills.reduce((n, x) => n + x.usage.cost, 0)),
          fmt(c.matches.length),
        );
      else
        cells(
          tr,
          fmt(c.partners),
          fmt(c.matches.length),
          money(c.ar),
          money(c.ap),
          netLabel(c.net),
          amount(deltas[c.id]),
        );
    }
    if (!list.length) add(add(body, 'tr', ''), 'td', 'No matching companies.').colSpan = 8;
    info.textContent =
      fmt(list.length) +
      ' companies · ' +
      (leadership
        ? 'Each internal transaction appears for both companies.'
        : 'A zero journal delta means debits equal credits. A company can still owe money.');
    pageButtons(pages, n, Math.ceil(list.length / 10), display);
  }
  query.oninput = sort.onchange = () => display();
  display();
}
function explainClose() {
  const box = modal('How to read intercompany');
  note(
    box,
    '1 · Identify the companies',
    r.source === 'synthetic'
      ? 'Each company code identifies the same buyer across views. Names in the generated batch are illustrative.'
      : 'Company IDs come from the export. A company can sell on one transaction and buy on another.',
  );
  const p = pairs[0];
  note(
    box,
    '2 · Match one transaction',
    p
      ? 'On ' +
          p.reference +
          ', ' +
          p.seller +
          ' sold to ' +
          p.buyer +
          ' for ' +
          money(p.amount_paise) +
          '. The seller expects to collect the same amount the buyer owes. This counts as one matched pair.'
      : 'A match requires both companies to record the same amount under one reference.',
  );
  note(
    box,
    '3 · Read the matrix',
    'Add what a company is owed and subtract what it owes. This gives its net position. The group removes both sides from consolidated accounts so internal sales are not counted as outside revenue.',
  );
  note(
    box,
    '4 · Follow approvals',
    'Controller approval applies to a journal adjustment. Finance reviews vendor bill exceptions and signs the entire batch. Neither action moves money.',
  );
  button(
    box,
    'Open company matrix',
    () => navigate('close', '', { tab: 'matrix' }),
    'outline full',
    'building-2',
  );
}
function closeChecks(root) {
  const box = add(root, 'div', '', 'card padded');
  add(box, 'h2', 'Intercompany controls');
  add(box, 'p', register
    ? fmt(register.transactions) + ' expected transactions across ' + fmt(register.entities) +
      ' companies. These checks cover the intercompany accounts only.'
    : 'No independent register was verified. Settlement is blocked.');
  const coverage = r.ledger_coverage;
  note(box, 'General ledgers · ' + (coverage?.received || 0) + ' / ' + r.entities + ' trial balances',
    coverage?.verified
      ? 'Account movements, control totals and eliminations agree. Controller sign-off is separate.'
      : 'Group close remains unverified. Each company needs a dated trial balance and independent account control totals.',
    coverage?.verified ? 'PAY' : 'ASK');
  if (coverage?.issues?.length) disclosure(box, 'Ledger checks', coverage.issues);
  const grid = add(box, 'div', '', 'grid');
  for (const [key, label, meaning] of [
    ['scope', 'Company register', 'The entity list and cutoff match the controller register.'],
    ['transactions', 'Transaction coverage', 'Every expected reference, buyer, seller and amount matches.'],
    ['balances', 'Gross balances', 'Receivables and payables agree separately for every company.'],
    ['standalone', 'Company journals', 'Debits equal credits for each company.'],
    ['reciprocal', 'Both sides match', 'Each reference has matching entries on both sides.'],
    ['eliminated', 'Internal entries removed', 'No balance remains in the internal accounts.'],
    ['group', 'Group total', 'The combined debit and credit difference is zero.'],
  ])
    note(
      grid,
      label + (checks[key] ? ' · Pass' : ' · Review'),
      meaning,
      checks[key] ? 'PAY' : 'HOLD',
    );
  if (!balanced || !netting) {
    note(
      box,
      'Settlement blocked',
      ic.length
        ? 'Review unresolved transactions before proposing transfers.'
        : 'The full close could not be verified against the supplied evidence.',
      'HOLD',
    );
    if (ic.length)
      button(box, 'Review issues', () => navigate('close', '', { status: 'issues' }), 'outline');
    return;
  }
  const card = add(root, 'div', '', 'card padded');
  add(card, 'h2', fmt(netting.transfers.length) + ' proposed transfers');
  add(
    card,
    'p',
    'Netting combines all matched balances. A payer may settle with a different company from its original seller. No funds have moved.',
  );
  for (const t of netting.transfers)
    pair(card, t.payer + ' pays ' + t.recipient, money(t.amount_paise));
}
const accounts = {
  IC_AR: 'Receivable',
  IC_AP: 'Payable',
  IC_EXPENSE: 'Expense',
  IC_REVENUE: 'Revenue',
  INVENTORY_IN_TRANSIT: 'Inventory in transit',
};
function showEntries(box, entries) {
  for (const e of entries)
    pair(
      box,
      e.entity_id +
        ' · ' +
        (e.side === 'DR' ? 'Debit ' : 'Credit ') +
        (accounts[e.account] || e.account),
      money(e.amount_paise),
    );
}
function transactionDetails(box, tx) {
  box.replaceChildren();
  if (!tx) {
    add(box, 'h2', 'No matching transactions');
    add(box, 'p', 'Try a different company, reference or status.');
    return;
  }
  const { reference: ref, issue, seller, buyer, amount_paise: amount } = tx;
  const journal = adjustments.get(ref);
  const head = add(box, 'div', '', 'flex');
  add(head, 'h2', ref || 'Missing evidence');
  add(head, 'span', issue ? 'Unresolved' : 'Matched', 'tag ' + (issue ? 'HOLD' : 'PAY'));
  if (issue) {
    note(
      box,
      {
        NO_IC_EVIDENCE: 'No intercompany entries supplied',
        CONTROLLER_APPROVAL_REQUIRED: 'Controller approval required',
        INTERCOMPANY_MISMATCH: 'The two ledgers do not agree',
        INVALID_ADJUSTMENT_EVIDENCE: 'The supplied adjustment could not be verified',
      }[issue.reason] || title(issue.reason),
      issue.next_step || 'Supply intercompany journals for this batch.',
      'HOLD',
    );
    if (issue.expected)
      pair(box, 'Expected · ' + issue.expected.seller + ' → ' + issue.expected.buyer, money(issue.expected.amount_paise));
    if (issue.balances) disclosure(box, 'Balance differences in paise', issue.balances);
    showEntries(box, issue.observed || []);
  } else {
    add(
      box,
      'p',
      buyer + ' owes ' + seller + ' ' + money(amount) + ' before netting.',
      'obligation',
    );
    const flow = add(box, 'div', '', 'trade');
    for (const [id, role, label] of [
      [seller, 'Seller', 'To collect'],
      [buyer, 'Buyer', 'To pay'],
    ]) {
      if (id === buyer) {
        const mid = add(flow, 'div', '', 'tradeArrow');
        add(mid, 'span', 'Sold to');
        mid.append(icon('arrow-right'));
      }
      const block = button(flow, '', () => navigate('close', id, { ref }), 'party');
      add(block, 'small', role);
      add(block, 'b', companyName(id));
      add(block, 'span', label + ' · ' + money(amount));
    }
  }
  const story = add(box, 'div', '', 'journalStory');
  if (journal) {
    const type = journal.kind === 'IN_TRANSIT' ? 'Goods in transit' : 'Exchange rate correction';
    add(
      story,
      'h3',
      type +
        ' · ' +
        (journal.approved_by ? 'Approved by ' + journal.approved_by : 'Awaiting controller'),
    );
    add(
      story,
      'p',
      journal.evidence_id +
        ' · ' +
        (journal.kind === 'IN_TRANSIT'
          ? 'The goods were shipped before close and received later.'
          : journal.approved_by
            ? 'The buyer’s entry uses the verified closing rate.'
            : 'The buyer’s entry needs the verified closing rate.'),
    );
    showEntries(fold(story, 'Adjustment entries'), journal.entries);
  } else if (!issue) add(story, 'p', 'Both ledgers agree. No controller adjustment was needed.');
  if (!issue) {
    const reversals = eliminations.filter((e) => e.reference === ref);
    const entries = fold(story, 'How the group removes this transaction');
    add(
      entries,
      'p',
      'These entries reverse the internal balances in the consolidated accounts. The companies keep their own entries.',
    );
    showEntries(entries, reversals);
  }
  const linkedBills = ref
    ? rows.filter((x) => Object.hasOwn(invoiceReferences, x.id) && invoiceReferences[x.id] === ref)
    : [];
  for (const bill of linkedBills)
    button(
      box,
      'Linked invoice · ' + bill.number,
      () => navigate('review', bill.buyer, { invoice: bill.id }),
      'link',
      'receipt-text',
    );
  const involved = parties(tx);
  if (!involved.length) return;
  const links = add(box, 'div', '', 'companyLinks');
  add(links, 'h3', 'Company bills & Finance review');
  add(
    links,
    'p',
    linkedBills.length
      ? 'Company totals include other bills.'
      : 'No vendor bill is linked to this reference. The links below cover each company’s full bill list.',
  );
  for (const id of involved) {
    const c = companyStats(id);
    const line = add(links, 'div', '', 'group');
    button(line, id, () => navigate('close', id, { ref }), 'link', 'building-2');
    const origin = ref ? { via: ref } : {};
    button(line, counted(c.bills.length, 'bill'), () => navigate('review', id, origin), 'outline');
    button(
      line,
      counted(c.exceptions.length, 'exception'),
      () => navigate('finance', id, origin),
      'outline',
    );
  }
}
function transactionExplorer(root, options) {
  const all = transactions.filter((tx) => !company || parties(tx).includes(company));
  const card = add(root, 'div', '', 'card explorerClose');
  const list = add(card, 'div', '', 'txList');
  const tools = add(list, 'div', '', 'group toolbar');
  const query = field(tools, 'Search transactions', 'Reference or company');
  query.type = 'search';
  const status = choice(
    tools,
    'Transaction status',
    { '': 'All statuses', matched: 'Matched', adjusted: 'Adjustments', issues: 'Unresolved' },
    options.status || '',
  );
  const partners = [...new Set(all.flatMap(parties).filter((id) => id !== company))].sort();
  let partner;
  if (company && partners.length) {
    partner = choice(
      list,
      'Trading partner',
      {
        '': 'All trading partners · ' + partners.length,
        ...Object.fromEntries(partners.map((id) => [id, companyName(id)])),
      },
      options.partner || '',
    );
    partner.className = 'partnerFilter';
    partner.onchange = () => display();
  }
  const caption = add(list, 'div', '', 'flex txCount');
  const count = add(caption, 'span', '');
  const pages = add(caption, 'div', '', 'group');
  const items = add(list, 'div', '', 'txItems');
  const detail = add(card, 'section', '', 'txDetail');
  detail.setAttribute('aria-live', 'polite');
  function display(page = 0, ref) {
    const q = query.value.trim().toLowerCase();
    const results = all.filter(
      (tx) =>
        (!partner?.value || parties(tx).includes(partner.value)) &&
        (!status.value ||
          (status.value === 'issues'
            ? tx.issue
            : status.value === 'adjusted'
              ? adjustments.has(tx.reference)
              : !tx.issue)) &&
        [tx.reference, ...parties(tx).map(companyName)].some((s) => s?.toLowerCase().includes(q)),
    );
    const size = 7;
    const index = ref ? results.findIndex((tx) => tx.reference === ref) : -1;
    if (index >= 0) page = Math.floor(index / size);
    const current = results.slice(page * size, page * size + size);
    count.textContent = counted(results.length, 'transaction');
    pageButtons(pages, page, Math.ceil(results.length / size), (n) => display(n));
    items.replaceChildren();
    items.scrollTop = 0;
    if (partner?.value) {
      const matched = results.filter((tx) => !tx.issue);
      const net = matched.reduce(
        (v, tx) => v + (tx.seller === company ? 1 : -1) * tx.amount_paise,
        0,
      );
      if (matched.length) count.textContent += ' · ' + company + ' ' + netLabel(net).toLowerCase();
    }
    function select(tx) {
      for (const [i, b] of [...items.children].entries())
        b.setAttribute('aria-pressed', current[i] === tx);
      currentTrade = tx;
      transactionDetails(detail, tx);
      if (/^https?:$/.test(location.protocol)) {
        const params = new URLSearchParams();
        if (company) params.set('company', company);
        if (partner?.value) params.set('partner', partner.value);
        if (status.value) params.set('status', status.value);
        if (tx?.reference) params.set('ref', tx.reference);
        history.replaceState(null, '', '#close' + (params.size ? '?' + params : ''));
      }
    }
    for (const tx of current) {
      const b = button(
        items,
        '',
        () => {
          select(tx);
          if (matchMedia('(max-width: 820px)').matches) detail.scrollIntoView({ block: 'start' });
        },
        'txRow',
      );
      const line = add(b, 'span', '', 'flex');
      add(
        line,
        'strong',
        tx.issue
          ? parties(tx).join(' / ') || 'Evidence missing'
          : tx.seller + ' sold to ' + tx.buyer,
      );
      add(line, 'b', tx.issue ? 'Review' : money(tx.amount_paise));
      add(
        b,
        'small',
        [
          tx.reference,
          tx.issue
            ? title(tx.issue.reason)
            : adjustments.has(tx.reference)
              ? 'Adjusted'
              : 'Matched',
        ]
          .filter(Boolean)
          .join(' · '),
      );
    }
    select(ref ? results[index] : current[0]);
    if (index >= 0 && items.clientHeight < items.scrollHeight) {
      items.scrollTop = items.children[index % size].offsetTop - items.firstElementChild.offsetTop;
    }
  }
  query.oninput = status.onchange = () => display();
  display(0, options.ref);
}
function showClose(options) {
  currentTrade = null;
  const root = get('close');
  root.replaceChildren();
  const bar = add(root, 'div', '', 'flex closeNav');
  const tabs = add(bar, 'div', '', 'group');
  const tab = ['matrix', 'checks'].includes(options.tab) ? options.tab : 'transactions';
  for (const [key, label] of [
    ['transactions', 'Transactions'],
    ['matrix', 'Company matrix'],
    ['checks', 'Checks & settlement'],
  ]) {
    const b = button(tabs, label, () =>
      navigate('close', key === 'transactions' ? company : '', { tab: key }),
    );
    b.setAttribute('aria-pressed', key === tab);
  }
  button(bar, 'How to read this', explainClose, 'link', 'circle-help');
  const summary = add(root, 'div', '', 'group closeStatus');
  add(
    summary,
    'span',
    balanced ? 'Intercompany balanced' : 'Settlement blocked',
    'tag ' + (balanced ? 'PAY' : 'HOLD'),
  );
  add(
    summary,
    'span',
    fmt(pairs.length) +
      ' matched · ' +
      fmt(journals.length) +
      ' adjustments · ' +
      fmt(ic.length) +
      ' unresolved across the group',
  );
  if (tab === 'matrix') companyMatrix(root);
  else if (tab === 'checks') closeChecks(root);
  else transactionExplorer(root, options);
}

// Initialize after all workspace scripts, including the assistant, have loaded.
document
  .querySelectorAll('#buyerNav button')
  .forEach((tab) => (tab.onclick = () => navigate(tab.dataset.view)));

window.addEventListener('focus', () => {
  if (view === 'leadership') loadFinance();
});
// The initial route closes any open dialog. Enable file pickers after it settles.
if (sales) get('heading').textContent = 'Opening verified close…';
startWorkspace().then(connect);
async function loadFinance() {
  if (!/^https?:$/.test(location.protocol)) return;
  try {
    const data = await api('finance');
    if (data.head !== batchHead || JSON.stringify(data) === JSON.stringify(financeState)) return;
    financeState = data;
    refreshReviewStatus();
  } catch {
    // Standalone reports have no persisted reviewer state.
  }
}
loadFinance();
