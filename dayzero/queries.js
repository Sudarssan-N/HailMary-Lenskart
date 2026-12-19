// The recorded guard result is the only source of payment status and evidence.
const riskCodes = new Set([
  'GRN_REUSED',
  'FICTITIOUS_VENDOR_SIGNAL',
  'BANK_CHANGE_UNVERIFIED',
  'SPLIT_INVOICE_SUSPECTED',
  'PROMPT_INJECTION_DETECTED',
  'DUP_EXACT',
  'DUP_NEAR',
  'PRIOR_DOCUMENT',
  'SENDER_MISMATCH',
]);
const riskFindings = (row) => row.evidence.filter((f) => riskCodes.has(f.reason));
const stepOf = (row, name) => row.steps.find((s) => s.step === name);
const signalNames = {
  unreviewed_text: 'Invoice note',
  beneficiary: 'Bank details',
  registration: 'Registration',
  previous_number: 'Repeated number',
  total: 'Invoice total',
};
function comparisonFor(row, f) {
  if (f.reason === 'DOCUMENT_MISMATCH' && f.observed === 'conflicting gross') {
    const amount = docs(row)
      .find((d) => d.source === f.reference)
      ?.spans.find((s) => s.field === 'gross' && s.value != null && s.value !== row.gross);
    if (amount) return [money(amount.value), money(row.gross)];
  }
  return [value(f.reason, f.observed), value(f.reason, f.expected)];
}
function findingSummary(row, f) {
  const [actual, expected] = comparisonFor(row, f);
  switch (f.reason) {
    case 'PROMPT_INJECTION_DETECTED':
      return 'The source contained an instruction that could influence processing.';
    case 'BANK_CHANGE_UNVERIFIED':
      return 'The bank details could not be verified against the vendor record.';
    case 'FICTITIOUS_VENDOR_SIGNAL':
      return (
        'The vendor and an employee share the same ' +
        f.observed.replace('employee overlap on ', '').replace(', ', ' and ') +
        ' reference.'
      );
    case 'SENDER_MISMATCH':
      return 'The sender or reply address did not match the vendor’s registered domain.';
    case 'SPLIT_INVOICE_SUSPECTED':
      return (
        'Together with ' +
        f.reference +
        ', the total of ' +
        actual +
        ' crosses the ' +
        expected +
        ' approval limit.'
      );
    case 'PR_BUDGET_EXCEEDED':
      return (
        f.reference +
        ' had ' +
        expected +
        ' available. This bill exceeds it by ' +
        money(Number(f.observed) - Number(f.expected)) +
        '.'
      );
    case 'APPROVAL_REQUIRED':
      return 'The amount of ' + actual + ' reached the approval threshold of ' + expected + '.';
    case 'DUP_EXACT':
      return 'The invoice number matches the earlier submission ' + f.reference + '.';
    case 'DUP_NEAR':
      return 'This looks similar to ' + expected + ' on record ' + f.reference + '.';
    case 'DOCUMENT_MISMATCH':
      if (f.observed === 'conflicting gross' && actual !== f.observed)
        return 'The bill shows ' + actual + ', but the batch records ' + expected + '.';
      break;
    case 'QTY_EXCEEDS_RECEIPT':
      return 'The billed quantity was ' + actual + ', while receipts covered ' + expected + '.';
    case 'PRICE_ABOVE_PO':
    case 'PRICE_BELOW_PO':
      return 'The billed unit price was ' + actual + '. The order specified ' + expected + '.';
    case 'DOCUMENT_REVIEW':
      return 'The document needs a manual check of its line items.';
  }
  return title(f.reason) + '. The check found ' + actual + ' and expected ' + expected + '.';
}

