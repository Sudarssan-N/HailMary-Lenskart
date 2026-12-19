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

function drawMap(root, left, right, inspect, canvas = get('map')) {
  const mainMap = canvas.id === 'map';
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
    if (mainMap) get('scale').textContent = Math.round(zoom * 100) + '%';
  }
  function scale(factor) {
    zoom = Math.min(3, Math.max(0.5, zoom * factor));
    transform();
  }
  if (mainMap) {
    get('out').onclick = () => scale(1 / 1.2);
    get('in').onclick = () => scale(1.2);
    get('scale').onclick = () => {
      zoom = 1;
      dx = dy = 0;
      transform();
    };
    get('fit').onclick = renderMap;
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
      const n = card(item, x, y);
      const previous = item.parent && list.find((other) => other.data.key === item.parent);
      connections.push({ a: previous || hub, b: n, offset, side, previous: !!previous, item });
      list.push(n);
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

async function api(path, body) {
  const response = await fetch(
    '/api/' + path,
    body
      ? {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ...body, head: batchHead }),
        }
      : {},
  );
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
