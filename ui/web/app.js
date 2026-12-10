// SST810 Rig: one Start, the rest by itself. Status 4x a second: the live values, what the rig
// does, the live test, the result. Settings and the test editor are folded away at the bottom.
'use strict';
const $ = (id) => document.getElementById(id);
let cfg = null;
let reportId = -1;
let flow = null;

async function api(path, body) {
  const opt = body === undefined ? {} : {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
  };
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({error: 'HTTP ' + r.status}));
  if (!r.ok && !j.error) j.error = 'HTTP ' + r.status;
  return j;
}

function msg(el, text, err) {
  el.textContent = text || '';
  el.classList.toggle('err', !!err);
}

function fmt(v, n) { return (v === null || v === undefined || Number.isNaN(v)) ? '-' : Number(v).toFixed(n); }
function sfmt(v, n) { return (v === null || v === undefined) ? '-' : (v >= 0 ? '+' : '') + Number(v).toFixed(n); }

function hms(s) {
  s = Math.max(0, Math.round(s));
  const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, x = s % 60;
  return (h ? h + ' h ' : '') + (h || m ? m + ' min ' : '') + (h ? '' : x + ' s');
}

function lamp(id, state, title) {
  const el = $(id);
  el.className = 'lamp ' + (state === true ? 'on' : state === false ? 'bad' : '');
  el.title = title || '';
}

// ------------------------------------------------------------------ status
async function poll() {
  let j;
  try { j = await api('/api/status'); } catch (e) { j = null; }
  if (!j || !j.rig) {
    lamp('l_plc', false, 'the rig program on this PC is not running');
    $('doing').textContent = 'The SST810 Rig program stopped: start it again from its shortcut.';
    return;
  }
  $('ver').textContent = 'v' + j.version;
  const rig = j.rig, sen = j.sensor;
  flow = j.flow;
  lamp('l_plc', rig.connected ? (rig.plc_old ? null : true) : false, rig.connected ?
    'PLC ' + rig.host + (rig.plc_old ? ': its program is older than this screen, upload roboplc/ again' : '') :
    'no PLC: ' + (rig.error || ''));
  lamp('l_sensor', sen.gate ? true : (sen.connected ? null : false),
    sen.gate ? sen.want + ', ' + sen.hz.toFixed(0) + ' Hz' : (flow.sensor_note || sen.gate_text));
  lamp('l_rig', rig.connected ? (rig.enabled ? true : null) : false,
    rig.connected ? (rig.enabled ? 'enabled' : rig.machine_text) : '');
  $('l_sensor').textContent = sen.gate ? 'Sensor ' + sen.hz.toFixed(0) + ' Hz' : 'Sensor';
  $('l_rig').textContent = rig.connected && rig.enabled ? 'Axis enabled' : 'Axis';
  paintLive(rig, sen, flow);
  paintFlow(flow, rig);
  if (flow.report_id !== reportId) {
    reportId = flow.report_id;
    if (reportId > 0) api('/api/flow/report').then((r) => { if (r && r.checks) showReport(r); });
  }
}

function paintLive(rig, sen, f) {
  const l = f.live;
  $('v_axis').textContent = rig.connected ? fmt(rig.pos, 3) : '-';
  $('v_sensor').textContent = l ? fmt(l.sensor, 3) : (sen.last ? fmt(sen.last.angle_x, 3) : '-');
  $('v_which').textContent = l ? '(' + l.which + ')' : '';
  $('v_diff').textContent = l ? sfmt(l.diff, 3) : '-';
  let note = '';
  if (!sen.gate) note = 'Sensor: ' + (f.sensor_note || sen.gate_text);
  else if (sen.last) note = 'Other angle ' + fmt(l && l.which.endsWith('X') ? sen.last.angle_y : sen.last.angle_x, 3) +
    ' deg, sensor ' + sen.hz.toFixed(0) + ' Hz.';
  if (sen.connected) note += ' Corrupt sensor frames: ' + (sen.garbled || 0) + '.';
  if (rig.connected && rig.smp_taken !== undefined) note += ' Axis samples (10 ms): ' + rig.smp_taken + ', missed ' + rig.smp_missed + '.';
  if (!rig.connected) note = 'PLC: ' + (rig.error || 'not connected') + (note ? '. ' + note : '');
  $('liveNote').textContent = note;
}