function explainRow(row, focus) {
  const intro = row.number + ' · ' + row.vendor + ' · ' + row.buyer + '\n';
  const findings = riskFindings(row);
  const result =
    row.action === 'PAY'
      ? 'All guard checks passed. The ledger recorded a simulated net payment of ' +
        money(row.net) +
        '. No money moved.'
      : actions[row.action] + '. No simulated payment was made.';
  if (focus === 'vendor')
    return (
      intro +
      'Vendor ' +
      row.vendor +
      ' billed ' +
      row.buyer +
      ' for ' +
      money(row.gross) +
      '. ' +
      (row.po ? 'The order reference is ' + row.po + '. ' : '') +
      result
    );
  if (focus === 'purchase') {
    const lines = row.paths.map((p) =>
      [
        p.pr || 'PR not supplied',
        p.po,
        p.receipts.length ? p.receipts.join(', ') : 'No matching GRN',
        row.number,
      ].join(' → '),
    );
    lines.push(
      row.receipt ? 'Claimed GRN · ' + row.receipt : 'Receipt quantities are pooled by PO.',
    );
    if (row.budget) {
      const b = row.budget;
      lines.push(
        'Approved ' +
          money(b.approved) +
          ' · already used ' +
          money(b.spent) +
          ' · available ' +
          money(b.remaining) +
          ' · billed ' +
          money(row.gross) +
          '.',
      );
      const over = row.evidence.find((e) => e.reason === 'PR_BUDGET_EXCEEDED');
      if (over) lines.push(findingSummary(row, over) + ' ' + over.next_step);
    }
    return intro + lines.join('\n') + '\n' + result;
  }
  if (focus === 'match') {
    const match = stepOf(row, 'three_way_match');
    return (
      intro +
      'The three-way match compared this invoice with ' +
      (row.po || 'the purchase order') +
      ' and goods receipts. Its proposal was “' +
      actions[match.proposal] +
      '”. ' +
      result
    );
  }
  if (focus === 'screen') {
    const screen = stepOf(row, 'screen');
    const flags = screen.flags.map((s) => signalNames[s] || title(s));
    return (
      intro +
      (flags.length
        ? 'Screening flagged ' + flags.join(' · ') + '.'
        : 'Screening raised no flags.') +
      ' Its proposal was “' +
      actions[screen.proposal] +
      '”. The guard then checked the underlying records independently. ' +
      result
    );
  }
  if (focus === 'risk') {
    if (!findings.length)
      return (
        intro +
        'I found no fraud flags in the recorded checks. That cannot rule out fraud. ' +
        result
      );
    return (
      intro +
      'I found ' +
      findings.length +
      (findings.length === 1 ? ' risk signal' : ' risk signals') +
      '. This does not establish fraud. ' +
      result +
      '\n' +
      findings.map((f) => findingSummary(row, f)).join(' ') +
      '\n' +
      findings.map((f) => f.next_step).join(' ')
    );
  }
  if (!row.evidence.length) return intro + result;
  if (focus === 'next')
    return (
      intro +
      'Assigned to ' +
      row.card.owner +
      '.\n' +
      [...new Set(row.evidence.map((f) => f.next_step))].join(' ')
    );
  const reasons = row.evidence.map((f) => findingSummary(row, f));
  return (
    intro +
    result +
    '\n' +
    reasons.join(' ') +
    (findings.length ? ' These signals do not prove fraud.' : '') +
    '\n' +
    row.card.owner +
    ' · ' +
    row.evidence[0].next_step
  );
}

// Match whole identifiers, preferring the longest match (CASE-FLOW-A over CASE-FLOW).
// Never let a model supply a record ID or pick one of several matching bills.
const words = (text) =>
  text
    .normalize('NFKC')
    .toLowerCase()
    .match(/[\p{L}\p{N}]+/gu) || [];
