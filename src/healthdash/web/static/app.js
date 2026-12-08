/* healthdash page: fetches /api/dashboard and draws it. Values reach the DOM only via
   textContent / d3 .text(), never innerHTML. */
(function () {
  'use strict';
  const parse = d3.utcParse('%Y-%m-%d');
  const fDate = d3.utcFormat('%-d %b');
  const fDateLong = d3.utcFormat('%-d %b %Y');
  const f1 = d3.format('.1f'), fInt = d3.format(',.0f'), fS2 = d3.format('+.2f'),
        fSInt = d3.format('+,.0f');
  const C = { s1: 'var(--s1)', s2: 'var(--s2)', s3: 'var(--s3)', muted: 'var(--muted-mark)',
              crit: 'var(--crit)' };
  const SERIES = [C.s1, C.s2, C.s3];
  const $ = (id) => document.getElementById(id);
  const fmt = (v, f) => (v == null ? '—' : f(v));
  const muscleName = (m) => m.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());
  let DATA = null;

  // ---- helpers -------------------------------------------------------------------------
  function svgIn(el, w, h, label) {
    el.replaceChildren();
    return d3.select(el).append('svg').attr('width', w).attr('height', h)
      .attr('viewBox', `0 0 ${w} ${h}`).attr('role', 'img').attr('aria-label', label);
  }
  function textW(svg, strs) {
    const t = svg.append('text'); let m = 0;
    strs.forEach((s) => { t.text(s); m = Math.max(m, t.node().getComputedTextLength()); });
    t.remove(); return m;
  }
  function grid(svg, y, ticks, x0, x1) {
    svg.append('g').attr('class', 'hd-grid').selectAll('line').data(ticks).join('line')
      .attr('x1', x0).attr('x2', x1).attr('y1', (d) => y(d)).attr('y2', (d) => y(d));
  }
  function yAxis(svg, y, ticks, f, x0) {
    svg.append('g').attr('class', 'hd-axis').attr('transform', `translate(${x0},0)`)
      .call(d3.axisLeft(y).tickValues(ticks).tickFormat(f).tickSize(0).tickPadding(6))
      .call((a) => a.select('.domain').remove());
  }
  function xAxis(svg, axis, y0) {
    svg.append('g').attr('class', 'hd-axis').attr('transform', `translate(0,${y0})`)
      .call(axis.tickSizeOuter(0));
  }
  function vbar(x0, w, y0, y1, r = 4) {
    const s = y1 <= y0 ? 1 : -1; r = Math.min(r, w / 2, Math.abs(y0 - y1));
    return `M${x0},${y0}V${y1 + s * r}Q${x0},${y1} ${x0 + r},${y1}H${x0 + w - r}Q${x0 + w},${y1} ${x0 + w},${y1 + s * r}V${y0}Z`;
  }
  function hbar(y0, h, x0, x1, r = 4) {
    r = Math.min(r, h / 2, Math.max(0, x1 - x0));
    return `M${x0},${y0}H${x1 - r}Q${x1},${y0} ${x1},${y0 + r}V${y0 + h - r}Q${x1},${y0 + h} ${x1 - r},${y0 + h}H${x0}Z`;
  }
  function tip(el) {
    const t = document.createElement('div'); t.className = 'hd-tip'; t.hidden = true; el.appendChild(t);
    return {
      show(x, y, title, rows) {
        t.replaceChildren();
        const h = document.createElement('div'); h.className = 'hd-tip-h'; h.textContent = title; t.appendChild(h);
        rows.forEach(([k, v, c]) => {
          const r = document.createElement('div'); r.className = 'hd-tip-r';
          if (c) { const s = document.createElement('i'); s.className = 'hd-sw'; s.style.background = c; r.appendChild(s); }
          const a = document.createElement('span'); a.textContent = k;
          const b = document.createElement('b'); b.textContent = v;
          r.append(a, b); t.appendChild(r);
        });
        t.hidden = false;
        const W = el.clientWidth, tw = t.offsetWidth;
        t.style.left = Math.max(0, x + 14 + tw > W ? x - 14 - tw : x + 14) + 'px';
        t.style.top = Math.max(0, y - 12) + 'px';
      },
      hide() { t.hidden = true; },
    };
  }
  function cross(el, svg, x, rows, W, H, m, content) {
    const tp = tip(el);
    const line = svg.append('line').attr('class', 'hd-cross').attr('y1', 8).attr('y2', H - m.b).style('opacity', 0);
    const bis = d3.bisector((r) => r.date).center;
    svg.append('rect').attr('x', m.l).attr('y', 0).attr('width', Math.max(0, W - m.l - m.r))
      .attr('height', H - m.b).attr('fill', 'transparent')
      .on('pointermove', (ev) => {
        const [px, py] = d3.pointer(ev, svg.node());
        const r = rows[bis(rows, x.invert(px))]; if (!r) return;
        const cx = x(r.date); line.attr('x1', cx).attr('x2', cx).style('opacity', 1);
        const [t, l] = content(r); tp.show(cx, py, t, l);
      })
      .on('pointerleave', () => { line.style('opacity', 0); tp.hide(); });
  }
  function bandHover(el, svg, x, rows, H, m, content) {
    const tp = tip(el);
    svg.append('g').selectAll('rect').data(rows).join('rect')
      .attr('x', (r) => x(r.week) - (x.step() - x.bandwidth()) / 2).attr('width', x.step())
      .attr('y', 0).attr('height', H - m.b).attr('fill', 'transparent')
      .on('pointermove', (ev, r) => { const [, py] = d3.pointer(ev, svg.node()); const [t, l] = content(r); tp.show(x(r.week) + x.bandwidth(), py, t, l); })
      .on('pointerleave', () => tp.hide());
  }
  function weekAxis(x, weeks, W, m) {
    const every = Math.ceil(weeks.length / Math.max(2, Math.floor((W - m.l - m.r) / 64)));
    return d3.axisBottom(x).tickValues(weeks.filter((w, i) => i % every === 0)).tickFormat((s) => fDate(parse(s)));
  }
  function empty(el, msg) {
    const p = document.createElement('p'); p.className = 'hd-empty'; p.textContent = msg; el.replaceChildren(p);
  }
  function setGood(el, good) { el.classList.toggle('hd-good', good === true); el.classList.toggle('hd-bad', good === false); }

  // ---- text ----------------------------------------------------------------------------
  function drawText(D) {
    const k = D.kpi, band = D.weight_band.pct;
    const warn = D.flags.filter((f) => f.status === 'warn').length;
    const parts = [];
    if (k.trend_kg != null) parts.push(`Trend weight is ${f1(k.trend_kg)} kg`);
    if (k.rate_pct != null) parts.push(`changing ${fS2(k.rate_pct)}% per week last full week (band ${fS2(band[0])} to ${fS2(band[1])}%)`);
    let s = parts.join(', ') + (parts.length ? '. ' : '');
    if (k.kcal_7d != null) s += `Calories averaged ${fInt(k.kcal_7d)} kcal over the last 7 days` + (k.kcal_target_7d ? ` against a target of ${fInt(k.kcal_target_7d)}` : '') + '. ';
    if (k.tdee != null) s += `Estimated TDEE ${fInt(k.tdee)} kcal. `;
    s += `${warn} of ${D.flags.length} rules need attention.`;
    $('takeaway').textContent = s;

    $('k-trend').textContent = fmt(k.trend_kg, f1);
    $('k-trend-s').textContent = k.as_of ? `Smoothed, as of ${fDateLong(parse(k.as_of))}` : 'No weigh-ins yet';
    $('k-rate').textContent = fmt(k.rate_pct, fS2);
    setGood($('k-rate'), k.rate_pct == null ? null : k.rate_pct >= band[0] && k.rate_pct <= band[1]);
    $('k-rate-s').textContent = `Band ${fS2(band[0])} to ${fS2(band[1])} (${D.weight_band.source})`;
    $('k-kcal').textContent = fmt(k.kcal_7d, fInt);
    const kd = k.kcal_7d != null && k.kcal_target_7d ? k.kcal_7d - k.kcal_target_7d : null;
    setGood($('k-kcal'), kd == null ? null : Math.abs(kd) <= 0.1 * k.kcal_target_7d);
    $('k-kcal-s').textContent = kd == null ? `${k.logged_days_7d} of 7 days logged`
      : `${fSInt(kd)} vs target ${fInt(k.kcal_target_7d)} · ${k.logged_days_7d}/7 logged`;
    $('k-prot').textContent = fmt(k.protein_7d, fInt);
    setGood($('k-prot'), k.protein_7d == null || !k.protein_target_7d ? null : k.protein_7d >= k.protein_target_7d);
    const pf = D.flags.find((f) => f.rule === 'Protein');
    $('k-prot-s').textContent = (k.protein_target_7d ? `Target ${fInt(k.protein_target_7d)} g · ` : '') + (pf ? pf.detail : '');
    $('k-tdee').textContent = fmt(k.tdee, fInt);
    const w = D.tdee.windows.find((x) => x.window_days === D.tdee.primary_window);
    $('k-tdee-s').textContent = `${methodName(k.tdee_method)}, ${k.tdee_window} days` + (w ? ` · data ${w.quality}` : '');
    $('band-src').textContent = `${fS2(band[0])} to ${fS2(band[1])}% (${D.weight_band.source})`;

    // flags
    $('flags-body').replaceChildren(...D.flags.map((f) => {
      const tr = document.createElement('tr');
      const a = document.createElement('td'); a.textContent = f.rule;
      const b = document.createElement('td'); const st = document.createElement('span');
      st.className = 'hd-st hd-st-' + f.status;
      st.textContent = f.status === 'warn' ? '⚠ Check' : f.status === 'ok' ? '✓ OK' : '– No data';
      b.appendChild(st);
      const c = document.createElement('td'); c.textContent = f.detail;
      tr.append(a, b, c); return tr;
    }));

    // sync table
    $('sync-body').replaceChildren(...D.sync.map((r) => {
      const tr = document.createElement('tr');
      [r.source, r.last_success_at ? new Date(r.last_success_at).toLocaleString() : '—', r.last_error || '—']
        .forEach((v) => { const td = document.createElement('td'); td.textContent = v; tr.appendChild(td); });
      return tr;
    }));
    const last = D.sync.map((r) => r.last_success_at).filter(Boolean).sort().pop();
    if (!$('sync-btn').disabled) $('sync-status').textContent = last ? `Last sync ${new Date(last).toLocaleString()}` : 'Not synced yet';
  }

  function methodName(m) {
    return { trend_slope: 'Trend slope', endpoints: 'Endpoints', formula: 'Formula', wearable: 'Wearable' }[m] || m;
  }

  function drawTdeeTable(D) {
    const T = D.tdee, ws = T.windows;
    const tbl = $('tdee-table'); tbl.replaceChildren();
    const head = tbl.createTHead().insertRow();
    ['Method', ...ws.map((w) => `${w.window_days} days`)].forEach((h) => { const th = document.createElement('th'); th.textContent = h; head.appendChild(th); });
    const body = tbl.createTBody();
    const row = (label, cells, primary) => {
      const tr = body.insertRow(); const td = tr.insertCell(); td.textContent = label;
      if (primary) { const b = document.createElement('span'); b.className = 'hd-badge'; b.textContent = 'primary'; td.appendChild(b); }
      cells.forEach((c) => { const x = tr.insertCell(); x.textContent = c; });
    };
    const P = T.primary_method;
    row('Trend slope', ws.map((w) => fmt(w.trend_slope, fInt)), P === 'trend_slope');
    row('Endpoints', ws.map((w) => fmt(w.endpoints, fInt)), P === 'endpoints');
    row('MacrosFirst estimate', ws.map((w) => fmt(w.macrosfirst, fInt)), false);
    row('Formula (BMR × activity)', ws.map(() => fmt(T.formula, fInt)), P === 'formula');
    row('Wearable (Google Health)', ws.map(() => '—'), P === 'wearable');
    row('Avg intake (logged days)', ws.map((w) => fmt(w.intake_avg, fInt)), false);
    row('Trend change per week', ws.map((w) => w.weight_change_kg_per_week == null ? '—' : `${fS2(w.weight_change_kg_per_week)} kg`), false);
    const tr = body.insertRow(); const td = tr.insertCell(); td.textContent = 'Data';
    ws.forEach((w) => {
      const c = tr.insertCell(); const s = document.createElement('span');
      s.className = 'hd-q-' + w.quality; s.textContent = w.quality;
      const d1 = document.createElement('div'); d1.className = 'hd-q-detail'; d1.textContent = `${w.logged_days}/${w.window_days} logged`;
      const d2 = document.createElement('div'); d2.className = 'hd-q-detail'; d2.textContent = `${w.weighins} weigh-ins`;
      c.append(s, d1, d2);
    });
    const notes = [];
    if (T.formula == null && T.formula_note) notes.push(`Formula: ${T.formula_note}.`);
    notes.push(`Wearable: ${T.wearable_note}.`);
    if (ws.every((w) => w.macrosfirst == null)) notes.push('MacrosFirst gives no estimate on a Manual plan.');
    $('tdee-note').textContent = notes.join(' ');
  }

  // ---- charts --------------------------------------------------------------------------
  function drawWeight(el, D) {
    const rows = D.daily.map((r) => ({ date: parse(r.date), w: r.weight_kg, t: r.trend_kg }));
    const withT = rows.filter((r) => r.t != null);
    if (!withT.length) return empty(el, 'No weigh-ins yet');
    const W = el.clientWidth, H = 260;
    const y = d3.scaleLinear(d3.extent(rows.flatMap((r) => [r.w, r.t]).filter((v) => v != null)), [H - 24, 10]).nice();
    const svg = svgIn(el, W, H, 'Daily bodyweight weigh-ins with a smoothed trend line');
    const yt = y.ticks(5), last = withT[withT.length - 1], endLab = `${f1(last.t)} kg`;
    const m = { l: textW(svg, yt.map(f1)) + 10, r: textW(svg, [endLab]) + 12, b: 24 };
    const x = d3.scaleUtc(d3.extent(rows, (r) => r.date), [m.l, W - m.r]);
    grid(svg, y, yt, m.l, W - m.r); yAxis(svg, y, yt, f1, m.l);
    xAxis(svg, d3.axisBottom(x).ticks(Math.max(2, Math.floor((W - m.l - m.r) / 90))).tickFormat(fDate), H - m.b);
    svg.append('g').selectAll('circle').data(rows.filter((r) => r.w != null)).join('circle')
      .attr('cx', (r) => x(r.date)).attr('cy', (r) => y(r.w)).attr('r', 3)
      .style('fill', C.muted).style('stroke', 'var(--panel)').attr('stroke-width', 1);
    svg.append('path').datum(withT).attr('fill', 'none').style('stroke', C.s1).attr('stroke-width', 2)
      .attr('d', d3.line().x((r) => x(r.date)).y((r) => y(r.t)));
    svg.append('text').attr('class', 'hd-endlab').attr('x', x(last.date) + 6).attr('y', y(last.t)).attr('dy', '0.32em').text(endLab);
    cross(el, svg, x, rows, W, H, m, (r) => [fDateLong(r.date), [
      ['Weigh-in', r.w == null ? 'none' : `${f1(r.w)} kg`, C.muted], ['Trend', fmt(r.t, (v) => `${f1(v)} kg`), C.s1]]]);
  }

  function drawIntake(el, D) {
    const hist = new Map(D.tdee.history.map((h) => [h.week, h.tdee]));
    const rows = D.weekly.filter((w) => w.kcal_avg != null).map((w) => ({
      week: w.week, kcal: w.kcal_avg, target: w.kcal_target_avg, tdee: hist.get(w.week) ?? null, logged: w.logged_days, complete: w.complete }));
    if (!rows.length) return empty(el, 'No food logged yet');
    const W = el.clientWidth, H = 260;
    const max = d3.max(rows.flatMap((r) => [r.kcal, r.tdee, r.target]).filter((v) => v != null));
    const y = d3.scaleLinear([0, max * 1.05], [H - 24, 10]).nice();
    const svg = svgIn(el, W, H, 'Weekly average calorie intake as bars, estimated TDEE as a line, and the target as a dashed line');
    const yt = y.ticks(5), m = { l: textW(svg, yt.map(fInt)) + 10, r: 8, b: 24 };
    const x = d3.scaleBand(rows.map((r) => r.week), [m.l, W - m.r]).paddingInner(0.3).paddingOuter(0.15);
    grid(svg, y, yt, m.l, W - m.r); yAxis(svg, y, yt, fInt, m.l);
    xAxis(svg, weekAxis(x, rows.map((r) => r.week), W, m), H - m.b);
    svg.append('g').selectAll('path').data(rows).join('path').style('fill', C.s1)
      .style('opacity', (r) => (r.complete ? 1 : 0.45)).attr('d', (r) => vbar(x(r.week), x.bandwidth(), y(0), y(r.kcal)));
    const cx = (r) => x(r.week) + x.bandwidth() / 2;
    const tg = rows.filter((r) => r.target != null);
    svg.append('path').datum(tg).attr('class', 'hd-ref').attr('d', d3.line().x(cx).y((r) => y(r.target)).curve(d3.curveStepAfter));
    const tl = rows.filter((r) => r.tdee != null);
    svg.append('path').datum(tl).attr('fill', 'none').style('stroke', C.s2).attr('stroke-width', 2).attr('d', d3.line().x(cx).y((r) => y(r.tdee)));
    svg.append('g').selectAll('circle').data(tl).join('circle').attr('r', 4).attr('cx', cx).attr('cy', (r) => y(r.tdee))
      .style('fill', C.s2).style('stroke', 'var(--panel)').attr('stroke-width', 2);
    bandHover(el, svg, x, rows, H, m, (r) => [`Week of ${fDateLong(parse(r.week))}${r.complete ? '' : ' (in progress)'}`, [
      ['Avg intake', `${fInt(r.kcal)} kcal`, C.s1], ['Est. TDEE', fmt(r.tdee, (v) => `${fInt(v)} kcal`), C.s2],
      ['Target', fmt(r.target, (v) => `${fInt(v)} kcal`), null], ['Days logged', `${r.logged}`, null]]]);
  }

  function drawRate(el, D) {
    const band = D.weight_band.pct;
    const rows = D.weekly.filter((w) => w.rate_pct != null).map((w) => ({ week: w.week, v: w.rate_pct, kg: w.trend_change_kg, complete: w.complete }));
    if (!rows.length) return empty(el, 'Needs weigh-ins in at least two weeks');
    const W = el.clientWidth, H = 260, fmtp = d3.format('+.2~f');
    const y = d3.scaleLinear(d3.extent([...rows.map((r) => r.v), 0, band[0], band[1]]), [H - 24, 10]).nice();
    const svg = svgIn(el, W, H, 'Weekly change in trend weight as a percentage of bodyweight, with the target band shaded');
    const yt = y.ticks(5), m = { l: textW(svg, yt.map(fmtp)) + 10, r: 8, b: 24 };
    const x = d3.scaleBand(rows.map((r) => r.week), [m.l, W - m.r]).paddingInner(0.3).paddingOuter(0.15);
    grid(svg, y, yt, m.l, W - m.r);
    svg.append('rect').attr('class', 'hd-band').attr('x', m.l).attr('width', Math.max(0, W - m.l - m.r))
      .attr('y', y(band[1])).attr('height', Math.max(0, y(band[0]) - y(band[1])));
    yAxis(svg, y, yt, fmtp, m.l); xAxis(svg, weekAxis(x, rows.map((r) => r.week), W, m), H - m.b);
    svg.append('line').attr('x1', m.l).attr('x2', W - m.r).attr('y1', y(0)).attr('y2', y(0)).style('stroke', 'var(--axis)');
    svg.append('g').selectAll('path').data(rows).join('path').style('fill', C.s1).style('opacity', (r) => (r.complete ? 1 : 0.45))
      .attr('d', (r) => vbar(x(r.week), x.bandwidth(), y(0), y(r.v)));
    bandHover(el, svg, x, rows, H, m, (r) => [`Week of ${fDateLong(parse(r.week))}${r.complete ? '' : ' (in progress)'}`, [
      ['Change', `${fmtp(r.v)}% of bodyweight`, C.s1], ['Trend change', `${fS2(r.kg)} kg`, null],
      ['Target band', `${fS2(band[0])} to ${fS2(band[1])}%`, null]]]);
  }

  function drawVolume(el, D) {
    const V = D.volume, wk = V.last_complete_week, data = V.by_week[wk] || {};
    $('vol-week').textContent = fDateLong(parse(wk));
    const names = Array.from(new Set([...V.tracked, ...Object.keys(data)]));
    const rows = names.map((mu) => ({ muscle: mu, v: data[mu] || 0, tracked: V.tracked.includes(mu) })).sort((a, b) => b.v - a.v);
    if (!Object.keys(data).length) return empty(el, 'No training logged in the last complete week');
    const [lo, hi] = V.band, W = el.clientWidth, H = rows.length * 24 + 30;
    const svg = svgIn(el, W, H, `Hard sets per muscle group in the week of ${wk}, with the target band shaded`);
    const out = (r) => r.tracked && (r.v < lo || r.v > hi);
    const lab = (r) => (out(r) ? `${d3.format('~g')(r.v)} ${r.v < lo ? 'below' : 'above'}` : d3.format('~g')(r.v));
    const m = { l: textW(svg, rows.map((r) => muscleName(r.muscle))) + 10, r: textW(svg, rows.map(lab)) + 12, b: 22 };
    const x = d3.scaleLinear([0, Math.max(d3.max(rows, (r) => r.v), hi) * 1.05], [m.l, W - m.r]).nice();
    const y = d3.scaleBand(rows.map((r) => r.muscle), [4, H - m.b]).paddingInner(0.3);
    const xt = x.ticks(Math.max(2, Math.floor((W - m.l - m.r) / 60)));
    svg.append('g').attr('class', 'hd-grid').selectAll('line').data(xt).join('line')
      .attr('x1', (v) => x(v)).attr('x2', (v) => x(v)).attr('y1', 4).attr('y2', H - m.b);
    svg.append('rect').attr('class', 'hd-band').attr('x', x(lo)).attr('width', x(hi) - x(lo)).attr('y', 4).attr('height', H - m.b - 4);
    xAxis(svg, d3.axisBottom(x).tickValues(xt).tickFormat(d3.format('~f')), H - m.b);
    svg.append('g').selectAll('text').data(rows).join('text').attr('x', m.l - 8).attr('text-anchor', 'end')
      .attr('y', (r) => y(r.muscle) + y.bandwidth() / 2).attr('dy', '0.32em').text((r) => muscleName(r.muscle));
    svg.append('g').selectAll('path').data(rows).join('path')
      .style('fill', (r) => (out(r) ? C.crit : r.tracked ? C.s1 : C.muted))
      .attr('d', (r) => hbar(y(r.muscle), y.bandwidth(), x(0), x(r.v)));
    svg.append('g').selectAll('text').data(rows).join('text').attr('class', 'hd-endlab')
      .attr('x', (r) => x(r.v) + 6).attr('y', (r) => y(r.muscle) + y.bandwidth() / 2).attr('dy', '0.32em').text(lab);
    const tp = tip(el);
    svg.append('g').selectAll('rect').data(rows).join('rect').attr('x', m.l).attr('width', Math.max(0, W - m.l - m.r))
      .attr('y', (r) => y(r.muscle) - (y.step() - y.bandwidth()) / 2).attr('height', y.step()).attr('fill', 'transparent')
      .on('pointermove', (ev, r) => { const [px] = d3.pointer(ev, svg.node()); tp.show(px, y(r.muscle), muscleName(r.muscle), [
        ['Hard sets', d3.format('~g')(r.v), out(r) ? C.crit : C.s1], ['Target band', r.tracked ? `${lo}–${hi}` : 'not tracked', null]]); })
      .on('pointerleave', () => tp.hide());
  }

  function drawE1rm(el, D) {
    const lifts = Object.keys(D.e1rm);
    const legend = $('e1rm-legend');
    legend.replaceChildren(...lifts.map((l, i) => {
      const s = document.createElement('span'); const sw = document.createElement('i');
      sw.className = 'hd-sw'; sw.style.background = SERIES[i % 3]; s.append(sw, document.createTextNode(l)); return s;
    }));
    $('e1rm-note').textContent = D.e1rm_unmatched.length
      ? `No Hevy exercise matched: ${D.e1rm_unmatched.join(', ')}. Set the titles under [training.main_lifts] in config.toml.` : '';
    const series = lifts.map((l, i) => ({ l, c: SERIES[i % 3], pts: D.e1rm[l].map((p) => ({ week: p.week, date: parse(p.week), v: p.e1rm_kg })) }))
      .filter((s) => s.pts.length);
    if (!series.length) return empty(el, 'No sessions of the main lifts in the last 26 weeks');
    const all = series.flatMap((s) => s.pts);
    const W = el.clientWidth, H = 260;
    const y = d3.scaleLinear(d3.extent(all, (r) => r.v), [H - 24, 10]).nice();
    const svg = svgIn(el, W, H, 'Weekly best estimated one-rep max for the main lifts');
    const yt = y.ticks(5), labs = series.map((s) => `${s.l} ${fInt(s.pts[s.pts.length - 1].v)}`);
    const m = { l: textW(svg, yt.map(fInt)) + 10, r: textW(svg, labs) + 12, b: 24 };
    const x = d3.scaleUtc(d3.extent(all, (r) => r.date), [m.l, W - m.r]);
    grid(svg, y, yt, m.l, W - m.r); yAxis(svg, y, yt, fInt, m.l);
    xAxis(svg, d3.axisBottom(x).ticks(Math.max(2, Math.floor((W - m.l - m.r) / 90))).tickFormat(fDate), H - m.b);
    const line = d3.line().x((r) => x(r.date)).y((r) => y(r.v));
    series.forEach((s) => {
      svg.append('path').datum(s.pts).attr('fill', 'none').style('stroke', s.c).attr('stroke-width', 2).attr('d', line);
      svg.append('g').selectAll('circle').data(s.pts).join('circle').attr('r', 3).attr('cx', (r) => x(r.date)).attr('cy', (r) => y(r.v))
        .style('fill', s.c).style('stroke', 'var(--panel)').attr('stroke-width', 1.5);
    });
    const ends = series.map((s, i) => ({ text: labs[i], y: y(s.pts[s.pts.length - 1].v), x: x(s.pts[s.pts.length - 1].date) })).sort((a, b) => a.y - b.y);
    for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 14) ends[i].y = ends[i - 1].y + 14;
    ends.forEach((e) => svg.append('text').attr('class', 'hd-endlab').attr('x', e.x + 6).attr('y', e.y).attr('dy', '0.32em').text(e.text));
    const weeks = Array.from(new Set(all.map((r) => r.week))).sort().map((w) => ({ date: parse(w), w }));
    cross(el, svg, x, weeks, W, H, m, (r) => [`Week of ${fDateLong(r.date)}`, series.map((s) => {
      const p = s.pts.find((q) => q.week === r.w); return [s.l, p ? `${f1(p.v)} kg` : '—', s.c];
    })]);
  }

  const CHARTS = [['chart-weight', drawWeight], ['chart-intake', drawIntake], ['chart-rate', drawRate],
                  ['chart-volume', drawVolume], ['chart-e1rm', drawE1rm]];

  function drawAll() {
    if (!DATA) return;
    drawText(DATA); drawTdeeTable(DATA);
    CHARTS.forEach(([id, fn]) => {
      const el = $(id);
      try { fn(el, DATA); } catch (e) { console.error(id, e); empty(el, 'This chart could not be drawn.'); }
    });
  }

  async function load() {
    try {
      const r = await fetch('/api/dashboard');
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      DATA = await r.json(); drawAll();
    } catch (e) {
      $('takeaway').textContent = `Could not load data (${e.message}). Is "hd serve" still running?`;
    }
  }

  $('sync-btn').addEventListener('click', async () => {
    const btn = $('sync-btn'), st = $('sync-status');
    btn.disabled = true; st.textContent = 'Syncing…';
    try {
      const r = await fetch('/api/sync', { method: 'POST', headers: { 'X-Healthdash': '1' } });
      const body = await r.json();
      if (!r.ok) throw new Error(body.detail || `HTTP ${r.status}`);
      st.textContent = body.results.length
        ? body.results.map((x) => `${x.source}: ${x.ok ? 'ok' : 'error, ' + x.errors.join('; ')}`).join(' · ')
        : 'No sources configured in .env';
    } catch (e) {
      st.textContent = `Sync failed: ${e.message}`;
    } finally {
      btn.disabled = false; await load();
    }
  });

  let rt = null;
  window.addEventListener('resize', () => { clearTimeout(rt); rt = setTimeout(drawAll, 150); });
  load();
})();
