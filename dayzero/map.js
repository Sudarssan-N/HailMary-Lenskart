// SVG keeps the standalone report usable without scripts from a CDN.
function svg(parent, tag, attrs, text) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  if (text != null) node.textContent = text;
  parent.append(node);
  return node;
}
function icon(name, size = 24) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  node.setAttribute('class', 'icon');
  node.setAttribute('aria-hidden', 'true');
  node.setAttribute('viewBox', '0 0 24 24');
  svg(node, 'use', {
    href: '#i-' + name,
    width: size,
    height: size,
    x: (24 - size) / 2,
    y: (24 - size) / 2,
  });
  return node;
}
const types = {
  file: ['Source file', 'file-text', '#e2565b', '#fff0ee'],
  vendor: ['Vendor', 'store', '#396ede', '#eaf2ff'],
  entity: ['Buyer entity', 'building-2', '#8960e7', '#f1eaff'],
  pr: ['Purchase request', 'clipboard-list', '#8960e7', '#f1eaff'],
  po: ['Purchase order', 'clipboard-list', '#d18422', '#fff3df'],
  receipt: ['Goods receipt', 'package-check', '#0c9c80', '#e0f8f2'],
  action: ['Decision', 'shield-check', '#119978', '#e0f8f2'],
  HOLD: ['Decision', 'shield-alert', '#e14b60', '#ffe9ed'],
  ASK: ['Decision', 'circle-help', '#cb800b', '#fff1d8'],
  gross: ['Bill total', 'receipt-text', '#0b9c76', '#e1f8f0'],
  date: ['Invoice date', 'history', '#6958dc', '#eeebff'],
  history: ['Past payment', 'history', '#4867bc', '#e4efff'],
  invoice: ['Invoice', 'receipt-text', '#624bef', '#f0ebff'],
};