const lookup = new Map();
let maxWords = 1;
function indexKey(key, kind, row) {
  const parts = words(key);
  if (!parts.length) return;
  maxWords = Math.max(maxWords, parts.length);
  const id = parts.join(' ');
  if (!lookup.has(id)) lookup.set(id, new Map());
  const group = lookup.get(id);
  if (!group.has(kind)) group.set(kind, new Set());
  group.get(kind).add(row);
}
for (const row of rows) {
  for (const key of [row.id, row.number, ...docs(row).map((d) => d.source)])
    indexKey(key, 'invoice', row);
  for (const po of row.po.split(', ')) indexKey(po, 'order', row);
  indexKey(row.vendor, 'vendor', row);
  for (const path of row.paths || []) {
    if (path.pr) indexKey(path.pr, 'purchase', row);
    for (const ref of path.receipts) indexKey(ref, 'purchase', row);
  }
}
const buyers = typeof companyIds === 'undefined' ? new Set(rows.map((r) => r.buyer)) : companyIds;
for (const id of buyers) {
  indexKey(id, 'entity', id);
  if (typeof companyNames !== 'undefined' && Object.hasOwn(companyNames, id))
    indexKey(companyNames[id], 'entity', id);
  if (typeof companyAliases !== 'undefined' && Object.hasOwn(companyAliases, id))
    for (const alias of companyAliases[id]) indexKey(alias, 'entity', id);
}
function resolveQuery(text, current = '') {
  const raw = words(text).join(' ');
  const clear = /\ball (?:companies|entities)\b|\bclear (?:company|entity)(?: filter)?\b/.test(raw);
  const switching =
    /\b(?:switch|change|set|focus) (?:the )?(?:(?:company|entity) )?(?:to|on)\b/.test(raw);
  const tokens = words(
    raw.replace(/\ball (?:companies|entities)\b|\bclear (?:company|entity)(?: filter)?\b/g, ' '),
  );
  const namedBuyers = new Set();
  const terms = [];
  let matches = null,
    specific = false,
    unknown = false;
  for (let i = 0; i < tokens.length;) {
    let n = Math.min(maxWords, tokens.length - i);
    let group;
    while (n && !(group = lookup.get(tokens.slice(i, i + n).join(' ')))) n--;
    if (group) {
      const prev = terms.at(-1);
      const kind =
        (prev === 'vendor' || prev === 'supplier') && group.has('vendor')
          ? 'vendor'
          : group.has('invoice')
            ? 'invoice'
            : group.keys().next().value;
      const found = group.get(kind);
      if (kind === 'entity') {
        for (const id of found) namedBuyers.add(id);
        terms.push('entity');
        i += n;
        continue;
      }
      specific ||= kind === 'invoice' || kind === 'order' || kind === 'purchase';
      matches = matches ? matches.filter((r) => found.has(r)) : [...found];
      terms.push(kind === 'purchase' ? 'procurement' : kind);
      i += n;
    } else {
      const part = tokens[i++];
      if (/\d/.test(part)) unknown = true;
      terms.push(part);
    }
  }
  const intent = terms.join(' ');
  // "This vendor" refers to the current selection. A named vendor must resolve.
  if (!matches) {
    const target = intent.match(/\b(?:bills|invoices|payments) (?:for|from|to) (\w+)/);
    if (
      target &&
      !/^(this|the|that|same|all|my|these|selected|current|those|vendor|supplier|company|entity|review|fraud|risk)$/.test(
        target[1],
      )
    )
      unknown = true;
    const named = intent.match(
      /(?<!this |that |the |same |current |selected )\b(?:vendor|supplier|invoice|bill) (?:id |no |number )?(\w+)/,
    );
    if (
      named &&
      !/^(bills|invoices|network|review|map|status|number|details|trace|decision|risk|paid|on|for|in|is|was|has|with|to|from|of|and|held|match|fraud|name|stack|payment|total|amount|due)$/.test(
        named[1],
      )
    )
      unknown = true;
  }
  const ambiguous = namedBuyers.size > 1 || (clear && namedBuyers.size > 0);
  const explicit = clear || namedBuyers.size === 1;
  if (
    !explicit &&
    (switching ||
      (/\b(?:company|entity) (?:called |named )?[a-z]+$/.test(intent) &&
        !/\b(?:company|entity) (summary|overview|bills|invoices|holds|payments|map|network|is)$/.test(
          intent,
        )))
  )
    unknown = true;
  const scope = clear ? '' : namedBuyers.values().next().value || current;
  if (scope && matches) matches = matches.filter((r) => r.buyer === scope);
  return { matches, specific, unknown, intent, scope, explicit, ambiguous };
}
const selectors = {
  all: () => true,
  summary: () => true,
  risk: (row) => riskFindings(row).length > 0,
  budget: (row) => row.evidence.some((f) => f.reason === 'PR_BUDGET_EXCEEDED'),
  duplicate: (row) => row.evidence.some((f) => /^(DUP_|PRIOR_DOCUMENT)/.test(f.reason)),
  bank: (row) => row.evidence.some((f) => f.reason === 'BANK_CHANGE_UNVERIFIED'),
  tax: (row) => row.evidence.some((f) => /^(GST|ITC_|EINVOICE_|HSN_|IRP_|TAX_)/.test(f.reason)),
  unpaid: (row) => row.action !== 'PAY',
  PAY: (row) => row.action === 'PAY',
  HOLD: (row) => row.action === 'HOLD',
  ASK: (row) => row.action === 'ASK',
};
const topics = [
  ['budget', /\b(over budget|budget breaches|overruns|exceed\w* .{0,15}budget)\b/],
  ['duplicate', /\b(duplicates?|repeated|twice)\b/],
  ['bank', /\b(bank|beneficiary)\b/],
  ['tax', /\b(tax|gst|gstin|hsn)\b/],
  ['risk', /\b(fraud\w*|risk\w*|suspicious|scam|red flags?|flagged)\b/],
  ['unpaid', /\b(unpaid|not paid|weren t paid)\b/],
  ['HOLD', /\b(hold|holds|held|blocked|stopped)\b/],
  ['ASK', /\b(input|clarification|pending|ask)\b/],
  ['PAY', /\b(paid|eligible|payable|approved|pay)\b/],
];
function localPlan({ intent: q, matches, specific, explicit }) {
  for (const [focus, pattern] of [
    ['network', /\b(vendor network|supplier network|vendor map)\b/],
    ['map', /\b(map|relationships?)\b/],
    ['close', /\bintercompany\b/],
    ['uploads', /\b(uploads|uploaded bills)\b/],
    ['finance', /\bfinance\b/],
    ['review', /\b(invoice review|dashboard|home)\b/],
  ])
    if (pattern.test(q)) return { tool: 'open_view', focus };
  if (!specific && /\b(summary|summari[sz]e|overview|breakdown|total exposure)\b/.test(q))
    return { tool: 'find_invoices', focus: 'summary' };
  const topic = topics.find(([, pattern]) => pattern.test(q))?.[0];
  const plural = /\b(all|list|invoices|payments|bills|cases|ones|those|them|these|how many)\b/.test(
    q,
  );
  const current = /\b(this|it|that|selected|current|why|explain|is there|was|my)\b/.test(q);
  const vendor = /\b(vendor|supplier)\b/.test(q);
  if (
    !specific &&
    (explicit ||
      plural ||
      (matches && matches.length > 1) ||
      (!matches && topic && !current && /\b(show|find|search|any)\b/.test(q)))
  )
    return { tool: 'find_invoices', focus: topic || 'all' };
  if (
    !matches &&
    !topic &&
    !/\b(why|explain|pr|grn|budget|requisition|procurement|invoice|bill|screen|screening|payment|verdict|status|decis\w*|trace|next|do|owner|match|receipt|order|vendor|supplier|how|evidence|details|who)\b/.test(
      q,
    )
  )
    return null;
  const focus = /\b(pr|grn|budget|requisition|procurement|purchase request)\b/.test(q)
    ? 'purchase'
    : /\b(screen|screening)\b/.test(q)
      ? 'screen'
      : ['risk', 'duplicate', 'bank'].includes(topic)
        ? 'risk'
        : /\b(next|owner|resolve|fix|responsible|do i do)\b/.test(q)
          ? 'next'
          : /\b(match|matching|receipts?|purchase order|po)\b/.test(q)
            ? 'match'
            : vendor && (!matches || /\b(who|which)\b/.test(q))
              ? 'vendor'
              : 'decision';
  return { tool: 'inspect_invoice', focus };
}

