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
  let DATA = null, W_RANGE = 120;
  const fIso = d3.utcFormat('%Y-%m-%d'), fWk = d3.utcFormat('%V');
  const hashWeek = () => { const m = /week=(\d{4}-\d{2}-\d{2})/.exec(location.hash); return m ? m[1] : null; };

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
    const past = D.view && D.view.week;
    const pastEnd = past ? d3.utcDay.offset(parse(past), 6) : null;
    $('k-rate-l').textContent = past ? 'Weight change, selected week' : 'Weight change, last full week';
    $('k-kcal-l').textContent = past ? 'Calories, selected week avg' : 'Calories, last 7 days avg';
    $('k-prot-l').textContent = past ? 'Protein, selected week avg' : 'Protein, last 7 days avg';
    const parts = [];
    if (k.trend_kg != null) parts.push(`Trend weight is ${f1(k.trend_kg)} kg`);
    if (k.rate_pct != null) parts.push(`changing ${fS2(k.rate_pct)}% per week ${past ? 'that week' : 'last full week'} (band ${fS2(band[0])} to ${fS2(band[1])}%)`);
    let s = (past ? `Week ${fWk(parse(past))}, ${fDate(parse(past))} to ${fDateLong(pastEnd)}: ` : '') + parts.join(', ') + (parts.length ? '. ' : '');
    if (k.kcal_7d != null) s += `Calories averaged ${fInt(k.kcal_7d)} kcal ${past ? 'that week' : 'over the last 7 days'}` + (k.kcal_target_7d ? ` against a target of ${fInt(k.kcal_target_7d)}` : '') + '. ';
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
    row('Wearable (Google Health)', ws.map((w) => fmt(w.wearable, fInt)), P === 'wearable');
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
    const wd = ws.map((w) => `${w.wearable_days}/${w.window_days}`).join(', ');
    if (ws.some((w) => w.wearable_days)) notes.push(`Days with the watch worn: ${wd}.`);
    $('tdee-note').textContent = notes.join(' ');
  }

  // ---- charts --------------------------------------------------------------------------
  function drawWeight(el, D) {
    const src = W_RANGE ? D.daily.slice(-W_RANGE) : D.daily;
    $('w-range-lab').textContent = W_RANGE ? (W_RANGE === 365 ? 'last year' : `last ${W_RANGE} days`) : 'all data';
    const rows = src.map((r) => ({ date: parse(r.date), w: r.weight_kg, t: r.trend_kg }));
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
      .attr('cx', (r) => x(r.date)).attr('cy', (r) => y(r.w)).attr('r', rows.length > 400 ? 2 : 3)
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
      week: w.week, kcal: w.kcal_avg, target: w.kcal_target_avg, tdee: hist.get(w.week) ?? null, logged: w.logged_days, complete: w.complete,
      burn: w.kcal_out_avg, worn: w.worn_days }));
    if (!rows.length) return empty(el, 'No food logged yet');
    const W = el.clientWidth, H = 260;
    const max = d3.max(rows.flatMap((r) => [r.kcal, r.tdee, r.target, r.burn]).filter((v) => v != null));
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
    const bl = rows.filter((r) => r.burn != null);
    svg.append('path').datum(bl).attr('fill', 'none').style('stroke', C.s3).attr('stroke-width', 2).attr('d', d3.line().x(cx).y((r) => y(r.burn)));
    svg.append('g').selectAll('rect').data(bl).join('rect').attr('width', 7).attr('height', 7).attr('x', (r) => cx(r) - 3.5).attr('y', (r) => y(r.burn) - 3.5)
      .style('fill', C.s3).style('stroke', 'var(--panel)').attr('stroke-width', 1.5);
    bandHover(el, svg, x, rows, H, m, (r) => [`Week of ${fDateLong(parse(r.week))}${r.complete ? '' : ' (in progress)'}`, [
      ['Avg intake', `${fInt(r.kcal)} kcal`, C.s1], ['Est. TDEE', fmt(r.tdee, (v) => `${fInt(v)} kcal`), C.s2],
      ['Burned (watch)', r.burn == null ? '—' : `${fInt(r.burn)} kcal · ${r.worn} days worn`, C.s3],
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

  // ---- detail panels -------------------------------------------------------------------
  const fK = d3.format(',.0f'), fG = d3.format('~g'), fP = d3.format('.0%');
  const inProg = (r) => (r.complete ? '' : ' (in progress)');

  // Generic weekly bar chart. rows: [{week, v, complete}], tipRows(r) -> tooltip rows.
  function weekBars(el, rows, opt) {
    const W = el.clientWidth, H = opt.h || 260;
    const y = d3.scaleLinear([0, (d3.max(rows, (r) => r.v) || 1) * 1.05], [H - 24, 10]).nice();
    const svg = svgIn(el, W, H, opt.label);
    const yt = y.ticks(opt.ticks || 5), m = { l: textW(svg, yt.map(opt.fmt)) + 10, r: 8, b: 24 };
    const x = d3.scaleBand(rows.map((r) => r.week), [m.l, W - m.r]).paddingInner(0.3).paddingOuter(0.15);
    grid(svg, y, yt, m.l, W - m.r); yAxis(svg, y, yt, opt.fmt, m.l);
    xAxis(svg, weekAxis(x, rows.map((r) => r.week), W, m), H - m.b);
    if (opt.ref != null) svg.append('line').attr('class', 'hd-ref').attr('x1', m.l).attr('x2', W - m.r).attr('y1', y(opt.ref)).attr('y2', y(opt.ref));
    svg.append('g').selectAll('path').data(rows.filter((r) => r.v)).join('path').style('fill', opt.color || C.s1)
      .style('opacity', (r) => (r.complete === false ? 0.45 : 1)).attr('d', (r) => vbar(x(r.week), x.bandwidth(), y(0), y(r.v)));
    bandHover(el, svg, x, rows, H, m, (r) => [`Week of ${fDateLong(parse(r.week))}${r.complete === false ? ' (in progress)' : ''}`, opt.tip(r)]);
  }

  function drawMacros(el, D) {
    const rows = D.weekly.filter((w) => w.protein_avg != null || w.carbs_avg != null || w.fat_avg != null).map((w) => {
      const p = (w.protein_avg || 0) * 4, c = (w.carbs_avg || 0) * 4, f = (w.fat_avg || 0) * 9;
      return { week: w.week, complete: w.complete, p, c, f, tot: p + c + f, target: w.kcal_target_avg, g: [w.protein_avg, w.carbs_avg, w.fat_avg] };
    });
    if (!rows.length) return empty(el, 'No macros logged yet');
    const W = el.clientWidth, H = 260;
    const y = d3.scaleLinear([0, d3.max(rows.flatMap((r) => [r.tot, r.target || 0])) * 1.05], [H - 24, 10]).nice();
    const svg = svgIn(el, W, H, 'Weekly average calories split into protein, carbs and fat, with the calorie target');
    const yt = y.ticks(5), m = { l: textW(svg, yt.map(fInt)) + 10, r: 8, b: 24 };
    const x = d3.scaleBand(rows.map((r) => r.week), [m.l, W - m.r]).paddingInner(0.3).paddingOuter(0.15);
    grid(svg, y, yt, m.l, W - m.r); yAxis(svg, y, yt, fInt, m.l);
    xAxis(svg, weekAxis(x, rows.map((r) => r.week), W, m), H - m.b);
    const parts = [['p', C.s1], ['c', C.s2], ['f', C.s3]];
    rows.forEach((r) => {
      let base = 0;
      parts.forEach(([k, c], i) => {
        const top = base + r[k]; if (!r[k]) return;
        const isTop = parts.slice(i + 1).every(([k2]) => !r[k2]);
        svg.append(isTop ? 'path' : 'rect').call((s) => (isTop
          ? s.attr('d', vbar(x(r.week), x.bandwidth(), y(base), y(top)))
          : s.attr('x', x(r.week)).attr('width', x.bandwidth()).attr('y', y(top)).attr('height', Math.max(0, y(base) - y(top)) - 1)))
          .style('fill', c).style('opacity', r.complete ? 1 : 0.45);
        base = top;
      });
    });
    const cx = (r) => x(r.week) + x.bandwidth() / 2;
    svg.append('path').datum(rows.filter((r) => r.target)).attr('class', 'hd-ref').attr('d', d3.line().x(cx).y((r) => y(r.target)).curve(d3.curveStepAfter));
    const g = (v) => (v == null ? '—' : `${fInt(v)} g`);
    bandHover(el, svg, x, rows, H, m, (r) => [`Week of ${fDateLong(parse(r.week))}${inProg(r)}`, [
      ['Protein', `${g(r.g[0])} · ${fP(r.p / r.tot)}`, C.s1], ['Carbs', `${g(r.g[1])} · ${fP(r.c / r.tot)}`, C.s2],
      ['Fat', `${g(r.g[2])} · ${fP(r.f / r.tot)}`, C.s3], ['Total', `${fInt(r.tot)} kcal`, null],
      ['Target', fmt(r.target, (v) => `${fInt(v)} kcal`), null]]]);
  }

  function drawProtKg(el, D) {
    const days = D.daily.slice(-D.daily_default_days).map((r) => ({
      date: parse(r.date), v: r.protein_g != null && r.trend_kg ? r.protein_g / r.trend_kg : null,
      g: r.protein_g, t: r.protein_target_g != null && r.trend_kg ? r.protein_target_g / r.trend_kg : null }));
    const logged = days.filter((r) => r.v != null);
    if (!logged.length) return empty(el, 'Needs protein logs and weigh-ins');
    days.forEach((r, i) => {
      const win = days.slice(Math.max(0, i - 6), i + 1).filter((q) => q.v != null);
      r.avg = win.length >= 4 ? d3.mean(win, (q) => q.v) : null;
    });
    const W = el.clientWidth, H = 260, f2 = d3.format('.2f');
    const y = d3.scaleLinear(d3.extent(days.flatMap((r) => [r.v, r.t]).filter((v) => v != null)), [H - 24, 10]).nice();
    const svg = svgIn(el, W, H, 'Daily protein per kg of trend bodyweight with a 7-day average and the target');
    const yt = y.ticks(5), m = { l: textW(svg, yt.map(f1)) + 10, r: 8, b: 24 };
    const x = d3.scaleUtc(d3.extent(days, (r) => r.date), [m.l, W - m.r]);
    grid(svg, y, yt, m.l, W - m.r); yAxis(svg, y, yt, f1, m.l);
    xAxis(svg, d3.axisBottom(x).ticks(Math.max(2, Math.floor((W - m.l - m.r) / 90))).tickFormat(fDate), H - m.b);
    svg.append('path').datum(days.filter((r) => r.t != null)).attr('class', 'hd-ref').attr('d', d3.line().x((r) => x(r.date)).y((r) => y(r.t)));
    svg.append('g').selectAll('circle').data(logged).join('circle').attr('cx', (r) => x(r.date)).attr('cy', (r) => y(r.v)).attr('r', 2.5).style('fill', C.muted);
    svg.append('path').datum(days).attr('fill', 'none').style('stroke', C.s1).attr('stroke-width', 2)
      .attr('d', d3.line().defined((r) => r.avg != null).x((r) => x(r.date)).y((r) => y(r.avg)));
    cross(el, svg, x, days, W, H, m, (r) => [fDateLong(r.date), [
      ['Day', r.v == null ? 'not logged' : `${f2(r.v)} g/kg (${fInt(r.g)} g)`, C.muted],
      ['7-day avg', fmt(r.avg, (v) => `${f2(v)} g/kg`), C.s1], ['Target', fmt(r.t, (v) => `${f2(v)} g/kg`), null]]]);
  }

  function drawWeekday(el, D) {
    const names = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
    const rows = D.weekday.map((r) => ({ ...r, name: names[r.weekday] }));
    if (!rows.some((r) => r.kcal_avg != null)) return empty(el, 'No food logged in the last 8 weeks');
    const W = el.clientWidth, H = 260;
    const y = d3.scaleLinear([0, d3.max(rows.flatMap((r) => [r.kcal_avg || 0, r.target_avg || 0])) * 1.05], [H - 24, 10]).nice();
    const svg = svgIn(el, W, H, 'Average calories by day of the week with the target for each day');
    const yt = y.ticks(5), m = { l: textW(svg, yt.map(fInt)) + 10, r: 8, b: 24 };
    const x = d3.scaleBand(names, [m.l, W - m.r]).paddingInner(0.3).paddingOuter(0.15);
    grid(svg, y, yt, m.l, W - m.r); yAxis(svg, y, yt, fInt, m.l);
    xAxis(svg, d3.axisBottom(x), H - m.b);
    svg.append('g').selectAll('path').data(rows.filter((r) => r.kcal_avg)).join('path').style('fill', C.s1)
      .attr('d', (r) => vbar(x(r.name), x.bandwidth(), y(0), y(r.kcal_avg)));
    svg.append('g').selectAll('line').data(rows.filter((r) => r.target_avg)).join('line').attr('class', 'hd-ref')
      .attr('x1', (r) => x(r.name) - 4).attr('x2', (r) => x(r.name) + x.bandwidth() + 4).attr('y1', (r) => y(r.target_avg)).attr('y2', (r) => y(r.target_avg));
    const tp = tip(el);
    svg.append('g').selectAll('rect').data(rows).join('rect').attr('x', (r) => x(r.name) - (x.step() - x.bandwidth()) / 2)
      .attr('width', x.step()).attr('y', 0).attr('height', H - m.b).attr('fill', 'transparent')
      .on('pointermove', (ev, r) => { const [, py] = d3.pointer(ev, svg.node()); tp.show(x(r.name) + x.bandwidth(), py, r.name, [
        ['Avg intake', fmt(r.kcal_avg, (v) => `${fInt(v)} kcal`), C.s1], ['Target', fmt(r.target_avg, (v) => `${fInt(v)} kcal`), null],
        ['vs target', r.kcal_avg && r.target_avg ? `${fSInt(r.kcal_avg - r.target_avg)} kcal` : '—', null], ['Days logged', `${r.logged}`, null]]); })
      .on('pointerleave', () => tp.hide());
  }

  function drawFibWat(el, D) {
    const fib = D.weekly.map((w) => ({ week: w.week, v: w.fiber_avg, complete: w.complete }));
    const wat = D.weekly.map((w) => ({ week: w.week, v: w.water_avg != null ? w.water_avg / 1000 : null, complete: w.complete }));
    const hasF = fib.some((r) => r.v), hasW = wat.some((r) => r.v);
    if (!hasF && !hasW) return empty(el, 'No fiber or water logged in MacrosFirst');
    el.replaceChildren();
    [[hasF, fib, 'Fiber, g/day', (v) => `${fInt(v)} g`, C.s3], [hasW, wat, 'Water, litres/day', (v) => `${f1(v)} L`, C.s1]].forEach(([has, rows, h, f, c]) => {
      const box = document.createElement('div'); box.className = 'hd-subchart';
      const t = document.createElement('div'); t.className = 'hd-subchart-h'; t.textContent = h;
      const ch = document.createElement('div'); ch.style.position = 'relative';
      box.append(t, ch); el.appendChild(box);
      if (!has) { empty(ch, 'Not logged'); return; }
      weekBars(ch, rows, { h: 120, ticks: 3, fmt: d3.format('~g'), color: c, label: h,
        tip: (r) => [[h.split(',')[0], fmt(r.v, f), c]] });
    });
  }

  function heatCell(sel, op) { // fill opacity and readable text colour
    return sel.style('fill', C.s1).style('fill-opacity', op);
  }
  function textOn(op) { return op > 0.55 ? '#fff' : 'var(--fg)'; }

  function drawConsist(el, D) {
    const tw = new Map(D.training.weeks.map((w) => [w.week, w.sessions]));
    const weeks = D.weekly.map((w) => ({ week: w.week, complete: w.complete,
      vals: [w.logged_days, w.weighins, tw.get(w.week) ?? 0] }));
    if (!weeks.length) return empty(el, 'No data yet');
    const rowsN = ['Food logged', 'Weigh-ins', 'Workouts'];
    const W = el.clientWidth, cellH = 28, H = rowsN.length * cellH + 26;
    const svg = svgIn(el, W, H, 'Heatmap of days per week with food logged, a weigh-in and a workout');
    const m = { l: textW(svg, rowsN) + 12, r: 4, b: 22 };
    const x = d3.scaleBand(weeks.map((w) => w.week), [m.l, W - m.r]).padding(0.08);
    const y = d3.scaleBand(rowsN, [0, H - m.b]).padding(0.08);
    xAxis(svg, weekAxis(x, weeks.map((w) => w.week), W, m), H - m.b);
    svg.select('.hd-axis .domain').remove();
    svg.append('g').selectAll('text').data(rowsN).join('text').attr('x', m.l - 8).attr('text-anchor', 'end')
      .attr('y', (r) => y(r) + y.bandwidth() / 2).attr('dy', '0.32em').text((r) => r);
    const cells = weeks.flatMap((w) => rowsN.map((r, i) => ({ w, r, v: w.vals[i] })));
    const op = (c) => Math.max(0.06, c.v / 7);
    heatCell(svg.append('g').selectAll('rect').data(cells).join('rect').attr('rx', 3)
      .attr('x', (c) => x(c.w.week)).attr('y', (c) => y(c.r)).attr('width', x.bandwidth()).attr('height', y.bandwidth()), op);
    if (x.bandwidth() >= 18) svg.append('g').selectAll('text').data(cells).join('text').attr('class', 'hd-heat-txt').attr('text-anchor', 'middle')
      .attr('x', (c) => x(c.w.week) + x.bandwidth() / 2).attr('y', (c) => y(c.r) + y.bandwidth() / 2).attr('dy', '0.32em')
      .style('fill', (c) => textOn(op(c))).text((c) => c.v);
    const tp = tip(el);
    svg.append('g').selectAll('rect').data(weeks).join('rect').attr('x', (w) => x(w.week)).attr('width', x.bandwidth())
      .attr('y', 0).attr('height', H - m.b).attr('fill', 'transparent')
      .on('pointermove', (ev, w) => { const [, py] = d3.pointer(ev, svg.node()); tp.show(x(w.week) + x.bandwidth(), py,
        `Week of ${fDateLong(parse(w.week))}${inProg(w)}`, rowsN.map((r, i) => [r, `${w.vals[i]} of 7 days`, null])); })
      .on('pointerleave', () => tp.hide());
  }

  function drawSessions(el, D) {
    const rows = D.training.weeks.map((w) => ({ ...w, v: w.sessions }));
    if (!rows.some((r) => r.v)) return empty(el, 'No workouts in the last 26 weeks');
    const avg = d3.mean(rows.filter((r) => r.complete), (r) => r.v);
    weekBars(el, rows, { fmt: d3.format('~d'), ticks: Math.min(5, d3.max(rows, (r) => r.v)), ref: avg,
      label: 'Workouts per week', tip: (r) => [['Sessions', `${r.sessions}`, C.s1],
        ['Avg duration', fmt(r.avg_minutes, (v) => `${v} min`), null], ['Total time', r.minutes ? `${fInt(r.minutes)} min` : '—', null],
        ['Working sets', `${r.working_sets}`, null], ['26-week average', `${f1(avg)} / week`, null]] });
  }

  function drawTonnage(el, D) {
    const rows = D.training.weeks.map((w) => ({ ...w, v: w.tonnage_kg / 1000 }));
    if (!rows.some((r) => r.v)) return empty(el, 'No weighted sets in the last 26 weeks');
    weekBars(el, rows, { fmt: (v) => `${fG(v)} t`, label: 'Weekly tonnage in tonnes',
      tip: (r) => [['Tonnage', `${fK(r.tonnage_kg)} kg`, C.s1], ['Working sets', `${r.working_sets}`, null],
        ['Sessions', `${r.sessions}`, null], ['Per session', r.sessions ? `${fK(r.tonnage_kg / r.sessions)} kg` : '—', null]] });
  }

  function drawHeat(el, D) {
    const V = D.volume, [lo, hi] = V.band;
    $('heat-band').textContent = `${lo}–${hi}`;
    const last = parse(V.last_complete_week), weeks = [];
    for (let i = 11; i >= 0; i--) weeks.push(d3.utcFormat('%Y-%m-%d')(d3.utcWeek.offset(last, -i)));
    const tot = {};
    weeks.forEach((w) => Object.entries(V.by_week[w] || {}).forEach(([mu, v]) => { tot[mu] = (tot[mu] || 0) + v; }));
    const muscles = Array.from(new Set([...V.tracked, ...Object.keys(tot)])).sort((a, b) => (tot[b] || 0) - (tot[a] || 0));
    if (!Object.keys(tot).length) return empty(el, 'No training in the last 12 weeks');
    const cellH = 24, W = el.clientWidth, H = muscles.length * cellH + 24;
    const svg = svgIn(el, W, H, 'Heatmap of hard sets per muscle group per week for the last 12 weeks');
    const m = { l: textW(svg, muscles.map(muscleName)) + 12, r: 4, b: 22 };
    const x = d3.scaleBand(weeks, [m.l, W - m.r]).padding(0.08);
    const y = d3.scaleBand(muscles, [0, H - m.b]).padding(0.1);
    xAxis(svg, weekAxis(x, weeks, W, m), H - m.b); svg.select('.hd-axis .domain').remove();
    svg.append('g').selectAll('text').data(muscles).join('text').attr('x', m.l - 8).attr('text-anchor', 'end')
      .attr('y', (r) => y(r) + y.bandwidth() / 2).attr('dy', '0.32em').text(muscleName);
    const max = Math.max(hi, d3.max(Object.values(V.by_week).flatMap((o) => Object.values(o))) || 1);
    const cells = weeks.flatMap((w) => muscles.map((mu) => ({ w, mu, v: (V.by_week[w] || {})[mu] || 0, tracked: V.tracked.includes(mu) })));
    const op = (c) => (c.v ? Math.max(0.08, c.v / max) : 0.03);
    const out = (c) => c.tracked && (c.v < lo || c.v > hi);
    heatCell(svg.append('g').selectAll('rect').data(cells).join('rect').attr('rx', 3)
      .attr('x', (c) => x(c.w) + 1).attr('y', (c) => y(c.mu) + 1).attr('width', x.bandwidth() - 2).attr('height', y.bandwidth() - 2)
      .style('stroke', (c) => (out(c) ? C.crit : 'none')).style('stroke-width', 1.5), op);
    if (x.bandwidth() >= 22) svg.append('g').selectAll('text').data(cells.filter((c) => c.v)).join('text').attr('class', 'hd-heat-txt')
      .attr('text-anchor', 'middle').attr('x', (c) => x(c.w) + x.bandwidth() / 2).attr('y', (c) => y(c.mu) + y.bandwidth() / 2).attr('dy', '0.32em')
      .style('fill', (c) => textOn(op(c))).text((c) => fG(c.v));
    const tp = tip(el);
    svg.append('g').selectAll('rect').data(cells).join('rect').attr('x', (c) => x(c.w)).attr('y', (c) => y(c.mu))
      .attr('width', x.step()).attr('height', y.step()).attr('fill', 'transparent')
      .on('pointermove', (ev, c) => { tp.show(x(c.w) + x.bandwidth(), y(c.mu), muscleName(c.mu), [
        ['Week of', fDateLong(parse(c.w)), null], ['Hard sets', fG(c.v), C.s1],
        ['Target band', c.tracked ? `${lo}–${hi}${out(c) ? (c.v < lo ? ' (below)' : ' (above)') : ''}` : 'not tracked', null]]); })
      .on('pointerleave', () => tp.hide());
  }

  function drawReps(el, D) {
    const R = D.training.rep_ranges, rows = Object.entries(R).map(([k, v]) => ({ k: `${k} reps`, v }));
    const tot = d3.sum(rows, (r) => r.v);
    if (!tot) return empty(el, 'No working sets in the last 12 weeks');
    const W = el.clientWidth, H = rows.length * 34 + 8;
    const svg = svgIn(el, W, H, 'Working sets per rep range over the last 12 weeks');
    const lab = (r) => `${fK(r.v)} sets · ${fP(r.v / tot)}`;
    const m = { l: textW(svg, rows.map((r) => r.k)) + 10, r: textW(svg, rows.map(lab)) + 12 };
    const x = d3.scaleLinear([0, d3.max(rows, (r) => r.v)], [m.l, W - m.r]);
    const y = d3.scaleBand(rows.map((r) => r.k), [4, H - 4]).paddingInner(0.35);
    svg.append('g').selectAll('text').data(rows).join('text').attr('x', m.l - 8).attr('text-anchor', 'end')
      .attr('y', (r) => y(r.k) + y.bandwidth() / 2).attr('dy', '0.32em').text((r) => r.k);
    svg.append('g').selectAll('path').data(rows).join('path').style('fill', C.s1).attr('d', (r) => hbar(y(r.k), y.bandwidth(), x(0), x(r.v)));
    svg.append('g').selectAll('text.l').data(rows).join('text').attr('class', 'hd-endlab').attr('x', (r) => x(r.v) + 6)
      .attr('y', (r) => y(r.k) + y.bandwidth() / 2).attr('dy', '0.32em').text(lab);
  }

  function drawPrs(D) {
    const P = D.training.prs, tbl = $('pr-table');
    tbl.replaceChildren(); $('pr-empty').hidden = P.length > 0;
    if (!P.length) return;
    const head = tbl.createTHead().insertRow();
    ['Date', 'Exercise', 'Set', 'e1RM', 'Gain'].forEach((h) => { const th = document.createElement('th'); th.textContent = h; head.appendChild(th); });
    const body = tbl.createTBody();
    P.forEach((p) => {
      const tr = body.insertRow();
      [fDate(parse(p.date)), p.exercise, `${fG(p.weight_kg)} kg × ${fG(p.reps)}`, `${f1(p.e1rm)} kg`, `+${f1(p.e1rm - p.prev_e1rm)} kg`]
        .forEach((v, i) => { const td = tr.insertCell(); td.textContent = v; if (i === 4) td.className = 'hd-good'; });
    });
  }

  const MEAS = { lean_mass_kg: 'Lean mass', fat_percent: 'Body fat', neck_cm: 'Neck', shoulder_cm: 'Shoulders', chest_cm: 'Chest',
    left_bicep_cm: 'Left bicep', right_bicep_cm: 'Right bicep', left_forearm_cm: 'Left forearm', right_forearm_cm: 'Right forearm',
    abdomen_cm: 'Abdomen', waist_cm: 'Waist', hips_cm: 'Hips', left_thigh_cm: 'Left thigh', right_thigh_cm: 'Right thigh',
    left_calf_cm: 'Left calf', right_calf_cm: 'Right calf' };
  function drawMeas(el, D) {
    const types = Object.keys(D.measurements);
    if (!types.length) return empty(el, 'No body measurements in Hevy');
    el.replaceChildren();
    const order = Object.keys(MEAS);
    types.sort((a, b) => order.indexOf(a) - order.indexOf(b)).forEach((t) => {
      const pts = D.measurements[t].map((p) => ({ date: parse(p.date), v: p.value }));
      const unit = t.endsWith('_kg') ? 'kg' : t.endsWith('percent') ? '%' : 'cm';
      const box = document.createElement('div'); box.className = 'hd-mini';
      const h = document.createElement('div'); h.className = 'hd-mini-h'; h.textContent = MEAS[t] || t;
      const v = document.createElement('div'); v.className = 'hd-mini-v'; v.textContent = `${f1(pts[pts.length - 1].v)} ${unit}`;
      const d = document.createElement('div'); d.className = 'hd-mini-d';
      d.textContent = pts.length > 1 ? `${fS2(pts[pts.length - 1].v - pts[0].v).replace(/0$/, '')} ${unit} since ${fDateLong(pts[0].date)} · ${pts.length} entries`
        : `${fDateLong(pts[0].date)} · 1 entry`;
      box.append(h, v, d); el.appendChild(box);
      if (pts.length < 2) return;
      const W = box.clientWidth - 24, H = 60;
      const svg = d3.select(box).append('svg').attr('width', W).attr('height', H).attr('role', 'img').attr('aria-label', `${MEAS[t] || t} over time`);
      const x = d3.scaleUtc(d3.extent(pts, (p) => p.date), [4, W - 4]);
      const y = d3.scaleLinear(d3.extent(pts, (p) => p.v), [H - 6, 6]); if (y.domain()[0] === y.domain()[1]) y.domain([pts[0].v - 1, pts[0].v + 1]);
      svg.append('path').datum(pts).attr('fill', 'none').style('stroke', C.s1).attr('stroke-width', 1.5).attr('d', d3.line().x((p) => x(p.date)).y((p) => y(p.v)));
      const tp = tip(box);
      svg.append('g').selectAll('circle').data(pts).join('circle').attr('r', 3).attr('cx', (p) => x(p.date)).attr('cy', (p) => y(p.v))
        .style('fill', C.s1).style('stroke', 'var(--panel)').attr('stroke-width', 1)
        .on('pointermove', (ev, p) => tp.show(x(p.date) + 12, y(p.v) + 60, fDateLong(p.date), [[MEAS[t] || t, `${f1(p.v)} ${unit}`, C.s1]]))
        .on('pointerleave', () => tp.hide());
    });
  }


  function drawGoogle(D) {
    const G = D.google || {}, b = $('google-btn');
    const soon = G.connected && G.days_left != null && G.days_left < 2;
    b.hidden = !G.configured || (G.connected && !soon);
    b.textContent = !G.connected ? (G.refresh_expires_at ? 'Reconnect Google (sign-in expired)' : 'Connect Google')
      : `Reconnect Google (${f1(G.days_left)} days left)`;
    b.classList.toggle('hd-urgent', !G.connected || soon);
    if (G.auth_error) $('sync-status').textContent = `Google sign-in failed: ${G.auth_error}`;
  }

  function drawSteps(el, D) {
    const rows = D.weekly.map((w) => ({ week: w.week, v: w.steps_avg, complete: w.complete, worn: w.worn_days }));
    if (!rows.some((r) => r.v)) return empty(el, 'No step data yet. Connect Google Health.');
    weekBars(el, rows, { fmt: d3.format('~s'), label: 'Average daily steps per week',
      tip: (r) => [['Steps / day', fmt(r.v, fInt), C.s1], ['Days worn', `${r.worn}`, null]] });
  }

  function drawSleep(el, D) {
    const rows = D.weekly.map((w) => ({ week: w.week, v: w.sleep_avg != null ? w.sleep_avg / 60 : null, complete: w.complete }));
    if (!rows.some((r) => r.v)) return empty(el, 'No sleep data yet. Connect Google Health.');
    const hm = (h) => `${Math.floor(h)}h ${String(Math.round((h % 1) * 60)).padStart(2, '0')}m`;
    weekBars(el, rows, { fmt: (v) => `${v} h`, ref: 7, label: 'Average hours asleep per night by week',
      tip: (r) => [['Asleep / night', fmt(r.v, hm), C.s1], ['Reference', '7h 00m', null]] });
  }

  function dailyAvgChart(el, rows, title, unit, f) {
    const box = document.createElement('div'); box.className = 'hd-subchart';
    const h = document.createElement('div'); h.className = 'hd-subchart-h'; h.textContent = title;
    const ch = document.createElement('div'); ch.style.position = 'relative';
    box.append(h, ch); el.appendChild(box);
    return () => drawDailyAvg(ch, rows, title, unit, f);
  }
  function drawDailyAvg(ch, rows, title, unit, f) {
    const pts = rows.filter((r) => r.v != null);
    if (pts.length < 2) return empty(ch, 'No data yet');
    rows.forEach((r, i) => { const win = rows.slice(Math.max(0, i - 6), i + 1).filter((q) => q.v != null); r.avg = win.length >= 3 ? d3.mean(win, (q) => q.v) : null; });
    const W = ch.clientWidth, H = 200;
    const y = d3.scaleLinear(d3.extent(pts, (r) => r.v), [H - 24, 10]).nice();
    const svg = svgIn(ch, W, H, `${title} per day with a 7-day average`);
    const yt = y.ticks(4), m = { l: textW(svg, yt.map(f)) + 10, r: 8, b: 24 };
    const x = d3.scaleUtc(d3.extent(rows, (r) => r.date), [m.l, W - m.r]);
    grid(svg, y, yt, m.l, W - m.r); yAxis(svg, y, yt, f, m.l);
    xAxis(svg, d3.axisBottom(x).ticks(Math.max(2, Math.floor((W - m.l - m.r) / 90))).tickFormat(fDate), H - m.b);
    svg.append('g').selectAll('circle').data(pts).join('circle').attr('cx', (r) => x(r.date)).attr('cy', (r) => y(r.v)).attr('r', 2.5).style('fill', C.muted);
    svg.append('path').datum(rows).attr('fill', 'none').style('stroke', C.s1).attr('stroke-width', 2)
      .attr('d', d3.line().defined((r) => r.avg != null).x((r) => x(r.date)).y((r) => y(r.avg)));
    cross(ch, svg, x, rows, W, H, m, (r) => [fDateLong(r.date), [['Day', r.v == null ? '—' : `${f(r.v)} ${unit}`, C.muted],
      ['7-day avg', fmt(r.avg, (v) => `${f1(v)} ${unit}`), C.s1]]]);
  }

  function drawHr(el, D) {
    const days = D.daily.slice(-D.daily_default_days);
    if (!days.some((r) => r.resting_hr != null || r.hrv_ms != null)) return empty(el, 'No heart data yet. Connect Google Health.');
    el.replaceChildren();
    const draws = [dailyAvgChart(el, days.map((r) => ({ date: parse(r.date), v: r.resting_hr })), 'Resting heart rate, bpm', 'bpm', fInt),
      dailyAvgChart(el, days.map((r) => ({ date: parse(r.date), v: r.hrv_ms })), 'Heart rate variability (RMSSD), ms', 'ms', fInt)];
    draws.forEach((d) => d());   // draw after both boxes exist, so each gets its real width
  }

  const CHARTS = [['chart-weight', drawWeight], ['chart-intake', drawIntake], ['chart-rate', drawRate],
                  ['chart-volume', drawVolume], ['chart-e1rm', drawE1rm],
                  ['chart-macros', drawMacros], ['chart-protkg', drawProtKg], ['chart-weekday', drawWeekday],
                  ['chart-fibwat', drawFibWat], ['chart-consist', drawConsist], ['chart-sessions', drawSessions],
                  ['chart-tonnage', drawTonnage], ['chart-heat', drawHeat], ['chart-reps', drawReps], ['chart-meas', drawMeas],
                  ['chart-steps', drawSteps], ['chart-sleep', drawSleep], ['chart-hr', drawHr]];

  function drawAll() {
    if (!DATA) return;
    drawWeekbar(DATA); drawText(DATA); drawTdeeTable(DATA); drawGoogle(DATA);
    try { drawPrs(DATA); } catch (e) { console.error('prs', e); }
    CHARTS.forEach(([id, fn]) => {
      const el = $(id);
      try { fn(el, DATA); } catch (e) { console.error(id, e); empty(el, 'This chart could not be drawn.'); }
    });
  }

  function drawWeekbar(D) {
    const V = D.view, sel = $('wk-sel');
    document.body.classList.toggle('hd-past', !!V.week);
    const opts = [['', `This week (live), week ${fWk(parse(V.this_week))}`]];
    if (V.first_week) {
      for (let d = d3.utcWeek.offset(parse(V.this_week), -1); d >= parse(V.first_week); d = d3.utcWeek.offset(d, -1)) {
        opts.push([fIso(d), `Week ${fWk(d)} · ${fDate(d)} to ${fDateLong(d3.utcDay.offset(d, 6))}`]);
      }
    }
    sel.replaceChildren(...opts.map(([v, t]) => { const o = document.createElement('option'); o.value = v; o.textContent = t; return o; }));
    sel.value = V.week || '';
    const i = sel.selectedIndex;
    $('wk-prev').disabled = i >= opts.length - 1;
    $('wk-next').disabled = i <= 0;
    $('wk-live').hidden = !V.week;
    $('wk-note').textContent = V.week
      ? `Showing everything as it stood at the end of Sunday ${fDateLong(d3.utcDay.offset(parse(V.week), 6))}. Later data is left out.`
      : '';
  }
  function goWeek(v) {
    const h = v ? `#week=${v}` : '';
    if (location.hash !== h) history.pushState(null, '', h || location.pathname);
    load();
  }
  $('wk-sel').addEventListener('change', (e) => goWeek(e.target.value));
  $('wk-prev').addEventListener('click', () => { const s = $('wk-sel'); if (s.selectedIndex < s.options.length - 1) goWeek(s.options[s.selectedIndex + 1].value); });
  $('wk-next').addEventListener('click', () => { const s = $('wk-sel'); if (s.selectedIndex > 0) goWeek(s.options[s.selectedIndex - 1].value); });
  $('wk-live').addEventListener('click', () => goWeek(''));
  window.addEventListener('popstate', () => load());

  async function load() {
    try {
      const wk = hashWeek();
      const r = await fetch('/api/dashboard' + (wk ? `?week=${wk}` : ''));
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

  document.querySelectorAll('#w-range button').forEach((b) => b.addEventListener('click', () => {
    W_RANGE = +b.dataset.days;
    document.querySelectorAll('#w-range button').forEach((o) => o.setAttribute('aria-pressed', String(o === b)));
    if (DATA) { try { drawWeight($('chart-weight'), DATA); } catch (e) { console.error(e); } }
  }));

  let rt = null;
  window.addEventListener('resize', () => { clearTimeout(rt); rt = setTimeout(drawAll, 150); });
  load();
})();