function drawMap(root, left, right, inspect, canvas = get('map'), lookup = get, fit = renderMap) {
  const mainMap = ['map', 'sales-map'].includes(canvas.id);
  const narrow = canvas.clientWidth < 560;
  const W = narrow ? 360 : 840,
    H = narrow ? 446 : 356;
  canvas.setAttribute('viewBox', '0 0 ' + W + ' ' + H);
  canvas.replaceChildren();
  const stage = svg(canvas, 'g', {}),
    paths = svg(stage, 'g', {});
  const centerY = narrow ? 166 : 160;
  let zoom = 1,
    dx = 0,
    dy = 0,
    drag;
  function transform() {
    stage.setAttribute(
      'transform',
      'translate(' +
        (dx + W / 2) +
        ' ' +
        (dy + centerY) +
        ') scale(' +
        zoom +
        ') translate(' +
        -W / 2 +
        ' ' +
        -centerY +
        ')',
    );
    if (mainMap) lookup('scale').textContent = Math.round(zoom * 100) + '%';
  }
  function scale(factor) {
    zoom = Math.min(3, Math.max(0.5, zoom * factor));
    transform();
  }
  if (mainMap) {
    lookup('out').onclick = () => scale(1 / 1.2);
    lookup('in').onclick = () => scale(1.2);
    lookup('scale').onclick = () => {
      zoom = 1;
      dx = dy = 0;
      transform();
    };
    lookup('fit').onclick = fit;
  }
  transform();

  const nodes = [];
  function card(data, x, y, main = false) {
    const [type, symbol, color, background] = types[data.kind];
    const w = narrow ? (main ? 182 : 158) : main ? 194 : 184,
      h = main ? 80 : 62;
    const g = svg(stage, 'g', {
      class: 'node',
      tabindex: 0,
      role: 'button',
      'aria-label': type + ' ' + data.value,
    });
    const node = { g, x, y, w, h, data };
    nodes.push(node);
    g.setAttribute('transform', 'translate(' + x + ' ' + y + ')');
    svg(g, 'title', {}, type + ' · ' + data.value);
    if (main)
      svg(g, 'rect', {
        x: -w / 2 - 6,
        y: -h / 2 - 6,
        width: w + 12,
        height: h + 12,
        rx: 19,
        fill: '#e8e4ff',
        stroke: '#dcd6ff',
      });
    svg(g, 'rect', {
      class: 'surface',
      x: -w / 2,
      y: -h / 2,
      width: w,
      height: h,
      rx: 13,
      fill: main ? '#5d48ea' : 'white',
      stroke: main ? '#5946e4' : '#dce0ed',
      'stroke-width': 1.2,
    });
    const size = main ? 42 : 34,
      ix = -w / 2 + (narrow ? 10 : 14),
      tx = ix + size + 10;
    svg(g, 'rect', {
      x: ix,
      y: -size / 2,
      width: size,
      height: size,
      rx: 10,
      fill: main ? '#ffffff29' : background,
    });
    const use = icon(symbol, 24);
    const is = main ? 24 : 19;
    for (const [k, v] of Object.entries({
      x: ix + (size - is) / 2,
      y: -is / 2,
      width: is,
      height: is,
      color: main ? 'white' : color,
    }))
      use.setAttribute(k, v);
    g.append(use);
    function line(text, y, size, weight, fill) {
      const el = svg(g, 'text', { x: tx, y, fill, 'font-size': size, 'font-weight': weight }, text);
      const space = w / 2 - tx - 8;
      if (el.getComputedTextLength() > space) {
        let n = text.length;
        while (n > 1 && el.getComputedTextLength() > space)
          el.textContent = text.slice(0, --n) + '…';
      }
    }
    line(data.label || type, main ? -14 : -5, 12.5, 500, main ? '#eeebff' : '#656e84');
    line(data.value, main ? 6 : 14, main ? 18 : narrow ? 13 : 15, 700, main ? '#fff' : '#20263b');
    if (main) line(data.caption, 24, 14, 600, 'white');
    node.activate = () => {
      nodes.forEach((n) => n.g.classList.toggle('chosen', n === node && !main));
      inspect(data);
    };
    g.onkeydown = (e) => {
      if (['Enter', ' '].includes(e.key)) {
        e.preventDefault();
        node.activate();
      }
    };
    g.onclick = (e) => {
      if (!mainMap || !e.detail) node.activate();
    };
    return node;
  }
  const hub = card(root, W / 2, centerY, true);
  const connections = [];
  function branch(items, side) {
    const list = [];
    items.forEach((item, i) => {
      const offset = i - (items.length - 1) / 2;
      const x = narrow
        ? W / 2 + side * 88
        : W / 2 + side * (items.length === 3 && i === 1 ? 292 : 263);
      const mobileY = items.length === 3 ? [45, 283, 365] : [45, 283];
      const y = narrow ? mobileY[i] : centerY + offset * (items.length === 2 ? 151 : 101);
      list.push(card(item, x, y));
    });
    items.forEach((item, i) => {
      const offset = i - (items.length - 1) / 2;
      const n = list[i];
      const previous = item.parent && list.find((other) => other.data.key === item.parent);
      connections.push({ a: previous || hub, b: n, offset, side, previous: !!previous, item });
    });
  }
  branch(left, -1);
  branch(right, 1);
  function redraw() {
    paths.replaceChildren();
    for (const { a, b, offset, side, previous, item } of connections) {
      const vertical = previous || narrow;
      const dir = Math.sign(b.y - a.y) || 1;
      // On phones the last pair connects via the gap between the two columns.
      const bottom = narrow && offset === 1 && !previous;
      const outside = narrow && previous && a.y < centerY && b.y > centerY;
      let x1 = vertical ? (previous ? a.x : a.x + side * 53) : a.x + (side * a.w) / 2;
      const y1 = vertical ? a.y + (dir * a.h) / 2 : a.y + offset * 20;
      let x2 = vertical ? b.x : b.x - (side * b.w) / 2;
      let y2 = vertical ? b.y - (dir * b.h) / 2 : b.y;
      if (bottom) {
        x1 = a.x + side * 5;
        x2 = b.x - (side * b.w) / 2;
        y2 = b.y;
      }
      if (outside) {
        x1 += side * 39;
        x2 += side * 39;
      }
      const mx = (x1 + x2) / 2,
        my = (y1 + y2) / 2;
      const curve = vertical ? [x1, my, x2, my] : [mx, y1, mx, y2];
      const stroke = item.alert ? '#ee8d98' : '#aaa2ed';
      const d = bottom
        ? 'M' + x1 + ' ' + y1 + ' V' + (y2 - 10) + ' Q' + x1 + ' ' + y2 + ' ' + x2 + ' ' + y2
        : 'M' + x1 + ' ' + y1 + ' C' + curve.join(' ') + ' ' + x2 + ' ' + y2;
      svg(paths, 'path', {
        d,
        fill: 'none',
        stroke,
        'stroke-width': 1.8,
        'stroke-dasharray': item.alert ? '5 4' : 'none',
      });
      for (const [cx, cy] of [
        [x1, y1],
        [x2, y2],
      ])
        svg(paths, 'circle', { cx, cy, r: 3.6, fill: 'white', stroke, 'stroke-width': 1.8 });
      if (!vertical && item.edge) {
        const label = svg(
          paths,
          'text',
          {
            x: mx,
            y: my + 4,
            fill: '#717694',
            'font-size': 12,
            'text-anchor': 'middle',
            'font-weight': 500,
          },
          item.edge,
        );
        const width = label.getComputedTextLength() + 14;
        const rect = svg(paths, 'rect', {
          x: mx - width / 2,
          y: my - 10,
          width,
          height: 20,
          rx: 7,
          fill: '#fbfbff',
        });
        paths.insertBefore(rect, label);
      }
    }
  }
  redraw();
  function point(event) {
    return new DOMPoint(event.clientX, event.clientY).matrixTransform(
      canvas.getScreenCTM().inverse(),
    );
  }
  canvas.onpointerdown = (e) => {
    if (e.button !== 0 || !mainMap) return;
    const n = nodes.find((n) => n.g.contains(e.target));
    drag = { n, start: point(e), x: n ? n.x : dx, y: n ? n.y : dy, moved: false };
    canvas.setPointerCapture(e.pointerId);
  };
  canvas.onpointermove = (e) => {
    if (!drag) return;
    const p = point(e),
      ax = p.x - drag.start.x,
      ay = p.y - drag.start.y;
    if (!drag.moved && Math.hypot(ax, ay) < 4) return;
    drag.moved = true;
    const n = drag.n;
    if (n) {
      n.x = drag.x + ax / zoom;
      n.y = drag.y + ay / zoom;
      n.g.setAttribute('transform', 'translate(' + n.x + ' ' + n.y + ')');
      redraw();
    } else {
      dx = drag.x + ax;
      dy = drag.y + ay;
      transform();
    }
  };
  canvas.onpointerup = () => {
    if (drag?.n && !drag.moved) drag.n.activate();
    drag = null;
  };
  canvas.onpointercancel = () => {
    drag = null;
  };
}

