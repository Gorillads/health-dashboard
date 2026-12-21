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
  const fIso = d3.utcFormat('%Y-%m-%d'), fWk = d3.utcFormat('%V');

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
    return d3.axisBottom(x).tickValues(weeks.filter((w, i) => i % every === 0)).tickFormat((s) => fTick(parse(s)));
  }
  function empty(el, msg) {
    const p = document.createElement('p'); p.className = 'hd-empty'; p.textContent = msg; el.replaceChildren(p);
  }
  function setGood(el, good) { el.classList.toggle('hd-good', good === true); el.classList.toggle('hd-bad', good === false); }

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
    const src = D.daily;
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
    xAxis(svg, d3.axisBottom(x).ticks(Math.max(2, Math.floor((W - m.l - m.r) / 90))).tickFormat(fTick), H - m.b);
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
      ? `No Hevy exercise matched: ${D.e1rm_unmatched.join(', ')}. Pick the exercises under Settings, Main lifts.` : '';
    const series = lifts.map((l, i) => ({ l, c: SERIES[i % 3], pts: D.e1rm[l].map((p) => ({ week: p.week, date: parse(p.week), v: p.e1rm_kg })) }))
      .filter((s) => s.pts.length);
    if (!series.length) return empty(el, 'No sessions of the main lifts in this range');
    const all = series.flatMap((s) => s.pts);
    const W = el.clientWidth, H = 260;
    const y = d3.scaleLinear(d3.extent(all, (r) => r.v), [H - 24, 10]).nice();
    const svg = svgIn(el, W, H, 'Weekly best estimated one-rep max for the main lifts');
    const yt = y.ticks(5), labs = series.map((s) => `${s.l} ${fInt(s.pts[s.pts.length - 1].v)}`);
    const m = { l: textW(svg, yt.map(fInt)) + 10, r: textW(svg, labs) + 12, b: 24 };
    const x = d3.scaleUtc(d3.extent(all, (r) => r.date), [m.l, W - m.r]);
    grid(svg, y, yt, m.l, W - m.r); yAxis(svg, y, yt, fInt, m.l);
    xAxis(svg, d3.axisBottom(x).ticks(Math.max(2, Math.floor((W - m.l - m.r) / 90))).tickFormat(fTick), H - m.b);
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
    const days = D.daily.map((r) => ({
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
    xAxis(svg, d3.axisBottom(x).ticks(Math.max(2, Math.floor((W - m.l - m.r) / 90))).tickFormat(fTick), H - m.b);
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
    if (!rows.some((r) => r.kcal_avg != null)) return empty(el, 'No food logged in the period');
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
    if (!rows.some((r) => r.v)) return empty(el, 'No workouts in this range');
    const avg = d3.mean(rows.filter((r) => r.complete), (r) => r.v);
    weekBars(el, rows, { fmt: d3.format('~d'), ticks: Math.min(5, d3.max(rows, (r) => r.v)), ref: avg,
      label: 'Workouts per week', tip: (r) => [['Sessions', `${r.sessions}`, C.s1],
        ['Avg duration', fmt(r.avg_minutes, (v) => `${v} min`), null], ['Total time', r.minutes ? `${fInt(r.minutes)} min` : '—', null],
        ['Working sets', `${r.working_sets}`, null], ['Average of complete weeks', `${f1(avg)} / week`, null]] });
  }

  function drawTonnage(el, D) {
    const rows = D.training.weeks.map((w) => ({ ...w, v: w.tonnage_kg / 1000 }));
    if (!rows.some((r) => r.v)) return empty(el, 'No weighted sets in this range');
    weekBars(el, rows, { fmt: (v) => `${fG(v)} t`, label: 'Weekly tonnage in tonnes',
      tip: (r) => [['Tonnage', `${fK(r.tonnage_kg)} kg`, C.s1], ['Working sets', `${r.working_sets}`, null],
        ['Sessions', `${r.sessions}`, null], ['Per session', r.sessions ? `${fK(r.tonnage_kg / r.sessions)} kg` : '—', null]] });
  }

  function drawHeat(el, D) {
    const V = D.volume, [lo, hi] = V.band;
    $('heat-band').textContent = `${lo}–${hi}`;
    const last = parse(V.last_complete_week), weeks = [];
    for (let d = parse(D.period.chart_start); d <= last; d = d3.utcDay.offset(d, 7)) weeks.push(fIso(d));
    const tot = {};
    weeks.forEach((w) => Object.entries(V.by_week[w] || {}).forEach(([mu, v]) => { tot[mu] = (tot[mu] || 0) + v; }));
    const muscles = Array.from(new Set([...V.tracked, ...Object.keys(tot)])).sort((a, b) => (tot[b] || 0) - (tot[a] || 0));
    if (!Object.keys(tot).length) return empty(el, 'No training in this range');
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
    if (!tot) return empty(el, 'No working sets in the period');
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
    const n = D.training.prs_in_period;
    $('pr-count').textContent = n > P.length ? `Showing the newest ${P.length} of ${n}.` : '';
    if (!P.length) return;
    const head = tbl.createTHead().insertRow();
    ['Date', 'Exercise', 'Set', 'e1RM', 'Gain'].forEach((h) => { const th = document.createElement('th'); th.textContent = h; head.appendChild(th); });
    const body = tbl.createTBody();
    P.forEach((p) => {
      const tr = body.insertRow();
      [fDate(parse(p.date)), exLink(p.exercise), `${fG(p.weight_kg)} kg × ${fG(p.reps)}`, `${f1(p.e1rm)} kg`, `+${f1(p.e1rm - p.prev_e1rm)} kg`]
        .forEach((v, i) => { const td = tr.insertCell(); if (v instanceof Node) td.appendChild(v); else td.textContent = v; if (i === 4) td.className = 'hd-good'; });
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
    xAxis(svg, d3.axisBottom(x).ticks(Math.max(2, Math.floor((W - m.l - m.r) / 90))).tickFormat(fTick), H - m.b);
    svg.append('g').selectAll('circle').data(pts).join('circle').attr('cx', (r) => x(r.date)).attr('cy', (r) => y(r.v)).attr('r', 2.5).style('fill', C.muted);
    svg.append('path').datum(rows).attr('fill', 'none').style('stroke', C.s1).attr('stroke-width', 2)
      .attr('d', d3.line().defined((r) => r.avg != null).x((r) => x(r.date)).y((r) => y(r.avg)));
    cross(ch, svg, x, rows, W, H, m, (r) => [fDateLong(r.date), [['Day', r.v == null ? '—' : `${f(r.v)} ${unit}`, C.muted],
      ['7-day avg', fmt(r.avg, (v) => `${f1(v)} ${unit}`), C.s1]]]);
  }

  function drawHr(el, D) {
    const days = D.daily;
    if (!days.some((r) => r.resting_hr != null || r.hrv_ms != null)) return empty(el, 'No heart data yet. Connect Google Health.');
    el.replaceChildren();
    const draws = [dailyAvgChart(el, days.map((r) => ({ date: parse(r.date), v: r.resting_hr })), 'Resting heart rate, bpm', 'bpm', fInt),
      dailyAvgChart(el, days.map((r) => ({ date: parse(r.date), v: r.hrv_ms })), 'Heart rate variability (RMSSD), ms', 'ms', fInt)];
    draws.forEach((d) => d());   // draw after both boxes exist, so each gets its real width
  }

  // ---- period state ------------------------------------------------------------------
  // The period and comparison live in localStorage; the tab lives in the URL hash.
  const TABS = ['overview', 'nutrition', 'body', 'training', 'strength', 'recovery', 'compare', 'recap', 'data', 'settings'];
  const PRESETS = [['week', 'This week'], ['4w', 'Last 4 weeks'], ['12w', 'Last 12 weeks'],
                   ['6m', 'Last 6 months'], ['12m', 'Last 12 months']];
  const store = {
    get(k, d) { try { return localStorage.getItem('hd.' + k) || d; } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem('hd.' + k, v); } catch (e) { /* private mode */ } },
  };
  const S = { period: store.get('period', '12w'), cmp: store.get('cmp', 'prev'),
              start: store.get('start', ''), end: store.get('end', ''), tab: 'overview' };
  (function legacyHash() {   // links from the old week picker: #week=YYYY-MM-DD
    const m = /week=(\d{4}-\d{2}-\d{2})/.exec(location.hash);
    if (m) { S.period = 'w' + m[1]; history.replaceState(null, '', location.pathname + '#overview'); }
  })();

  function query() {
    const q = new URLSearchParams({ period: S.period, cmp: S.cmp });
    if (S.period === 'custom') { q.set('start', S.start); q.set('end', S.end); }
    return q.toString();
  }
  function setPeriod(p) {
    S.period = p; if (!p.startsWith('w')) store.set('period', p);
    load();
  }

  function periodLabel(P) {
    const a = parse(P.start), b = parse(P.end);
    const span = P.start === P.end ? fDateLong(a) : `${fDate(a)} to ${fDateLong(b)}`;
    if (P.name.startsWith('w')) return `Week ${fWk(a)}, ${span}`;
    return span;
  }
  const CMP_TEXT = { prev: 'the previous period', yoy: 'the same period last year' };

  function drawControls(D) {
    const P = D.period, sel = $('per');
    const opts = [...PRESETS, ...P.years.slice().reverse().map((y) => [`y${y}`, `${y}`]),
                  ['all', 'All data'], ['custom', 'Custom dates']];
    if (P.name.startsWith('w')) opts.unshift([P.name, `Week ${fWk(parse(P.start))} (picked)`]);
    sel.replaceChildren(...opts.map(([v, t]) => { const o = document.createElement('option'); o.value = v; o.textContent = t; return o; }));
    sel.value = P.name;
    $('cmp').value = P.compare_mode;
    $('cust').hidden = P.name !== 'custom';
    if (P.name === 'custom') { $('cust-a').value = P.start; $('cust-b').value = P.end; }
    $('cust-a').min = $('cust-b').min = P.first_date || ''; $('cust-a').max = $('cust-b').max = D.today;
    const c = P.compare;
    $('per-label').textContent = periodLabel(P) + (c ? ` · compared with ${CMP_TEXT[P.compare_mode]}, ${fDate(parse(c.start))} to ${fDateLong(parse(c.end))}` : '')
      + ' · orange: trained, blue: food logged';
    const cs = parse(P.chart_start);
    document.querySelectorAll('.hd-range').forEach((el) => { el.textContent = `${fDate(cs)} to ${fDateLong(parse(P.end))}`; });
    const ctx = $('ctx-note');
    ctx.hidden = P.chart_start >= P.start;
    ctx.textContent = ctx.hidden ? '' : `Tiles cover the period. Charts on the other tabs start ${fDateLong(cs)} so there are at least 12 weeks of context.`;
  }

  function drawStrip(D) {
    const P = D.period, el = $('strip');
    const btns = P.strip.map((w) => {
      const b = document.createElement('button'); b.type = 'button'; b.className = 'hd-wk';
      const mon = parse(w.week), sun = d3.utcDay.offset(mon, 6);
      const picked = P.name === `w${w.week}`;
      if (!picked && w.week <= P.end && fIso(sun) >= P.start) b.classList.add('in');
      b.setAttribute('aria-pressed', String(picked));
      b.title = `Week ${fWk(mon)}: ${fDate(mon)} to ${fDateLong(sun)}`;
      const n = document.createElement('span'); n.className = 'n'; n.textContent = `W${fWk(mon)}`;
      const d = document.createElement('span'); d.className = 'd'; d.textContent = fDate(mon);
      const c = document.createElement('span'); c.className = 'c';
      w.days.forEach((v) => { const i = document.createElement('i'); i.className = v == null ? 'f' : v === 2 ? 't' : v === 1 ? 'l' : ''; c.appendChild(i); });
      b.append(n, d, c);
      b.addEventListener('click', () => setPeriod(picked ? store.get('period', '12w') : `w${w.week}`));
      return b;
    });
    const keep = el.scrollLeft, first = !el.childElementCount;
    el.replaceChildren(...btns);
    const picked = el.querySelector('[aria-pressed="true"]');
    if (first) el.scrollLeft = el.scrollWidth;
    else el.scrollLeft = keep;
    if (picked) picked.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }

  // ---- overview --------------------------------------------------------------------------
  const hm = (h) => `${Math.floor(h)}h ${String(Math.round((h % 1) * 60)).padStart(2, '0')}m`;
  // dir: 1 more is better, -1 less is better, 0 neither. tot: a sum, scaled per week in sparks.
  const TILES = [
    { k: 'weight_kg', l: 'Trend weight', u: 'kg', f: f1, dir: 0, ctx: (s) => (s.rate_pct_week == null ? '' : `${fS2(s.rate_pct_week)}% of bodyweight a week`) },
    { k: 'kcal', l: 'Calories per day', u: 'kcal', f: fInt, dir: 0, ctx: (s) => (s.kcal_target ? `target ${fInt(s.kcal_target)} · ` : '') + `${s.logged_days} of ${s.days} days logged` },
    { k: 'protein_g', l: 'Protein per day', u: 'g', f: fInt, dir: 1, ctx: (s) => (s.protein_target_days ? `on target ${s.protein_hit_days} of ${s.protein_target_days} days with a target` : 'no MacrosFirst target in the period') },
    { k: 'tdee', l: 'Estimated TDEE', u: 'kcal', f: fInt, dir: 0, ctx: (s, D) => `${methodName(D.tdee.primary_method)}, ${D.tdee.primary_window} days to the period end` },
    { k: 'sessions', l: 'Workouts', u: '', f: fInt, dir: 1, tot: 1, ctx: (s) => `${f1(s.sessions / (s.days / 7))} a week` },
    { k: 'training_min', l: 'Training time', u: 'h', f: (v) => f1(v / 60), dir: 1, tot: 1, ctx: (s) => (s.avg_session_min ? `average workout ${s.avg_session_min} min` : '') },
    { k: 'tonnage_kg', l: 'Volume lifted', u: 't', f: (v) => f1(v / 1000), dir: 1, tot: 1, ctx: (s) => `${fInt(s.working_sets)} working sets` },
    { k: 'prs', l: 'Personal records', u: '', f: fInt, dir: 1, tot: 1, ctx: () => 'new best e1RM' },
    { k: 'steps', l: 'Steps per day', u: '', f: fInt, dir: 1, ctx: (s) => `${s.worn_days} days with the watch worn` },
    { k: 'sleep_h', l: 'Sleep per night', u: '', f: hm, dir: 1, ctx: () => 'naps left out' },
    { k: 'resting_hr', l: 'Resting heart rate', u: 'bpm', f: fInt, dir: -1, ctx: () => '' },
    { k: 'hrv_ms', l: 'Heart rate variability', u: 'ms', f: fInt, dir: 1, ctx: () => 'RMSSD' },
    { k: 'carbs_g', l: 'Carbs per day', u: 'g', f: fInt, dir: 0, ctx: () => '' },
    { k: 'fat_g', l: 'Fat per day', u: 'g', f: fInt, dir: 0, ctx: () => '' },
    { k: 'kcal_out', l: 'Burned per day (watch)', u: 'kcal', f: fInt, dir: 0, ctx: () => 'days with the watch worn' },
    { k: 'working_sets', l: 'Working sets', u: '', f: fInt, dir: 1, tot: 1, ctx: (s) => `${f1(s.working_sets / (s.days / 7))} a week` },
  ];
  function delta(t, a, b) {
    if (a == null || b == null) return null;
    const diff = a - b, rel = b ? diff / Math.abs(b) : 0;
    let txt;
    if (t.k === 'weight_kg') txt = `${fS2(diff)} kg`;
    else if (t.k === 'sleep_h') txt = `${diff >= 0 ? '+' : '−'}${Math.round(Math.abs(diff) * 60)} min`;
    else if (!b) txt = fSInt(diff);
    else txt = d3.format('+.0%')(rel).replace('-', '−');
    const tiny = t.k === 'weight_kg' ? Math.abs(diff) < 0.1 : Math.abs(rel) < 0.02;
    const cls = t.dir === 0 || tiny ? 'n' : (diff > 0) === (t.dir > 0) ? 'g' : 'b';
    return { txt, cls, arrow: tiny ? '→' : diff > 0 ? '↑' : '↓' };
  }
  function drawTiles(D) {
    const P = D.period, s = P.stats, p = P.compare_stats;
    const el = $('tiles');
    el.replaceChildren(...TILES.map((t) => {
      const box = document.createElement('div'); box.className = 'hd-tile';
      const l = document.createElement('div'); l.className = 'hd-tl'; l.textContent = t.l;
      const v = document.createElement('div'); v.className = 'hd-tv'; v.textContent = s[t.k] == null ? '—' : t.f(s[t.k]);
      if (t.u && s[t.k] != null) { const u = document.createElement('span'); u.className = 'hd-unit'; u.textContent = ` ${t.u}`; v.appendChild(u); }
      box.append(l, v);
      const dl = p ? delta(t, s[t.k], p[t.k]) : null;
      if (dl) {
        const c = document.createElement('div'); c.className = `hd-chip ${dl.cls}`; c.textContent = `${dl.arrow} ${dl.txt} `;
        const vs = document.createElement('span'); vs.className = 'v'; vs.textContent = `vs ${P.compare_mode === 'yoy' ? 'last year' : 'previous period'}`;
        c.appendChild(vs); box.appendChild(c);
      }
      const cx = document.createElement('div'); cx.className = 'hd-ts'; cx.textContent = s[t.k] == null ? 'no data in the period' : t.ctx(s, D);
      const sp = document.createElement('div'); sp.className = 'hd-spark';
      box.append(cx, sp);
      return box;
    }));
    // sparklines need the boxes laid out first
    el.querySelectorAll('.hd-spark').forEach((sp, i) => {
      const t = TILES[i];
      // weeks clipped to 1-3 days by the period edge are too short to compare, so skip them
      const pts = P.sparks.map((w, j) => [j, w[t.k] == null || w.days < 4 ? null : t.tot ? w[t.k] * 7 / w.days : w[t.k]]).filter((q) => q[1] != null);
      if (pts.length < 2) { sp.remove(); return; }
      const W = sp.clientWidth, H = 38;
      const x = d3.scaleLinear([0, P.sparks.length - 1], [2, W - 4]);
      const ext = d3.extent(pts, (q) => q[1]);
      const y = d3.scaleLinear(ext[0] === ext[1] ? [ext[0] - 1, ext[1] + 1] : ext, [H - 4, 4]);
      const svg = d3.select(sp).append('svg').attr('width', W).attr('height', H).attr('role', 'img')
        .attr('aria-label', `${t.l}, week by week${t.tot ? ' (per week)' : ''}`);
      svg.append('path').datum(pts).attr('fill', 'none').style('stroke', C.s1).attr('stroke-width', 1.8)
        .attr('d', d3.line().x((q) => x(q[0])).y((q) => y(q[1])));
      const lp = pts[pts.length - 1];
      svg.append('circle').attr('cx', x(lp[0])).attr('cy', y(lp[1])).attr('r', 3).style('fill', C.s1);
      const tp = tip(sp);
      svg.append('rect').attr('width', W).attr('height', H).attr('fill', 'transparent')
        .on('pointermove', (ev) => {
          const [px] = d3.pointer(ev); const j = Math.max(0, Math.min(P.sparks.length - 1, Math.round(x.invert(px))));
          const w = P.sparks[j], v = w[t.k];
          tp.show(x(j), -30, `Week of ${fDateLong(parse(w.start))}${w.days < 7 ? ` (${w.days} days)` : ''}`,
            [[t.l, v == null ? '—' : `${t.f(v)}${t.u ? ' ' + t.u : ''}`, C.s1]]);
        })
        .on('pointerleave', () => tp.hide());
    });
  }

  // ---- overview: timeline ----------------------------------------------------------------
  // One row per measure, all on the same dates. Daily up to 120 days, weekly averages beyond.
  function timelineRows(D) {
    const P = D.period, byDay = new Map(D.daily.map((r) => [r.date, r]));
    const mins = new Map();
    D.sessions.forEach((s) => mins.set(s.date, (mins.get(s.date) || 0) + (s.minutes || 0)));
    const a = parse(P.start), b = parse(P.end), n = d3.utcDay.count(a, b) + 1;
    const days = d3.range(n).map((i) => {
      const d = d3.utcDay.offset(a, i), k = fIso(d), r = byDay.get(k) || {};
      const worn = r.steps != null && r.steps >= 1000;
      return { date: d, days: 1, kcal: r.kcal_in ?? null, target: r.kcal_target ?? null, burn: worn ? r.kcal_out : null,
        weight: r.weight_kg ?? null, trend: r.trend_kg ?? null, min: mins.get(k) || 0, steps: worn ? r.steps : null,
        sleep: r.sleep_min != null ? r.sleep_min / 60 : null };
    });
    if (n <= 120) {   // daily: smooth the burn line over 7 days, it is noisy day to day
      days.forEach((r, i) => { const w = days.slice(Math.max(0, i - 6), i + 1).map((q) => q.burn).filter((v) => v != null); r.burnLine = w.length >= 3 ? d3.mean(w) : null; });
      return { daily: true, rows: days };
    }
    const weeks = d3.groups(days, (r) => fIso(d3.utcMonday.floor(r.date))).map(([, rs]) => {
      const m = (k) => { const v = rs.map((r) => r[k]).filter((x) => x != null); return v.length ? d3.mean(v) : null; };
      const lastT = rs.map((r) => r.trend).filter((x) => x != null).pop() ?? null;
      return { date: rs[0].date, days: rs.length, kcal: m('kcal'), target: m('target'), burn: m('burn'), burnLine: m('burn'),
        weight: null, trend: lastT, min: d3.sum(rs, (r) => r.min) * 7 / rs.length, steps: m('steps'), sleep: m('sleep') };
    });
    return { daily: false, rows: weeks };
  }

  function drawTimeline(el, D) {
    const { daily, rows } = timelineRows(D);
    $('tl-sub').textContent = `${daily ? 'Daily values' : 'Weekly averages (training: minutes per week)'} for ${periodLabel(D.period)}, the same dates on every row. Hover to read one ${daily ? 'day' : 'week'} across all rows.`;
    if (!rows.some((r) => r.kcal != null || r.trend != null || r.min)) return empty(el, 'No data in this period');
    const lanes = [
      { k: 'kcal', l: 'Calories in', h: 110, f: fInt, kind: 'bar', c: C.s1, ext: (r) => [r.kcal, r.target, r.burnLine], floor: 0.7 },
      { k: 'trend', l: 'Weight, kg', h: 90, f: f1, kind: 'line', c: C.s1, ext: (r) => [r.trend, r.weight] },
      { k: 'min', l: daily ? 'Training, minutes' : 'Training, minutes per week', h: 70, f: fInt, kind: 'bar', c: C.s2, ext: (r) => [r.min] },
      { k: 'steps', l: 'Steps per day', h: 70, f: d3.format('~s'), kind: 'bar', c: C.s3, ext: (r) => [r.steps] },
      { k: 'sleep', l: 'Sleep, hours', h: 70, f: d3.format('~f'), kind: 'line', c: C.s1, ext: (r) => [r.sleep] },
    ].filter((L) => rows.some((r) => L.ext(r).some((v) => v != null && v !== 0)));
    const gap = 24, W = el.clientWidth, H = d3.sum(lanes, (L) => L.h + gap) + 24;
    const svg = svgIn(el, W, H, 'Calories, weight, training time, steps and sleep on a shared timeline');
    const scales = lanes.map((L) => {
      const vals = rows.flatMap(L.ext).filter((v) => v != null);
      let [lo, hi] = d3.extent(vals);
      if (L.kind === 'bar') lo = L.floor ? Math.min(lo, hi * L.floor) : 0;
      if (lo === hi) { lo -= 1; hi += 1; }
      return d3.scaleLinear([lo, hi], [0, 1]).nice(L.h > 80 ? 3 : 2);
    });
    const ml = textW(svg, lanes.flatMap((L, i) => scales[i].ticks(L.h > 80 ? 3 : 2).map(L.f))) + 10;
    const m = { l: ml, r: 8 };
    const x = d3.scaleBand(rows.map((r) => r.date), [m.l, W - m.r]).paddingInner(rows.length > 60 ? 0.15 : 0.25);
    if (x.bandwidth() > 28) x.paddingInner(1 - 28 / x.step());   // a week of days: keep bars slim
    const cx = (r) => x(r.date) + x.bandwidth() / 2;
    let top = 0;
    lanes.forEach((L, i) => {
      const y = scales[i].copy().range([top + L.h, top + 22]);
      L.y = y;
      svg.append('text').attr('class', 'hd-lane').attr('x', 0).attr('y', top + 8).text(L.l);
      const yt = y.ticks(L.h > 80 ? 3 : 2);
      grid(svg, y, yt, m.l, W - m.r); yAxis(svg, y, yt, L.f, m.l);
      if (L.kind === 'bar') {
        const base = y.domain()[0];
        svg.append('g').selectAll('path').data(rows.filter((r) => r[L.k])).join('path').style('fill', L.c)
          .style('opacity', (r) => (r.days < 7 && !daily ? 0.5 : 1))
          .attr('d', (r) => vbar(x(r.date), x.bandwidth(), y(base), y(r[L.k]), 3));
      }
      if (L.k === 'kcal') {
        svg.append('path').datum(rows.filter((r) => r.target != null)).attr('class', 'hd-ref')
          .attr('d', d3.line().x(cx).y((r) => y(r.target)).curve(d3.curveStepAfter));
        svg.append('path').datum(rows).attr('fill', 'none').style('stroke', C.s2).attr('stroke-width', 2)
          .attr('d', d3.line().defined((r) => r.burnLine != null).x(cx).y((r) => y(r.burnLine)));
      }
      if (L.kind === 'line') {
        if (L.k === 'trend' && daily) svg.append('g').selectAll('circle').data(rows.filter((r) => r.weight != null)).join('circle')
          .attr('cx', cx).attr('cy', (r) => y(r.weight)).attr('r', 2.5).style('fill', C.muted);
        svg.append('path').datum(rows).attr('fill', 'none').style('stroke', L.c).attr('stroke-width', 2)
          .attr('d', d3.line().defined((r) => r[L.k] != null).x(cx).y((r) => y(r[L.k])));
      }
      top += L.h + gap;
    });
    const every = Math.ceil(rows.length / Math.max(2, Math.floor((W - m.l) / 70)));
    svg.append('g').selectAll('text').data(rows.filter((r, i) => i % every === 0)).join('text')
      .attr('x', cx).attr('y', H - 4).attr('text-anchor', 'middle').text((r) => fDate(r.date));
    const tp = tip(el);
    const line = svg.append('line').attr('class', 'hd-cross').attr('y1', 14).attr('y2', H - 20).style('opacity', 0);
    svg.append('rect').attr('x', m.l).attr('width', Math.max(0, W - m.l - m.r)).attr('height', H).attr('fill', 'transparent')
      .on('pointermove', (ev) => {
        const [px, py] = d3.pointer(ev, svg.node());
        const i = Math.max(0, Math.min(rows.length - 1, Math.floor((px - m.l) / x.step()))), r = rows[i];
        line.attr('x1', cx(r)).attr('x2', cx(r)).style('opacity', 1);
        const kc = (v) => (v == null ? '—' : `${fInt(v)} kcal`);
        tp.show(cx(r), py, daily ? fDateLong(r.date) : `Week of ${fDateLong(r.date)}${r.days < 7 ? ` (${r.days} days)` : ''}`, [
          ['Calories in', r.kcal == null ? 'not logged' : kc(r.kcal), C.s1], ['Target', kc(r.target), null],
          ['Burned (watch)', kc(r.burn), C.s2],
          ...(daily ? [['Weigh-in', r.weight == null ? 'none' : `${f1(r.weight)} kg`, C.muted]] : []),
          ['Trend weight', r.trend == null ? '—' : `${f1(r.trend)} kg`, C.s1],
          [daily ? 'Training' : 'Training / week', r.min ? `${fInt(r.min)} min` : 'rest', C.s2],
          ['Steps', r.steps == null ? '—' : fInt(r.steps), C.s3], ['Sleep', r.sleep == null ? '—' : hm(r.sleep), C.s1]]);
      })
      .on('pointerleave', () => { line.style('opacity', 0); tp.hide(); });
  }

  // ---- overview: goals -------------------------------------------------------------------
  function goalRow(label, value, frac) {
    const g = document.createElement('div'); g.className = 'hd-goal';
    const r = document.createElement('div'); r.className = 'hd-goal-r';
    const a = document.createElement('span'); if (label instanceof Node) a.appendChild(label); else a.textContent = label;
    const b = document.createElement('b'); b.textContent = value;
    r.append(a, b);
    const t = document.createElement('div'); t.className = 'hd-track';
    t.setAttribute('role', 'img'); t.setAttribute('aria-label', `${label}: ${Math.round((frac || 0) * 100)}%`);
    const i = document.createElement('i'); i.style.width = `${Math.max(0, Math.min(1, frac || 0)) * 100}%`;
    if (frac >= 1) i.className = 'done';
    t.appendChild(i); g.append(r, t);
    return g;
  }
  function goalCol(title, children, note) {
    const col = document.createElement('div');
    const h = document.createElement('h3'); h.textContent = title; col.appendChild(h);
    children.forEach((c) => col.appendChild(c));
    if (note) { const p = document.createElement('p'); p.className = 'hd-goal-note'; p.textContent = note; col.appendChild(p); }
    return col;
  }
  const fMonthYear = d3.utcFormat('%B %Y');
  function drawGoals(D) {
    const G = D.goals, cols = [];
    const w = G.weight;
    if (!w) cols.push(goalCol('Goal weight', [], 'No goal weight. Set one under Settings, or in MacrosFirst.'));
    else {
      const g = (v) => `${v > 0 ? '+' : ''}${fInt(v * 1000)} g a week`;
      const note = {
        reached: 'Goal reached.',
        on_track: `${f1(Math.abs(w.left_kg))} kg to go: about ${Math.ceil(w.weeks_to_go)} weeks at your 4-week rate of ${g(w.rate_kg_week)}, around ${w.eta ? fMonthYear(parse(w.eta)) : '—'}.`,
        flat: `${f1(Math.abs(w.left_kg))} kg to go. Weight is about flat over the last 4 weeks${w.rate_kg_week != null ? ` (${g(w.rate_kg_week)})` : ''}, so there is no estimated date.`,
        away: `${f1(Math.abs(w.left_kg))} kg to go, but the last 4 weeks moved away from the goal (${g(w.rate_kg_week)}).`,
      }[w.status];
      cols.push(goalCol('Goal weight', [goalRow(`${f1(w.start_kg)} kg at start, goal ${f1(w.target_kg)} kg`, `${f1(w.current_kg)} kg`, w.progress)],
        `${note} Goal from ${w.source}.`));
    }
    const k = G.week;
    const of = (a, b) => `${a} of ${b}`;
    cols.push(goalCol(`Week of ${fDate(parse(k.week))}${k.complete ? '' : ' (so far)'}`, [
      goalRow('Protein on target', k.protein_target_days ? `${of(k.protein_days, k.protein_target_days)} days with a target` : 'no target', k.protein_target_days ? k.protein_days / k.protein_target_days : 0),
      goalRow('Calories within 10% of target', k.kcal_target_days ? `${of(k.kcal_band_days, k.kcal_target_days)} days with a target` : 'no target', k.kcal_target_days ? k.kcal_band_days / k.kcal_target_days : 0),
      goalRow('Workouts', of(k.sessions, k.sessions_target), k.sessions_target ? k.sessions / k.sessions_target : 0),
      goalRow(`Muscles with ${DATA.volume.band[0]}–${DATA.volume.band[1]} hard sets`, of(k.muscles_in_band, k.muscles_tracked), k.muscles_tracked ? k.muscles_in_band / k.muscles_tracked : 0),
    ], `${k.logged_days} of ${k.days} days logged.${k.complete ? '' : ' The week is not over yet.'}`));
    if (!G.strength.length) cols.push(goalCol('Strength goals (e1RM)', [], 'No strength goals yet. Add an e1RM goal per main lift under Settings.'));
    else {
      cols.push(goalCol('Strength goals (e1RM)', G.strength.map((s) => {
        const txt = s.current_kg == null ? `no sessions in 4 weeks / ${fInt(s.goal_kg)} kg`
          : `${fInt(s.current_kg)} / ${fInt(s.goal_kg)} kg` + ({ reached: ', reached', on_track: `, about ${Math.ceil(s.weeks_to_go)} weeks`, flat: ', flat lately', too_little_data: '' }[s.status] || '');
        const t = (DATA.main_lifts[s.lift] || [])[0];
        return goalRow(t ? exLink(t, s.lift) : s.lift, txt, s.progress);
      }), 'Current: best e1RM of the last 4 weeks. Weeks to go: straight line through the last 12 weekly bests.'));
    }
    $('goals').replaceChildren(...cols);
    $('goals-sub').textContent = D.period.live ? 'As of today.' : `As it stood on ${fDateLong(parse(D.period.end))}.`;
  }

  function drawOverview(D) {
    const P = D.period, s = P.stats, p = P.compare_stats;
    let h;
    if (s.weight_kg == null) h = 'No weigh-ins in this period';
    else if (s.weight_change_kg == null || Math.abs(s.weight_change_kg) < 0.3) h = `Weight steady at ${f1(s.weight_kg)} kg`;
    else h = `${s.weight_change_kg > 0 ? 'Up' : 'Down'} ${f1(Math.abs(s.weight_change_kg))} kg to ${f1(s.weight_kg)} kg`;
    if (p && p.tonnage_kg) {
      const r = s.tonnage_kg / p.tonnage_kg - 1;
      if (Math.abs(r) >= 0.03) h += `, training volume ${r > 0 ? 'up' : 'down'} ${Math.round(Math.abs(r) * 100)}%`;
    }
    $('finding').textContent = h;
    const parts = [`${periodLabel(P)}${P.live ? '' : ' (as it stood then)'}.`];
    if (s.kcal != null) parts.push(`You ate ${fInt(s.kcal)} kcal a day${s.tdee ? ` against an estimated TDEE of ${fInt(s.tdee)}` : ''}, logging ${s.logged_days} of ${s.days} days.`);
    parts.push(`${s.sessions} workouts, ${f1(s.training_min / 60)} hours, ${s.prs} personal records.`);
    const warn = D.flags.filter((f) => f.status === 'warn').length;
    parts.push(`${warn} of ${D.flags.length} rules need attention.`);
    $('takeaway').textContent = parts.join(' ');
    $('flags-sub').textContent = `Fixed rules on the last 7 complete days${P.live ? '' : ` before ${fDateLong(d3.utcDay.offset(parse(P.end), 1))}`}. A flag is a prompt to look, not advice.`;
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
  }

  function drawSyncTable(D) {
    $('sync-body').replaceChildren(...D.sync.map((r) => {
      const tr = document.createElement('tr');
      [r.source, r.last_success_at ? new Date(r.last_success_at).toLocaleString() : '—', r.last_error || '—']
        .forEach((v) => { const td = document.createElement('td'); td.textContent = v; tr.appendChild(td); });
      return tr;
    }));
    const last = D.sync.map((r) => r.last_success_at).filter(Boolean).sort().pop();
    if (!$('sync-btn').disabled && !(D.google && D.google.auth_error)) $('sync-status').textContent = last ? `Last sync ${new Date(last).toLocaleString()}` : 'Not synced yet';
    const G = D.google || {};
    $('google-state').textContent = !G.configured ? 'Google Health: not set up (see README).'
      : G.connected ? `Google Health: connected${G.days_left != null ? `, sign-in valid for ${f1(G.days_left)} more days` : ''}.`
        : 'Google Health: not connected. Use Connect Google at the top.';
    $('sched-state').textContent = schedText(D.schedule);
    $('band-src').textContent = `${fS2(D.weight_band.pct[0])} to ${fS2(D.weight_band.pct[1])}% (${D.weight_band.source})`;
  }

  function schedText(S) {
    if (!S) return '';
    const t = (iso) => new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    const parts = [];
    if (!S.running) parts.push('Automatic sync is off while this server runs without a schedule.');
    else if (!S.sync_every_minutes) parts.push('Automatic sync: off (sync_every_minutes = 0).');
    else {
      let s = `Automatic sync every ${S.sync_every_minutes} min`;
      if (S.last_sync) s += `, last ${t(S.last_sync.at)}${S.last_sync.ok ? '' : ' with errors: ' + S.last_sync.errors.join('; ')}`;
      if (S.next_sync_at) s += `, next ${t(S.next_sync_at)}`;
      parts.push(s + '.');
    }
    if (!S.backup_keep) parts.push('Automatic backups: off.');
    else {
      const m = S.last_backup && S.last_backup.match(/(\d{4})-(\d{2})-(\d{2})-(\d{2})(\d{2})/);
      const last = m ? `${fDateLong(new Date(Date.UTC(+m[1], m[2] - 1, +m[3])))} ${m[4]}:${m[5]}` : 'none yet';
      parts.push(`Backups: last ${last}. ${S.backup_count} stored (newest ${S.backup_keep} kept) in ${S.backup_dir}.`);
    }
    if (S.last_backup_error) parts.push(`Last backup failed: ${S.last_backup_error}`);
    return parts.join(' ');
  }

  // A scheduled sync in the background: reload the page data when it has new data.
  let seenSync = null;
  setInterval(async () => {
    if (document.hidden || $('sync-btn').disabled) return;
    try {
      const r = await fetch('/api/status'); if (!r.ok) return;
      const st = await r.json();
      if (seenSync !== null && st.last_sync_at && st.last_sync_at !== seenSync) {
        exForget(); CDATA = null; RDATA = null; KDATA = null; SDATA = null; await load();
      }
      seenSync = st.last_sync_at;
    } catch { /* server stopped; the next load shows it */ }
  }, 60000);

  // ---- zoom: every time chart can show more history than the period ----------------------
  // Like a map: hold − to keep widening the time span, hold + to narrow it, a click moves one
  // smooth step, and Ctrl + scroll (or a trackpad pinch) over a chart zooms freely. The span
  // always ends where the period ends. All history is fetched once per page load and cut to
  // the span in the browser, so every frame of the animation is drawn from real data.
  // Charts that show an aggregate (calories by weekday, rep ranges) are refetched for the
  // exact range when the zoom comes to rest.
  let TICKY = false;
  const fTickY = d3.utcFormat("%b '%y"), fTick = (d) => (TICKY ? fTickY(d) : fDate(d));
  const longRange = (a, b) => { TICKY = d3.utcDay.count(a, b) > 300; };
  const NOZOOM = new Set(['chart-volume']);            // one week only: nothing to zoom
  const ZAGG = new Set(['chart-weekday', 'chart-reps']);
  const ZS = {}, ZDRAW = {}, ZEXACT = new Map();
  let ZALL = null;                                     // all-history payload, or its promise
  const STEP = 1.6, HOLD_MS = 220, HOLD_RATE = 1.3;    // per click; e-folds per second held
  function zReset() { ZALL = null; ZEXACT.clear(); Object.keys(ZS).forEach((k) => delete ZS[k]); }
  function zBounds() {
    const P = DATA.period, pe = parse(P.end), cs = parse(P.chart_start);
    const first = P.first_date ? parse(P.first_date) : cs, min = d3.utcDay.count(cs, pe) + 1;
    return { pe, min, max: Math.max(min, d3.utcDay.count(first, pe) + 1), first };
  }
  function zSpan(id) {
    const b = zBounds();
    if (ZS[id] == null) ZS[id] = +store.get('zd.' + id, 0) || b.min;
    return Math.min(b.max, Math.max(b.min, ZS[id]));
  }
  const zAt = (id) => zSpan(id) <= zBounds().min + 0.5;   // showing just the period
  function zStartIso(id) { const b = zBounds(); return fIso(d3.utcDay.offset(b.pe, -(Math.round(zSpan(id)) - 1))); }
  function zLabel(id) {
    const b = zBounds(), s = zSpan(id);
    if (s <= b.min + 0.5) return 'Period';
    if (s >= b.max - 0.5) return `All, since ${d3.utcFormat('%b %Y')(b.first)}`;
    if (s < 84) return `${Math.round(s / 7)} weeks`;
    if (s < 700) return `${Math.round(s / 30.44)} months`;
    return `${(s / 365.25).toFixed(1)} years`;
  }
  function zAll() {
    if (ZALL && !(ZALL instanceof Promise)) return ZALL;
    if (!ZALL) {
      const P = DATA.period, gen = DATA;
      ZALL = fetch(`/api/dashboard?period=custom&start=${P.first_date || P.chart_start}&end=${P.end}&cmp=none`)
        .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
        .then((body) => { if (DATA !== gen) return; ZALL = body; Object.keys(ZS).forEach((id) => zDraw(id)); })
        .catch((e) => { ZALL = null; console.error('zoom', e); });
    }
    return null;
  }
  // The all-history payload cut to start at `a` (ISO date).
  function zSlice(A, a) {
    const wk = fIso(d3.utcMonday.floor(parse(a)));
    const keep = (rows, k, v) => (rows || []).filter((r) => r[k] >= v);
    const each = (o, k, v) => Object.fromEntries(Object.entries(o || {}).map(([n, rows]) => [n, keep(rows, k, v)]));
    return { ...A, daily: keep(A.daily, 'date', a), weekly: keep(A.weekly, 'week', wk),
      sessions: keep(A.sessions, 'date', a), e1rm: each(A.e1rm, 'week', wk),
      measurements: each(A.measurements, 'date', a),
      tdee: { ...A.tdee, history: keep(A.tdee.history, 'week', wk) },
      training: { ...A.training, weeks: keep(A.training.weeks, 'week', wk) },
      volume: { ...A.volume, weeks: A.volume.weeks.filter((w) => w >= wk),
                by_week: Object.fromEntries(Object.entries(A.volume.by_week).filter(([w]) => w >= wk)) },
      period: { ...A.period, start: a, chart_start: wk } };
  }
  function zExact(a) {
    const k = `${a}|${DATA.period.end}`, c = ZEXACT.get(k);
    if (c && !(c instanceof Promise)) return c;
    if (!c) {
      const gen = DATA;
      ZEXACT.set(k, fetch(`/api/dashboard?period=custom&start=${a}&end=${DATA.period.end}&cmp=none`)
        .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
        .then((body) => { if (DATA !== gen) return; ZEXACT.set(k, body); ZAGG.forEach((id) => zDraw(id)); })
        .catch((e) => { ZEXACT.delete(k); console.error('zoom', e); }));
    }
    return null;
  }
  // The dashboard payload for chart `id` at its span (null while history loads).
  function zPayload(id, moving) {
    if (zAt(id)) return DATA;
    const a = zStartIso(id);
    if (ZAGG.has(id)) return moving ? null : zExact(a);
    const A = zAll(); return A ? zSlice(A, a) : null;
  }
  function zDraw(id, moving) { if (ZDRAW[id]) ZDRAW[id](moving); }
  function zSettle(id) {
    store.set('zd.' + id, zAt(id) ? '' : String(Math.round(zSpan(id))));
    zDraw(id, false);
  }
  const ZANIM = {};
  function zAnimate(id, to) {
    const b = zBounds(), from = zSpan(id); to = Math.min(b.max, Math.max(b.min, to));
    if (Math.abs(to - from) < 0.5) return;
    if (to > b.min) zAll();
    cancelAnimationFrame(ZANIM[id]);
    const t0 = performance.now(), dur = 480, ease = d3.easeCubicInOut;
    let last = null;
    const frame = (t) => {
      const k = Math.min(1, (t - t0) / dur);
      ZS[id] = Math.exp(Math.log(from) + (Math.log(to) - Math.log(from)) * ease(k));   // even on a log scale, like a map
      const s = zStartIso(id);
      if (s !== last) { last = s; zDraw(id, k < 1); }
      if (k < 1) ZANIM[id] = requestAnimationFrame(frame); else zSettle(id);
    };
    ZANIM[id] = requestAnimationFrame(frame);
  }
  function zHold(id, dir) {             // keep zooming while the button is held
    cancelAnimationFrame(ZANIM[id]);
    if (dir > 0) zAll();
    let prev = performance.now(), last = null;
    const frame = (t) => {
      const b = zBounds();
      ZS[id] = Math.min(b.max, Math.max(b.min, zSpan(id) * Math.exp(dir * HOLD_RATE * (t - prev) / 1000)));
      prev = t;
      const s = zStartIso(id);
      if (s !== last) { last = s; zDraw(id, true); }
      ZANIM[id] = requestAnimationFrame(frame);
    };
    ZANIM[id] = requestAnimationFrame(frame);
  }
  // The − / + bar above chart `id`, built once; returns nothing.
  function zBar(id, redraw) {
    const box = $(id); if (!box || !DATA) return;
    ZDRAW[id] = redraw;
    let bar = box.previousElementSibling;
    if (!bar || !bar.classList.contains('hd-zoom')) {
      bar = el('div', 'hd-zoom'); box.before(bar);
      const lab = el('span', 'hd-zoom-l'), out = el('button', null, '−'), inn = el('button', null, '+');
      out.type = inn.type = 'button'; out.dataset.dir = '1'; inn.dataset.dir = '-1';
      out.title = 'More history (hold to keep zooming out, Ctrl + scroll on the chart works too)';
      inn.title = 'Less history (hold to keep zooming in)';
      out.setAttribute('aria-label', 'Show more history in this chart'); inn.setAttribute('aria-label', 'Show less history in this chart');
      bar.append(lab, out, inn);
      [out, inn].forEach((btn) => {
        const dir = +btn.dataset.dir;
        let t0 = 0, timer = null, held = false;
        const end = () => {
          if (!t0) return;
          clearTimeout(timer);
          if (held) { cancelAnimationFrame(ZANIM[id]); zSettle(id); } else zAnimate(id, zSpan(id) * STEP ** dir);
          t0 = 0; held = false;
        };
        btn.addEventListener('pointerdown', (e) => {
          if (btn.disabled || e.button !== 0) return;
          t0 = performance.now(); btn.setPointerCapture(e.pointerId);
          timer = setTimeout(() => { held = true; zHold(id, dir); }, HOLD_MS);
        });
        btn.addEventListener('pointerup', end); btn.addEventListener('pointercancel', end);
        btn.addEventListener('click', (e) => { if (e.detail === 0) zAnimate(id, zSpan(id) * STEP ** dir); });   // keyboard
      });
      let wheelT = null;
      box.addEventListener('wheel', (e) => {
        if (!e.ctrlKey || bar.hidden) return;
        e.preventDefault(); cancelAnimationFrame(ZANIM[id]);
        const b = zBounds();
        if (e.deltaY > 0) zAll();
        ZS[id] = Math.min(b.max, Math.max(b.min, zSpan(id) * Math.exp(e.deltaY * 0.006)));
        cancelAnimationFrame(ZANIM['w' + id]);
        ZANIM['w' + id] = requestAnimationFrame(() => zDraw(id, true));
        clearTimeout(wheelT); wheelT = setTimeout(() => zSettle(id), 250);
      }, { passive: false });
    }
    const b = zBounds(), s = zSpan(id);
    bar.hidden = b.max <= b.min;
    bar.querySelector('.hd-zoom-l').textContent = zLabel(id);
    bar.querySelector('[data-dir="1"]').disabled = s >= b.max - 0.5;
    bar.querySelector('[data-dir="-1"]').disabled = s <= b.min + 0.5;
  }
  // For charts that hold all their data already (exercise views): the start date, or null.
  function zStart(id, redraw) { zBar(id, redraw); return zAt(id) ? null : zStartIso(id); }
  // For charts drawn from the dashboard payload: the payload cut to the zoom (null: loading).
  function zData(id, redraw, moving) { zBar(id, redraw); return zPayload(id, moving); }
  function runChart(id, fn, moving) {
    const box = $(id); if (!box) return;
    const D = NOZOOM.has(id) ? DATA : zData(id, (mv) => runChart(id, fn, mv), moving);
    if (!D) { if (!box.querySelector('svg')) empty(box, 'Loading more history…'); return; }
    longRange(parse(D.period.chart_start), parse(D.period.end));
    try { fn(box, D); } catch (e) { console.error(id, e); empty(box, 'This chart could not be drawn.'); }
    TICKY = false;
    const card = box.closest('.hd-card'), cs = parse(D.period.chart_start), pe = parse(D.period.end);
    if (card) card.querySelectorAll('.hd-range').forEach((r) => { r.textContent = `${(cs.getUTCFullYear() === pe.getUTCFullYear() ? fDate : fDateLong)(cs)} to ${fDateLong(pe)}`; });
  }

  // ---- tabs and drawing ----------------------------------------------------------------
  const TAB_CHARTS = {
    nutrition: [['chart-intake', drawIntake], ['chart-macros', drawMacros], ['chart-protkg', drawProtKg],
                ['chart-weekday', drawWeekday], ['chart-fibwat', drawFibWat], ['chart-consist', drawConsist]],
    body: [['chart-weight', drawWeight], ['chart-rate', drawRate], ['chart-meas', drawMeas]],
    training: [['chart-sessions', drawSessions], ['chart-tonnage', drawTonnage], ['chart-e1rm', drawE1rm],
               ['chart-volume', drawVolume], ['chart-heat', drawHeat], ['chart-reps', drawReps]],
    recovery: [['chart-steps', drawSteps], ['chart-sleep', drawSleep], ['chart-hr', drawHr]],
  };
  const safe = (name, fn) => { try { fn(); } catch (e) { console.error(name, e); } };
  function drawTab() {
    if (!DATA) return;
    if (S.tab === 'overview') {
      safe('tiles', () => drawTiles(DATA)); safe('goals', () => drawGoals(DATA));
      runChart('chart-timeline', drawTimeline);
      loadCorr();
    }
    if (S.tab === 'nutrition') safe('tdee', () => drawTdeeTable(DATA));
    if (S.tab === 'compare') {
      if (!CDATA) { safe('cmpctl', fillCmp); fetchCompare(); } else safe('compare', drawCompare);
      safe('mt', drawMT); safeAsync('excmp', drawExCmp);
    }
    if (S.tab === 'training') safeAsync('exercise', drawExercise);
    if (S.tab === 'recap') loadRecap();
    if (S.tab === 'strength') loadStrength();
    if (S.tab === 'training') safe('prs', () => drawPrs(DATA));
    (TAB_CHARTS[S.tab] || []).forEach(([id, fn]) => runChart(id, fn));
  }
  function drawAll() {
    if (!DATA) return;
    safe('controls', () => drawControls(DATA)); safe('strip', () => drawStrip(DATA));
    safe('overview', () => drawOverview(DATA)); safe('sync', () => drawSyncTable(DATA));
    safe('google', () => drawGoogle(DATA));
    drawTab();
  }
  function route() {
    const t = location.hash.slice(1);
    S.tab = TABS.includes(t) ? t : 'overview';
    document.querySelectorAll('#tabs button').forEach((b) => b.setAttribute('aria-selected', String(b.dataset.tab === S.tab)));
    document.querySelectorAll('.hd-view').forEach((v) => { v.hidden = v.dataset.view !== S.tab; });
    if (S.tab === 'settings') loadSettings();
    drawTab();
  }
  $('tabs').addEventListener('click', (e) => {
    const b = e.target.closest('button'); if (!b) return;
    if (location.hash === '#' + b.dataset.tab) route(); else location.hash = b.dataset.tab;
  });
  window.addEventListener('hashchange', route);

  $('per').addEventListener('change', (e) => {
    const v = e.target.value;
    if (v === 'custom') {
      const P = DATA && DATA.period;
      S.start = S.start || (P ? P.start : ''); S.end = S.end || (P ? P.end : '');
      store.set('start', S.start); store.set('end', S.end);
    }
    setPeriod(v);
  });
  ['cust-a', 'cust-b'].forEach((id) => $(id).addEventListener('change', () => {
    if (!$('cust-a').value || !$('cust-b').value) return;
    S.start = $('cust-a').value; S.end = $('cust-b').value;
    store.set('start', S.start); store.set('end', S.end); setPeriod('custom');
  }));
  $('cmp').addEventListener('change', (e) => { S.cmp = e.target.value; store.set('cmp', S.cmp); load(); });

  let seq = 0;
  async function load() {
    const my = ++seq;
    try {
      const r = await fetch('/api/dashboard?' + query());
      const body = await r.json();
      if (!r.ok) throw new Error(body.detail || `HTTP ${r.status}`);
      if (my !== seq) return;          // a newer request is on its way
      DATA = body; zReset(); drawAll();
    } catch (e) {
      if (S.period !== '12w' && /period|custom|week|year/.test(e.message)) { S.period = '12w'; store.set('period', '12w'); return load(); }
      $('finding').textContent = 'Could not load data';
      $('takeaway').textContent = `${e.message}. Is "hd serve" still running?`;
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
      exForget(); CDATA = null; RDATA = null; KDATA = null; SDATA = null; seenSync = null;
      await load(); btn.disabled = false;
    }
  });

  // ---- shared bits for Compare and the exercise view --------------------------------------
  const SER4 = [C.s1, C.s2, C.s3, 'var(--s4)'];
  const fS1 = d3.format('+.1f'), fWkDate = d3.utcFormat('%-d %b %Y');
  const DAY = 864e5;
  function segs(box, list, cur, cb) {
    box.replaceChildren(...list.map(([k, l]) => {
      const b = el('button', null, l); b.type = 'button'; b.setAttribute('aria-pressed', String(k === cur));
      b.addEventListener('click', () => cb(k)); return b;
    }));
  }
  function picks(box, items, sel, max, cb) {
    box.replaceChildren(...items.map(([k, l]) => {
      const on = sel.includes(k), b = el('button', null, l); b.type = 'button';
      b.setAttribute('aria-pressed', String(on));
      b.disabled = !on && sel.length >= max;
      b.addEventListener('click', () => { const i = sel.indexOf(k); if (i >= 0) { if (sel.length > 1) sel.splice(i, 1); } else if (sel.length < max) sel.push(k); cb(); });
      return b;
    }));
  }
  function exLink(title, text) {
    const b = el('button', 'hd-exlink', text || title); b.type = 'button'; b.dataset.ex = title;
    b.title = `Open ${title} on the Training tab`; return b;
  }
  function legend(box, items) {
    box.replaceChildren(...items.map(([c, label]) => {
      const s = el('span'), i = el('i', 'hd-sw'); i.style.background = c;
      s.append(i, typeof label === 'string' ? document.createTextNode(label) : label); return s;
    }));
  }
  function table(tbl, head, rows) {
    tbl.replaceChildren();
    const h = tbl.createTHead().insertRow();
    head.forEach((t) => { const th = el('th', null, t); h.appendChild(th); });
    const body = tbl.createTBody();
    rows.forEach((cells) => {
      const tr = body.insertRow();
      cells.forEach((c) => { const td = tr.insertCell(); if (c instanceof Node) td.appendChild(c); else td.textContent = c; });
    });
  }
  // Lines on a shared x (numbers: ms or day index). series: [{name, color, pts: [{x, v}]}].
  function lines(box, series, o) {
    const all = series.flatMap((s) => s.pts).filter((p) => p.v != null);
    if (!all.length) return empty(box, o.none || 'No data in this range');
    const W = box.clientWidth, H = o.H || 260;
    const xs = [...new Set(series.flatMap((s) => s.pts.map((p) => p.x)))].sort((a, b) => a - b);
    let ext = d3.extent([...all.map((p) => p.v), ...(o.refs || []).map((r) => r.v), ...(o.zero ? [0] : [])]);
    if (ext[0] === ext[1]) ext = [ext[0] - 1, ext[1] + 1];
    const y = d3.scaleLinear(ext, [H - 26, 12]).nice(5);
    const svg = svgIn(box, W, H, o.label);
    const yt = o.ticks || y.ticks(5), m = { l: textW(svg, yt.map(o.f)) + 12, r: 12, b: 26 };
    const x = d3.scaleLinear(o.xDomain || d3.extent(xs), [m.l, W - m.r]);
    if (!o.xDomain && xs.length === 1) x.domain([xs[0] - 1, xs[0] + 1]);
    grid(svg, y, yt, m.l, W - m.r); yAxis(svg, y, yt, o.f, m.l);
    const n = Math.max(2, Math.floor((W - m.l - m.r) / 80));
    const tv = o.xDomain ? x.ticks(n) : xs.filter((v, i) => i % Math.ceil(xs.length / n) === 0);
    xAxis(svg, d3.axisBottom(x).tickValues(tv).tickFormat(o.xf), H - m.b);
    (o.refs || []).forEach((r) => {
      svg.append('line').attr('class', 'hd-ref').attr('x1', m.l).attr('x2', W - m.r).attr('y1', y(r.v)).attr('y2', y(r.v));
      svg.append('text').attr('x', W - m.r).attr('y', y(r.v) - 5).attr('text-anchor', 'end').text(r.label);
    });
    series.forEach((s) => {
      svg.append('path').datum(s.pts).attr('fill', 'none').style('stroke', s.color).attr('stroke-width', 2.2)
        .attr('d', d3.line().defined((p) => p.v != null).x((p) => x(p.x)).y((p) => y(p.v)));
      if (o.dots !== false && xs.length <= 60) {
        svg.append('g').selectAll('circle').data(s.pts.filter((p) => p.v != null)).join('circle')
          .attr('cx', (p) => x(p.x)).attr('cy', (p) => y(p.v)).attr('r', 3).style('fill', s.color);
      }
    });
    if (o.marks) svg.append('g').selectAll('circle').data(o.marks).join('circle').attr('cx', (p) => x(p.x)).attr('cy', (p) => y(p.v))
      .attr('r', 5).style('fill', C.s2).style('stroke', 'var(--bg)').attr('stroke-width', 1.5);
    const tp = tip(box), line = svg.append('line').attr('class', 'hd-cross').attr('y1', 8).attr('y2', H - m.b).style('opacity', 0);
    svg.append('rect').attr('x', m.l).attr('width', Math.max(0, W - m.l - m.r)).attr('height', H - m.b).attr('fill', 'transparent')
      .on('pointermove', (ev) => {
        const [px, py] = d3.pointer(ev, svg.node()); const xv = xs[d3.minIndex(xs, (v) => Math.abs(x(v) - px))];
        line.attr('x1', x(xv)).attr('x2', x(xv)).style('opacity', 1);
        tp.show(x(xv), py, o.tipTitle(xv), series.map((s) => { const p = s.pts.find((q) => q.x === xv); return [s.name, p && p.v != null ? o.tipF(p.v, s, p) : '—', s.color]; }));
      })
      .on('pointerleave', () => { line.style('opacity', 0); tp.hide(); });
    return { x, y };
  }
  function mondays(a, b) {   // Monday dates (UTC) covering [a, b]
    const out = []; for (let d = d3.utcMonday.floor(a); d <= b; d = d3.utcDay.offset(d, 7)) out.push(d); return out;
  }

  // ---- compare: two periods ------------------------------------------------------------
  const CMP = { mode: store.get('cmode', 'w'), a: -1, b: 0, m1: 'kcal_in', m2: 'trend_chg' };
  let CDATA = null, cseq = 0;
  const fMon = d3.utcFormat('%B %Y');
  function cmpOptions() {
    if (!DATA || !DATA.period.first_date) return [];
    const today = parse(DATA.today), first = parse(DATA.period.first_date), out = [];
    const so = (e) => (e >= today ? ' (so far)' : '');
    if (CMP.mode === 'w') {
      for (let mon = d3.utcMonday.floor(today); mon >= d3.utcMonday.floor(first) && out.length < 160; mon = d3.utcDay.offset(mon, -7)) {
        const sun = d3.utcDay.offset(mon, 6);
        out.push([mon, sun, `Week ${fWk(mon)}, ${fDate(mon)} to ${fWkDate(sun)}${so(sun)}`, `Week ${fWk(mon)}`]);
      }
    } else if (CMP.mode === 'm') {
      for (let s = d3.utcMonth.floor(today); s >= d3.utcMonth.floor(first) && out.length < 60; s = d3.utcMonth.offset(s, -1)) {
        const e = d3.utcDay.offset(d3.utcMonth.offset(s, 1), -1);
        out.push([s, e, fMon(s) + so(e), fMon(s)]);
      }
    } else {
      for (let e = today; d3.utcDay.offset(e, -27) >= d3.utcDay.offset(first, -27) && out.length < 40; e = d3.utcDay.offset(e, -28)) {
        const s = d3.utcDay.offset(e, -27);
        out.push([s, e, `${fDate(s)} to ${fWkDate(e)}`, `${fDate(s)} to ${fDate(e)}`]);
      }
    }
    return out;
  }
  // The newest option is skipped as "latest" while it is too young to say much.
  function latest(o) {
    if (o.length < 2) return 0;
    const days = d3.utcDay.count(o[0][0], parse(DATA.today)) + 1;
    return days < { w: 3, m: 7, b: 14 }[CMP.mode] ? 1 : 0;
  }
  function fillCmp() {
    const o = cmpOptions();
    if (CMP.a < 0) { CMP.a = latest(o); CMP.b = CMP.a + 1; }
    CMP.a = Math.min(CMP.a, Math.max(0, o.length - 1)); CMP.b = Math.min(CMP.b, Math.max(0, o.length - 1));
    ['ca', 'cb'].forEach((id, j) => {
      const s = $(id);
      s.replaceChildren(...o.map((x, i) => { const op = el('option', null, x[2]); op.value = String(i); return op; }));
      s.value = String(j ? CMP.b : CMP.a);
    });
    segs($('cmode'), [['w', 'Weeks'], ['m', 'Months'], ['b', '4-week blocks']], CMP.mode, (k) => { CMP.mode = k; store.set('cmode', k); CMP.a = -1; fillCmp(); fetchCompare(); });
    $('cq2').textContent = `Latest vs a year earlier`;
    $('cq2').disabled = o.length <= latest(o) + ({ w: 52, m: 12, b: 13 }[CMP.mode]);
  }
  async function fetchCompare() {
    const o = cmpOptions(); if (o.length < 1) { $('cmp-find').textContent = 'No data to compare yet'; return; }
    const A = o[CMP.a], B = o[CMP.b], my = ++cseq;
    const q = new URLSearchParams({ a_start: fIso(A[0]), a_end: fIso(A[1]), b_start: fIso(B[0]), b_end: fIso(B[1]) });
    try {
      const r = await fetch('/api/compare?' + q); const body = await r.json();
      if (!r.ok) throw new Error(body.detail || `HTTP ${r.status}`);
      if (my !== cseq) return;
      CDATA = { ...body, la: A[3], lb: B[3] };
      safe('compare', drawCompare);
    } catch (e) { $('cmp-find').textContent = `Could not compare: ${e.message}`; }
  }
  // Totals (workouts, volume, ...) are compared per day when the two periods differ in length.
  function cmpVal(t, s) { return s[t.k]; }
  function drawCompare() {
    const D = CDATA; if (!D) return;
    const sa = D.a.stats, sb = D.b.stats, uneven = sa.days !== sb.days;
    const rows = TILES.map((t) => {
      const a = cmpVal(t, sa), b = cmpVal(t, sb);
      const fair = t.tot && uneven && a != null && b != null;
      const dl = delta(t, fair ? a / sa.days : a, fair ? b / sb.days : b);
      const name = el('span', null, t.l); if (t.u) name.appendChild(el('span', 'hd-unit', ` ${t.u}`));
      const chip = el('span', `hd-chip ${dl ? dl.cls : 'n'}`, dl ? `${dl.arrow} ${dl.txt}${fair ? ' per day' : ''}` : '—');
      const bar = el('div', 'hd-dv'); bar.setAttribute('role', 'img');
      if (dl && b && t.k !== 'weight_kg') {
        const rel = Math.max(-0.5, Math.min(0.5, ((fair ? a / sa.days : a) - (fair ? b / sb.days : b)) / Math.abs(fair ? b / sb.days : b)));
        const i = el('i'); i.className = dl.cls; i.style.left = `${rel < 0 ? 50 + rel * 100 : 50}%`; i.style.width = `${Math.abs(rel) * 100}%`;
        bar.appendChild(i); bar.setAttribute('aria-label', dl.txt);
      } else bar.setAttribute('aria-label', 'not shown');
      return [name, a == null ? '—' : t.f(a), b == null ? '—' : t.f(b), chip, bar];
    });
    table($('cmp-table'), ['Stat', `A: ${D.la}`, `B: ${D.lb}`, 'A vs B', 'Change (±50% scale)'], rows);
    $('cmp-note').textContent = `A: ${fDateLong(parse(D.a.start))} to ${fDateLong(parse(D.a.end))} (${sa.days} days). B: ${fDateLong(parse(D.b.start))} to ${fDateLong(parse(D.b.end))} (${sb.days} days).`
      + (uneven ? ' The periods differ in length, so totals are compared per day.' : '') + ' Green is the better direction, red the worse; grey has no better direction.';
    const bits = [];
    if (sa.kcal != null && sb.kcal != null) bits.push(Math.abs(sa.kcal - sb.kcal) < 25 ? 'ate about the same' : `ate ${fInt(Math.abs(sa.kcal - sb.kcal))} kcal a day ${sa.kcal > sb.kcal ? 'more' : 'less'}`);
    if (sa.tonnage_kg != null && sb.tonnage_kg != null) { const d = sa.tonnage_kg / sa.days * 7 - sb.tonnage_kg / sb.days * 7; bits.push(Math.abs(d) < 100 ? 'lifted about the same' : `lifted ${f1(Math.abs(d) / 1000)} t a week ${d > 0 ? 'more' : 'less'}`); }
    const wc = sa.weight_change_kg;
    if (wc != null) bits.push(Math.abs(wc) < 0.05 ? 'weight held steady' : `weight ${wc > 0 ? 'rose' : 'fell'} ${f1(Math.abs(wc))} kg${sb.weight_change_kg != null ? ` (B: ${fS1(sb.weight_change_kg)} kg)` : ''}`);
    $('cmp-find').textContent = bits.length ? `In ${D.la} you ${bits.join(', ')} compared with ${D.lb}` : `${D.la} compared with ${D.lb}`;
    drawOverlay('cc1', 'cs1', 'm1'); drawOverlay('cc2', 'cs2', 'm2');
  }
  const OVM = {
    kcal_in: ['Calories in, kcal', (r) => r.kcal_in, fInt],
    protein_g: ['Protein, g', (r) => r.protein_g, fInt],
    trend_chg: ['Trend weight change since day 1, kg', (r, r0) => (r.trend_kg != null && r0 != null ? r.trend_kg - r0 : null), fS2],
    steps: ['Steps (watch worn)', (r) => (r.steps >= 1000 ? r.steps : null), fInt],
    kcal_out: ['Burned (watch), kcal', (r) => (r.steps >= 1000 ? r.kcal_out : null), fInt],
    sleep: ['Sleep, hours', (r) => (r.sleep_min != null ? r.sleep_min / 60 : null), f1],
    cum_min: ['Training time so far, min', null, fInt, 'train_min'],
    cum_ton: ['Volume lifted so far, t', null, (v) => f1(v), 'tonnage_kg', 1000],
    cum_sets: ['Working sets so far', null, fInt, 'sets'],
    resting_hr: ['Resting heart rate, bpm', (r) => r.resting_hr, fInt],
    hrv_ms: ['HRV, ms', (r) => r.hrv_ms, fInt],
  };
  function ovSeries(days, key) {
    const [, get, , cum, div] = OVM[key];
    if (cum) { let t = 0; return days.map((r, j) => ({ x: j, v: r[cum] == null ? null : (t += r[cum]) / (div || 1), d: r.date })); }
    const r0 = days.map((r) => r.trend_kg).find((v) => v != null);
    return days.map((r, j) => ({ x: j, v: get(r, r0), d: r.date }));
  }
  function drawOverlay(boxId, selId, key) {
    const D = CDATA, sel = $(selId);
    if (!sel.childElementCount) {
      sel.replaceChildren(...Object.entries(OVM).map(([k, v]) => { const o = el('option', null, v[0]); o.value = k; return o; }));
      sel.addEventListener('change', () => { CMP[key] = sel.value; drawOverlay(boxId, selId, key); });
    }
    sel.value = CMP[key];
    const [lab, , f] = OVM[CMP[key]];
    legend($(boxId + '-leg'), [[C.s1, `A: ${D.la}`], [C.s2, `B: ${D.lb}`]]);
    const sa = ovSeries(D.a.days, CMP[key]), sb = ovSeries(D.b.days, CMP[key]);
    lines($(boxId), [{ name: `A ${D.la}`, color: C.s1, pts: sa }, { name: `B ${D.lb}`, color: C.s2, pts: sb }], {
      label: `${lab}, period A and B by day`, f, xf: (v) => `Day ${v + 1}`, H: 230, zero: !!OVM[CMP[key]][3],
      tipTitle: (v) => `Day ${v + 1}`,
      tipF: (v, s, p) => `${f(v)} · ${fDate(parse(p.d))}`,
      none: 'No data for this measure in either period',
    });
  }
  $('ca').addEventListener('change', (e) => { CMP.a = +e.target.value; fetchCompare(); });
  $('cb').addEventListener('change', (e) => { CMP.b = +e.target.value; fetchCompare(); });
  $('cq1').addEventListener('click', () => { CMP.a = -1; fillCmp(); fetchCompare(); });
  $('cq2').addEventListener('click', () => { const L = latest(cmpOptions()); CMP.a = L; CMP.b = L + { w: 52, m: 12, b: 13 }[CMP.mode]; fillCmp(); fetchCompare(); });

  // ---- compare: metrics over time (follows the period at the top) ---------------------
  const MT = [
    ['kcal', 'Calories in', 'kcal/day', fInt, 'kcal_in'], ['prot', 'Protein', 'g/day', fInt, 'protein_g'],
    ['carbs', 'Carbs', 'g/day', fInt, 'carbs_g'], ['fat', 'Fat', 'g/day', fInt, 'fat_g'],
    ['trend', 'Trend weight', 'kg', f1, null], ['burn', 'Burned (watch)', 'kcal/day', fInt, null],
    ['steps', 'Steps', 'per day', fInt, null], ['sleep', 'Sleep', 'h', f1, null],
    ['rhr', 'Resting HR', 'bpm', fInt, 'resting_hr'], ['hrv', 'HRV', 'ms', fInt, 'hrv_ms'],
    ['min', 'Training time', 'min/week', fInt, null], ['ton', 'Volume lifted', 't/week', f1, null], ['sets', 'Working sets', 'per week', fInt, null],
  ].map(([k, l, u, f, src]) => ({ k, l, u, f, src }));
  const MTk = Object.fromEntries(MT.map((m) => [m.k, m]));
  const MTsel = (store.get('mt', 'kcal,trend,min')).split(',').filter((k) => MTk[k]).slice(0, 4);
  if (!MTsel.length) MTsel.push('kcal', 'trend');
  let MTmode = store.get('mtmode', 'one');
  function mtValue(k, ds, tr) {
    const m = MTk[k], mean = (f) => { const v = ds.map(f).filter((x) => x != null); return v.length ? d3.mean(v) : null; };
    if (m.src) return mean((r) => r.day[m.src]);
    if (k === 'trend') { const v = ds.map((r) => r.day.trend_kg).filter((x) => x != null); return v.length ? v[v.length - 1] : null; }
    if (k === 'burn') return mean((r) => (r.day.steps >= 1000 ? r.day.kcal_out : null));
    if (k === 'steps') return mean((r) => (r.day.steps >= 1000 ? r.day.steps : null));
    if (k === 'sleep') return mean((r) => (r.day.sleep_min != null ? r.day.sleep_min / 60 : null));
    const past = ds.filter((r) => r.date < tr);
    if (past.length < 4) return null;   // a per-week rate from 1-3 days swings wildly
    const per = { min: 'minutes', ton: 'tonnage_kg', sets: 'working_sets' }[k];
    const tot = d3.sum(past, (r) => d3.sum(r.ses, (s) => s[per] || 0)) * 7 / past.length;
    return k === 'ton' ? tot / 1000 : tot;
  }
  function drawMT() {
    const D = zData('mt', () => safe('mt', drawMT)); if (!D) { if (!$('mt').querySelector('svg')) empty($('mt'), 'Loading more history…'); return; }
    const P = D.period, box = $('mt');
    longRange(parse(P.start), parse(P.end));
    picks($('mt-pick'), MT.map((m) => [m.k, m.l]), MTsel, 4, () => { store.set('mt', MTsel.join(',')); drawMT(); });
    segs($('mt-mode'), [['one', 'One chart'], ['own', 'Own scales']], MTmode, (k) => { MTmode = k; store.set('mtmode', k); drawMT(); });
    const pe = parse(P.end), span = d3.utcDay.count(parse(P.start), pe) + 1;
    const a = span < 28 ? parse(P.chart_start) : parse(P.start), n = d3.utcDay.count(a, pe) + 1, daily = n <= 120;
    const byDay = new Map(D.daily.map((r) => [r.date, r])), ses = d3.group(D.sessions, (s) => s.date), tr = parse(D.today);
    const days = d3.range(n).map((i) => { const d = d3.utcDay.offset(a, i), k = fIso(d); return { date: d, day: byDay.get(k) || {}, ses: ses.get(k) || [] }; });
    const buckets = daily ? days.map((r, i) => [r.date, days.slice(Math.max(0, i - 6), i + 1)])
      : d3.groups(days, (r) => +d3.utcMonday.floor(r.date)).map(([w, rs]) => [new Date(w), rs]);
    const rows = buckets.map(([d, ds]) => { const r = { x: +d }; MTsel.forEach((k) => { r[k] = mtValue(k, ds, tr); }); return r; });
    const sel = MTsel.map((k) => MTk[k]);
    $('mt-sub').textContent = `${daily ? 'Each point is the 7 days up to that date, so day-to-day noise is smoothed out.' : 'Each point is one Monday-to-Sunday week.'}${span < 28 ? ' The period is short, so this shows the last 12 weeks.' : ''} ${MTmode === 'one' ? 'Each line runs from its own lowest to its own highest value, so different units fit on one chart. Hover for the real numbers.' : 'Each measure has its own row and scale, on the same dates.'}`;
    legend($('mt-leg'), sel.map((s, j) => [SER4[j], `${s.l}, ${s.u}`]));
    const tipT = (v) => (daily ? `7 days to ${fDateLong(new Date(v))}` : `Week of ${fDateLong(new Date(v))}`);
    if (!rows.some((r) => sel.some((s) => r[s.k] != null))) return empty(box, 'No data in this period');
    if (MTmode === 'one') {
      const ext = Object.fromEntries(sel.map((s) => [s.k, d3.extent(rows, (r) => r[s.k])]));
      const norm = (s, v) => { const [lo, hi] = ext[s.k]; return v == null ? null : hi > lo ? (v - lo) / (hi - lo) : 0.5; };
      lines(box, sel.map((s, j) => ({ name: s.l, color: SER4[j], s, pts: rows.map((r) => ({ x: r.x, v: norm(s, r[s.k]), raw: r[s.k] })) })), {
        label: `${sel.map((s) => s.l).join(', ')} over time, each on its own range`, H: 300, dots: false, ticks: [0, 0.5, 1],
        f: (v) => ({ 0: 'Lowest', 0.5: 'Middle', 1: 'Highest' }[v] ?? ''), xf: (v) => fTick(new Date(v)),
        tipTitle: tipT, tipF: (v, se, p) => `${se.s.f(p.raw)} ${se.s.u}`,
      });
    } else {
      box.replaceChildren();
      sel.forEach((s, j) => {
        const sub = el('div', 'hd-subchart'); sub.appendChild(el('div', 'hd-subchart-h', `${s.l}, ${s.u}`));
        const c = el('div', 'hd-chart hd-chart-auto'); sub.appendChild(c); box.appendChild(sub);
        lines(c, [{ name: s.l, color: SER4[j], pts: rows.map((r) => ({ x: r.x, v: r[s.k] })) }], {
          label: `${s.l} over time`, H: 130, dots: false, f: s.f, xf: (v) => fTick(new Date(v)), tipTitle: tipT, tipF: (v) => `${s.f(v)} ${s.u}`,
        });
      });
    }
  }

  // ---- exercises: list, detail cache, side by side ------------------------------------
  let EXCAT = null; const EXD = new Map();
  async function exCatalog() {
    if (!EXCAT) { const r = await fetch('/api/exercises'); EXCAT = await r.json(); }
    return EXCAT;
  }
  async function exDetail(titles) {
    const need = titles.filter((t) => !EXD.has(t));
    if (need.length) {
      const q = new URLSearchParams(); need.forEach((t) => q.append('title', t));
      const r = await fetch('/api/exercises/detail?' + q); const body = await r.json();
      Object.entries(body).forEach(([t, v]) => EXD.set(t, v));
    }
    return titles.map((t) => EXD.get(t));
  }
  function exForget() { EXCAT = null; EXD.clear(); }
  const EXsel = (store.get('ex', '') || '').split('\n').filter(Boolean).slice(0, 4);
  let EXm = store.get('exm', 'e1');
  const EXM = { e1: ['Best e1RM', 'kg', fInt], top: ['Heaviest set', 'kg', f1], vol: ['Volume', 't per week', f1], sets: ['Working sets', 'per week', fInt] };
  const wkOf = (iso) => +d3.utcMonday.floor(parse(iso));
  const bestOf = (ss, k) => { const v = ss.map((s) => s[k]).filter((x) => x != null); return v.length ? d3.max(v) : null; };
  async function drawExCmp() {
    const cat = await exCatalog(), titles = cat.exercises.map((e) => e.title);
    if (!titles.length) { $('ex-pick').replaceChildren(); return empty($('exc'), 'No exercises in Hevy yet'); }
    for (let i = EXsel.length - 1; i >= 0; i -= 1) if (!titles.includes(EXsel[i])) EXsel.splice(i, 1);
    if (!EXsel.length) {
      Object.values(cat.main_lifts).forEach((ts) => { const t = ts.find((x) => titles.includes(x)); if (t && EXsel.length < 3) EXsel.push(t); });
      titles.forEach((t) => { if (EXsel.length < 3 && !EXsel.includes(t)) EXsel.push(t); });
    }
    const shown = [...new Set([...EXsel, ...titles.slice(0, 18)])];
    const redraw = () => { store.set('ex', EXsel.join('\n')); drawExCmp(); };
    picks($('ex-pick'), shown.map((t) => [t, t]), EXsel, 4, redraw);
    const dl = $('ex-all'); dl.replaceChildren(...titles.map((t) => { const o = el('option'); o.value = t; return o; }));
    segs($('ex-mode'), Object.entries(EXM).map(([k, v]) => [k, v[0]]), EXm, (k) => { EXm = k; store.set('exm', k); drawExCmp(); });
    const det = await exDetail(EXsel);
    const D = DATA, P = D.period, pe = parse(P.end), ps = parse(P.start), za = zStart('exc', () => safeAsync('excmp', drawExCmp));
    const a = za ? parse(za) : d3.utcDay.count(ps, pe) < 55 ? parse(P.chart_start) : ps, wk = mondays(a, pe).map((d) => +d);
    longRange(a, pe);
    const [lab, unit, f] = EXM[EXm];
    const series = EXsel.map((t, j) => {
      const byW = d3.group(det[j].sessions.filter((s) => s.date >= fIso(a) && s.date <= P.end), (s) => wkOf(s.date));
      return { name: t, color: SER4[j], pts: wk.map((w) => {
        const ss = byW.get(w) || [];
        const v = { e1: bestOf(ss, 'e1rm'), top: bestOf(ss, 'top_kg'), vol: d3.sum(ss, (s) => s.volume_kg) / 1000, sets: d3.sum(ss, (s) => s.n_sets) }[EXm];
        return { x: w, v: ss.length || EXm === 'vol' || EXm === 'sets' ? v : null };
      }) };
    });
    $('ex-sub').textContent = `${lab}${unit ? ', ' + unit : ''}, per week.${a < ps && !za ? ' The period is short, so this shows the last 12 weeks.' : ''}${EXm === 'e1' ? ` e1RM uses sets of ${cat.e1rm_max_reps} reps or fewer, so high-rep exercises can have gaps.` : ''} Click a name for its full history.`;
    legend($('ex-leg'), EXsel.map((t, j) => [SER4[j], exLink(t)]));
    lines($('exc'), series, { label: `${lab} per week for ${EXsel.join(', ')}`, f, xf: (v) => fTick(new Date(v)), zero: EXm === 'vol' || EXm === 'sets',
      tipTitle: (v) => `Week of ${fDateLong(new Date(v))}`, tipF: (v) => `${f(v)} ${unit}`, none: 'None of these exercises were trained in this range' });
    const long = d3.utcDay.count(ps, pe) > 40, s4 = fIso(d3.utcDay.offset(ps, 27)), e4 = fIso(d3.utcDay.offset(pe, -27));
    table($('ex-table'), ['Exercise', 'Sessions', 'Sets', 'Volume, t', 'Heaviest, kg', 'Best e1RM', 'e1RM change', 'Records'], EXsel.map((t, j) => {
      const ss = det[j].sessions.filter((s) => s.date >= P.start && s.date <= P.end);
      const first = bestOf(ss.filter((s) => s.date <= s4), 'e1rm'), last = bestOf(ss.filter((s) => s.date >= e4), 'e1rm');
      const ch = long && first && last ? el('span', `hd-chip ${last - first > 1 ? 'g' : last - first < -1 ? 'b' : 'n'}`, `${fS1(last - first)} kg`) : '—';
      return [exLink(t), fInt(ss.length), fInt(d3.sum(ss, (s) => s.n_sets)), f1(d3.sum(ss, (s) => s.volume_kg) / 1000), fmt(bestOf(ss, 'top_kg'), f1), fmt(bestOf(ss, 'e1rm'), fInt), ch,
        fInt(det[j].prs.filter((p) => p.date >= P.start && p.date <= P.end).length)];
    }));
  }
  $('ex-find').addEventListener('change', (e) => {
    const t = e.target.value.trim(); e.target.value = '';
    if (!EXCAT || !EXCAT.exercises.some((x) => x.title === t) || EXsel.includes(t)) return;
    if (EXsel.length >= 4) EXsel.shift();
    EXsel.push(t); store.set('ex', EXsel.join('\n')); safeAsync('excmp', drawExCmp);
  });
  async function safeAsync(name, fn) { try { await fn(); } catch (e) { console.error(name, e); } }

  // ---- training tab: one exercise --------------------------------------------------------
  let EX = store.get('exone', ''), exScroll = false;
  async function drawExercise() {
    const cat = await exCatalog(), titles = cat.exercises.map((e) => e.title);
    const card = $('ex-one');
    if (!titles.length) { $('x-title').textContent = 'No exercises in Hevy yet'; return; }
    if (!titles.includes(EX)) EX = Object.values(cat.main_lifts).flat().find((t) => titles.includes(t)) || titles[0];
    const sel = $('x-sel');
    sel.replaceChildren(...cat.exercises.map((e) => { const o = el('option', null, `${e.title} · ${e.sessions} sessions`); o.value = e.title; return o; }));
    sel.value = EX;
    const [x] = await exDetail([EX]);
    const za = zStart('x-chart', () => safeAsync('exercise', drawExercise));
    const D = DATA, P = D.period, ps = parse(P.start), pe = parse(P.end), a = parse(za || P.chart_start), tr = parse(D.today);
    longRange(a, pe);
    const all = x.sessions.filter((s) => s.date <= P.end), inP = all.filter((s) => s.date >= P.start), view = all.filter((s) => s.date >= fIso(a));
    const useE1 = view.filter((s) => s.e1rm != null).length >= Math.max(1, view.length / 2), k = useE1 ? 'e1rm' : 'top_kg', kl = useE1 ? 'e1RM' : 'heaviest set';
    const s4 = fIso(d3.utcDay.offset(ps, 27)), e4 = fIso(d3.utcDay.offset(pe, -27));
    const now = bestOf(all.filter((s) => s.date >= e4), k), start = bestOf(inP.filter((s) => s.date <= s4), k);
    const best = all.filter((s) => s[k] != null).reduce((p, q) => (!p || q[k] > p[k] ? q : p), null);
    const prs = x.prs.filter((p) => p.date <= P.end), prIn = prs.filter((p) => p.date >= P.start);
    const lastS = all[all.length - 1];
    $('x-title').textContent = `${EX}: ${now != null ? `${fInt(now)} kg ${kl}` : `no sessions in the last 4 weeks of the period`}`;
    $('x-sub').textContent = `${periodLabel(P)}. ${useE1 ? `e1RM is estimated from the best set of ${cat.e1rm_max_reps} reps or fewer (Epley).` : `Most sets are over ${cat.e1rm_max_reps} reps, so this uses the heaviest set instead of e1RM.`}${x.lift ? ` Counts toward the main lift ${x.lift}.` : ''}`;
    const T = [
      [`Best ${kl}, to the period end`, best ? `${fInt(best[k])} kg` : '—', best ? fDateLong(parse(best.date)) : 'no sessions'],
      [`Change in ${kl}`, now != null && start != null && d3.utcDay.count(ps, pe) > 40 ? `${fS1(now - start)} kg` : '—', 'first vs last 4 weeks of the period'],
      ['Sessions', fInt(inP.length), `${fInt(d3.sum(inP, (s) => s.n_sets))} working sets`],
      ['Volume', `${f1(d3.sum(inP, (s) => s.volume_kg) / 1000)} t`, 'weight × reps, working sets'],
      ['Records', fInt(prIn.length), 'new best e1RM in the period'],
      ['Last trained', lastS ? fDate(parse(lastS.date)) : '—', lastS ? `${d3.utcDay.count(parse(lastS.date), tr)} days ago` : ''],
    ];
    $('x-tiles').replaceChildren(...T.map(([l, v, c]) => { const b = el('div', 'hd-tile'); b.append(el('div', 'hd-tl', l), el('div', 'hd-tv', v), el('div', 'hd-ts', c)); return b; }));
    // progress: grey dots per session, weekly best line, records in orange, goal line
    const goal = useE1 && x.goal_kg ? x.goal_kg : null;
    $('x-ch').textContent = `${useE1 ? 'Estimated 1RM' : 'Heaviest set'} per session`;
    $('x-chsub').textContent = `Grey dots are sessions, the line is the best of each week, orange marks a record. ${fDateLong(a)} to ${fDateLong(pe)}.${goal ? ` Dashed line: your ${x.lift} goal of ${fInt(goal)} kg.` : ''}`;
    const byW = d3.group(view, (s) => wkOf(s.date));
    const wkLine = mondays(a, pe).map((d) => ({ x: +d + 3 * DAY, v: bestOf(byW.get(+d) || [], k) })).filter((p) => p.v != null);
    const dots = view.filter((s) => s[k] != null).map((s) => ({ x: +parse(s.date), v: s[k], s }));
    const box = $('x-chart');
    if (!dots.length) empty(box, 'No sessions of this exercise in this range');
    else {
      const r = lines(box, [{ name: 'Best of the week', color: C.s1, pts: wkLine }], {
        label: `${EX} ${kl} per session`, f: fInt, xf: (v) => fTick(new Date(v)), H: 280, dots: false, xDomain: [+a, +pe + DAY / 2],
        refs: goal ? [{ v: goal, label: `Goal ${fInt(goal)} kg` }] : [],
        marks: useE1 ? prs.filter((p) => p.date >= fIso(a)).map((p) => ({ x: +parse(p.date), v: p.e1rm })) : [],
        tipTitle: (v) => `Week of ${fDateLong(d3.utcMonday.floor(new Date(v)))}`, tipF: (v) => `${f1(v)} kg`,
      });
      const svg = d3.select(box).select('svg');
      svg.insert('g', ':scope > path').selectAll('circle').data(dots).join('circle').attr('cx', (p) => r.x(p.x)).attr('cy', (p) => r.y(p.v)).attr('r', 3).style('fill', C.muted)
        .append('title').text((p) => `${fDateLong(new Date(p.x))}: ${f1(p.v)} kg; sets ${p.s.sets.map(([w, n]) => `${fG(w || 0)}×${fG(n || 0)}`).join(', ')}`);
    }
    // sets per week
    const wk2 = mondays(a, pe).map((d) => ({ x: +d, v: d3.sum(byW.get(+d) || [], (s) => s.n_sets) }));
    const b2 = $('x-sets'), W2 = b2.clientWidth, H2 = 180;
    const svg2 = svgIn(b2, W2, H2, `${EX} working sets per week`);
    const y2 = d3.scaleLinear([0, d3.max(wk2, (w) => w.v) || 1], [H2 - 26, 10]).nice(4), yt2 = y2.ticks(4).filter(Number.isInteger);
    const m2 = { l: textW(svg2, yt2.map(fInt)) + 12, r: 8, b: 26 };
    const xb = d3.scaleBand(wk2.map((w) => w.x), [m2.l, W2 - m2.r]).paddingInner(0.25);
    if (xb.bandwidth() > 28) xb.paddingInner(1 - 28 / xb.step());
    grid(svg2, y2, yt2, m2.l, W2 - m2.r); yAxis(svg2, y2, yt2, fInt, m2.l);
    const every = Math.ceil(wk2.length / Math.max(2, Math.floor((W2 - m2.l) / 64)));
    xAxis(svg2, d3.axisBottom(xb).tickValues(wk2.filter((w, i) => i % every === 0).map((w) => w.x)).tickFormat((v) => fTick(new Date(v))), H2 - m2.b);
    svg2.append('g').selectAll('path').data(wk2.filter((w) => w.v)).join('path').attr('d', (w) => vbar(xb(w.x), xb.bandwidth(), y2(0), y2(w.v))).style('fill', C.s1)
      .append('title').text((w) => `Week of ${fDateLong(new Date(w.x))}: ${w.v} sets`);
    // records and recent sessions
    const rp = prs.filter((p) => p.date >= fIso(a)).reverse().slice(0, 8);
    $('x-prs-empty').hidden = rp.length > 0;
    table($('x-prs'), ['Date', 'Set', 'e1RM', 'Gain'], rp.map((p) => [fDateLong(parse(p.date)), `${fG(p.weight_kg)} kg × ${fG(p.reps)}`, `${f1(p.e1rm)} kg`, el('span', 'hd-good', `+${f1(p.e1rm - p.prev_e1rm)} kg`)]));
    const grp = (sets) => d3.rollups(sets, (v) => v.length, ([w, n]) => `${w ? `${fG(w)} kg` : 'bodyweight'} × ${fG(n || 0)}`).map(([t, n]) => (n > 1 ? `${n} × ${t}` : t)).join(', ');
    $('x-sess-empty').hidden = inP.length > 0;
    table($('x-sess'), ['Date', 'Working sets', 'Volume, kg', useE1 ? 'Best e1RM' : 'Heaviest'], inP.slice(-10).reverse().map((s) => [fDateLong(parse(s.date)), grp(s.sets), fInt(s.volume_kg), fmt(s[k], f1)]));
    if (exScroll) { exScroll = false; card.scrollIntoView({ block: 'start' }); }
  }
  $('x-sel').addEventListener('change', (e) => { EX = e.target.value; store.set('exone', EX); safeAsync('exercise', drawExercise); });
  document.addEventListener('click', (e) => {
    const b = e.target.closest('[data-ex]'); if (!b) return;
    EX = b.dataset.ex; store.set('exone', EX); exScroll = true;
    if (S.tab === 'training') safeAsync('exercise', drawExercise);
    if (S.tab === 'recap') loadRecap(); else location.hash = 'training';
  });

  // ---- strength ----------------------------------------------------------------------------
  // /api/strength: main lifts vs OpenPowerlifting raw lifters, month by month, and the balance
  // of every other exercise against your own main lifts.
  let SDATA = null, sseq = 0, SLIFT = store.get('stlift', 'squat');
  const SOV = { ref: store.get('stref', 'general'), sex: '', age: '', bw: '' };   // what-if overrides, this visit only
  const LIFTC = { squat: C.s1, bench: C.s2, deadlift: C.s3 };
  const SEXN = { M: 'men', F: 'women' };
  const REFN = { bench: ['Push', 'bench press'], squat: ['Legs', 'squat'], deadlift: ['Pull and hinge', 'deadlift'] };
  const fMonth = d3.utcFormat('%b %Y');
  function ordinal(n) {
    n = Math.round(n); const t = n % 100;
    return n + (t >= 11 && t <= 13 ? 'th' : ['th', 'st', 'nd', 'rd'][n % 10] || 'th');
  }
  async function loadStrength() {
    if (SDATA) { safe('strength', drawStrength); return; }
    const my = ++sseq, q = new URLSearchParams();
    Object.entries(SOV).forEach(([k, v]) => { if (v) q.set(k, v); });
    try {
      const r = await fetch('/api/strength?' + q); const body = await r.json();
      if (!r.ok) throw new Error(body.detail || `HTTP ${r.status}`);
      if (my !== sseq) return;
      SDATA = body; safe('strength', drawStrength);
    } catch (e) { $('st-find').textContent = `Could not load strength: ${e.message}`; }
  }
  function stControls() {
    const D = SDATA, P = D.profile, age = $('st-age'), gen = D.ref === 'general';
    const opts = [['', 'Profile'], ...(gen ? [] : [['all', 'All ages']]), ...D.age_groups.map((g) => [g, g])];
    age.replaceChildren(...opts.map(([v, l]) => { const o = el('option', null, l); o.value = v; return o; }));
    segs($('st-ref'), [['general', 'General population'], ['competitors', 'Powerlifting competitors']], D.ref, (k) => {
      if (k === SOV.ref) return;
      SOV.ref = k; SOV.age = ''; store.set('stref', k); SDATA = null; loadStrength();
    });
    $('st-intro').textContent = gen
      ? 'Your squat, bench press and deadlift against adults of your sex and age (Cooper Institute norms), and your other exercises against your own main lifts. Each lift is your best estimated one-rep max (Epley) in the last 12 months. This tab does not follow the period at the top.'
      : 'Your squat, bench press and deadlift against raw powerlifting competitors of your sex, age group and bodyweight, and your other exercises against your own main lifts. Each lift is your best estimated one-rep max (Epley) in the last 12 months. This tab does not follow the period at the top.';
    if (!$('st-bw').dataset.on) {
      $('st-bw').dataset.on = '1';
      const re = () => { SOV.sex = $('st-sex').value; SOV.age = age.value; SOV.bw = $('st-bw').value; SDATA = null; loadStrength(); };
      $('st-sex').addEventListener('change', re); age.addEventListener('change', re);
      $('st-bw').addEventListener('change', re);
      $('st-reset').addEventListener('click', () => { $('st-sex').value = ''; age.value = ''; $('st-bw').value = ''; re(); });
    }
    $('st-sex').value = SOV.sex; age.value = SOV.age; $('st-bw').value = SOV.bw;
    $('st-bw').placeholder = P.bw && P.bw_source === 'weight trend' ? `${f1(P.bw)} (trend)` : 'Weight trend';
    $('st-reset').hidden = !(SOV.sex || SOV.age || SOV.bw);
    const bits = [];
    if (P.sex) bits.push(`${SEXN[P.sex]}${P.sex_source === 'chosen' ? ' (chosen)' : ''}`);
    if (P.age) bits.push(P.age === 'all' ? 'all ages' : `age ${P.age}${P.age_source === 'chosen' ? ' (chosen)' : ''}`);
    if (P.bw) bits.push(`${f1(P.bw)} kg${P.bw_source === 'weight trend' && P.bw_date ? `, trend on ${fDateLong(parse(P.bw_date))}` : P.bw_source === 'chosen' ? ' (chosen)' : ''}`);
    $('st-prof').textContent = `Comparing as: ${bits.join(', ')}`;
  }
  function drawStrength() {
    const D = SDATA; if (!D) return;
    safe('st-ctl', stControls);
    const ok = D.lifts.filter((l) => l.status === 'ok');
    const need = D.needs.map((n) => ({ sex: 'sex (Settings, Profile, or "Sex" above)', age: 'birth date (Settings, Profile, or "Age group" above)', bodyweight: 'bodyweight (no weigh-ins yet; enter one above)' }[n]));
    if (need.length) $('st-find').textContent = `To compare, add your ${need.join(' and ')}`;
    else if (!ok.length) $('st-find').textContent = 'No squat, bench press or deadlift sets yet';
    else {
      const top = ok.reduce((a, b) => (b.percentile > a.percentile ? b : a));
      const who = D.ref === 'general' ? `${SEXN[D.profile.sex]} your age` : `raw powerlifting competitors like you`;
      $('st-find').textContent = `Your ${top.name.toLowerCase()} is stronger than ${Math.round(top.percentile)}% of ${who}`;
    }
    safe('st-tiles', drawStTiles);
    [['st-profile', drawStProfile], ['st-dist', drawStDist], ['st-hist', drawStHist], ['st-bal', drawStBal]].forEach(([id, fn]) => {
      const box = $(id);
      try { fn(box); } catch (e) { console.error(id, e); empty(box, 'This chart could not be drawn.'); }
    });
    const B = D.baseline, G = D.general;
    if (D.ref === 'general') {
      const r = G.ratios[D.profile.sex || 'M'];
      $('st-src').replaceChildren(
        document.createTextNode(`Bench press: ${G.source}, ${G.title}. ${G.population}, by sex and age band, at the 5th, 25th, 50th, 75th and 95th percentile; between those the spread is interpolated. Squat and deadlift have no general-population norms, so they are estimated as the bench norm times the typical squat/bench (${r.squat}) and deadlift/bench (${r.deadlift}) ratio of raw lifters in OpenPowerlifting. Treat them as a rough guide. The patients were fitter than average and used a machine bench, so you may rank a bit lower than against everyone. Norms as listed by `),
        Object.assign(el('a', null, 'fitnessnorms.com'), { href: G.url, target: '_blank', rel: 'noopener' }), document.createTextNode('.'));
      return;
    }
    $('st-src').replaceChildren(
      document.createTextNode(`Baseline: ${B.source} data of ${fDateLong(parse(B.data_date))}, raw (unequipped) competitors, each lifter's best meet lift (${['squat', 'bench', 'deadlift'].map((k) => fInt(B.lifters[k])).join(', ')} lifters). ${B.license}. This page uses data from the OpenPowerlifting project, `),
      Object.assign(el('a', null, 'openpowerlifting.org'), { href: B.source_url, target: '_blank', rel: 'noopener' }),
      document.createTextNode('. Competitors are a strong, self-selected group, so percentiles here are lower than against the general public.'));
  }
  function drawStTiles() {
    const box = $('st-tiles');
    box.replaceChildren(...SDATA.lifts.map((L) => {
      const t = el('div', 'hd-tile'), v = el('div', 'hd-tv');
      t.appendChild(el('div', 'hd-tl', L.name));
      if (L.status === 'ok') {
        v.textContent = ordinal(L.percentile); v.appendChild(el('span', 'hd-unit', ' percentile'));
        const d = L.vs_median_pct;
        const g = L.group;
        t.append(v, el('div', 'hd-ts', `${f1(L.best.e1rm)} kg e1RM, ${f1(L.x_bw)}× bodyweight`),
          el('div', 'hd-ts', `Median ${f1(L.median)} kg (you ${d >= 0 ? '+' : ''}${f1(d)}%)`),
          el('div', 'hd-ts', g.n == null ? `${SEXN[g.sex]} ${g.age}, ${g.estimated ? `estimated: bench norm × ${g.ratio}` : 'Cooper Institute norms'}` : `${fInt(g.n)} ${SEXN[g.sex]}, ${g.age === 'all' ? 'all ages' : g.age}, ${f1(g.bw_lo)} to ${f1(g.bw_hi)} kg`));
        if (!L.recent) t.appendChild(el('div', 'hd-ts', `Last done ${fDateLong(parse(L.best.date))}, older than 12 months`));
        const c = el('span', `hd-chip ${L.percentile >= 50 ? 'g' : 'n'}`, `${L.best.weight_kg} kg × ${L.best.reps} on ${fDate(parse(L.best.date))}`);
        t.appendChild(c);
      } else {
        v.textContent = '—'; t.appendChild(v);
        const why = { no_sets: `No sets of ${L.titles.join(' or ')} with 1 to 10 reps`,
                      no_profile: L.best ? `${f1(L.best.e1rm)} kg e1RM. Needs your sex, age and bodyweight to compare` : 'Needs your sex, age and bodyweight',
                      no_group: 'Too few competitors near your bodyweight' }[L.status];
        t.appendChild(el('div', 'hd-ts', why));
      }
      return t;
    }));
  }
  function drawStProfile(box) {
    const ok = SDATA.lifts.filter((l) => l.status === 'ok');
    if (!ok.length) return empty(box, 'Nothing to compare yet');
    const W = box.clientWidth, row = 40, m = { t: 8, r: 52, b: 26, l: 0 };
    const svg0 = svgIn(box, W, 0, 'Strength profile');
    m.l = textW(svg0, ok.map((l) => l.name)) + 12;
    const H = m.t + m.b + row * ok.length;
    const svg = svgIn(box, W, H, `Strength profile: ${ok.map((l) => `${l.name} ${ordinal(l.percentile)} percentile`).join(', ')}`);
    const x = d3.scaleLinear([0, 100], [m.l, W - m.r]);
    svg.append('g').attr('class', 'hd-grid').selectAll('line').data([0, 25, 75, 100]).join('line')
      .attr('x1', x).attr('x2', x).attr('y1', m.t).attr('y2', H - m.b);
    xAxis(svg, d3.axisBottom(x).tickValues([0, 25, 50, 75, 100]), H - m.b);
    ok.forEach((l, i) => {
      const y0 = m.t + i * row + 8, h = row - 16;
      svg.append('rect').attr('x', m.l).attr('y', y0).attr('width', W - m.r - m.l).attr('height', h).attr('rx', 4).style('fill', 'var(--panel-2)');
      svg.append('path').attr('d', hbar(y0, h, m.l, x(l.percentile))).style('fill', LIFTC[l.lift]);
      svg.append('text').attr('x', m.l - 10).attr('y', y0 + h / 2).attr('dy', '0.35em').attr('text-anchor', 'end').attr('class', 'hd-endlab').text(l.name);
      svg.append('text').attr('x', x(l.percentile) + 6).attr('y', y0 + h / 2).attr('dy', '0.35em').attr('class', 'hd-endlab').text(ordinal(l.percentile));
    });
    svg.append('line').attr('class', 'hd-ref').attr('x1', x(50)).attr('x2', x(50)).attr('y1', m.t).attr('y2', H - m.b);
  }
  function drawStDist(box) {
    const ok = SDATA.lifts.filter((l) => l.status === 'ok');
    if (!ok.length) { $('st-dseg').replaceChildren(); $('st-dsub').textContent = ''; return empty(box, 'Nothing to compare yet'); }
    if (!ok.some((l) => l.lift === SLIFT)) SLIFT = ok[0].lift;
    segs($('st-dseg'), ok.map((l) => [l.lift, l.name]), SLIFT, (k) => { SLIFT = k; store.set('stlift', k); safe('st-dist', () => drawStDist(box)); });
    const L = ok.find((l) => l.lift === SLIFT), g = L.group;
    $('st-dsub').textContent = g.n == null
      ? `How one-rep maxes spread among ${SEXN[g.sex]} aged ${g.age} at your bodyweight (${f1(g.bw_lo)} kg)${g.estimated ? ', estimated from bench press norms' : ''}. Dashed: the median.`
      : `How estimated maxes spread among ${fInt(g.n)} raw ${SEXN[g.sex]}${g.age === 'all' ? '' : ` aged ${g.age}`} at ${f1(g.bw_lo)} to ${f1(g.bw_hi)} kg. Dashed: the median.`;
    // Density from the percentile curve: 10% of lifters over the kg span from p-5 to p+5,
    // then a moving average. A wide span evens out meet lifts clustering at round numbers.
    const c = L.curve, K = 5;
    let dens = [];
    for (let i = K; i < c.length - K; i++) dens.push({ kg: c[i][1], d: (2 * K) / Math.max(c[i + K][1] - c[i - K][1], 0.5) });
    dens = dens.map((p, i, a) => ({ kg: p.kg, d: d3.mean(a.slice(Math.max(0, i - 5), i + 6), (q) => q.d) }));
    const W = box.clientWidth, H = 260, m = { t: 28, r: 12, b: 42, l: 12 };
    const svg = svgIn(box, W, H, `${L.name}: stronger than ${Math.round(L.percentile)}% of the group`);
    const x = d3.scaleLinear([Math.min(c[0][1], L.best.e1rm) * 0.95, Math.max(c[c.length - 1][1], L.best.e1rm) * 1.03], [m.l, W - m.r]).nice();
    const y = d3.scaleLinear([0, d3.max(dens, (p) => p.d) * 1.1], [H - m.b, m.t]);
    const pts = [{ kg: c[0][1], d: 0 }, ...dens, { kg: c[c.length - 1][1], d: 0 }];
    const col = LIFTC[L.lift];
    svg.append('path').attr('d', d3.area().x((p) => x(p.kg)).y0(y(0)).y1((p) => y(p.d)).curve(d3.curveBasis)(pts))
      .style('fill', col).style('fill-opacity', 0.18);
    svg.append('path').attr('d', d3.line().x((p) => x(p.kg)).y((p) => y(p.d)).curve(d3.curveBasis)(pts))
      .attr('fill', 'none').style('stroke', col).attr('stroke-width', 2);
    xAxis(svg, d3.axisBottom(x).ticks(Math.max(3, Math.floor(W / 90))), H - m.b);
    svg.append('text').attr('x', (m.l + W - m.r) / 2).attr('y', H - 6).attr('text-anchor', 'middle').text('Estimated one-rep max (kg)');
    const xm = x(L.median);
    svg.append('line').attr('class', 'hd-ref').attr('x1', xm).attr('x2', xm).attr('y1', m.t).attr('y2', H - m.b);
    const xu = x(L.best.e1rm), end = xu > W * 0.65;
    svg.append('line').attr('x1', xu).attr('x2', xu).attr('y1', m.t - 6).attr('y2', H - m.b).style('stroke', 'var(--fg)').attr('stroke-width', 2);
    svg.append('text').attr('class', 'hd-endlab').attr('x', xu + (end ? -6 : 6)).attr('y', m.t - 12)
      .attr('text-anchor', end ? 'end' : 'start').text(`You ${f1(L.best.e1rm)} kg, ${ordinal(L.percentile)} percentile`);
  }
  function drawStHist(box) {
    const ok = SDATA.lifts.filter((l) => l.status === 'ok' && l.history.length);
    const leg = $('st-hleg');
    if (!ok.length) { leg.replaceChildren(); return empty(box, 'Nothing to compare yet'); }
    legend(leg, ok.map((l) => [LIFTC[l.lift], l.name]));
    const months = [...new Set(ok.flatMap((l) => l.history.map((h) => h.month)))].sort();
    const rows = months.map((mo) => {
      const r = { date: new Date(`${mo}-15T00:00:00Z`), month: mo };
      ok.forEach((l) => { r[l.lift] = l.history.find((h) => h.month === mo) || null; });
      return r;
    });
    const W = box.clientWidth, H = 240, m = { t: 12, r: 16, b: 26, l: 40 };
    const svg = svgIn(box, W, H, 'Percentile over time');
    const x = d3.scaleUtc(rows.length > 1 ? d3.extent(rows, (r) => r.date) : [d3.utcDay.offset(rows[0].date, -20), d3.utcDay.offset(rows[0].date, 20)], [m.l, W - m.r]);
    const y = d3.scaleLinear([0, 100], [H - m.b, m.t]);
    grid(svg, y, [0, 25, 50, 75, 100], m.l, W - m.r);
    yAxis(svg, y, [0, 25, 50, 75, 100], (v) => v, m.l);
    xAxis(svg, d3.axisBottom(x).ticks(Math.max(2, Math.floor(W / 110))), H - m.b);
    ok.forEach((l) => {
      const pts = rows.filter((r) => r[l.lift]);
      svg.append('path').datum(pts).attr('fill', 'none').style('stroke', LIFTC[l.lift]).attr('stroke-width', 2)
        .attr('d', d3.line().x((r) => x(r.date)).y((r) => y(r[l.lift].percentile)));
      svg.append('g').selectAll('circle').data(pts).join('circle').attr('r', 3)
        .attr('cx', (r) => x(r.date)).attr('cy', (r) => y(r[l.lift].percentile))
        .style('fill', LIFTC[l.lift]).style('stroke', 'var(--panel)').attr('stroke-width', 1.5);
    });
    cross(box, svg, x, rows, W, H, m, (r) => [fMonth(r.date), ok.filter((l) => r[l.lift]).map((l) => {
      const h = r[l.lift];
      return [l.name, `${ordinal(h.percentile)} · ${f1(h.e1rm)} kg at ${f1(h.bw)} kg`, LIFTC[l.lift]];
    })]);
  }
  function drawStBal(box) {
    const D = SDATA, rows = D.balance;
    const refs = Object.fromEntries(D.lifts.filter((l) => l.best && l.recent).map((l) => [l.lift, l]));
    $('st-bsub').textContent = `Every other exercise done in at least ${D.min_sessions} sessions in the last 12 months: best estimated max as a share of the main lift it leans on (by Hevy's primary muscle) and as a multiple of bodyweight. The tick marks 100%. Click a name for its history.`;
    if (!rows.length) return empty(box, 'No other weighted exercises with 1 to 10 reps in two or more sessions');
    const groups = [...new Set(rows.map((r) => r.ref))];
    box.replaceChildren(...groups.map((g) => {
      const part = rows.filter((r) => r.ref === g), wrap = el('div', 'hd-st-grp');
      const ref = g && refs[g];
      const head = g ? `${REFN[g][0]}: % of your ${REFN[g][1]}${ref ? ` (${f1(ref.best.e1rm)} kg)` : ', not done in 12 months'}` : 'Other muscles: x bodyweight only';
      wrap.appendChild(el('h3', 'hd-st-h', head));
      const max = Math.max(100, d3.max(part, (r) => r.pct_of_ref || 0));
      part.forEach((r) => {
        const row = el('div', 'hd-hrow'), bar = el('div', 'hd-hbar'), i = el('i');
        const share = r.pct_of_ref != null ? r.pct_of_ref / max : (r.x_bw || 0) / 3;
        i.style.width = `${Math.min(1, share) * 100}%`; i.style.background = g ? LIFTC[g] : C.muted; bar.appendChild(i);
        if (r.pct_of_ref != null) { const mk = el('b', 'hd-st-100'); mk.style.left = `${(100 / max) * 100}%`; bar.appendChild(mk); }
        const val = [`${f1(r.e1rm)} kg`];
        if (r.pct_of_ref != null) val.push(`${fInt(r.pct_of_ref)}%`);
        if (r.x_bw != null) val.push(`${r.x_bw.toFixed(2)}× BW`);
        const v = el('span', 'hd-hval', val.join(' · '));
        v.title = `Best set ${r.best.weight_kg} kg × ${r.best.reps} on ${fDateLong(parse(r.best.date))}, ${r.sessions} sessions${r.muscle ? `, ${muscleName(r.muscle)}` : ''}`;
        row.append(exLink(r.title), bar, v); wrap.appendChild(row);
      });
      return wrap;
    }));
  }

  // ---- recap ------------------------------------------------------------------------------
  let RDATA = null, rkey = '', rseq = 0;
  let HMk = store.get('hm', 'train'), MONk = store.get('mon', 'sessions');
  const fMonS = d3.utcFormat('%b'), fMonY = d3.utcFormat("%b '%y"), fMonL = d3.utcFormat('%B %Y');
  const TILEk = Object.fromEntries(TILES.map((t) => [t.k, t]));
  async function loadRecap() {
    const q = query(); if (RDATA && rkey === q) { safe('recap', drawRecap); return; }
    const my = ++rseq;
    try {
      const r = await fetch('/api/recap?' + q); const body = await r.json();
      if (!r.ok) throw new Error(body.detail || `HTTP ${r.status}`);
      if (my !== rseq) return;
      RDATA = body; rkey = q; safe('recap', drawRecap);
    } catch (e) { $('r-title').textContent = `Could not load the recap: ${e.message}`; }
  }
  function bigTile(label, value, unit, ctx, chip, hl) {
    const b = el('div', 'hd-tile' + (hl ? ' hd-hl' : ''));
    const v = el('div', 'hd-tv', value); if (unit) v.appendChild(el('span', 'hd-unit', ` ${unit}`));
    b.append(el('div', 'hd-tl', label), v, el('div', 'hd-ts', ctx));
    if (chip) b.appendChild(chip);
    return b;
  }
  function rchip(k, a, b, dir) {
    if (b == null || a == null) return null;
    const t = TILEk[k] || { k, dir: dir ?? 1 }, d = delta(t, a, b); if (!d) return null;
    const c = el('div', `hd-chip ${d.cls}`, `${d.arrow} ${d.txt} `);
    c.appendChild(el('span', 'v', `vs ${RDATA.period.compare_mode === 'yoy' ? 'last year' : 'previous period'}`));
    return c;
  }
  function drawRecap() {
    const R = RDATA, P = R.period, s = R.stats, p = R.compare_stats, T = R.totals;
    const yr = /^y(\d{4})$/.exec(P.name);
    $('r-title').textContent = yr ? `Your ${yr[1]} in training and food` : P.name === 'all' ? 'Your whole history in training and food' : `Your ${periodLabel(P)}`;
    $('r-sub').textContent = `${periodLabel(P)}${P.compare ? `, compared with ${CMP_TEXT[P.compare_mode]}` : ''}. Follows the period at the top.`;
    const thisYear = parse(R.today).getUTCFullYear();
    const yb = $('r-year'); yb.hidden = P.name === `y${thisYear}`; yb.textContent = `Show all of ${thisYear}`;
    const steps = T.steps >= 1e6 ? `${f1(T.steps / 1e6)} million` : fInt(T.steps);
    const wchg = s.weight_kg != null && T.trend_start_kg != null ? s.weight_kg - T.trend_start_kg : s.weight_change_kg;
    $('r-big').replaceChildren(
      bigTile('Workouts', fInt(s.sessions), '', `${f1(s.sessions / (s.days / 7))} a week`, rchip('sessions', s.sessions, p && p.sessions), true),
      bigTile('Hours trained', fInt(s.training_min / 60), '', s.avg_session_min ? `average workout ${s.avg_session_min} min` : 'no timed workouts', rchip('training_min', s.training_min, p && p.training_min)),
      bigTile('Tonnes lifted', fInt(s.tonnage_kg / 1000), '', `about ${fInt(s.tonnage_kg / 1500)} cars of 1.5 t`, rchip('tonnage_kg', s.tonnage_kg, p && p.tonnage_kg)),
      bigTile('Personal records', fInt(s.prs), '', `${fInt(s.working_sets)} working sets, ${fInt(T.reps)} reps`, rchip('prs', s.prs, p && p.prs)),
      bigTile('Steps', steps, '', T.steps ? `about ${fInt(T.steps * 0.75 / 1000)} km at 0.75 m a step` : 'no step data', null),
      bigTile('Sleep per night', s.sleep_h != null ? hm(s.sleep_h) : '—', '', 'average, naps left out', rchip('sleep_h', s.sleep_h, p && p.sleep_h)),
      bigTile('Days food logged', fInt(s.logged_days), '', `of ${s.days} · ${T.kcal_target_days ? `${fInt(T.kcal_band_days)} of ${fInt(T.kcal_target_days)} with a target were within 10%` : 'no MacrosFirst targets in the period'}`, rchip('logged', s.logged_days, p && p.logged_days, 1)),
      bigTile('Weight change', wchg != null ? fS1(wchg) : '—', wchg != null ? 'kg' : '', T.trend_start_kg != null && s.weight_kg != null ? `${f1(T.trend_start_kg)} to ${f1(s.weight_kg)} kg, trend` : 'trend weight', null),
    );
    segs($('r-hmseg'), [['train', 'Training'], ['steps', 'Steps'], ['band', 'Calories on target'], ['sleep', 'Sleep']], HMk, (k) => { HMk = k; store.set('hm', k); drawRecap(); });
    segs($('r-mseg'), [['sessions', 'Workouts'], ['hours', 'Hours'], ['tonnes', 'Tonnes'], ['kcal', 'Calories'], ['steps', 'Steps'], ['sleep', 'Sleep']], MONk, (k) => { MONk = k; store.set('mon', k); drawRecap(); });
    safe('calendar', drawCalendar); safe('months', drawMonths); safe('topex', drawTopEx); safe('rstrength', drawRStrength); safe('facts', drawFacts);
  }
  const HM_TXT = {
    train: ['Training minutes per day. Lighter to darker: a short workout to 90 minutes or more. Empty: rest day.', (r) => (r.workouts ? Math.max(r.train_min || 0, 20) : r.workouts === 0 ? 0 : null), 0, 90],
    steps: ['Steps per day with the watch worn. Lighter to darker: 1,000 to 15,000 or more. Empty: not worn.', (r) => (r.steps >= 1000 ? r.steps : null), 1000, 15000],
    band: ['Calories against the day\'s target. Dark: within 10%. Light: off target. Outlined: logged, but there was no MacrosFirst target that day. Empty: not logged.', (r) => (r.kcal_in == null ? null : !r.kcal_target ? null : Math.abs(r.kcal_in - r.kcal_target) <= 0.1 * r.kcal_target ? 1 : 0.01), 0, 1],
    sleep: ['Hours asleep per night. Lighter to darker: under 5.5 h to 9 h or more. Empty: no data.', (r) => (r.sleep_min != null ? r.sleep_min / 60 : null), 5.5, 9],
  };
  function drawCalendar() {
    const R = RDATA, box = $('r-hm'), [txt, val, lo, hi] = HM_TXT[HMk];
    box.replaceChildren();
    const rows = R.days.map((r) => ({ ...r, d: parse(r.date) }));
    const level = (v) => (v == null || v <= 0 ? 0 : 1 + Math.min(3, Math.floor(Math.max(0, (v - lo) / (hi - lo)) * 4)));   // 0 empty, 1..4
    const tp = tip(box), byYear = d3.groups(rows, (r) => r.d.getUTCFullYear());
    const avail = box.clientWidth;
    byYear.forEach(([Y, ds]) => {
      if (byYear.length > 1) box.appendChild(el('div', 'hd-hm-y', String(Y)));
      const wrap = el('div', 'hd-hm-wrap'); box.appendChild(wrap);
      const m0 = d3.utcMonday.floor(ds[0].d), nW = d3.utcMonday.count(m0, ds[ds.length - 1].d) + 1;
      const cell = Math.max(10, Math.min(22, Math.floor((avail - 40) / nW) - 3)), stp = cell + 3, W = 36 + nW * stp, H = 7 * stp + 20;
      const svg = d3.select(wrap).append('svg').attr('width', W).attr('height', H).attr('viewBox', `0 0 ${W} ${H}`)
        .attr('role', 'img').attr('aria-label', `Calendar for ${Y}: ${txt}`);
      ['Mon', 'Wed', 'Fri', 'Sun'].forEach((t, j) => svg.append('text').attr('x', 0).attr('y', 18 + j * 2 * stp + cell / 2).attr('dy', '.32em').text(t));
      const col = (r) => Math.round((+d3.utcMonday.floor(r.d) - +m0) / (7 * DAY));
      svg.append('g').selectAll('rect').data(ds).join('rect')
        .attr('x', (r) => 36 + col(r) * stp).attr('y', (r) => 18 + ((r.d.getUTCDay() + 6) % 7) * stp)
        .attr('width', cell).attr('height', cell).attr('rx', 3)
        .attr('class', (r) => `hd-hm-c l${level(val(r))}${HMk === 'band' && r.kcal_in != null && !r.kcal_target ? ' nt' : ''}${r.date === R.today ? ' today' : ''}`)
        .on('pointermove', (ev, r) => {
          const [px, py] = d3.pointer(ev, box);
          tp.show(px, py, d3.utcFormat('%A %-d %b %Y')(r.d), [
            ['Workout', r.workouts ? `${r.workouts > 1 ? `${r.workouts} workouts, ` : ''}${fInt(r.train_min || 0)} min, ${f1((r.tonnage_kg || 0) / 1000)} t` : r.workouts === 0 ? 'rest' : '—'],
            ['Steps', r.steps != null ? fInt(r.steps) : '—'],
            ['Calories', r.kcal_in != null ? `${fInt(r.kcal_in)}${r.kcal_target ? ` of ${fInt(r.kcal_target)}` : ''}` : 'not logged'],
            ['Sleep', r.sleep_min != null ? hm(r.sleep_min / 60) : '—']]);
        })
        .on('pointerleave', () => tp.hide());
      let firsts = ds.filter((r) => r.d.getUTCDate() === 1);
      if (!firsts.length || col(firsts[0]) - col(ds[0]) >= 3) firsts = [ds[0], ...firsts];   // no label crowding at the start
      svg.append('g').selectAll('text').data(firsts).join('text').attr('x', (r) => 36 + col(r) * stp).attr('y', 10).text((r) => fMonS(r.d));
    });
    const lg = el('div', 'hd-hm-legend'); lg.appendChild(el('span', null, 'Less'));
    [0, 1, 2, 3, 4].forEach((l) => lg.appendChild(el('i', `hd-hm-c l${l}`)));
    lg.appendChild(el('span', null, 'More')); lg.appendChild(el('span', 'hd-hm-txt', txt));
    box.appendChild(lg);
  }
  const MONV = {
    sessions: ['Workouts', (m) => m.sessions, fInt, 0], hours: ['Hours trained', (m) => m.training_min / 60, f1, 0],
    tonnes: ['Tonnes lifted', (m) => m.tonnage_kg / 1000, f1, 0], kcal: ['Calories per day', (m) => m.kcal, fInt, null],
    steps: ['Steps per day (watch worn)', (m) => m.steps, fInt, 0], sleep: ['Sleep per night', (m) => m.sleep_h, hm, null],
  };
  function drawMonths() {
    const R = RDATA, box = $('r-mon'), [lab, get, f, zero] = MONV[MONk];
    const ms = R.months.map((m) => ({ ...m, d: parse(m.start), v: get(m) }));
    if (!ms.some((m) => m.v)) return empty(box, 'No data in this period');
    const W = box.clientWidth, H = 250;
    const vals = ms.map((m) => m.v).filter((v) => v != null);
    const lo = zero === 0 ? 0 : Math.floor(d3.min(vals) * 0.9);
    const y = d3.scaleLinear([lo, d3.max(vals)], [H - 26, 30]).nice(4);
    const svg = svgIn(box, W, H, `${lab} per month`);
    const yt = y.ticks(4), m = { l: textW(svg, yt.map(MONk === 'sleep' ? (v) => `${v} h` : d3.format('~s'))) + 12, r: 8, b: 26 };
    const x = d3.scaleBand(ms.map((o) => o.start), [m.l, W - m.r]).paddingInner(0.25);
    if (x.bandwidth() > 56) x.paddingInner(1 - 56 / x.step());
    grid(svg, y, yt, m.l, W - m.r); yAxis(svg, y, yt, MONk === 'sleep' ? (v) => `${v} h` : d3.format('~s'), m.l);
    const full = ms.filter((o) => !o.partial && o.v != null);
    const dirBest = MONk === 'kcal' ? null : MONk;   // calories have no "best"
    const best = dirBest && full.length > 1 ? full.reduce((a, b) => (b.v > a.v ? b : a)) : null;
    svg.append('g').selectAll('path').data(ms.filter((o) => o.v != null && y(o.v) < y(lo))).join('path')
      .attr('d', (o) => vbar(x(o.start), x.bandwidth(), y(lo), y(o.v)))
      .style('fill', (o) => (o === best ? C.s2 : C.s1)).style('opacity', (o) => (o.partial ? 0.45 : 1));
    if (x.bandwidth() >= 26) svg.append('g').selectAll('text').data(ms.filter((o) => o.v != null)).join('text').attr('class', 'hd-endlab')
      .attr('x', (o) => x(o.start) + x.bandwidth() / 2).attr('y', (o) => y(o.v) - 5).attr('text-anchor', 'middle').text((o) => f(o.v));
    const every = Math.ceil(ms.length / Math.max(2, Math.floor((W - m.l) / 46)));
    const multiYear = ms[0].d.getUTCFullYear() !== ms[ms.length - 1].d.getUTCFullYear();
    xAxis(svg, d3.axisBottom(x).tickValues(ms.filter((o, i) => i % every === 0).map((o) => o.start)).tickFormat((s) => (multiYear ? fMonY : fMonS)(parse(s))), H - m.b);
    const tp = tip(box);
    svg.append('g').selectAll('rect').data(ms).join('rect').attr('x', (o) => x(o.start) - (x.step() - x.bandwidth()) / 2).attr('width', x.step()).attr('height', H - m.b).attr('fill', 'transparent')
      .on('pointermove', (ev, o) => {
        const [px, py] = d3.pointer(ev, box);
        tp.show(px, py, fMonL(o.d) + (o.partial ? ` (${o.days} days)` : ''), [
          ['Workouts', fInt(o.sessions)], ['Hours', f1(o.training_min / 60)], ['Tonnes', f1(o.tonnage_kg / 1000)], ['Records', fInt(o.prs)],
          ['Calories per day', fmt(o.kcal, fInt)], ['Steps per day', fmt(o.steps, fInt)], ['Sleep', o.sleep_h != null ? hm(o.sleep_h) : '—']]);
      })
      .on('pointerleave', () => tp.hide());
    $('r-mon-sub').textContent = `${lab}. Pale bars are months the period only partly covers.${best ? ` Orange: best full month, ${fMonL(best.d)}.` : ''}`;
  }
  function drawTopEx() {
    const top = RDATA.top_exercises, box = $('r-top');
    if (!top.length) return empty(box, 'No workouts in this period');
    const max = top[0].sets;
    box.replaceChildren(...top.map((t) => {
      const r = el('div', 'hd-hrow'), bar = el('div', 'hd-hbar'), i = el('i');
      i.style.width = `${(t.sets / max) * 100}%`; bar.appendChild(i);
      r.append(exLink(t.title), bar, el('span', 'hd-hval', `${fInt(t.sets)} sets`)); return r;
    }));
  }
  function drawRStrength() {
    const box = $('r-str'), S2 = RDATA.strength.filter((s) => s.start_kg || s.end_kg);
    if (!S2.length) return empty(box, 'No main-lift sessions in this period');
    box.replaceChildren(...S2.map((s) => {
      const r = el('div', 'hd-goal-r hd-strow');
      const a = el('span'); a.appendChild(s.title ? exLink(s.title, s.lift) : el('b', null, s.lift));
      a.appendChild(el('span', null, `  ${fmt(s.start_kg, fInt)} → ${fmt(s.end_kg, fInt)} kg`));
      const d = s.start_kg && s.end_kg ? s.end_kg - s.start_kg : null;
      const c = el('span', `hd-chip ${d == null ? 'n' : d > 1 ? 'g' : d < -1 ? 'b' : 'n'}`, `${d == null ? '—' : `${fS1(d)} kg`} · ${s.records} record${s.records === 1 ? '' : 's'}`);
      r.append(a, c); return r;
    }));
  }
  function drawFacts() {
    const F = RDATA.facts, box = $('r-facts');
    const t = (h) => `${Math.floor(h)}:${String(Math.round((h % 1) * 60)).padStart(2, '0')}`;
    const items = [
      F.favourite_day && [F.favourite_day, `favourite training day, ${F.favourite_day_workouts} workouts`],
      F.usual_start != null && [t(F.usual_start), 'usual start time (median)'],
      F.longest_run_weeks != null && (F.longest_run_weeks
        ? [`${F.longest_run_weeks} week${F.longest_run_weeks === 1 ? '' : 's'}`, `longest run of weeks with ${F.run_target}+ workouts (your weekly target)`]
        : ['No week', `reached your target of ${F.run_target} workouts`]),
      F.longest_workout_min && [`${F.longest_workout_min} min`, `longest workout, ${fDateLong(parse(F.longest_workout_date))}`],
      F.heaviest_week && [`${f1(F.heaviest_week_kg / 1000)} t`, `heaviest week, ${fDateLong(parse(F.heaviest_week))}`],
      F.weekend_kcal_diff != null && [`${fSInt(F.weekend_kcal_diff)} kcal`, 'on weekend days compared with weekdays'],
    ].filter(Boolean);
    if (!items.length) return empty(box, 'Not enough data in this period');
    box.replaceChildren(...items.map(([b, s]) => { const d = el('div'); d.append(el('b', null, b), el('span', null, s)); return d; }));
  }
  $('r-year').addEventListener('click', () => setPeriod(`y${parse(DATA.today).getUTCFullYear()}`));

  // ---- overview: correlations --------------------------------------------------------------
  const ANY = { x: store.get('anyx', 'steps'), y: store.get('anyy', 'burn'), by: store.get('anyby', 'week') };
  let KDATA = null, kkey = '', kseq = 0;
  const fR = d3.format('.2f'), fPct = (v) => d3.format('+.0%')(v).replace('-', '−');
  const LINK = { none: 'no clear link', weak: 'a weak', moderate: 'a moderate', strong: 'a strong' };
  function scatter(box, pts, o) {
    if (pts.length < 5) return empty(box, o.none || 'Not enough data yet: needs at least 5 points.');
    const W = box.clientWidth, H = o.H || 280;
    const svg = svgIn(box, W, H, o.label);
    const y = d3.scaleLinear(d3.extent(pts, (p) => p.y), [H - 44, 30]).nice(5), yt = y.ticks(5);
    const m = { l: textW(svg, yt.map(o.fy)) + 12, r: 12, b: 44 };
    const x = d3.scaleLinear(d3.extent(pts, (p) => p.x), [m.l, W - m.r]).nice();
    grid(svg, y, yt, m.l, W - m.r); yAxis(svg, y, yt, o.fy, m.l);
    xAxis(svg, d3.axisBottom(x).ticks(Math.max(2, Math.floor((W - m.l) / 90))).tickFormat(o.fx), H - m.b);
    svg.append('text').attr('x', W - m.r).attr('y', H - 6).attr('text-anchor', 'end').text(`${o.xl} →`);
    svg.append('text').attr('x', 0).attr('y', 2).attr('dy', '.7em').text(`↑ ${o.yl}`);
    if (o.zero && y.domain()[0] < 0 && y.domain()[1] > 0) svg.append('line').attr('class', 'hd-ref').attr('x1', m.l).attr('x2', W - m.r).attr('y1', y(0)).attr('y2', y(0));
    if (o.fit) {
      const [x0, x1] = x.domain(), f = o.fit, id = `${box.id}-clip`;
      svg.append('clipPath').attr('id', id).append('rect').attr('x', m.l).attr('y', 30).attr('width', W - m.l - m.r).attr('height', H - m.b - 30);
      svg.append('line').attr('x1', x(x0)).attr('x2', x(x1)).attr('y1', y(f.a + f.b * x0)).attr('y2', y(f.a + f.b * x1))
        .style('stroke', C.s2).attr('stroke-width', 2).attr('clip-path', `url(#${id})`);
    }
    if (o.mark) {
      svg.append('line').attr('class', 'hd-cross').attr('x1', x(o.mark.x)).attr('x2', x(o.mark.x)).attr('y1', 30).attr('y2', H - m.b).style('opacity', 1);
      svg.append('text').attr('x', x(o.mark.x) + 4).attr('y', 40).text(o.mark.label);
    }
    const tp = tip(box);
    svg.append('g').selectAll('circle').data(pts).join('circle').attr('cx', (p) => x(p.x)).attr('cy', (p) => y(p.y)).attr('r', pts.length > 150 ? 3 : 4.5)
      .style('fill', C.s1).style('fill-opacity', 0.7).style('stroke', 'var(--bg)').attr('stroke-width', 1)
      .on('pointermove', (ev, p) => { const [px, py] = d3.pointer(ev, box); tp.show(px, py, o.title(p), o.rows(p)); })
      .on('pointerleave', () => tp.hide());
  }
  function linkText(f) {
    if (!f) return '';
    return f.strength === 'none' ? `r = ${fR(f.r)}: no clear link.` : `r = ${fR(f.r)}: ${LINK[f.strength]} ${f.r > 0 ? 'positive' : 'negative'} link.`;
  }
  async function loadCorr() {
    const q = `${query()}&x=${encodeURIComponent(ANY.x)}&y=${encodeURIComponent(ANY.y)}&by=${ANY.by}`;
    if (KDATA && kkey === q) { safe('corr', drawCorr); return; }
    const my = ++kseq;
    try {
      const r = await fetch('/api/correlations?' + q); const body = await r.json();
      if (!r.ok) throw new Error(body.detail || `HTTP ${r.status}`);
      if (my !== kseq) return;
      KDATA = body; kkey = q; safe('corr', drawCorr);
    } catch (e) { $('any-sub').textContent = `Could not load: ${e.message}`; }
  }
  function drawCorr() {
    const K = KDATA, wide = K.weeks_window.wider ? ` The period is short, so this uses the 52 weeks to ${fDateLong(parse(K.period.end))}.` : '';
    // calories and weight change
    const E = K.energy, tdee = DATA && DATA.kpi.tdee;
    scatter($('sc-energy'), E.points, {
      label: 'Weekly calories against weekly weight change', fx: fInt, fy: (v) => `${v > 0 ? '+' : v < 0 ? '−' : ''}${fInt(Math.abs(v))}`,
      xl: 'calories per day, week average', yl: 'g per week', zero: true, fit: E.fit,
      mark: E.break_even_kcal ? { x: E.break_even_kcal, label: `steady at ${fInt(E.break_even_kcal)}` } : null,
      title: (p) => `Week of ${fDateLong(parse(p.date))}`, rows: (p) => [['Calories per day', fInt(p.x)], ['Weight change', `${fSInt(p.y)} g`]],
      none: 'Needs at least 5 complete weeks with food logged on 5+ days and weigh-ins.',
    });
    $('sc-energy-sub').textContent = E.fit
      ? `Each dot is a complete week with food logged on 5+ days. ${E.break_even_kcal ? `The line crosses zero at about ${fInt(E.break_even_kcal)} kcal a day: eating that much held your weight steady${tdee ? ` (your TDEE estimate is ${fInt(tdee)})` : ''}. Each extra 100 kcal a day went with about ${fSInt(E.fit.b * 100)} g a week.` : 'The link between calories and weight change is too weak here to estimate a steady point.'} ${linkText(E.fit)}${wide}`
      : `Each dot is a complete week with food logged on 5+ days.${wide}`;
    // sleep and training
    const Sl = K.sleep;
    scatter($('sc-sleep'), Sl.points, {
      label: 'Sleep against workout volume compared with your usual', fx: (v) => `${fG(v)} h`, fy: fPct,
      xl: 'hours asleep that night', yl: 'volume vs your usual', zero: true, fit: Sl.fit,
      title: (p) => d3.utcFormat('%A %-d %b %Y')(parse(p.date)), rows: (p) => [['Sleep', hm(p.x)], ['Volume vs your usual for that weekday', fPct(p.y)]],
      none: 'Needs sleep data and at least 5 workouts on weekdays you train often.',
    });
    $('sc-sleep-sub').textContent = `Each dot is a training day: the sleep logged for that date against the day's volume compared with your usual for that weekday. ${Sl.fit ? `${linkText(Sl.fit)} ${Sl.fit.strength === 'none' ? '' : Sl.fit.r > 0 ? 'More sleep went with more volume.' : 'More sleep went with less volume.'}` : ''}${wide}`;
    // any two metrics
    const M = Object.fromEntries(K.metrics.map((m) => [m.key, m])), A = K.any;
    ['any-x', 'any-y'].forEach((id, j) => {
      const s = $(id), cur = j ? ANY.y : ANY.x;
      s.replaceChildren(...K.metrics.map((m) => {
        const o = el('option', null, `${m.label}${m.unit ? `, ${m.unit}` : ''}${!m.daily && ANY.by === 'day' ? ' (weekly only)' : ''}`);
        o.value = m.key; o.disabled = !m.daily && ANY.by === 'day'; return o;
      }));
      s.value = cur;
    });
    segs($('any-by'), [['week', 'By week'], ['day', 'By day']], ANY.by, (k) => {
      ANY.by = k; store.set('anyby', k);
      if (k === 'day') { if (!M[ANY.x].daily) ANY.x = 'steps'; if (!M[ANY.y].daily) ANY.y = 'burn'; }
      loadCorr();
    });
    const X = M[A.x], Y = M[A.y], fx = (v) => d3.format(Math.abs(v) < 20 ? '~r' : ',.0f')(v);
    const unit = (m) => (m.unit ? `, ${m.unit}` : '');
    if (A.x === A.y) { empty($('sc-any'), 'Pick two different measures.'); $('any-sub').textContent = ''; return; }
    scatter($('sc-any'), A.points, {
      label: `${Y.label} against ${X.label}`, fx, fy: fx, xl: `${X.label}${unit(X)}`, yl: `${Y.label}${unit(Y)}`, fit: A.fit,
      zero: A.y === 'weight_change',
      title: (p) => (A.by === 'week' ? `Week of ${fDateLong(parse(p.date))}` : fDateLong(parse(p.date))),
      rows: (p) => [[X.label, `${fx(p.x)}${X.unit ? ' ' + X.unit : ''}`], [Y.label, `${fx(p.y)}${Y.unit ? ' ' + Y.unit : ''}`]],
      none: 'Not enough data: needs at least 5 points with both measures.',
    });
    const span = A.wider ? ` (the period is short, so this uses the last ${A.by === 'week' ? '52 weeks' : '90 days'})` : '';
    let per = '';
    if (A.fit && A.fit.strength !== 'none') {
      const xs = A.points.map((p) => p.x), step = d3.tickStep(0, d3.max(xs) - d3.min(xs), 4) || 1;
      const u = (m) => (m.unit ? ` (${m.unit})` : '');
      per = ` On average, +${fx(step)} in ${X.label.toLowerCase()}${u(X)} went with ${A.fit.b * step >= 0 ? '+' : '−'}${fx(Math.abs(A.fit.b * step))} in ${Y.label.toLowerCase()}${u(Y)}.`;
    }
    $('any-sub').textContent = `${A.points.length} ${A.by === 'week' ? 'complete weeks' : 'days'}${span}. ${linkText(A.fit)}${per} A link is not proof of cause.`;
  }
  $('any-x').addEventListener('change', (e) => { ANY.x = e.target.value; store.set('anyx', ANY.x); loadCorr(); });
  $('any-y').addEventListener('change', (e) => { ANY.y = e.target.value; store.set('anyy', ANY.y); loadCorr(); });
  $('any-swap').addEventListener('click', () => { [ANY.x, ANY.y] = [ANY.y, ANY.x]; store.set('anyx', ANY.x); store.set('anyy', ANY.y); loadCorr(); });

  // ---- settings tab ------------------------------------------------------------------
  // GET /api/settings describes the fields; values saved here win over config.toml.
  let SET = null, DRAFT = null, RESET = new Set(), LIFTS = [];
  const LIFT_KEYS = ['training.main_lifts', 'goals.strength_e1rm_kg'];
  const clone = (v) => JSON.parse(JSON.stringify(v));
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }

  function setMsg(text, kind) { const m = $('set-msg'); m.textContent = text || ''; m.className = 'hd-set-msg' + (kind ? ' ' + kind : ''); }
  function changedKeys() { return Object.keys(DRAFT).filter((k) => !same(DRAFT[k], SET.values[k])); }
  function isDirty() { return SET && (changedKeys().length > 0 || RESET.size > 0); }
  function refreshBar() {
    const n = SET ? changedKeys().length + RESET.size : 0;
    $('set-bar').hidden = !n;
    $('set-dirty').textContent = n === 1 ? '1 unsaved change' : `${n} unsaved changes`;
    document.querySelectorAll('.hd-set-row').forEach((r) => {
      const keys = r.dataset.keys.split(',');
      r.classList.toggle('changed', keys.some((k) => !same(DRAFT[k], SET.values[k]) || RESET.has(k)));
    });
  }
  function put(key, v) { DRAFT[key] = v; RESET.delete(key); refreshBar(); }

  function fileText(f, v) {
    if (f.kind === 'lifts') return Object.keys(v || {}).join(', ') || 'none';
    if (f.kind === 'muscles') return `${(v || []).length} muscles`;
    if (f.kind === 'pair') return `${v[0]} to ${v[1]}`;
    if (f.kind === 'rate') return v == null ? 'use plan' : `${v > 0 ? '+' : ''}${v} %`;
    if (f.kind === 'select') { const o = f.options.find((x) => x[0] === v); return o ? o[1] : String(v); }
    if (v == null || v === '' || (f.blank && !v)) return 'blank';
    return `${v}${f.unit ? ' ' + f.unit : ''}`;
  }
  function numInput(f, v, onChange, extra) {
    const i = el('input', 'hd-in'); i.type = 'number'; i.inputMode = 'decimal';
    i.min = f.min; i.max = f.max; i.step = f.step || 'any';
    i.value = v == null ? '' : v;
    i.setAttribute('aria-label', extra || f.label);
    i.addEventListener('input', () => onChange(i.value === '' ? null : Number(i.value)));
    return i;
  }

  function rateWidget(f, c) {
    const v = DRAFT[f.key], P = SET.plan, kg = SET.weight_kg;
    const dir = el('select', 'hd-select'); dir.setAttribute('aria-label', 'Direction');
    const planTxt = P && P.weight_goal ? `Use MacrosFirst plan (${P.weight_goal}${P.weekly_rate_pct != null && P.weight_goal !== 'maintain' ? ` ${P.weekly_rate_pct} %` : ''})` : 'Use MacrosFirst plan';
    [['plan', planTxt], ['gain', 'Gain'], ['lose', 'Lose'], ['maintain', 'Maintain']].forEach(([a, b]) => { const o = el('option', null, b); o.value = a; dir.appendChild(o); });
    dir.value = v == null ? 'plan' : v > 0 ? 'gain' : v < 0 ? 'lose' : 'maintain';
    const num = numInput(f, v == null || v === 0 ? '' : Math.abs(v), () => apply(), 'Rate, % bodyweight per week');
    num.placeholder = '0.25';
    const unit = el('span', 'hd-unit', f.unit);
    const hint = el('span', 'hd-set-h');
    function apply() {
      const d = dir.value, r = num.value === '' ? null : Math.abs(Number(num.value));
      num.disabled = d === 'plan' || d === 'maintain';
      let out = d === 'plan' ? null : d === 'maintain' ? 0 : (r == null ? (d === 'gain' ? 0.25 : -0.5) : (d === 'gain' ? r : -r));
      if (d !== 'plan' && d !== 'maintain' && r == null) num.value = Math.abs(out);
      hint.textContent = out && kg ? `About ${out > 0 ? '+' : '−'}${fInt(Math.abs(out) / 100 * kg * 1000)} g a week at ${f1(kg)} kg.` : '';
      put(f.key, out);
    }
    dir.addEventListener('change', apply);
    num.disabled = dir.value === 'plan' || dir.value === 'maintain';
    hint.textContent = v && kg ? `About ${v > 0 ? '+' : '−'}${fInt(Math.abs(v) / 100 * kg * 1000)} g a week at ${f1(kg)} kg.` : '';
    c.append(dir, num, unit, hint);
  }

  function musclesWidget(f, c) {
    const box = el('div', 'hd-checks');
    const all = [...new Set([...SET.options.muscles, ...DRAFT[f.key]])].sort();
    all.forEach((m) => {
      const l = el('label'); const i = el('input'); i.type = 'checkbox'; i.checked = DRAFT[f.key].includes(m);
      i.addEventListener('change', () => {
        const s = new Set(DRAFT[f.key]); if (i.checked) s.add(m); else s.delete(m);
        put(f.key, [...s].sort());
      });
      l.append(i, document.createTextNode(m.replace(/_/g, ' '))); box.appendChild(l);
    });
    c.appendChild(box);
  }

  function liftsFromDraft() {
    const g = DRAFT['goals.strength_e1rm_kg'] || {};
    LIFTS = Object.entries(DRAFT['training.main_lifts'] || {}).map(([name, titles]) => ({ name, titles: [...titles], goal: g[name] || null }));
  }
  function pushLifts() {
    const lifts = {}, goals = {};
    LIFTS.forEach((l) => {
      const n = l.name.trim(); if (!n) return;
      lifts[n] = l.titles; if (l.goal) goals[n] = l.goal;
    });
    DRAFT['training.main_lifts'] = lifts; DRAFT['goals.strength_e1rm_kg'] = goals;
    LIFT_KEYS.forEach((k) => RESET.delete(k));
    refreshBar();
  }
  function liftsWidget(f, c) {
    const box = el('div', 'hd-lifts');
    let dl = $('set-ex');
    if (!dl) { dl = el('datalist'); dl.id = 'set-ex'; document.body.appendChild(dl); }
    dl.replaceChildren(...SET.options.exercises.map((x) => { const o = el('option'); o.value = x.title; o.label = `${x.workouts} workouts`; return o; }));
    function draw() {
      box.replaceChildren(...LIFTS.map((l, idx) => {
        const card = el('div', 'hd-lift'), top = el('div', 'hd-lift-top');
        const name = el('input', 'hd-in wide'); name.value = l.name; name.placeholder = 'Lift name'; name.setAttribute('aria-label', 'Lift name');
        name.addEventListener('input', () => { l.name = name.value; pushLifts(); });
        const goal = numInput({ min: 1, max: 1000, step: 2.5, label: `${l.name} e1RM goal` }, l.goal, (v) => { l.goal = v; pushLifts(); });
        goal.placeholder = 'no goal';
        const rm = el('button', 'hd-btn', 'Remove'); rm.type = 'button';
        rm.addEventListener('click', () => { LIFTS.splice(idx, 1); pushLifts(); draw(); });
        top.append(name, el('span', 'hd-unit', 'goal'), goal, el('span', 'hd-unit', 'kg e1RM'), rm);
        const chips = el('div', 'hd-xchips');
        l.titles.forEach((t, ti) => {
          const ch = el('span', 'hd-xchip', t); const x = el('button', null, '×'); x.type = 'button';
          x.setAttribute('aria-label', `Remove ${t}`);
          x.addEventListener('click', () => { l.titles.splice(ti, 1); pushLifts(); draw(); });
          ch.appendChild(x); chips.appendChild(ch);
        });
        const add = el('input', 'hd-in wide'); add.setAttribute('list', 'set-ex'); add.placeholder = 'Add Hevy exercise…';
        add.setAttribute('aria-label', `Add a Hevy exercise to ${l.name || 'this lift'}`);
        const take = () => { const t = add.value.trim(); if (t && !l.titles.includes(t)) { l.titles.push(t); pushLifts(); draw(); } else add.value = ''; };
        add.addEventListener('change', take);
        add.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); take(); } });
        chips.appendChild(add);
        if (!l.titles.length) chips.appendChild(el('span', 'hd-set-h', 'Add at least one exercise.'));
        card.append(top, chips); return card;
      }));
      const more = el('button', 'hd-btn', 'Add lift'); more.type = 'button';
      more.disabled = LIFTS.length >= 12;
      more.addEventListener('click', () => { LIFTS.push({ name: '', titles: [], goal: null }); draw(); box.querySelector('.hd-lift:last-of-type input').focus(); });
      box.appendChild(more);
    }
    liftsFromDraft(); draw();
    c.appendChild(box);
  }

  function fieldRow(f) {
    const keys = f.kind === 'lifts' ? LIFT_KEYS : [f.key];
    const row = el('div', 'hd-set-row'); row.dataset.keys = keys.join(',');
    const lab = el('div'); lab.appendChild(el('div', 'hd-set-l', f.label));
    if (f.help) lab.appendChild(el('p', 'hd-set-h', f.help));
    const c = el('div', 'hd-set-c'), v = DRAFT[f.key];
    if (f.kind === 'number') {
      const shown = f.blank && !v ? null : v;
      const i = numInput(f, shown, (x) => put(f.key, x == null && !f.blank ? SET.values[f.key] : x));
      if (f.key === 'goals.weight_kg' && SET.plan && SET.plan.target_weight_kg) i.placeholder = `plan: ${f1(SET.plan.target_weight_kg)}`;
      c.appendChild(i); if (f.unit) c.appendChild(el('span', 'hd-unit', f.unit));
    } else if (f.kind === 'pair') {
      const a = numInput(f, v[0], (x) => put(f.key, [x, DRAFT[f.key][1]]), `${f.label}, low`);
      const b = numInput(f, v[1], (x) => put(f.key, [DRAFT[f.key][0], x]), `${f.label}, high`);
      c.append(a, el('span', 'hd-unit', 'to'), b, el('span', 'hd-unit', f.unit));
    } else if (f.kind === 'select') {
      const s = el('select', 'hd-select'); s.setAttribute('aria-label', f.label);
      f.options.forEach(([a, b]) => { const o = el('option', null, b); o.value = a; s.appendChild(o); });
      s.value = v; s.addEventListener('change', () => put(f.key, s.value)); c.appendChild(s);
    } else if (f.kind === 'date') {
      const i = el('input', 'hd-in wide'); i.type = 'date'; i.value = v || ''; i.max = fIso(new Date());
      i.setAttribute('aria-label', f.label); i.addEventListener('change', () => put(f.key, i.value)); c.appendChild(i);
    } else if (f.kind === 'rate') rateWidget(f, c);
    else if (f.kind === 'muscles') musclesWidget(f, c);
    else if (f.kind === 'lifts') liftsWidget(f, c);
    const over = keys.filter((k) => SET.overridden.includes(k));
    if (over.length) {
      const o = el('div', 'hd-set-o');
      o.appendChild(el('span', null, `Saved in the app. config.toml has: ${fileText(f, SET.file[f.key])}.`));
      const b = el('button', null, 'Use file value'); b.type = 'button';
      b.addEventListener('click', () => {
        keys.forEach((k) => { DRAFT[k] = clone(SET.file[k]); RESET.add(k); });
        drawSettings(true);
      });
      o.appendChild(b); c.appendChild(o);
    }
    row.append(lab, c);
    return row;
  }

  function drawSettings(keepDraft) {
    if (!SET) return;
    if (!keepDraft) { DRAFT = clone(SET.values); RESET = new Set(); }
    const cards = SET.sections.map((s) => {
      const card = el('div', 'hd-card'); card.appendChild(el('h2', null, s.title));
      s.fields.filter((f) => f.kind !== 'hidden').forEach((f) => card.appendChild(fieldRow(f)));
      return card;
    });
    $('set-form').replaceChildren(...cards);
    refreshBar();
  }

  async function loadSettings() {
    if (SET && isDirty()) return;
    try {
      const r = await fetch('/api/settings');
      const body = await r.json();
      if (!r.ok) throw new Error(body.detail || `HTTP ${r.status}`);
      SET = body; drawSettings(false);
    } catch (e) { setMsg(`Could not load settings: ${e.message}`, 'b'); }
  }

  $('set-discard').addEventListener('click', () => { drawSettings(false); setMsg(''); });
  $('set-save').addEventListener('click', async () => {
    const btn = $('set-save');
    const set = {}; changedKeys().filter((k) => !RESET.has(k)).forEach((k) => { set[k] = DRAFT[k]; });
    btn.disabled = true; setMsg('Saving…');
    try {
      const r = await fetch('/api/settings', { method: 'PUT', headers: { 'X-Healthdash': '1', 'Content-Type': 'application/json' },
        body: JSON.stringify({ set, reset: [...RESET] }) });
      const body = await r.json();
      if (!r.ok) throw new Error(typeof body.detail === 'string' ? body.detail : `HTTP ${r.status}`);
      SET = body; drawSettings(false); setMsg('Saved. The dashboard now uses these values.', 'g');
      exForget(); CDATA = null; RDATA = null; KDATA = null; SDATA = null;
      load();
    } catch (e) { setMsg(`Not saved: ${e.message.replace(/^Not saved: /, '')}`, 'b'); } finally { btn.disabled = false; }
  });
  window.addEventListener('beforeunload', (e) => { if (isDirty()) { e.preventDefault(); e.returnValue = ''; } });

  let rt = null;
  window.addEventListener('resize', () => { clearTimeout(rt); rt = setTimeout(drawTab, 150); });
  route();
  load();
})();