const BUSY = ['preparing', 'running', 'comparing'];

function paintFlow(f, rig) {
  const busy = BUSY.includes(f.state);
  $('startBtn').disabled = !f.can_start;
  $('allBtn').disabled = !f.can_start || !(cfg && cfg.all && cfg.all.tests.length);
  $('startBtn').title = f.can_start ? '' : f.why_not;
  $('testSel').disabled = busy;
  let doing = '';
  if (busy) {
    doing = (f.set ? 'Test ' + f.set.index + ' of ' + f.set.total + ': ' : '') + (f.step || f.state);
  } else if (f.state === 'done' && !f.error) {
    doing = 'Finished.' + (f.results.length > 1 ? ' ' + f.results.filter((r) => r.ok).length + ' of ' +
      f.results.length + ' passed.' : '');
  } else if (!f.can_start) {
    doing = f.why_not;
  } else {
    doing = 'Ready. Choose a test and press Start: the rig switches on, enables the axis and runs it by itself.';
  }
  $('doing').textContent = doing;
  $('errBox').hidden = !f.error;
  $('errBox').textContent = f.error ? 'Stopped: ' + f.error : '';
  // progress of the running test
  const running = f.state === 'running' && rig.connected && rig.seq === 1;
  $('progRow').hidden = !running;
  if (running) {
    $('prog').max = Math.max(1, rig.nruns);
    $('prog').value = Math.max(0, rig.run - (rig.act === 2 || rig.act === 3 ? 1 : 0));
    let t = 'part ' + rig.run + ' of ' + rig.nruns;
    const run = f.run;
    if (run && run.minutes) t += ', about ' + hms(run.minutes * 60) + ' in all, started ' + run.started;
    $('progTxt').textContent = t;
  }
  // the results of this Start
  const tb = $('results').tBodies[0];
  tb.innerHTML = '';
  for (const r of f.results) {
    const tr = document.createElement('tr');
    cell(tr, r.test); cell(tr, r.stamp, 'muted');
    cell(tr, r.ok === true ? 'PASS' : r.ok === false ? 'FAIL' : 'stopped', r.ok === true ? 'pass' : 'fail');
    cell(tr, r.verdict, 'left');
    tb.appendChild(tr);
  }
  $('results').hidden = !f.results.length;
  paintLiveTest(f.live_test, busy);
  paintEvents(f.events || []);
}

let lastEvents = '';
function paintEvents(ev) {
  const key = ev.length ? ev[0].t + ev[0].text + ev.length : '';
  if (key === lastEvents) return;
  lastEvents = key;
  const ul = $('events');
  ul.innerHTML = '';
  if (!ev.length) { const li = document.createElement('li'); li.className = 'muted'; li.textContent = 'nothing yet'; ul.appendChild(li); }
  for (const e of ev) {
    const li = document.createElement('li');
    li.className = 'ev-' + e.kind;
    const t = document.createElement('span'); t.className = 'ev-t'; t.textContent = e.t;
    li.appendChild(t); li.appendChild(document.createTextNode(e.text));
    ul.appendChild(li);
  }
}

function paintLiveTest(lt, busy) {
  $('liveTest').hidden = !lt;
  if (!lt) return;
  $('liveZero').textContent = sfmt(lt.zero, 3);
  const tb = $('liveTbl').tBodies[0];
  tb.innerHTML = '';
  for (const r of lt.rows) {
    const tr = document.createElement('tr');
    cell(tr, r.run);
    cell(tr, r.kind === 'hold' ? 'hold at ' + fmt(r.target, 1) + ' deg' : 'swing set (largest)');
    cell(tr, sfmt(r.eps, 4)); cell(tr, fmt(r.sd, 4)); cell(tr, r.limit === undefined ? '' : '±' + r.limit);
    if (r.ok === null || r.ok === undefined) cell(tr, r.kind === 'swing' ? 'judged at the end' : '', 'muted');
    else cell(tr, r.ok ? 'ok' : 'over', r.ok ? 'pass' : 'fail');
    tb.appendChild(tr);
  }
  if (lt.trace && lt.trace.t.length > 1) liveFig.draw(lt.trace);
}