// Shared rendering helpers for the local dashboards.
const fmt = (n) => n.toLocaleString('en-IN');
const money = (n) => (n / 100).toLocaleString('en-IN', { style: 'currency', currency: 'INR' });

function add(parent, tag, text, cls = '') {
  const el = document.createElement(tag);
  el.className = cls;
  el.textContent = text;
  parent.append(el);
  return el;
}

const date = (s) =>
  s
    ? new Date(s + 'T00:00:00').toLocaleDateString('en-GB', {
        day: 'numeric',
        month: 'short',
        year: 'numeric',
      })
    : '—';

function button(box, text, handler, cls = '', symbol) {
  const b = add(box, 'button', text, cls);
  if (symbol) b.prepend(icon(symbol));
  b.onclick = handler;
  return b;
}
function pair(box, label, text) {
  const row = add(box, 'div', '', 'pair flex');
  add(row, 'span', label);
  add(row, 'b', text);
}
function note(box, heading, body, cls = '') {
  const block = add(box, 'div', '', 'note ' + cls);
  add(block, 'div', heading, 'group').prepend(
    icon(cls === 'HOLD' ? 'triangle-alert' : cls === 'PAY' ? 'circle-check' : 'info'),
  );
  if (body) add(block, 'p', body);
  return block;
}
function disclosure(box, label, data) {
  const el = add(box, 'details', '');
  add(el, 'summary', label);
  add(el, 'pre', JSON.stringify(data, null, 2));
}

