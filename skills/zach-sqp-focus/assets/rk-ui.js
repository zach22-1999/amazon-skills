/* report_kit UI · 图表与格子组件（离线、无依赖，内联 SVG）
 * 数据由 <script type="application/json" id="rk-data"> 提供，图表从数据画出，避免手抄数字。
 * 所有函数：RK.xxx(目标选择器或元素, 行数组, 选项)；字段可写字段名或函数 row => 值。
 * 组件：bubble 气泡/散点 · columns 柱 · bars 横条列表 · heat 热力格 · matrix 状态矩阵 · meter 指数条
 *       actions 可勾选/可导出的操作单 · download 导出 CSV
 * 颜色写 CSS 变量名（如 'blue'、'orange' 或 'var(--rk-blue)'），亮暗模式自动跟随。 */
(function (global) {
  'use strict';
  var NS = 'http://www.w3.org/2000/svg';
  function $(t) { return typeof t === 'string' ? document.querySelector(t) : t; }
  function get(row, f) { return typeof f === 'function' ? f(row) : row == null ? undefined : row[f]; }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  function color(c) { if (!c) return 'var(--rk-gray)'; return /^(#|var\(|rgb|hsl)/.test(c) ? c : 'var(--rk-' + c + ')'; }
  function svg(w, h, label) { return '<svg viewBox="0 0 ' + w + ' ' + h + '" role="img" aria-label="' + esc(label || '图表') + '">'; }
  /* 按容器实际宽度出图，字号不随缩放变小 */
  function width(target, o, d) { if (o.width) return o.width; var el = $(target); var w = el && el.clientWidth; return w && w > 200 ? Math.round(w) : d; }
  function mount(target, html) { var el = $(target); if (!el) throw new Error('RK: 找不到 ' + target); el.classList.add('rk-chart'); el.innerHTML = html; return el; }

  var fmt = {
    pct: function (v, d) { return v == null || isNaN(v) ? '–' : (v * 100).toFixed(d == null ? 1 : d) + '%'; },
    idx: function (v) { return v == null || isNaN(v) ? '–' : Number(v).toFixed(2); },
    num: function (v) { return v == null || isNaN(v) ? '–' : Math.round(v).toLocaleString('en-US'); },
    signed: function (v, d) { return v == null || isNaN(v) ? '–' : (v > 0 ? '+' : '') + (v * 100).toFixed(d == null ? 0 : d) + '%'; },
    short: function (v) { if (v == null || isNaN(v)) return '–'; var a = Math.abs(v); if (a >= 1e8) return (v / 1e8).toFixed(1) + '亿'; if (a >= 1e4) return (v / 1e4).toFixed(a >= 1e5 ? 0 : 1) + '万'; return Math.round(v).toLocaleString('en-US'); },
    money: function (v, cur) { if (v == null || isNaN(v)) return '–'; var s = cur || '$'; return (v < 0 ? '-' : '') + s + (Math.abs(v) >= 1000 ? Math.round(Math.abs(v)).toLocaleString('en-US') : Math.abs(v).toFixed(Math.abs(v) < 10 ? 2 : 0)); }
  };

  function data(id) { var el = document.getElementById(id || 'rk-data'); return el ? JSON.parse(el.textContent) : null; }

  /* 气泡/散点：opts {x,y,r?,color?,label,xFmt,yFmt,xTitle,yTitle,corners:{tl,tr,bl,br},highlight?,tip?,height} */
  function bubble(target, rows, o) {
    o = o || {}; var W = width(target, o, 760), H = o.height || Math.round(W < 500 ? Math.max(300, W * 0.72) : Math.min(380, Math.max(260, W * 0.48))), L = 44, R = 16, T = 18, B = 38;
    var pts = rows.filter(function (r) { return get(r, o.x) != null && get(r, o.y) != null; });
    if (!pts.length) return mount(target, '<div class="rk-empty">没有可画的数据</div>');
    var xs = pts.map(function (r) { return get(r, o.x); }), ys = pts.map(function (r) { return get(r, o.y); });
    var xmax = o.xMax || Math.max.apply(null, xs) * 1.08, ymax = o.yMax || Math.max.apply(null, ys) * 1.18 || 1;
    var rs = o.r ? pts.map(function (r) { return get(r, o.r) || 0; }) : [], rmax = Math.max.apply(null, rs.concat([1e-9]));
    var xf = o.xFmt || fmt.short, yf = o.yFmt || fmt.pct;
    function X(v) { return L + (W - L - R) * v / xmax; } function Y(v) { return T + (H - T - B) * (1 - v / ymax); }
    var s = svg(W, H, o.ariaLabel);
    for (var i = 0; i <= 4; i++) { var yv = ymax * i / 4; s += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + Y(yv) + '" y2="' + Y(yv) + '" style="stroke:var(--rk-muted)"/><text x="' + (L - 8) + '" y="' + (Y(yv) + 4) + '" font-size="10" text-anchor="end" style="fill:var(--rk-muted-fg)">' + yf(yv, 0) + '</text>'; }
    for (var j = 0; j <= 4; j++) { var xv = xmax * j / 4; s += '<text x="' + X(xv) + '" y="' + (H - B + 16) + '" font-size="10" text-anchor="middle" style="fill:var(--rk-muted-fg)">' + xf(xv) + '</text>'; }
    if (o.xTitle) s += '<text x="' + (W - R) + '" y="' + (H - 4) + '" font-size="10" text-anchor="end" style="fill:var(--rk-muted-fg)">' + esc(o.xTitle) + '</text>';
    if (o.yTitle) s += '<text x="' + L + '" y="' + (T - 6) + '" font-size="10" style="fill:var(--rk-muted-fg)">' + esc(o.yTitle) + '</text>';
    var c = o.corners || {};
    if (c.tl) s += '<text x="' + (L + 8) + '" y="' + (T + 12) + '" font-size="10" style="fill:var(--rk-gray)">' + esc(c.tl) + '</text>';
    if (c.tr) s += '<text x="' + (W - R - 4) + '" y="' + (T + 12) + '" font-size="10" text-anchor="end" style="fill:var(--rk-gray)">' + esc(c.tr) + '</text>';
    if (c.bl) s += '<text x="' + (L + 8) + '" y="' + (H - B - 6) + '" font-size="10" style="fill:var(--rk-gray)">' + esc(c.bl) + '</text>';
    if (c.br) s += '<text x="' + (W - R - 4) + '" y="' + (H - B - 6) + '" font-size="10" text-anchor="end" style="fill:var(--rk-gray)">' + esc(c.br) + '</text>';
    var items = pts.map(function (r, k) {
      var rawLabel = String(get(r, o.label) || '');
      var dispLabel = W < 500 && rawLabel.length > 20 ? rawLabel.slice(0, 19) + '…' : rawLabel;
      return { r: r, label: rawLabel, disp: dispLabel, cx: X(get(r, o.x)), cy: Y(get(r, o.y)), rad: o.r ? 6 + 20 * Math.sqrt((rs[k] || 0) / rmax) : (o.size || 7), hl: o.highlight && o.highlight(r) };
    }).sort(function (a, b) { return b.rad - a.rad; });
    items.forEach(function (p) {
      s += '<circle cx="' + p.cx.toFixed(1) + '" cy="' + p.cy.toFixed(1) + '" r="' + p.rad.toFixed(1) + '" style="fill:' + color(o.color ? get(p.r, o.color) : 'blue') + ';fill-opacity:.85;stroke:var(--rk-card);stroke-width:1.5"><title>' + esc(o.tip ? o.tip(p.r) : p.label) + '</title></circle>';
    });
    var fSize = W < 500 ? 10 : 11, lh = fSize + 3;
    function textW(str) {
      var w = 0; for (var i = 0; i < str.length; i++) w += str.charCodeAt(i) > 127 ? fSize : fSize * 0.56;
      return w + 4;
    }
    function rectOverlap(a, b) { return !(a.x2 <= b.x1 || a.x1 >= b.x2 || a.y2 <= b.y1 || a.y1 >= b.y2); }
    function hitScore(box, owner) {
      var score = 0;
      for (var i = 0; i < placed.length; i++) if (rectOverlap(box, placed[i])) score += 100;
      for (var j = 0; j < items.length; j++) {
        var c = items[j];
        var pad = c === owner ? 0 : 2;
        var cb = { x1: c.cx - c.rad - pad, y1: c.cy - c.rad - pad, x2: c.cx + c.rad + pad, y2: c.cy + c.rad + pad };
        if (rectOverlap(box, cb)) score += c === owner ? 200 : 40;
      }
      if (box.x1 < L || box.x2 > W - 2 || box.y1 < T - 2 || box.y2 > H - B + 4) score += 500;
      return score;
    }
    var placed = [];
    // Place highlighted / larger bubbles first so key labels get the cleanest spot
    items.slice().sort(function (a, b) { return (b.hl ? 1 : 0) - (a.hl ? 1 : 0) || b.rad - a.rad; }).forEach(function (p) {
      var w = textW(p.disp), cands = [];
      var clamp = function (v, lo, hi) { return Math.max(lo, Math.min(hi, v)); };
      var midX = clamp(p.cx - w / 2, L + 2, Math.max(L + 2, W - w - 4));
      var dirs = [
        { x: p.cx + p.rad + 5, y: p.cy + fSize * 0.35, anchor: 'start', bx: p.cx + p.rad + 5 },
        { x: p.cx - p.rad - 5, y: p.cy + fSize * 0.35, anchor: 'end', bx: p.cx - p.rad - 5 - w },
        { x: midX + w / 2, y: p.cy - p.rad - 6, anchor: 'middle', bx: midX },
        { x: midX + w / 2, y: p.cy + p.rad + lh, anchor: 'middle', bx: midX }
      ];
      dirs.forEach(function (d) {
        [0, -1, 1, -2, 2, -3, 3].forEach(function (step) {
          var y = d.y + step * (lh + 1);
          var x = d.anchor === 'start' ? clamp(d.x, L + 2, Math.max(L + 2, W - w - 4))
            : d.anchor === 'end' ? clamp(d.x, w + L + 2, W - 4)
            : clamp(d.x, w / 2 + L + 2, Math.max(w / 2 + L + 2, W - w / 2 - 4));
          var bx = d.anchor === 'start' ? x : d.anchor === 'end' ? x - w : x - w / 2;
          cands.push({ x: x, y: y, anchor: d.anchor, x1: bx, y1: y - fSize, x2: bx + w, y2: y + 3, step: Math.abs(step) });
        });
      });
      var best = cands[0], bestScore = Infinity;
      for (var k = 0; k < cands.length; k++) {
        var sc = hitScore(cands[k], p) + cands[k].step * 4 + (cands[k].anchor === 'middle' ? 6 : 0);
        if (sc < bestScore) { bestScore = sc; best = cands[k]; if (sc === 0) break; }
      }
      placed.push(best);
      var dist = Math.hypot((best.x1 + best.x2) / 2 - p.cx, (best.y1 + best.y2) / 2 - p.cy);
      if (best.step >= 2 && dist > p.rad + 18) {
        var tx = clamp(p.cx, best.x1 + 4, best.x2 - 4), ty = best.y2 < p.cy ? best.y2 : best.y1;
        s += '<line x1="' + p.cx.toFixed(1) + '" y1="' + p.cy.toFixed(1) + '" x2="' + tx.toFixed(1) + '" y2="' + ty.toFixed(1) + '" style="stroke:var(--rk-border);stroke-width:1"/>';
      }
      s += '<text x="' + best.x.toFixed(1) + '" y="' + best.y.toFixed(1) + '" font-size="' + fSize + '" text-anchor="' + best.anchor + '" style="fill:var(--rk-fg);paint-order:stroke;stroke:var(--rk-card);stroke-width:3px;stroke-linejoin:round"' + (p.hl ? ' font-weight="700"' : '') + '>' + esc(p.disp) + '</text>';
    });
    return mount(target, s + '</svg>');
  }

  /* 柱：opts {label, series:[{key,name,color}], overlay?:true 叠放, fmt, height} */
  function columns(target, rows, o) {
    o = o || {}; var W = width(target, o, 360), H = o.height || 150, B = 20, n = rows.length || 1, ser = o.series || [];
    var mx = Math.max.apply(null, rows.map(function (r) { return Math.max.apply(null, ser.map(function (sr) { return get(r, sr.key) || 0; })); }).concat([1e-9]));
    var slot = (W - 10) / n, groupW = Math.min(30, slot - 6), bw = o.overlay ? groupW : groupW / ser.length;
    var s = svg(W, H + B, o.ariaLabel);
    rows.forEach(function (r, i) {
      var x0 = 5 + i * slot + (slot - groupW) / 2;
      ser.forEach(function (sr, k) {
        var v = get(r, sr.key), hgt = H * (v || 0) / mx, x = o.overlay ? x0 : x0 + k * bw;
        s += '<rect x="' + x.toFixed(1) + '" y="' + (H - hgt).toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + hgt.toFixed(1) + '" rx="2" style="fill:' + color(sr.color) + '"><title>' + esc(get(r, o.label) + ' ' + sr.name + '：' + (o.fmt || fmt.num)(v)) + '</title></rect>';
      });
      s += '<text x="' + (x0 + groupW / 2) + '" y="' + (H + 14) + '" font-size="9" text-anchor="middle" style="fill:var(--rk-muted-fg)">' + esc(get(r, o.label)) + '</text>';
    });
    return mount(target, s + '</svg>');
  }

  /* 横条列表：opts {label, series:[{key,name,color}], fmt, right: row=>html, highlight, max} */
  function bars(target, rows, o) {
    o = o || {}; var ser = o.series || [];
    if (!rows.length) return mount(target, '<div class="rk-empty">' + esc(o.empty || '没有数据') + '</div>');
    var mx = o.max || Math.max.apply(null, rows.map(function (r) { return Math.max.apply(null, ser.map(function (sr) { return get(r, sr.key) || 0; })); }).concat([1e-9]));
    var f = o.fmt || fmt.pct;
    var html = rows.map(function (r) {
      var lab = esc(get(r, o.label));
      return '<div style="display:grid;grid-template-columns:minmax(110px,1.2fr) 2fr ' + (o.right ? 'auto' : '') + ';gap:10px;align-items:center;padding:5px 0">' +
        '<div class="rk-small">' + (o.highlight && o.highlight(r) ? '<span class="rk-chip">' + lab + '</span>' : lab) + '</div><div style="display:flex;flex-direction:column;gap:3px">' +
        ser.map(function (sr) { var v = get(r, sr.key); return '<div class="rk-bar" title="' + esc(sr.name + ' ' + f(v)) + '"><span style="width:' + (100 * (v || 0) / mx).toFixed(1) + '%;background:' + color(sr.color) + '"></span></div>'; }).join('') +
        '</div>' + (o.right ? '<div>' + o.right(r) + '</div>' : '') + '</div>';
    }).join('');
    return mount(target, html);
  }

  /* 热力格：opts {label, cols:[{key,name}], pivot=1, span=0.5, fmt, highlight, lowColor='orange', highColor='blue'} */
  function heat(target, rows, o) {
    o = o || {}; var pv = o.pivot == null ? 1 : o.pivot, sp = o.span || 0.5, f = o.fmt || fmt.idx;
    var lo = color(o.lowColor || 'orange'), hi = color(o.highColor || 'blue');
    var s = '<div class="rk-table-wrap"><table class="rk-cells"><thead><tr><th class="l"></th>' + o.cols.map(function (c) { return '<th>' + esc(c.name) + '</th>'; }).join('') + '</tr></thead><tbody>';
    rows.forEach(function (r) {
      var lab = esc(get(r, o.label));
      s += '<tr><td class="l">' + (o.highlight && o.highlight(r) ? '<span class="rk-chip">' + lab + '</span>' : lab) + '</td>';
      o.cols.forEach(function (c) {
        var v = get(r, c.key);
        if (v == null) { s += '<td><span class="rk-cell thin" title="样本不足或不可比">–</span></td>'; return; }
        var k = Math.min(1, Math.abs(v - pv) / sp), a = Math.round(12 + 70 * k), bg = 'color-mix(in srgb, ' + (v < pv ? lo : hi) + ' ' + a + '%, transparent)';
        s += '<td><span class="rk-cell" style="background:' + bg + ';color:' + (k > 0.6 ? 'var(--rk-on-fill)' : 'inherit') + ';font-size:12px">' + f(v) + '</span></td>';
      });
      s += '</tr>';
    });
    return mount(target, s + '</tbody></table></div>');
  }

  /* 状态矩阵：opts {label, cols:[{id,name,title}], cell:(row,col)=>{state:'act|good|danger|pass|thin', text, title}, highlight} */
  function matrix(target, rows, o) {
    var s = '<div class="rk-table-wrap"><table class="rk-cells"><thead><tr><th class="l"></th>' + o.cols.map(function (c) {
      return '<th title="' + esc(c.title || '') + '"><span class="id">' + esc(c.id) + '</span>' + esc(c.name || '') + '</th>'; }).join('') + '</tr></thead><tbody>';
    rows.forEach(function (r) {
      var lab = esc(get(r, o.label));
      s += '<tr><td class="l">' + (o.highlight && o.highlight(r) ? '<span class="rk-chip">' + lab + '</span>' : lab) + '</td>';
      o.cols.forEach(function (c) { var x = o.cell(r, c) || { state: 'pass' }; s += '<td><span class="rk-cell ' + esc(x.state) + '" title="' + esc(x.title || '') + '">' + esc(x.text || '') + '</span></td>'; });
      s += '</tr>';
    });
    return mount(target, s + '</tbody></table></div>');
  }

  /* 指数条：items [{label,value}]，opts {pivot=1, max=1.5, fmt} —— 低于基准橙、高于蓝，竖线为基准 */
  function meter(target, items, o) {
    o = o || {}; var pv = o.pivot == null ? 1 : o.pivot, mx = o.max || 1.5, f = o.fmt || fmt.idx;
    return mount(target, items.map(function (it) {
      var v = it.value, w = v == null ? 0 : Math.min(100, 100 * v / mx);
      return '<div style="display:grid;grid-template-columns:84px 1fr 40px;gap:8px;align-items:center;font-size:12px;margin:6px 0"><span>' + esc(it.label) + '</span>' +
        '<div class="rk-bar" style="height:10px"><span style="width:' + w.toFixed(1) + '%;background:' + (v == null ? 'var(--rk-gray)' : v < pv ? 'var(--rk-orange)' : 'var(--rk-blue)') + '"></span><i style="left:' + (100 * pv / mx).toFixed(1) + '%"></i></div><b class="rk-num">' + f(v) + '</b></div>';
    }).join(''));
  }


  /* 导出 CSV（UTF-8 带 BOM，Excel 直接打开不乱码）。cols: [{key,name}]，key 可为函数 */
  function download(filename, rows, cols) {
    var q = function (v) {
      v = v == null ? '' : String(v);
      if (/^[=+\-@\t\r]/.test(v) && isNaN(Number(v))) v = "'" + v;   // 防 Excel 公式注入，纯数字（含负数）不加
      return /[",\r\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v;
    };
    var lines = [cols.map(function (c) { return q(c.name); }).join(',')].concat(rows.map(function (r) {
      return cols.map(function (c) { return q(get(r, c.key)); }).join(','); }));
    var blob = new Blob(['\ufeff' + lines.join('\r\n')], { type: 'text/csv;charset=utf-8' });
    var a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = filename;
    document.body.appendChild(a); a.click(); setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 0);
  }

  /* 操作单：可勾选完成、填负责人和备注、按列筛选、导出 CSV；进度存本机浏览器（不写回任何系统）。
     opts {id:'no', cols:[{key,name,cls?,render?}], filter:'where', badge:{key,cls:row=>类名}, storageKey, exportName} */
  function actions(target, rows, o) {
    var el = $(target), key = 'rk-actions:' + (o.storageKey || document.title), saved = {};
    try { saved = JSON.parse(localStorage.getItem(key) || '{}'); } catch (e) { saved = {}; }
    var current = '全部', idOf = function (r) { return String(get(r, o.id || 'no')); };
    function st(r) { return saved[idOf(r)] || (saved[idOf(r)] = { done: false, owner: r.owner || '', note: '' }); }
    function persist() { try { localStorage.setItem(key, JSON.stringify(saved)); } catch (e) { /* 本地存储不可用时只在本页有效 */ } }
    var values = o.filter ? ['全部'].concat(rows.map(function (r) { return get(r, o.filter); }).filter(function (v, i, a) { return v && a.indexOf(v) === i; })) : [];
    function draw() {
      var shown = rows.filter(function (r) { return current === '全部' || get(r, o.filter) === current; });
      var done = rows.filter(function (r) { return st(r).done; }).length;
      var h = '<div style="display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:10px"><div class="rk-chips">' +
        values.map(function (v) { return '<button class="rk-chip-btn' + (v === current ? ' on' : '') + '" data-f="' + esc(v) + '">' + esc(v) + '</button>'; }).join('') +
        '</div><div class="rk-meta"><span>已完成 ' + done + ' / ' + rows.length + '</span><button class="rk-btn primary" data-export>导出操作单 CSV</button></div></div>';
      h += '<div class="rk-table-wrap"><table class="rk-table compact rk-actions"><thead><tr><th>完成</th>' + o.cols.map(function (c) { return '<th class="' + (c.cls || '') + '">' + esc(c.name) + '</th>'; }).join('') +
        '<th>负责人</th><th>备注</th></tr></thead><tbody>';
      shown.forEach(function (r) {
        var s = st(r), id = esc(idOf(r));
        h += '<tr class="' + (s.done ? 'done' : '') + '"><td><input type="checkbox" name="done-' + id + '" data-done="' + id + '"' + (s.done ? ' checked' : '') + ' aria-label="标记完成"></td>' +
          o.cols.map(function (c) {
            var v = c.render ? c.render(r) : esc(get(r, c.key));
            if (o.badge && c.key === o.badge.key) v = '<span class="rk-badge ' + o.badge.cls(r) + '">' + v + '</span>';
            return '<td class="' + (c.cls || '') + '">' + v + '</td>'; }).join('') +
          '<td><input class="rk-input" name="owner-' + id + '" aria-label="负责人" data-owner="' + id + '" value="' + esc(s.owner) + '" placeholder="填写"></td>' +
          '<td><input class="rk-input" name="note-' + id + '" aria-label="备注" data-note="' + id + '" value="' + esc(s.note) + '" placeholder="执行情况"></td></tr>';
      });
      el.innerHTML = h + '</tbody></table></div><p class="rk-card-desc" style="margin-top:6px">进度只保存在这台电脑的浏览器里；要交接或归档请导出 CSV。所有动作需在后台核对后人工执行。</p>';
    }
    el.addEventListener('click', function (e) {
      var f = e.target.getAttribute('data-f');
      if (f != null) { current = f; draw(); }
      if (e.target.hasAttribute('data-export')) {
        download((o.exportName || '操作单') + '.csv', rows, o.cols.map(function (c) { return { key: c.key, name: c.name }; }).concat([
          { key: function (r) { return st(r).done ? '已完成' : '未完成'; }, name: '完成' },
          { key: function (r) { return st(r).owner; }, name: '负责人' }, { key: function (r) { return st(r).note; }, name: '备注' }]));
      }
    });
    el.addEventListener('change', function (e) {
      var t = e.target, id;
      if ((id = t.getAttribute('data-done')) != null) { saved[id].done = t.checked; persist(); draw(); }
      if ((id = t.getAttribute('data-owner')) != null) { saved[id].owner = t.value; persist(); }
      if ((id = t.getAttribute('data-note')) != null) { saved[id].note = t.value; persist(); }
    });
    el.classList.add('rk-chart'); draw(); return el;
  }

  global.RK = { data: data, fmt: fmt, esc: esc, bubble: bubble, columns: columns, bars: bars, heat: heat, matrix: matrix, meter: meter, actions: actions, download: download };
})(window);