// ------------------------------------------------------------------ start / stop
function chosen() {
  const id = $('testSel').value;
  const t = cfg.tests.find((x) => x.id === id);
  return t ? {id, name: t.name, minutes: t.minutes, about: t.about || ''} : null;
}

$('startBtn').addEventListener('click', async () => {
  const c = chosen();
  if (!c) return;
  if (!confirm('Start "' + c.name + '"? About ' + hms(c.minutes * 60) + '.\n\nThe rig switches on and ' +
    'enables the axis by itself, then the axis moves through the test. Keep clear of the arm.')) return;
  $('startBtn').disabled = true;
  const j = await api('/api/test/start', {id: c.id});
  if (!j.ok) { $('errBox').hidden = false; $('errBox').textContent = j.error; }
});

$('allBtn').addEventListener('click', async () => {
  const a = cfg.all;
  if (!a || !a.tests.length) return;
  const names = a.tests.map((id, i) => {
    const t = cfg.tests.find((x) => x.id === id);
    return (i + 1) + '. ' + t.name + ' (about ' + hms(t.minutes * 60) + ')';
  });
  if (!confirm('Run all tests, the shortest first? About ' + hms(a.minutes * 60) + ' in all:\n\n' +
    names.join('\n') + '\n\nThe rig switches on and enables the axis by itself, then runs them one after ' +
    'the other. Stop ends the run; the finished tests keep their results. Keep clear of the arm.')) return;
  $('allBtn').disabled = true; $('startBtn').disabled = true;
  const j = await api('/api/test/start', {id: 'all'});
  if (!j.ok) { $('errBox').hidden = false; $('errBox').textContent = j.error; }
});

$('stopBtn').addEventListener('click', async () => {
  const j = await api('/api/test/stop', {});
  if (j && j.error) { $('errBox').hidden = false; $('errBox').textContent = j.error; }
});

$('testSel').addEventListener('change', () => {
  const c = chosen();
  $('testAbout').textContent = c ? c.about + ' About ' + hms(c.minutes * 60) + '.' : '';
  api('/api/config', {test: $('testSel').value});
});

// ------------------------------------------------------------------ config and the test editor
const CHECK_KEYS = ['hold_tol', 'noise_tol', 'drift_tol', 'settle_s', 'dyn_tol', 'amp_tol', 'gain_tol', 'rate_tol',
  'int_tol', 'int_abs', 'lag_tol_ms', 'lever_m', 'lever_tol'];
let editId = null;

function fillConfig(c) {
  cfg = c;
  $('host').value = c.plc_host; $('port').value = c.plc_port;
  const sel = $('testSel');
  sel.innerHTML = '';
  const group = (label) => { const g = document.createElement('optgroup'); g.label = label; sel.appendChild(g); return g; };
  const add = (g, id, text) => { const o = document.createElement('option'); o.value = id; o.textContent = text; g.appendChild(o); };
  const gt = group('One test');
  for (const t of c.tests) add(gt, t.id, t.name + '  (about ' + hms(t.minutes * 60) + ')');
  $('allBtn').title = c.all && c.all.tests.length ? 'Runs ' + c.all.tests.length + ' tests, the shortest first, about ' +
    hms(c.all.minutes * 60) + ' in all' : 'no test is part of Run all tests';
  sel.value = c.test;
  if (!sel.value) sel.value = c.tests[0].id;
  const ch = chosen();
  $('testAbout').textContent = ch ? ch.about + ' About ' + hms(ch.minutes * 60) + '.' : '';
  // the editor
  const es = $('editSel');
  es.innerHTML = '';
  for (const t of c.tests) { const o = document.createElement('option'); o.value = t.id; o.textContent = t.name; es.appendChild(o); }
  if (!editId || !c.tests.some((t) => t.id === editId)) editId = c.tests.some((t) => t.id === c.test) ? c.test : c.tests[0].id;
  es.value = editId;
  fillEditor(c.tests.find((t) => t.id === editId));
  $('delTest').disabled = c.tests.length < 2;
}