function pageButtons(parent, index, total, change) {
  parent.replaceChildren();
  if (total <= 1) return;
  button(parent, '', () => change(index - 1), 'square', 'chevron-left').disabled = index === 0;
  parent.firstChild.setAttribute('aria-label', 'Previous page');
  add(parent, 'span', index + 1 + ' / ' + total);
  button(parent, '', () => change(index + 1), 'square', 'chevron-right').disabled =
    index === total - 1;
  parent.lastChild.setAttribute('aria-label', 'Next page');
}

function panel(root, label, action, handler) {
  const card = add(root, 'section', '', 'card summaryPanel');
  const line = add(card, 'div', '', 'flex');
  add(line, 'h2', label);
  if (action) button(line, action, handler, 'link', 'arrow-up-right');
  return card;
}
function stack(parent, parts) {
  const line = add(parent, 'div', '', 'stack');
  const total = parts.reduce((sum, [value]) => sum + value, 0);
  for (const [value, color, label] of parts) {
    if (!value) continue;
    const bar = add(line, 'span', '', color);
    bar.style.flex = (100 * value) / total + ' 1 0';
    bar.title = label;
  }
}

async function api(path, body, head = batchHead) {
  const headers = {};
  if (path.startsWith('orders')) {
    if (remember(cutoffKey)) headers['X-Cutoff'] = remember(cutoffKey);
    if (salesDigest) headers['X-Archive'] = salesDigest;
  }
  if (body) headers['Content-Type'] = 'application/json';
  const response = await fetch('/api/' + path, {
    method: body ? 'POST' : 'GET',
    headers,
    body: body ? JSON.stringify({ ...body, head }) : undefined,
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Request failed. Reload the page.');
  return data;
}
function tableBody(parent, headers, cls = 'inspectable') {
  const table = add(add(parent, 'div', '', 'scroll'), 'table', '', cls);
  const head = add(add(table, 'thead', ''), 'tr', '');
  for (const h of headers) add(head, 'th', h);
  return add(table, 'tbody', '');
}
function cells(tr, ...items) {
  for (const text of items) add(tr, 'td', text);
}
function tile(parent, label, number, detail, color, symbol, handler) {
  const cls = 'card metric ' + color;
  const t = handler ? button(parent, '', handler, cls) : add(parent, 'div', '', cls);
  const line = add(t, 'div', '', 'group');
  add(line, 'span', '', 'badge').append(icon(symbol));
  add(line, 'span', label);
  add(t, 'b', number);
  add(t, 'small', detail);
  return t;
}
function choice(parent, label, options, selected) {
  const sel = add(parent, 'select', '');
  sel.setAttribute('aria-label', label);
  for (const [key, text] of Object.entries(options)) add(sel, 'option', text).value = key;
  if (selected !== undefined) sel.value = selected;
  return sel;
}
function field(parent, label, placeholder) {
  const input = add(parent, 'input', '');
  input.setAttribute('aria-label', label);
  input.placeholder = placeholder;
  return input;
}
function listOptions(values, label) {
  return { '': label, ...Object.fromEntries([...new Set(values)].sort().map((s) => [s, s])) };
}

function comparison(box, first, second) {
  const grid = add(box, 'div', '', 'splitAmounts');
  for (const [label, text] of [first, second]) {
    const block = add(grid, 'div', '');
    add(block, 'small', label);
    add(block, 'b', text);
  }
}

const amount = (n) => (n == null ? '—' : money(n));
const statusTone = { EXCEPTION: 'HOLD', PENDING: 'ASK', CLOSED: 'PAY' };
const orderReasons = {
  PG_AMOUNT: 'Gateway amount mismatch',
  COD_AMOUNT: 'COD amount mismatch',
  BULK_AMOUNT: 'Bulk amount mismatch',
  DUPLICATE_REMIT: 'Duplicate remittance',
  COD_REMIT_MISSING: 'COD remittance missing',
  JIT_MISSING: 'JIT evidence missing',
};
const findings = (o) =>
  [...new Set([o.errors, o.gaps].filter(Boolean).join('|').split('|').filter(Boolean))]
    .map((key) => (Object.hasOwn(orderReasons, key) ? orderReasons[key] : title(key)))
    .join(' · ');

// Both workspaces record acknowledgements independently of their source ledgers.
function openDisputes(state, id) {
  const flags = new Map();
  for (const event of state?.feedback || []) {
    if (event.invoice_id !== id) continue;
    if (event.action === 'false_positive') flags.set(event.reason, event);
    else flags.delete(event.reason);
  }
  return flags;
}
function feedbackControls(box, state, id, codes, label, submit) {
  if (!state.feedback) return;
  const flags = openDisputes(state, id);
  const events = state.feedback.filter((e) => e.invoice_id === id);
  for (const item of flags.values())
    note(box, 'False positive reported · ' + label(item.reason), item.explanation, 'ASK');
  if (events.length) {
    const history = add(box, 'details', '');
    add(history, 'summary', 'Feedback history · ' + events.length);
    for (const e of events.slice().reverse()) {
      add(history, 'b', label(e.reason) + (e.action === 'retract' ? ' · Retracted' : ' · Flagged'));
      add(history, 'p', e.explanation);
      add(history, 'small', e.reviewer + ' · ' + e.recorded + ' UTC');
    }
  }
  if (state.signed || state.identity === 'controller') return;
  const form = add(box, 'div', '', 'feedbackForm');
  add(form, 'small', state.identity ? 'Select a finding and explain the evidence.' : 'Select a finding, explain the evidence and enter your reviewer name below.');
  const reason = choice(
    form,
    'Disputed finding',
    Object.fromEntries([...new Set(codes)].filter(Boolean).map((key) => [key, label(key)])),
  );
  const why = add(form, 'textarea', '');
  why.setAttribute('aria-label', 'Reason for feedback');
  why.maxLength = 500;
  why.rows = 2;
  const save = button(
    form,
    '',
    () => {
      if (!why.value.trim()) return why.focus();
      submit(flags.has(reason.value) ? 'retract' : 'false_positive', {
        reason: reason.value,
        explanation: why.value.trim(),
      });
    },
    'primary',
  );
  function update() {
    const retract = flags.has(reason.value);
    why.placeholder = retract
      ? 'Why should this report be withdrawn?'
      : 'Why is this finding incorrect? Include a supporting reference.';
    save.textContent = retract ? 'Retract report' : 'Save false positive';
    save.disabled = !why.value.trim();
  }
  reason.onchange = () => {
    why.value = '';
    update();
  };
  why.oninput = update;
  update();
  add(
    form,
    'small',
    'Feedback leaves the finding and decision in place. Review the exception separately.',
  );
  const toggle = button(
    box,
    flags.size ? 'Update feedback' : 'Mark false positive',
    () => {
      form.hidden = !form.hidden;
      if (!form.hidden) why.focus();
    },
    'link',
  );
  form.before(toggle);
  form.hidden = true;
}
function confirmGroups(parent, state, include, label, refresh, endpoint = 'reviews') {
  if (!state?.groups || state.signed || state.identity === 'controller') return;
  const groups = state.groups
    .map((g) => ({
      ...g,
      members: g.members.filter((m) => include(m, g)),
    }))
    .filter((g) => g.members.length > 1)
    .sort((a, b) => b.members.length - a.members.length);
  if (!groups.length) return;
  button(
    parent,
    'Confirm by reason',
    () => {
      const box = modal('Confirm by reason');
      add(
        box,
        'p',
        'Includes unreviewed matches across all filtered pages. Mixed findings, evidence gaps and disputed findings require individual review.',
      );
      const group = choice(
        box,
        'Reason group',
        Object.fromEntries(
          groups.map((g, n) => [
            n,
            label(g.reason) + ' · ' + g.disposition + ' · ' + g.members.length,
          ]),
        ),
      );
      group.className = 'full';
      const preview = add(box, 'div', '', 'groupPreview');
      const line = add(box, 'div', '', 'group controls');
      const name = field(line, 'Reviewer name', 'Reviewer name');
      name.value = state.identity || reviewer;
      name.readOnly = !!state.identity;
      name.maxLength = 60;
      const error = add(box, 'p', '', 'error');
      const confirm = button(
        line,
        '',
        async () => {
          reviewer = name.value.trim();
          if (!reviewer) {
            error.textContent = 'Enter a reviewer name.';
            return name.focus();
          }
          group.disabled = confirm.disabled = true;
          const { reason, disposition, members } = groups[group.value];
          try {
            const updated = await api(
              endpoint,
              {
                action: 'confirm_group',
                reviewer,
                reason,
                disposition,
                invoice_ids: members.map((m) => m.id),
              },
              state.head,
            );
            if (line.isConnected) get('modal').close();
            refresh(updated);
          } catch (e) {
            error.textContent = e.message;
            group.disabled = confirm.disabled = false;
          }
        },
        'primary',
      );
      function show() {
        const { members, disposition } = groups[group.value];
        preview.replaceChildren();
        const sales = disposition === 'EXCEPTION';
        pair(
          preview,
          sales ? 'Order value' : 'Gross billed',
          members.some((m) => m.amount == null)
            ? 'Incomplete'
            : money(members.reduce((v, m) => v + m.amount, 0)),
        );
        pair(
          preview,
          sales ? 'Stores' : 'Companies',
          fmt(new Set(members.map((m) => m.scope)).size),
        );
        const body = tableBody(preview, [
          sales ? 'Order' : 'Invoice ID',
          sales ? 'Store' : 'Company',
          'Amount',
        ]);
        for (const m of members)
          cells(add(body, 'tr', ''), m.id, m.scope, m.amount == null ? 'Unknown' : money(m.amount));
        add(
          preview,
          'small',
          'This records one acknowledgement per row. It never changes the source decision or releases funds.',
        );
        confirm.textContent = 'Confirm ' + members.length + ' · ' + disposition;
      }
      group.onchange = show;
      show();
    },
    'outline',
    'clipboard-list',
  );
}
function sampleCard(parent, sample, open) {
  if (!sample) return;
  const line = add(parent, 'section', '', 'card cases');
  const info = add(line, 'div', '');
  add(info, 'h2', 'Source checks · ' + sample.passed + ' / ' + sample.total + ' agree');
  add(
    info,
    'small',
    'Status and finding codes checked against 12 selected exceptions and 3 controls in the organisers’ synthetic ZIP. This small sample cannot measure overall accuracy.',
  );
  button(
    line,
    'Inspect labels',
    () => {
      const box = modal('Source checks · Order close');
      add(
        box,
        'p',
        'Two reported exceptions per category checked against original feeds, plus two closed orders and a pending bank batch. These are project review labels.',
      );
      for (const item of sample.cases) {
        const detail = note(
          box,
          item.expected.flat().join(' · ') + (item.passed ? ' · Agrees' : ' · Mismatch'),
          item.basis,
          item.passed ? 'PAY' : 'HOLD',
        );
        if (!item.passed)
          add(detail, 'p', 'Observed · ' + (item.observed?.flat().join(' · ') || 'Missing'));
        button(
          detail,
          'Order ' + item.order,
          () => {
            get('modal').close();
            open(item.order);
          },
          'link',
        );
      }
    },
    'outline',
    'list-tree',
  );
}