// A provider can choose a read operation, never its company, record IDs or amounts.
function scopedPlan(resolved, proposed, previousFocus) {
  const local = localPlan(resolved);
  const repeat =
    resolved.explicit && !resolved.specific && /\b(same|those|these|them)\b/.test(resolved.intent);
  if (repeat && local?.focus === 'all') return { tool: 'find_invoices', focus: previousFocus };
  if (local?.focus === 'purchase') return local;
  if (local?.tool === 'find_invoices') {
    if (local.focus !== 'all') return local;
    if (resolved.explicit && proposed?.tool !== 'find_invoices') return local;
  }
  return proposed || local;
}

// Pick a read-only tool family before resolving records. An ERP store is never a buyer.
function questionWorkspace(text, resolved, current, owner) {
  const q = words(text).join(' ');
  const term = text.toUpperCase().match(/\b(?:R?IHK[A-Z0-9]+|\d{9,})\b/)?.[0];
  const store = text.toUpperCase().match(/\bHK[A-Z0-9]{4}\b/)?.[0];
  const salesIntent =
    term ||
    store ||
    /\b(order close|order to (bank|cash)|sales?|hit the bank|reached the bank|stores?|settlements?|gateway|cod|cash on delivery|refunds?|mt940|lkin)\b/.test(
      q,
    ) ||
    /\borders?\b/.test(q.replace(/\bpurchase orders?\b/g, ''));
  const buyerIntent =
    resolved.matches ||
    /\b(procurement|purchasing|purchase|payables?|bills?|suppliers?|vendors?|holds?|held|budget|pr|po|grn|intercompany|uploads?|company summary|invoice review)\b/.test(
      q,
    );
  const change =
    /^(?:(?:please|now|can you|go|switch|take me|return|move|open|show me|show|back|to|the) )*(order close|sales|orders|procurement|purchasing|payables)(?: flow| workspace| tab)?$/.test(
      q,
    );
  if (resolved.ambiguous)
    return { error: 'Choose one buyer at a time. The current selection is unchanged.' };
  const scoped =
    resolved.explicit || /\b(same|current|this|selected|that) (company|buyer|entity)\b/.test(q);
  if (salesIntent && scoped && resolved.scope && resolved.scope !== owner)
    return {
      error:
        'Order close only covers ' +
        owner +
        '. There are no sales records for ' +
        resolved.scope +
        ' in this snapshot. Your procurement selection is unchanged.',
    };
  if (
    salesIntent &&
    !scoped &&
    !term &&
    !store &&
    !buyerIntent &&
    /\b(?:orders?|sales|settlements?) (?:for|in) (?!all\b|the\b|this\b|lkin\b|store\b|hk[a-z0-9]{4}\b)\w+/.test(
      q,
    )
  )
    return {
      error:
        'Unknown order scope. Choose a store from the matrix or use ' +
        owner +
        ' for the full snapshot.',
    };
  if (salesIntent && buyerIntent && (!resolved.specific || term || store))
    return {
      error:
        'Choose order close or procurement for this question. Their source records have different owners.',
    };
  if (salesIntent && !resolved.specific) return { orders: true, change, term, store };
  if (buyerIntent || resolved.explicit) return { orders: false, change };
  return { orders: current === 'sales', change: false };
}