function fillEditor(t) {
  $('t_name').value = t.name; $('t_about').value = t.about || '';
  $('planTime').textContent = hms(t.minutes * 60);
  $('logMode').value = t.log;
  $('t_in_all').checked = t.in_all !== false;
  const p = t.plan;
  $('angles').value = p.angles.join(', ');
  $('hold_s').value = p.hold_s; $('move_v').value = p.move_v; $('move_a').value = p.move_a;
  $('limit').value = p.limit; $('final_s').value = p.final_s;
  $('do_holds').checked = p.do_holds; $('do_swings').checked = p.do_swings; $('do_return').checked = p.do_return;
  holdHours();
  const tb = $('swings').tBodies[0];
  tb.innerHTML = '';
  p.swings.forEach((s, i) => {
    const tr = document.createElement('tr');
    tr.innerHTML = `<td><input type="checkbox" ${s.on ? 'checked' : ''}> ${i + 1}</td>` +
      ['a', 'v', 'acc', 'n'].map((k) => `<td><input data-k="${k}" value="${s[k]}"></td>`).join('');
    tb.appendChild(tr);
  });
  const ck = Object.assign({}, cfg.check_defaults, t.check);
  for (const k of CHECK_KEYS) $('c_' + k).value = ck[k];
  $('c_accel_reject').checked = !!ck.accel_reject;
}

function holdHours() {
  const v = Number($('hold_s').value);
  $('hold_h').textContent = v >= 3600 ? '= ' + (v / 3600).toFixed(2) + ' h' : '';
}

function readTest() {
  const num = (id) => { const v = Number($(id).value); if (!Number.isFinite(v)) throw new Error(id + ': not a number'); return v; };
  const angles = $('angles').value.split(/[,;\s]+/).filter((x) => x !== '').map(Number);
  if (angles.some((x) => !Number.isFinite(x))) throw new Error('hold angles: numbers separated by commas');
  const swings = [...$('swings').tBodies[0].rows].map((tr) => {
    const o = {on: tr.querySelector('input[type=checkbox]').checked};
    tr.querySelectorAll('input[data-k]').forEach((inp) => { o[inp.dataset.k] = Number(inp.value); });
    return o;
  });
  const t = cfg.tests.find((x) => x.id === editId);
  const check = {accel_reject: $('c_accel_reject').checked};
  for (const k of CHECK_KEYS) check[k] = num('c_' + k);
  return {
    id: t.id, name: $('t_name').value.trim(), about: $('t_about').value.trim(), log: $('logMode').value, check,
    in_all: $('t_in_all').checked,
    plan: {
      angles, swings, hold_s: num('hold_s'), move_v: num('move_v'), move_a: num('move_a'), limit: num('limit'),
      final_s: num('final_s'), do_holds: $('do_holds').checked, do_swings: $('do_swings').checked,
      do_return: $('do_return').checked, axis_id: t.plan.axis_id,
    },
  };
}

function cleanTests(list) { return list.map((t) => { const o = Object.assign({}, t); delete o.minutes; return o; }); }

async function saveTests(tests) {
  const j = await api('/api/config', {tests: cleanTests(tests)});
  if (j.error) { msg($('planMsg'), j.error, true); return false; }
  fillConfig(await api('/api/config'));
  return true;
}

$('savePlan').addEventListener('click', async () => {
  let t;
  try { t = readTest(); } catch (e) { msg($('planMsg'), e.message, true); return; }
  if (await saveTests(cfg.tests.map((x) => (x.id === t.id ? t : x)))) {
    msg($('planMsg'), 'saved'); setTimeout(() => msg($('planMsg'), ''), 2000);
  }
});
$('editSel').addEventListener('change', () => { editId = $('editSel').value; fillEditor(cfg.tests.find((t) => t.id === editId)); });
$('copyTest').addEventListener('click', async () => {
  let t;
  try { t = readTest(); } catch (e) { msg($('planMsg'), e.message, true); return; }
  const name = prompt('Name of the new test', t.name + ' (copy)');
  if (!name) return;
  t.name = name.trim();
  t.id = t.name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') + '-' + Date.now().toString(36);
  editId = t.id;
  if (await saveTests(cfg.tests.concat([t]))) msg($('planMsg'), 'copied');
});
$('delTest').addEventListener('click', async () => {
  const t = cfg.tests.find((x) => x.id === editId);
  if (!confirm('Delete the test "' + t.name + '"?\nIts logs and reports stay.')) return;
  editId = null;
  await saveTests(cfg.tests.filter((x) => x.id !== t.id));
});
$('hold_s').addEventListener('input', holdHours);
$('saveHost').addEventListener('click', async () => {
  const j = await api('/api/config', {plc_host: $('host').value.trim(), plc_port: Number($('port').value)});
  if (!j.error) fillConfig(await api('/api/config'));
});

