// SST810 Rig UI: status 4x a second, the sensor, commands, the plan, the test and its result.
'use strict';
const $ = (id) => document.getElementById(id);
let cfg = null;
let reportId = -1;

async function api(path, body, raw) {
  const opt = body === undefined ? {} : {
    method: 'POST',
    headers: {'Content-Type': raw ? 'text/csv' : 'application/json'},
    body: raw ? body : JSON.stringify(body),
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

function hms(s) {
  s = Math.max(0, Math.round(s));
  const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, x = s % 60;
  return (h ? h + ' h ' : '') + (h || m ? m + ' min ' : '') + x + ' s';
}

// ------------------------------------------------------------------ status
async function poll() {
  let j;
  try { j = await api('/api/status'); } catch (e) { j = null; }
  if (!j || !j.rig) {
    $('conn').textContent = 'UI server gone'; $('conn').className = 'badge bad';
    return;
  }
  $('ver').textContent = 'v' + j.version;
  paintSensor(j.sensor);
  paintFlow(j.flow, j.rig, j.sensor);
  if (j.flow.report_id !== reportId) {
    reportId = j.flow.report_id;
    if (reportId > 0) api('/api/flow/report').then((r) => { if (r && r.checks) showReport(r); });
    refreshLogs();
  }
  const s = j.rig;
  if (!s.connected) {
    $('conn').textContent = 'no PLC: ' + (s.error || ''); $('conn').className = 'badge bad';
    for (const k of ['on', 'link', 'drives', 'ready', 'enabled', 'homed', 'moving']) $('l_' + k).classList.remove('on');
    $('machine').textContent = '-';
    return;
  }
  $('conn').textContent = 'PLC ' + s.host + ' (' + s.rtt_ms + ' ms)'; $('conn').className = 'badge ok';
  for (const k of ['on', 'link', 'drives', 'ready', 'enabled', 'homed', 'moving']) $('l_' + k).classList.toggle('on', !!s[k]);
  $('machine').textContent = s.machine_text;
  $('pos').textContent = fmt(s.pos, 3);
  $('vel').textContent = fmt(s.vel_pos, 2);
  $('target').textContent = fmt(s.target, 3);
  let st = s.seq_text;
  if (s.seq >= 3 && s.err_text) st += ': ' + s.err_text;
  $('seq').textContent = st;
  let now = '-';
  if (s.seq === 1) {
    now = s.phase_text + ', ' + s.act_text;
    if (s.phase === 1) now += ' at angle ' + (s.step + 1);
    if (s.phase === 2) now += ', set ' + (s.step + 1) + (s.cycle ? ', cycle ' + s.cycle : '');
    if (s.act === 2 && s.left_s > 0) now += ', ' + s.left_s.toFixed(0) + ' s left';
  }
  $('now').textContent = now;
  $('prog').max = Math.max(1, s.nruns);
  $('prog').value = s.seq === 2 ? s.nruns : Math.max(0, s.run - (s.act === 2 || s.act === 3 ? 1 : 0));
  $('progTxt').textContent = s.nruns ? (s.run + ' / ' + s.nruns) : '';
  const running = s.seq === 1;
  $('savePlan').disabled = running;
  $('testSel').disabled = running; $('copyTest').disabled = running;
  $('delTest').disabled = running || !cfg || cfg.tests.length < 2;
  $('gotoBtn').disabled = running;
  $('logInfo').textContent = s.log ? s.log.file + ', ' + s.log.rows + ' rows' : '-';
}

// ------------------------------------------------------------------ sensor
function paintSensor(x) {
  const lamp = (id, on) => $(id).classList.toggle('on', !!on);
  lamp('s_open', x.connected);
  lamp('s_data', x.connected && x.age_s !== null && x.age_s < 0.5);
  lamp('s_rate', x.connected && x.hz >= 90);
  lamp('s_motion', x.connected && x.motion);
  const l = x.connected ? x.last : null;
  $('s_ax').textContent = l ? fmt(l.angle_x, 3) : '-';
  $('s_ay').textContent = l ? fmt(l.angle_y, 3) : '-';
  if (l && l.acc_x !== null) {
    $('s_acc').textContent = [l.acc_x, l.acc_y, l.acc_z].map((v) => fmt(v, 4)).join('  ');
    $('s_g').textContent = fmt(Math.hypot(l.acc_x, l.acc_y, l.acc_z), 4);
    $('s_gyro').textContent = [l.gyro_x, l.gyro_y, l.gyro_z].map((v) => fmt(v, 2)).join('  ');
  } else {
    $('s_acc').textContent = $('s_g').textContent = $('s_gyro').textContent = '-';
  }
  $('s_stream').textContent = x.connected ? x.hz.toFixed(1) + ' Hz, ' + x.frames + ' frames, largest gap ' +
    x.max_gap_ms + ' ms (5 s)' : '-';
  msg($('sMsg'), x.gate ? '' : x.gate_text, !!x.want && !x.gate && x.open_s > 3);
  $('sConnect').disabled = !!x.want;
  $('sDisconnect').disabled = !x.want;
  $('sPort').disabled = !!x.want;
  $('sLogInfo').textContent = x.log ? x.log.file + ', ' + x.log.rows + ' rows' : '-';
}

async function loadPorts() {
  const j = await api('/api/sensor/ports');
  const sel = $('sPort');
  const cur = sel.value || j.last;
  sel.innerHTML = '';
  const ports = j.ports || [];
  if (j.last && !ports.some((p) => p.port === j.last)) ports.unshift({port: j.last, text: 'last used'});
  for (const p of ports) {
    const o = document.createElement('option');
    o.value = p.port; o.textContent = p.port + ' ' + p.text;
    sel.appendChild(o);
  }
  if (!ports.length) { const o = document.createElement('option'); o.value = ''; o.textContent = 'no serial port found'; sel.appendChild(o); }
  if (cur) sel.value = cur;
}

// ------------------------------------------------------------------ the steps
const FLOW_TEXT = {idle: '', running: 'running', comparing: 'comparing', result: 'done', aborted: 'stopped'};

function paintFlow(f, rig, sen) {
  const set = (id, cls, text) => { $(id).className = 'step ' + cls; $(id).querySelector('span').textContent = text; };
  const st = f.state;
  const active = st === 'running' || st === 'comparing';
  set('st_sensor', f.sensor_ok ? 'done' : (active ? 'bad' : 'now'), f.sensor_why);
  set('st_rig', active ? 'done' : (f.rig_ok ? 'done' : (f.sensor_ok ? 'now' : 'wait')), active ? 'test running' : f.rig_why);
  const run = f.run;
  if (st === 'running') {
    set('st_test', 'now', rig.connected && rig.seq === 1 ? (rig.run + ' / ' + rig.nruns + ', ' + rig.act_text) : 'ending');
    set('st_data', 'now', (rig.log ? rig.log.rows : 0) + ' axis rows, ' + (sen.log ? sen.log.rows : 0) + ' sensor rows');
    set('st_cmp', 'wait', ''); set('st_res', 'wait', '');
  } else if (st === 'comparing') {
    set('st_test', 'done', 'done'); set('st_data', 'done', 'saved'); set('st_cmp', 'now', 'comparing'); set('st_res', 'wait', '');
  } else if (st === 'result') {
    set('st_test', 'done', 'done ' + run.started); set('st_data', 'done', run.stamp); set('st_cmp', 'done', 'done');
    set('st_res', run.ok ? 'done' : 'bad', run.ok ? 'PASS' : 'FAIL');
  } else if (st === 'aborted') {
    set('st_test', 'bad', run.why); set('st_data', 'wait', 'not compared'); set('st_cmp', 'wait', ''); set('st_res', 'bad', 'no result');
  } else {
    set('st_test', f.can_start ? 'now' : 'wait', cfg ? curTest().name : '');
    set('st_data', 'wait', ''); set('st_cmp', 'wait', ''); set('st_res', 'wait', '');
  }
  $('startBtn').disabled = !f.can_start;
  let why = '';
  if (!f.can_start && !active) why = !f.sensor_ok ? 'Sensor: ' + f.sensor_why : (!f.rig_ok ? 'Rig: ' + f.rig_why : '');
  msg($('startWhy'), why);
  let fm = '';
  if (st === 'running') fm = '"' + run.test + '" (' + run.stamp + ') running since ' + run.started + '.';
  else if (st === 'comparing') fm = 'Comparing ' + run.rig_log + ' with ' + run.sensor_log + ' ...';
  else if (st === 'aborted') fm = 'Test ' + run.stamp + ' stopped: ' + run.why + '. Its logs are kept; nothing was compared.';
  else if (st === 'result') fm = 'Test ' + run.stamp + ': ' + run.verdict;
  msg($('flowMsg'), fm, st === 'aborted');
  $('flowMsg').dataset.state = FLOW_TEXT[st] || '';
}

async function command(cmd, extra) {
  msg($('cmdMsg'), '...');
  const j = await api('/api/cmd', Object.assign({cmd}, extra || {}));
  msg($('cmdMsg'), j.ok ? '' : j.error, !j.ok);
  if (j.ok && cmd === 'start') refreshLogs();
  return j;
}

// ------------------------------------------------------------------ config and the tests
const CHECK_KEYS = ['hold_tol', 'noise_tol', 'drift_tol', 'settle_s', 'dyn_tol', 'amp_tol', 'gain_tol', 'rate_tol'];

function curTest() { return cfg.tests.find((t) => t.id === cfg.test) || cfg.tests[0]; }

function fillConfig(c) {
  cfg = c;
  $('host').value = c.plc_host; $('port').value = c.plc_port;
  const sel = $('testSel');
  sel.innerHTML = '';
  for (const t of c.tests) {
    const o = document.createElement('option');
    o.value = t.id; o.textContent = t.name + '  (about ' + hms(t.minutes * 60) + ')';
    sel.appendChild(o);
  }
  const t = curTest();
  sel.value = t.id;
  $('testAbout').textContent = t.about || '';
  $('t_name').value = t.name; $('t_about').value = t.about || '';
  $('planTime').textContent = hms(t.minutes * 60);
  $('logMode').value = t.log;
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
  const ck = Object.assign({}, c.check_defaults, t.check);
  for (const k of CHECK_KEYS) $('c_' + k).value = ck[k];
  $('c_accel_reject').checked = !!ck.accel_reject;
  $('delTest').disabled = c.tests.length < 2;
}

function holdHours() {
  const v = Number($('hold_s').value);
  $('hold_h').textContent = v >= 3600 ? '= ' + (v / 3600).toFixed(2) + ' h' : '';
}

// the test as edited on the screen
function readTest() {
  const num = (id) => { const v = Number($(id).value); if (!Number.isFinite(v)) throw new Error(id + ': not a number'); return v; };
  const angles = $('angles').value.split(/[,;\s]+/).filter((x) => x !== '').map(Number);
  if (angles.some((x) => !Number.isFinite(x))) throw new Error('hold angles: numbers separated by commas');
  const swings = [...$('swings').tBodies[0].rows].map((tr) => {
    const o = {on: tr.querySelector('input[type=checkbox]').checked};
    tr.querySelectorAll('input[data-k]').forEach((inp) => { o[inp.dataset.k] = Number(inp.value); });
    return o;
  });
  const t = curTest();
  const check = {accel_reject: $('c_accel_reject').checked};
  for (const k of CHECK_KEYS) check[k] = num('c_' + k);
  return {
    id: t.id, name: $('t_name').value.trim(), about: $('t_about').value.trim(), log: $('logMode').value, check,
    plan: {
      angles, swings, hold_s: num('hold_s'), move_v: num('move_v'), move_a: num('move_a'), limit: num('limit'),
      final_s: num('final_s'), do_holds: $('do_holds').checked, do_swings: $('do_swings').checked,
      do_return: $('do_return').checked, axis_id: t.plan.axis_id,
    },
  };
}

function cleanTests(list) { return list.map((t) => { const o = Object.assign({}, t); delete o.minutes; return o; }); }

async function saveTests(tests, test) {
  const j = await api('/api/config', {tests: cleanTests(tests), test});
  if (j.error) { msg($('planMsg'), j.error, true); return false; }
  fillConfig(j);
  return true;
}

// save the edited test (before Start and Go to, too)
async function savePlan() {
  let t;
  try { t = readTest(); } catch (e) { msg($('planMsg'), e.message, true); return false; }
  const tests = cfg.tests.map((x) => (x.id === t.id ? t : x));
  if (!(await saveTests(tests, t.id))) return false;
  msg($('planMsg'), 'saved');
  setTimeout(() => msg($('planMsg'), ''), 2000);
  return true;
}

async function selectTest(id) {
  const j = await api('/api/config', {test: id});
  if (j.error) { msg($('planMsg'), j.error, true); $('testSel').value = cfg.test; return; }
  fillConfig(j);
}

async function copyTest() {
  let t;
  try { t = readTest(); } catch (e) { msg($('planMsg'), e.message, true); return; }
  const name = prompt('Name of the new test', t.name + ' (copy)');
  if (!name) return;
  t.name = name.trim();
  t.id = t.name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') + '-' + Date.now().toString(36);
  if (await saveTests(cfg.tests.concat([t]), t.id)) msg($('planMsg'), 'copied');
}

async function deleteTest() {
  const t = curTest();
  if (!confirm('Delete the test "' + t.name + '"?\nIts logs and reports stay.')) return;
  const rest = cfg.tests.filter((x) => x.id !== t.id);
  await saveTests(rest, rest[0].id);
}

// ------------------------------------------------------------------ comparison
async function refreshLogs() {
  const j = await api('/api/logs');
  const sel = $('rigLog');
  const cur = sel.value;
  sel.innerHTML = '';
  for (const l of j.logs || []) {
    const o = document.createElement('option');
    o.value = l.name;
    o.textContent = l.name + '  (' + l.kb + ' kB' + (l.sensor ? ', sensor log' : ', NO sensor log') + (l.report ? ', compared' : '') + ')';
    o.dataset.sensor = l.sensor || '';
    sel.appendChild(o);
  }
  if (cur) sel.value = cur;
  sel.title = j.dir || '';
}

async function analyse() {
  const f = $('sensorFile').files[0];
  const opt = $('rigLog').selectedOptions[0];
  if (!opt) { msg($('cmpMsg'), 'no test yet', true); return; }
  const paired = opt.dataset.sensor;
  if (!f && !paired) { msg($('cmpMsg'), 'this test has no sensor log: choose one', true); return; }
  const name = f ? f.name : paired;
  msg($('cmpMsg'), 'comparing with ' + name + ' ...');
  $('analyseBtn').disabled = true;
  try {
    const q = '/api/analyse?rig=' + encodeURIComponent(opt.value) + '&sensor=' + encodeURIComponent(name);
    const j = f ? await api(q, f, true) : await api(q, '', true);
    if (j.error) { msg($('cmpMsg'), j.error, true); return; }
    msg($('cmpMsg'), '');
    showReport(j);
    refreshLogs();
  } finally {
    $('analyseBtn').disabled = false;
  }
}

function cell(tr, v, cls) {
  const td = document.createElement('td');
  td.textContent = v;
  if (cls) td.className = cls;
  tr.appendChild(td);
}

function showReport(r) {
  $('result').hidden = false;
  if ($('manual').open === false) $('result').scrollIntoView({behavior: 'smooth', block: 'start'});
  $('verdict').textContent = r.verdict;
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
  $('notes').innerHTML = '';
  for (const n of r.notes) { const li = document.createElement('li'); li.textContent = n; $('notes').appendChild(li); }
  $('info').textContent = Object.entries(r.info).map(([k, v]) => k.padEnd(24) + ' ' + v).join('\n');
  $('saved').textContent = r.saved || '';
  if (r.plot) {
    chart($('plotAngle'), r.plot.t, [
      {y: r.plot.axis, color: '#1d2733', label: 'axis (deg)'},
      {y: r.plot.sensor, color: '#2a7dd1', label: 'sensor (deg)'},
    ], {y: r.plot.err, color: '#c0392b', label: 'error (deg, right scale)'});
    chart($('plotRate'), r.plot.t, [
      {y: r.plot.vel, color: '#1d2733', label: 'axis speed (deg/s)'},
      {y: r.plot.gyro, color: '#2a7dd1', label: 'gyro (deg/s)'},
    ]);
  }
}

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
  g.strokeStyle = '#e1e6ea'; g.fillStyle = '#607080';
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
  const legend = (l) => { g.fillStyle = l.color; g.fillRect(lx, 6, 12, 3); g.fillStyle = '#1d2733'; g.fillText(l.label, lx + 16, 12); lx += g.measureText(l.label).width + 32; };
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

// ------------------------------------------------------------------ wiring
document.querySelectorAll('button[data-cmd]').forEach((b) => b.addEventListener('click', () => command(b.dataset.cmd)));
$('gotoBtn').addEventListener('click', async () => {
  if (!(await savePlan())) return;
  command('goto', {target: Number($('gotoTgt').value)});
});
$('startBtn').addEventListener('click', async () => {
  if (!(await savePlan())) return;
  if (!confirm('Start "' + curTest().name + '"?\n\nThe axis moves through its plan for about ' +
    $('planTime').textContent + '.\nThe sensor and the axis are logged; the comparison runs at the end.')) return;
  msg($('startWhy'), 'starting ...');
  const j = await api('/api/test/start', {});
  msg($('startWhy'), j.ok ? '' : j.error, !j.ok);
  refreshLogs();
});
$('sPorts').addEventListener('click', loadPorts);
$('sConnect').addEventListener('click', async () => {
  const j = await api('/api/sensor/connect', {port: $('sPort').value});
  msg($('sMsg'), j.ok ? 'opening ...' : j.error, !j.ok);
});
$('sDisconnect').addEventListener('click', async () => {
  const j = await api('/api/sensor/disconnect', {});
  msg($('sMsg'), j.ok ? '' : j.error, !j.ok);
});
$('savePlan').addEventListener('click', savePlan);
$('saveHost').addEventListener('click', async () => {
  const j = await api('/api/config', {plc_host: $('host').value.trim(), plc_port: Number($('port').value)});
  if (!j.error) fillConfig(j);
});
$('testSel').addEventListener('change', () => selectTest($('testSel').value));
$('copyTest').addEventListener('click', copyTest);
$('delTest').addEventListener('click', deleteTest);
$('hold_s').addEventListener('input', holdHours);
$('refreshLogs').addEventListener('click', refreshLogs);
$('analyseBtn').addEventListener('click', analyse);

(async () => {
  fillConfig(await api('/api/config'));
  loadPorts();
  refreshLogs();
  poll();
  setInterval(poll, 250);
})();
