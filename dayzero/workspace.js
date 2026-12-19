// Only navigation references survive a refresh, keyed by the verified procurement ledger.
const orderPages = ['leadership', 'stores', 'orders', 'settlements', 'finance'];
function remember(key, value) {
  try {
    const name = 'dayzero/' + r.control_checks.head + '/' + key;
    if (value === undefined) return sessionStorage.getItem(name);
    sessionStorage.setItem(name, value);
  } catch {
    // Private browsing may disable storage. In-page switching still works.
  }
}
function buyerLabel() {
  return company ? companyName(company) : 'All companies';
}
function setWorkspace(section) {
  const buying = section === 'procurement';
  const overview = section === 'overview';
  get('procurement').hidden = !buying;
  get('workspace').hidden = buying;
  get('cutoffBar').hidden = buying || !get('cutoffBar').childElementCount;
  get('buyerNav').hidden = !buying;
  get('salesNav').hidden = section !== 'orders';
  get('sectionNav').hidden = overview;
  get('buyerTools').hidden = !buying;
  get('lookup').hidden = buying;
  get('source').hidden = buying;
  get('status').hidden = !buying;
  get('buyerCode').hidden = !company;
  get('buyerCode').textContent = company;
  get('buyerTab').title = 'Procurement · ' + buyerLabel();
  get('guideDock').classList.remove('compact');
  get('footer').textContent = 'Day Zero  ·  Finance close  ·  Simulation only  ·  No funds moved';
  for (const [tab, current] of [
    ['buyerTab', buying],
    ['salesTab', section === 'orders'],
    ['overviewTab', overview],
  ])
    get(tab).setAttribute('aria-pressed', String(current));
  const label = buying
    ? 'Procurement · ' + buyerLabel()
    : (overview ? 'Overview' : 'Order close') +
      ' · ' +
      sales.owner() +
      (company ? '  /  Buyer saved · ' + company : '');
  get('guideCompany').textContent = label;
  if (sales) remember('company', company);
  // Previous messages stay readable. A link must never silently change its buyer or ledger.
  const scope = (buying ? 'buyer/' : 'orders/') + company;
  if (messages.dataset.scope !== scope) {
    for (const b of messages.querySelectorAll('.reply button'))
      b.disabled = b.closest('.reply').dataset.scope !== scope;
    if (messages.childElementCount) add(messages, 'small', label, 'toolCall');
    messages.dataset.scope = scope;
  }
  if (!get('conversation').hidden) suggest();
}
function resumeBuyer() {
  const id = active?.id || remember('bill/' + company);
  navigate('review', company, inCompany(byId.get(id)) ? { invoice: id } : {});
}
function openLinkedTab() {
  const [key, query] = location.hash.slice(1).split('?');
  const { company: selected, ...options } = Object.fromEntries(new URLSearchParams(query));
  if (sales && (!key || orderPages.includes(key))) {
    return sales.open(key || 'leadership', options, true);
  }
  const id = key.replace(/^ap-/, '');
  const available = [...get('buyerNav').querySelectorAll('button')].some(
    (t) => t.dataset.view === id,
  );
  navigate(available ? id : 'review', selected || '', options, true);
}
async function startWorkspace() {
  if (sales) {
    const saved = remember('company');
    if (companyIds.includes(saved)) company = saved;
    try {
      await sales.start();
      get('workflows').hidden = false;
      get('overviewTab').onclick = () => sales.open('leadership');
      get('salesTab').onclick = () => sales.resume();
      get('buyerTab').onclick = resumeBuyer;
    } catch (e) {
      sales = null;
      navigate('review', company);
      note(get('review'), 'Order close unavailable', e.message, 'HOLD');
      return;
    }
  }
  window.addEventListener('hashchange', openLinkedTab);
  openLinkedTab();
}
function procurementOverview(parent) {
  const items = companyRows();
  const box = add(parent, 'section', '', 'card buyerSummary');
  const info = add(box, 'div', '');
  add(info, 'h2', 'Procurement · ' + buyerLabel()).prepend(icon('clipboard-list'));
  add(info, 'p', fmt(r.entities) + ' buyers · Simulated payments' + (asOf ? ' · ' + asOf : ''));
  if (!company && register)
    button(info, fmt(pairs.length) + (pairs.length === 1 ? ' intercompany match · ' : ' intercompany matches · ') + (balanced ? 'Checks passed' : 'Review required'),
      () => navigate('close', '', { tab: 'checks' }), 'link', 'arrow-left-right');
  for (const [key, label] of [
    ['all', 'Supplier bills'],
    ['HOLD', 'On hold'],
    ['ASK', 'Needs input'],
    ['PAY', 'Eligible'],
  ]) {
    const count = items.filter(selectors[key]).length;
    const link = button(
      box,
      '',
      () => navigate('review', company, { decision: key }),
      'buyerStat ' + key,
    );
    add(link, 'b', fmt(count));
    add(link, 'span', label);
  }
  button(box, 'Review bills', resumeBuyer, 'outline', 'arrow-right');
}