// ------------------------------------------------------------------ the result
function cell(tr, v, cls) {
  const td = document.createElement('td');
  td.textContent = v;
  if (cls) td.className = cls;
  tr.appendChild(td);
}

function showReport(r) {
  $('resCard').hidden = false;
  $('verdict').textContent = (r.test ? r.test + ': ' : '') + r.verdict;
  $('verdict').className = r.ok ? 'pass' : 'fail';
  const cb = $('checks').tBodies[0]; cb.innerHTML = '';
  for (const c of r.checks) {
    const tr = document.createElement('tr');
    tr.title = c.why || '';
    cell(tr, c.name); cell(tr, c.result ? 'PASS' : 'FAIL', c.result ? 'pass' : 'fail'); cell(tr, c.value); cell(tr, c.limit);
    cb.appendChild(tr);
  }
  const hb = $('holds').tBodies[0]; hb.innerHTML = '';
  for (const h of r.holds) {
    const tr = document.createElement('tr');
    cell(tr, h.run); cell(tr, fmt(h.target, 2)); cell(tr, fmt(h.axis, 3)); cell(tr, fmt(h.sensor, 3));
    cell(tr, fmt(h.err, 3)); cell(tr, fmt(h.noise, 4)); cell(tr, fmt(h.drift, 4)); cell(tr, fmt(h.g, 3));
    cell(tr, fmt(h.gyro_rest, 3)); cell(tr, h.pass ? 'PASS' : 'FAIL', h.pass ? 'pass' : 'fail');
    hb.appendChild(tr);
  }
  const sb = $('swingRes').tBodies[0]; sb.innerHTML = '';
  for (const s of r.swings) {
    const tr = document.createElement('tr');
    cell(tr, s.run); cell(tr, fmt(s.amp, 1)); cell(tr, fmt(s.vmax, 1)); cell(tr, fmt(s.p99, 3)); cell(tr, fmt(s.max, 3));
    cell(tr, fmt(s.gain, 4)); cell(tr, fmt(s.cross_p99, 3)); cell(tr, fmt(s.drift, 3));
    cell(tr, fmt(s.rate_p99, 2)); cell(tr, fmt(s.acc_tilt_p99, 3));
    if (s.pass === null) cell(tr, 'not judged (fast)', 'muted'); else cell(tr, s.pass ? 'PASS' : 'FAIL', s.pass ? 'pass' : 'fail');
    sb.appendChild(tr);
  }
  const lh = r.long_holds || [];
  $('longBox').hidden = !lh.length;
  const lb = $('longRes').tBodies[0]; lb.innerHTML = '';
  for (const x of lh) {
    const tr = document.createElement('tr');
    cell(tr, fmt(x.target, 1)); cell(tr, fmt(x.hours, 1)); cell(tr, fmt(x.first, 4)); cell(tr, fmt(x.last, 4));
    cell(tr, fmt(x.range, 4)); cell(tr, x.means.map((m) => fmt(m, 3)).join('  '));
    lb.appendChild(tr);
  }
  const mb = $('measured').tBodies[0]; mb.innerHTML = '';
  for (const m of r.measured || []) {
    const tr = document.createElement('tr');
    cell(tr, m.name); cell(tr, m.value); cell(tr, m.why);
    mb.appendChild(tr);
  }
  $('measuredBox').hidden = !(r.measured || []).length;
  const fol = r.follow || [];
  $('followBox').hidden = !fol.length;
  const fb = $('followRes').tBodies[0]; fb.innerHTML = '';
  for (const g of fol) {
    const tr = document.createElement('tr');
    cell(tr, g.kind + (g.run ? ' ' + g.run : '')); cell(tr, fmt(g.vmax, 1)); cell(tr, fmt(g.amax, 0));
    cell(tr, sfmt(g.ferr, 4)); cell(tr, g.ends || ''); cell(tr, g.ends ? fmt(g.overshoot, 4) : '');
    cell(tr, g.settle_ms === null ? '' : fmt(g.settle_ms, 0)); cell(tr, g.ends ? g.unsettled : '', g.unsettled ? 'fail' : '');
    cell(tr, g.rest_ms === null ? '' : fmt(g.rest_ms, 0));
    fb.appendChild(tr);
  }
  $('notes').innerHTML = '';
  for (const n of r.notes) { const li = document.createElement('li'); li.textContent = n; $('notes').appendChild(li); }
  $('info').textContent = Object.entries(r.info).map(([k, v]) => k.padEnd(24) + ' ' + v).join('\n');
  $('saved').textContent = r.saved || '';
  if (r.plot) resFig.draw(Object.assign({}, r.plot, {diff: r.plot.err}));
}

// ------------------------------------------------------------------ the figure: position, speed, acceleration
// Four panes. Pos / Vel / Acc: the axis (encoder), the sensor, the drive's command, and the
// sensor - axis difference (right scale). Follow: the following error, command - axis. The buttons
// pick a pane; each curve can be switched on or off. One choice for the live figure and the
// result's, kept in this browser. The command is off at first: tick it to see whether the drive
// follows (stops where the command stops, without overshoot or ringing).
const C_AXIS = '#e6edf3', C_SENSOR = '#4aa3ff', C_DIFF = '#ff6b5b', C_CMD = '#f2c94c';
const PANES = [
  {id: 'pos', name: 'Pos', unit: 'deg', keys: [['axis', 'axis', C_AXIS], ['sensor', 'sensor', C_SENSOR],
    ['cmd', 'command', C_CMD], ['diff', 'difference', C_DIFF, 'right']]},
  {id: 'vel', name: 'Vel', unit: 'deg/s', keys: [['vel', 'axis', C_AXIS], ['gyro', 'sensor (gyro)', C_SENSOR],
    ['cvel', 'command', C_CMD], ['dvel', 'difference', C_DIFF, 'right']]},
  {id: 'acc', name: 'Acc', unit: 'deg/s\u00b2', keys: [['acc', 'axis', C_AXIS], ['sacc', 'sensor', C_SENSOR],
    ['cacc', 'command', C_CMD], ['dacc', 'difference', C_DIFF, 'right']]},
  {id: 'fol', name: 'Follow', unit: 'deg', keys: [['ferr', 'following error (command \u2212 axis)', C_CMD]]},
];
const OFF_FIRST = ['cmd', 'cvel', 'cacc', 'ferr'];
let show = (() => {
  let v = null;
  try { v = JSON.parse(localStorage.getItem('rigShow')); } catch (e) { /* default */ }
  const o = v && typeof v === 'object' ? v : {};
  PANES.forEach((p) => p.keys.forEach(([k]) => { if (!(k in o)) o[k] = !OFF_FIRST.includes(k); }));
  return o;
})();
const figures = [];

function setShow(fn) {
  PANES.forEach((p) => p.keys.forEach(([k]) => { show[k] = fn(p, k); }));
  localStorage.setItem('rigShow', JSON.stringify(show));
  figures.forEach((f) => f.redraw());
}

function makeFigure(el) {
  const bar = document.createElement('div');
  bar.className = 'figbar';
  const btn = (text, fn) => { const b = document.createElement('button'); b.textContent = text; b.onclick = fn; bar.appendChild(b); };
  PANES.forEach((p) => btn(p.name, () => setShow((q) => q.id === p.id)));
  btn('All', () => setShow(() => true));
  const boxes = {};
  PANES.forEach((p) => {
    const g = document.createElement('span');
    g.className = 'figgroup';
    g.appendChild(document.createTextNode(p.name + ':'));
    p.keys.forEach(([k, label, color]) => {
      const l = document.createElement('label');
      const c = document.createElement('input');
      c.type = 'checkbox';
      c.onchange = () => { show[k] = c.checked; localStorage.setItem('rigShow', JSON.stringify(show)); figures.forEach((f) => f.redraw()); };
      boxes[k] = c;
      const sw = document.createElement('i'); sw.style.background = color;
      l.appendChild(c); l.appendChild(sw); l.appendChild(document.createTextNode(label));
      g.appendChild(l);
    });
    bar.appendChild(g);
  });
  el.appendChild(bar);
  const cvs = {};
  PANES.forEach((p) => {
    const c = document.createElement('canvas'); c.width = 1100; c.height = 200; el.appendChild(c); cvs[p.id] = c;
  });
  const note = document.createElement('p'); note.className = 'hint'; el.appendChild(note);
  let data = null;
  const f = {
    draw(d) { data = d; f.redraw(); },
    redraw() {
      PANES.forEach((p) => p.keys.forEach(([k]) => { boxes[k].checked = !!show[k]; }));
      if (!data) return;
      PANES.forEach((p) => {
        const on = p.keys.some(([k]) => show[k] && data[k]);
        cvs[p.id].hidden = !on;
        if (!on) return;
        const left = [];
        let right = null;
        for (const [k, label, color, side] of p.keys) {
          if (!show[k] || !data[k]) continue;
          const l = {y: data[k], color, label: label + ' (' + p.unit + (side ? ', right scale)' : ')')};
          if (side) right = l; else left.push(l);
        }
        chart(cvs[p.id], data.t, left, right);
      });
      note.textContent = data.sacc_from ? 'Sensor acceleration: ' + data.sacc_from + '.' : '';
    },
  };
  figures.push(f);
  f.redraw();
  return f;
}
const liveFig = makeFigure($('liveFig'));
const resFig = makeFigure($('resFig'));

// a small line chart: lines on the left scale, an optional one on the right scale
function chart(cv, xs, lines, right) {
  const g = cv.getContext('2d');
  const W = cv.width, H = cv.height, L = 50, R = right ? 55 : 10, T = 22, B = 22;
  g.clearRect(0, 0, W, H);
  g.font = '11px Segoe UI, sans-serif';
  const range = (arrs) => {
    let lo = Infinity, hi = -Infinity;
    for (const a of arrs) for (const v of a) if (v !== null) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
    if (!Number.isFinite(lo)) { lo = -1; hi = 1; }
    if (hi - lo < 1e-6) { lo -= 0.5; hi += 0.5; }
    const p = (hi - lo) * 0.05;
    return [lo - p, hi + p];
  };
  const x0 = xs[0], x1 = xs[xs.length - 1] || 1;
  const X = (x) => L + (x - x0) / (x1 - x0 || 1) * (W - L - R);
  const [lo, hi] = range(lines.map((l) => l.y));
  const Y = (v) => T + (hi - v) / (hi - lo) * (H - T - B);
  g.strokeStyle = '#26303b'; g.fillStyle = '#8b9bab';
  for (let i = 0; i <= 4; i++) {
    const v = lo + (hi - lo) * i / 4, y = Y(v);
    g.beginPath(); g.moveTo(L, y); g.lineTo(W - R, y); g.stroke();
    g.fillText(v.toFixed(2), 4, y + 4);
  }
  g.fillText('time (s)', W / 2, H - 6);
  const draw = (arr, color, Yf) => {
    g.strokeStyle = color; g.lineWidth = 1.2; g.beginPath();
    let pen = false;
    arr.forEach((v, i) => {
      if (v === null) { pen = false; return; }
      if (pen) g.lineTo(X(xs[i]), Yf(v)); else g.moveTo(X(xs[i]), Yf(v));
      pen = true;
    });
    g.stroke();
  };
  for (const l of lines) draw(l.y, l.color, Y);
  let lx = L;
  const legend = (l) => { g.fillStyle = l.color; g.fillRect(lx, 6, 12, 3); g.fillStyle = '#c9d4de'; g.fillText(l.label, lx + 16, 12); lx += g.measureText(l.label).width + 32; };
  lines.forEach(legend);
  if (right) {
    const [rl, rh] = range([right.y]);
    const Y2 = (v) => T + (rh - v) / (rh - rl) * (H - T - B);
    draw(right.y, right.color, Y2);
    g.fillStyle = right.color;
    for (let i = 0; i <= 4; i++) { const v = rl + (rh - rl) * i / 4; g.fillText(v.toFixed(3), W - R + 4, Y2(v) + 4); }
    legend(right);
  }
}

// ------------------------------------------------------------------ start-up
(async () => {
  fillConfig(await api('/api/config'));
  api('/api/logs').then((j) => { $('dataDir').textContent = j.dir || ''; });
  poll();
  setInterval(poll, 250);
})();
