/*  – mobile single-page app (vanilla JS, talks to the REST API) */
const $ = (s, r = document) => r.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const peso = n => '₱' + Number(n || 0).toLocaleString();
const iso = d => new Date(d.getTime() - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10);
const todayISO = () => iso(new Date());
const addDays = (s, n) => { const d = new Date(s + 'T00:00'); d.setDate(d.getDate() + n); return iso(d); };
const fd = s => new Date(s + 'T00:00').toLocaleDateString('en-PH', { month: 'short', day: 'numeric' });
const dayCount = (a, b) => Math.round((new Date(b) - new Date(a)) / 864e5) + 1;
const label = s => String(s || '').replace(/_/g, ' ').replace(/^./, c => c.toUpperCase());

const S = {
  token: localStorage.getItem('token'), user: JSON.parse(localStorage.getItem('user') || 'null'),
  range: { start: addDays(todayISO(), 1), end: addDays(todayISO(), 3), type: 'with_driver' }, carType: '', uploads: {}, timer: null,
};

/* ---------- API ---------- */
async function api(path, { method = 'GET', body } = {}) {
  let res;
  try {
    res = await fetch('/api' + path, { method, headers: { 'Content-Type': 'application/json', ...(S.token ? { Authorization: 'Bearer ' + S.token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  } catch { throw new Error('No internet connection. Please try again.'); }
  let data = null; try { data = await res.json(); } catch { }
  if (!res.ok) {
    if (res.status === 401 && S.token) logout(true);
    throw new Error(data?.error?.message || 'Something went wrong (' + res.status + ')');
  }
  return data;
}
async function fileBlobUrl(path) {
  const r = await fetch('/api' + path, { headers: { Authorization: 'Bearer ' + S.token } });
  if (!r.ok) throw new Error('File not available');
  return URL.createObjectURL(await r.blob());
}
function toast(msg, bad) { const t = $('#toast'); t.textContent = msg; t.className = 'show' + (bad ? ' bad' : ''); clearTimeout(toast.t); toast.t = setTimeout(() => t.className = '', 2800); }
function logout(expired) { S.token = null; S.user = null; localStorage.clear(); if (expired) toast('Session expired. Please log in.', true); location.hash = '#/login'; }

/* ---------- drawing helpers ---------- */
const ICONS = {
  home: '<path d="M3 11l9-8 9 8M5 10v10h14V10"/>', car: '<path d="M3 15l2-6h14l2 6v4h-3v-2H6v2H3zM6 15h12"/>', book: '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M4 9h16"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c1-5 15-5 16 0"/>', dash: '<rect x="4" y="4" width="7" height="7"/><rect x="13" y="4" width="7" height="7"/><rect x="4" y="13" width="7" height="7"/><rect x="13" y="13" width="7" height="7"/>',
  pin: '<path d="M12 21s7-6 7-11a7 7 0 10-14 0c0 5 7 11 7 11z"/><circle cx="12" cy="10" r="2.5"/>', chart: '<path d="M5 20V10M12 20V4M19 20v-7"/>',
};
const ico = n => `<svg viewBox="0 0 24 24">${ICONS[n]}</svg>`;
const tiles = () => `<div class="tiles">${[1, 2, 3].map(i => `<img src="/static/cars/${i}.jpg" alt="">`).join('')}</div>`;
function heroPhoto() { return `<img class="herobanner" src="/static/cars/hero.jpg" alt="NorSam cars" onerror="this.outerHTML=tiles()">`; }
function heroCarDrawn() {  // side-view car with the NorSam logo on the door (frontend/logo.png), text decal if no logo yet
  const svg = carSvgRaw('MPV', 'NorSam car').replace('</svg>', '<g id="decal"><rect x="34" y="29" width="26" height="12.5" rx="2.5" fill="#fff" opacity=".92"/><text x="47" y="38" font-size="4.6" font-weight="800" fill="#0b3d4d" text-anchor="middle" font-family="Inter,Arial,sans-serif">NORSAM</text></g></svg>');
  return `<div class="herocar">${svg}</div>`;
}
function heroCar() {  // the NorSam logo replaces the car; the drawn car is only a fallback if logo.png is missing
  return `<div class="herologo"><img src="/static/logo_hero.png" alt="" onerror="this.parentElement.outerHTML=heroCarDrawn()"></div>`;
}
function applyLogo() {
  const im = new Image();
  im.onload = () => { const g = $('#decal'); if (g) g.innerHTML = '<rect x="34" y="29" width="26" height="12.5" rx="2.5" fill="#fff" opacity=".95"/><image href="/static/logo.png" x="40" y="29.3" width="14" height="11.9" preserveAspectRatio="xMidYMid meet"/>'; };
  im.src = '/static/logo.png';
}
function photoFail(img) {  // try .png, then fall back to the drawn car
  if (!img.dataset.png) { img.dataset.png = 1; img.src = img.src.replace(/\.jpg$/, '.png'); return; }
  img.outerHTML = carSvgRaw(img.dataset.type, img.alt);
}
function carSvg(type, name = '', id = 0) {
  if (!id) return carSvgRaw(type, name);
  return `<img class="photo" src="/static/cars/${id}.jpg" data-type="${esc(type)}" alt="${esc(name)}" loading="lazy" onerror="photoFail(this)">`;
}
function carSvgRaw(type, name = '') {
  const colors = { Van: '#e8eef0', MPV: '#c9d3d6', Sedan: '#f4f6f7' };
  const c = colors[type] || '#ddd';
  const body = type === 'Van' ? `<path d="M6 44V22q0-6 6-6h44q8 0 12 10l6 8v10z" fill="${c}" stroke="#7b8d94" stroke-width="2"/><path d="M62 20h8l8 12H62z" fill="#9fc4cf"/><path d="M14 22h10v10H14zM28 22h10v10H28zM42 22h10v10H42z" fill="#9fc4cf"/>`
    : type === 'MPV' ? `<path d="M8 44V32q0-4 4-5l8-10h36q6 0 10 8l10 4q4 1 4 5v10z" fill="${c}" stroke="#7b8d94" stroke-width="2"/><path d="M24 20h14v10H20zM42 20h12l6 10H42z" fill="#9fc4cf"/>`
      : `<path d="M6 44V35q0-4 5-5l12-2 10-10h22l10 10 10 2q5 1 5 5v9z" fill="${c}" stroke="#7b8d94" stroke-width="2"/><path d="M38 20h14l8 8H34zM28 28l8-8h-4l-10 8z" fill="#9fc4cf"/>`;
  return `<svg viewBox="0 0 100 60" role="img" aria-label="${esc(name)}">${body}<circle cx="26" cy="46" r="7" fill="#223"/><circle cx="26" cy="46" r="3" fill="#aaa"/><circle cx="76" cy="46" r="7" fill="#223"/><circle cx="76" cy="46" r="3" fill="#aaa"/></svg>`;
}
const badge = (s, txt) => `<span class="badge b-${esc(s)}">${esc(txt || label(s))}</span>`;
const rangeText = () => `${fd(S.range.start)} – ${fd(S.range.end)} · ${S.range.type === 'with_driver' ? 'With driver' : 'Self-drive'}`;

/* ---------- shell ---------- */
const NAV = {
  customer: [['#/home', 'home', 'Home'], ['#/cars', 'car', 'Cars'], ['#/bookings', 'book', 'Bookings'], ['#/profile', 'user', 'Profile']],
  admin: [['#/a/dash', 'dash', 'Dashboard'], ['#/a/bookings', 'book', 'Bookings'], ['#/a/map', 'pin', 'Live map'], ['#/a/reports', 'chart', 'Reports']],
  driver: [['#/d/trips', 'car', 'My trips'], ['#/profile', 'user', 'Profile']],
};
function shell({ title, sub = '', back = '', html }) {
  const role = S.user?.role, hash = location.hash;
  const nav = (NAV[role] || []).map(([h, i, t]) => `<a href="${h}" class="${hash.startsWith(h) ? 'on' : ''}">${ico(i)}${t}</a>`).join('');
  $('#app').innerHTML = `<header class="top">${back ? `<button class="back" data-act="back" aria-label="Back">‹</button>` : ''}<div class="grow"><h1>${esc(title)}</h1>${sub ? `<small>${esc(sub)}</small>` : ''}</div>${role === 'admin' ? '<span class="pill">Admin</span>' : role === 'driver' ? '<span class="pill">Driver</span>' : ''}${role ? '<button class="out" data-act="logout" aria-label="Log out">Log out</button>' : ''}</header><main>${html}</main>${nav ? `<nav class="bottom">${nav}</nav>` : ''}`;
}
const loading = () => `<div class="skeleton"></div><div class="skeleton"></div><div class="skeleton"></div>`;
function guard(ok) { if (!S.user) { location.hash = '#/login'; return false; } if (ok && !ok.includes(S.user.role)) { location.hash = home(); return false; } return true; }
const home = () => ({ admin: '#/a/dash', driver: '#/d/trips' }[S.user?.role] || '#/home');

/* ---------- screens: auth ---------- */
const EYE = {  // show/hide password icons
  show: '<svg viewBox="0 0 24 24"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>',
  hide: '<svg viewBox="0 0 24 24"><path d="M3 3l18 18M10.6 5.1A10 10 0 0112 5c6.4 0 10 7 10 7a17 17 0 01-3.2 4.1M6.6 6.6C3.8 8.4 2 12 2 12s3.6 7 10 7a9.6 9.6 0 004.4-1.1"/><path d="M9.9 9.9a3 3 0 004.2 4.2"/></svg>',
};
function authScreen(mode) {
  const reg = mode === 'register';
  $('#app').innerHTML = `<div class="center"><div><p style="opacity:.8;margin:6px 0 0"></p></div>
  <div class="card col"><form data-form="${mode}" class="col" novalidate>
   ${reg ? '<label class="f">Full name<input type="text" id="full_name" autocomplete="name" required></label>' : ''}
   <label class="f">Email<input type="email" id="email" autocomplete="email" inputmode="email" required></label>
   ${reg ? '<label class="f">Mobile number<input type="tel" id="phone" placeholder="09171234567" autocomplete="tel" required></label>' : ''}
   <label class="f">Password<span class="pw"><input type="password" id="password" autocomplete="${reg ? 'new-password' : 'current-password'}" required><button type="button" class="eye" data-act="eye" aria-label="Show password" aria-pressed="false">${EYE.show}</button></span>${reg ? '<span>At least 8 characters, letters and numbers.</span>' : ''}</label>
   ${reg ? '<label class="row" style="font-size:12.5px;align-items:flex-start"><input type="checkbox" id="consent" style="margin-top:3px"> <span>I agree that NorSam may collect my name, contact details and ID to process bookings (Data Privacy Act, RA 10173).</span></label>' : ''}
   <div class="err" id="err"></div><button class="btn" type="submit">${reg ? 'Create account' : 'Log in'}</button></form>
   ${reg ? '' : '<button class="link" data-act="go" data-to="#/forgot">Forgot Password?</button>'}
   <button class="link" data-act="go" data-to="#/${reg ? 'login' : 'register'}">${reg ? 'I already have an account' : 'New here? Create an account'}</button></div>
  </div>`;
}

/* ---------- screens: forgot / reset password (ADDED ONLY) ---------- */
function forgotScreen() {
  $('#app').innerHTML = `<div class="center"><div></div>
  <div class="card col"><form data-form="forgot" class="col" novalidate>
   <label class="f">Email<input type="email" id="email" autocomplete="email" inputmode="email" required></label>
   <div class="err" id="err"></div><button class="btn" type="submit">Send reset link</button></form>
   <button class="link" data-act="go" data-to="#/login">Back to Log in</button></div>
  </div>`;
}
function resetScreen(token) {
  $('#app').innerHTML = `<div class="center"><div></div>
  <div class="card col"><form data-form="reset" data-token="${esc(token)}" class="col" novalidate>
   <label class="f">New password<span class="pw"><input type="password" id="password" autocomplete="new-password" required><button type="button" class="eye" data-act="eye" aria-label="Show password" aria-pressed="false">${EYE.show}</button></span><span>At least 8 characters, letters and numbers.</span></label>
   <label class="f">Confirm new password<span class="pw"><input type="password" id="confirm" autocomplete="new-password" required><button type="button" class="eye" data-act="eye" aria-label="Show password" aria-pressed="false">${EYE.show}</button></span></label>
   <div class="err" id="err"></div><button class="btn" type="submit">Reset password</button></form>
   <button class="link" data-act="go" data-to="#/login">Back to Log in</button></div>
  </div>`;
}

/* ---------- screens: customer ---------- */
async function homeScreen() {
  shell({ title: '', sub: 'Hi, ' + S.user.full_name.split(' ')[0], html: loading() });
  const cars = await api(`/cars?start=${S.range.start}&end=${S.range.end}`);
  shell({
    title: '', sub: 'Hi, ' + S.user.full_name.split(' ')[0], html: `
   <div class="hero"><b style="font-size:18px">Rent a car in Catarman</b><span style="opacity:.8;font-size:13px">Self-drive or with a driver. Pay by GCash, bank or cash.</span>${heroCar()}</div>
   <div class="card col"><div class="two"><label class="f">Start date<input type="date" id="start" min="${todayISO()}" value="${S.range.start}"></label><label class="f">End date<input type="date" id="end" min="${todayISO()}" value="${S.range.end}"></label></div>
   <div class="seg"><label><input type="radio" name="rt" value="self_drive" ${S.range.type === 'self_drive' ? 'checked' : ''}>Self-drive</label><label><input type="radio" name="rt" value="with_driver" ${S.range.type === 'with_driver' ? 'checked' : ''}>With driver</label></div>
   <button class="btn" data-act="search">Search cars</button></div>
   <h2>Popular cars</h2>${cars.slice(0, 3).map(carCard).join('')}`
  });
}
function carCard(c) {
  const st = c.status === 'maintenance' ? ['bad', 'Maintenance'] : c.available ? ['ok', 'Available'] : ['bad', 'Booked'];
  return `<div class="card click car" data-act="go" data-to="#/car/${c.id}">${carSvg(c.type, c.name, c.id)}<div class="grow"><h3>${esc(c.name)}</h3><div class="mute">${esc(c.type)} · ${c.seats} seats</div>
  <div class="money">${peso(c.rate_self_drive)} self-drive</div><div class="money">${peso(c.rate_with_driver)} with driver</div></div>${badge(st[0], st[1])}</div>`;
}
async function carsScreen() {
  shell({ title: 'Car list', sub: 'Choose your car', html: loading() });
  const cars = await api(`/cars?start=${S.range.start}&end=${S.range.end}${S.carType ? '&type=' + S.carType : ''}`);
  shell({
    title: 'Car list', sub: 'Choose your car', html: `
   <div class="card row between"><span>${esc(rangeText())}</span><button class="link" data-act="go" data-to="#/home">Change</button></div>
   <div class="chips">${['', 'Van', 'MPV', 'Sedan'].map(t => `<button class="chip ${S.carType === t ? 'on' : ''}" data-act="type" data-t="${t}">${t || 'All'}</button>`).join('')}</div>
   ${cars.map(carCard).join('') || '<div class="note">No cars match.</div>'}
   <div class="note"><b>Need a driver?</b> Pick “With driver” and the admin assigns one.</div>`
  });
}
async function carScreen(id) {
  shell({ title: 'Car details', back: 1, html: loading() });
  const [c, av] = await Promise.all([api('/cars/' + id), api(`/cars/${id}/availability`)]);
  shell({
    title: c.name, sub: `${c.type} · ${c.seats} seats · ${c.plate_no}`, back: 1, html: `
   <div class="card solo">${carSvg(c.type, c.name, c.id)}</div>
   <div class="two"><div class="card"><div class="mute">Self-drive / day</div><div class="big">${peso(c.rate_self_drive)}</div></div><div class="card"><div class="mute">With driver / day</div><div class="big">${peso(c.rate_with_driver)}</div></div></div>
   <div class="card"><h3>Dates already taken</h3>${av.taken.length ? av.taken.map(t => `<div class="mute">${fd(t.start_date)} – ${fd(t.end_date)}</div>`).join('') : '<div class="mute">No upcoming bookings 🎉</div>'}</div>
   <div class="card"><h3>Rental rules</h3><div class="mute">Valid ID (and driver’s license for self-drive) · Deposit ₱1,000 after approval · Return on time to avoid late alerts · Car is tracked by GPS during the rental only.</div></div>
   ${c.status === 'available' ? `<button class="btn" data-act="go" data-to="#/book/${c.id}">Book this car</button>` : '<div class="note">This car is under maintenance.</div>'}`
  });
}
async function bookScreen(id) {
  S.uploads = {};
  const c = await api('/cars/' + id);
  shell({
    title: 'Booking', sub: 'Step 1 of 2: your details', back: 1, html: `
   <div class="card car">${carSvg(c.type, c.name, c.id)}<div class="grow"><h3>${esc(c.name)}</h3><div class="mute">${peso(c.rate_with_driver)} / day with driver</div></div></div>
   <form data-form="book" data-car="${c.id}" class="col" novalidate>
   <div class="two"><label class="f">Start date<input type="date" id="start" min="${todayISO()}" value="${S.range.start}"></label><label class="f">End date<input type="date" id="end" min="${todayISO()}" value="${S.range.end}"></label></div>
   <div class="mute">Rental type</div><div class="seg"><label><input type="radio" name="rt" value="self_drive" ${S.range.type === 'self_drive' ? 'checked' : ''}>Self-drive</label><label><input type="radio" name="rt" value="with_driver" ${S.range.type === 'with_driver' ? 'checked' : ''}>With driver</label></div>
   <label class="f">Pick-up place<input type="text" id="pickup" value="Catarman Airport"></label>
   <label class="upload" id="up-id"><input type="file" accept="image/*" hidden data-up="id">⬆ Upload ID and license</label>
   <div class="total row between"><div><div class="mute">Estimated total (<span id="days">0</span> days)</div><div class="mute">Deposit is paid after the admin approves.</div></div><b class="big" id="total">₱0</b></div>
   <label class="row" style="font-size:13px"><input type="checkbox" id="agree"> I accept the rental agreement and cancellation policy</label>
   <div class="err" id="err"></div><button class="btn" type="submit">Submit booking</button></form>`
  });
  const calc = () => {
    const s = $('#start').value, e = $('#end').value, t = $('input[name=rt]:checked').value, d = s && e ? dayCount(s, e) : 0;
    $('#days').textContent = d > 0 ? d : 0; $('#total').textContent = peso(d > 0 ? d * (t === 'with_driver' ? c.rate_with_driver : c.rate_self_drive) : 0);
  };
  $('main').addEventListener('input', calc); calc();
}
async function bookingsScreen() {
  shell({ title: 'My bookings', html: loading() });
  const list = await api('/bookings');
  shell({ title: 'My bookings', sub: list.length + ' total', html: list.map(bookingCard('#/booking/')).join('') || '<div class="note">No bookings yet. Pick a car to get started.</div>' });
}
const bookingCard = pre => b => `<div class="card click col" data-act="go" data-to="${pre}${b.id}"><div class="row between"><h3>#${b.id} · ${esc(b.car_name)}</h3>${badge(b.status)}</div>
  <div class="mute">${fd(b.start_date)} – ${fd(b.end_date)} · ${label(b.rental_type)}${pre.includes('/a/') ? ' · ' + esc(b.customer_name) : ''}</div>
  <div class="row between"><b>${peso(b.total_amount)}</b>${b.payment_status ? badge(b.payment_status, 'Payment: ' + b.payment_status) : ''}</div></div>`;

async function bookingScreen(id, admin) {
  S.uploads = {};
  shell({ title: 'Booking #' + id, back: 1, html: loading() });
  const b = await api('/bookings/' + id);
  const step = b.status === 'completed' ? 4 : b.status === 'active' ? 3 : b.payment_status === 'paid' ? 2 : b.status === 'approved' ? 1 : 0;
  const dead = ['rejected', 'cancelled'].includes(b.status);
  let actions = '';
  if (admin) {
    if (b.status === 'pending') {
      const drivers = b.rental_type === 'with_driver' ? await api('/admin/drivers') : [];
      actions = `${drivers.length ? `<label class="f">Assign driver<select id="driver">${drivers.map(d => `<option value="${d.id}">${esc(d.full_name)}</option>`).join('')}</select></label>` : ''}
      <div class="two"><button class="btn ok" data-act="approve" data-id="${b.id}">Approve</button><button class="btn bad" data-act="reject" data-id="${b.id}">Reject</button></div>`;
    } else if (b.status === 'approved' && b.payment_status === 'pending') {
      actions = `${b.has_receipt ? `<button class="btn sec" data-act="file" data-path="/bookings/${b.id}/file/receipt">View receipt (${label(b.payment_method)})</button>` : `<div class="note">Cash payment – confirm once received.</div>`}
      <div class="two"><button class="btn ok" data-act="payok" data-id="${b.payment_id}">Confirm paid</button><button class="btn bad" data-act="payno" data-id="${b.payment_id}">Reject</button></div>`;
    } else if (b.status === 'approved' && b.payment_status === 'paid') actions = `<button class="btn" data-act="pickup" data-id="${b.id}">Hand over car (start rental)</button>`;
    else if (b.status === 'active') actions = `<button class="btn" data-act="return" data-id="${b.id}">Mark car as returned</button>`;
  } else {
    if (b.status === 'approved' && (!b.payment_status || b.payment_status === 'rejected')) actions = payForm(b);
    else if (b.payment_status === 'pending') actions = '<div class="note">⏳ Payment submitted. The admin will check it and send you an SMS.</div>';
    if (b.status === 'completed' && !b.rated) actions += ratingForm(b);
    if (['pending', 'approved'].includes(b.status)) actions += `<button class="btn bad" data-act="cancel" data-id="${b.id}">Cancel booking</button>`;
  }
  shell({
    title: 'Booking #' + b.id, sub: dead ? label(b.status) : 'Booking status', back: 1, html: `
   <div class="card col"><div class="steps">${[0, 1, 2, 3, 4].map(i => `<i class="${!dead && i <= step ? 'on' : ''}"></i>`).join('')}</div>
   <div class="mute">${dead ? label(b.status) : ['Submitted – waiting for approval', 'Approved – please pay the deposit', 'Deposit paid', 'Rental in progress', 'Completed'][step]}</div></div>
   <div class="card car">${carSvg(b.car_type, b.car_name, b.car_id)}<div class="grow"><h3>${esc(b.car_name)}</h3><div class="mute">${fd(b.start_date)} – ${fd(b.end_date)} (${b.days} days)</div><div class="mute">${label(b.rental_type)} · ${esc(b.pickup_place)}</div></div></div>
   <div class="card col"><div class="row between"><span class="mute">Rate per day</span><b>${peso(b.rate_per_day)}</b></div><div class="row between"><span class="mute">Total</span><b>${peso(b.total_amount)}</b></div><div class="row between"><span class="mute">Deposit</span><b>${peso(b.deposit_amount)}</b></div>
   ${admin ? `<div class="row between"><span class="mute">Customer</span><span>${esc(b.customer_name)} · ${esc(b.customer_phone)}</span></div>` : ''}${b.driver_name ? `<div class="row between"><span class="mute">Driver</span><span>${esc(b.driver_name)}</span></div>` : ''}</div>
   ${admin && b.has_id_doc ? `<button class="btn sec" data-act="file" data-path="/bookings/${b.id}/file/id">View ID / license</button>` : ''}${actions}`
  });
}
const payForm = b => `<div class="card col"><h3>Pay deposit ${peso(b.deposit_amount)}</h3><form data-form="pay" data-id="${b.id}" class="col" novalidate>
 <label class="pay"><input type="radio" name="pm" value="gcash" checked><b>G</b><div><b style="all:unset;font-weight:700">GCash</b><div class="mute">Send to 0917 000 0000</div></div></label>
 <label class="pay"><input type="radio" name="pm" value="bank_transfer"><b>B</b><div><b style="all:unset;font-weight:700">Bank transfer</b><div class="mute">Account no. 0000 0000 00</div></div></label>
 <label class="pay"><input type="radio" name="pm" value="cash"><b>₱</b><div><b style="all:unset;font-weight:700">Cash</b><div class="mute">Pay at the office or at pick-up</div></div></label>
 <div id="receiptbox" class="col"><label class="f">Reference no.<input type="text" id="ref" placeholder="e.g. 1234567890"></label><label class="upload" id="up-receipt"><input type="file" accept="image/*" hidden data-up="receipt">⬆ Upload GCash or bank receipt</label></div>
 <div class="err" id="err"></div><button class="btn" type="submit">Submit payment</button></form></div>`;
const ratingForm = b => `<div class="card col"><h3>Rate your rental</h3><form data-form="rate" data-id="${b.id}" class="col"><select id="stars"><option value="5">★★★★★ Excellent</option><option value="4">★★★★ Good</option><option value="3">★★★ OK</option><option value="2">★★ Poor</option><option value="1">★ Bad</option></select><textarea id="comment" rows="2" placeholder="Comment (optional)"></textarea><button class="btn" type="submit">Send rating</button></form></div>`;

async function profileScreen() {
  shell({ title: 'Profile', html: loading() });
  const notes = await api('/notifications');
  shell({
    title: 'Profile', sub: label(S.user.role), html: `
   <div class="card col"><h3>${esc(S.user.full_name)}</h3><div class="mute">${esc(S.user.email)} · ${esc(S.user.phone)}</div></div>
   <h2>SMS inbox</h2><div class="mute">Messages sent to your phone number appear here.</div>
   ${notes.map(n => `<div class="card col"><div class="row between"><span class="mute">${esc(n.created_at)}</span>${badge(n.status)}</div><div>${esc(n.message)}</div></div>`).join('') || '<div class="note">No messages yet.</div>'}
   <button class="btn bad" data-act="logout">Log out</button>`
  });
}

/* ---------- screens: driver ---------- */
async function tripsScreen() {
  shell({ title: 'My trips', html: loading() });
  const list = await api('/bookings');
  shell({ title: 'My trips', sub: 'Assigned bookings', html: list.map(b => `<div class="card col"><div class="row between"><h3>#${b.id} · ${esc(b.car_name)}</h3>${badge(b.status)}</div><div class="mute">${fd(b.start_date)} – ${fd(b.end_date)} · Pick-up: ${esc(b.pickup_place)}</div><div class="mute">Customer: ${esc(b.customer_name)} · ${esc(b.customer_phone)}</div></div>`).join('') || '<div class="note">No trips assigned yet.</div>' });
}

/* ---------- screens: admin ---------- */
async function dashScreen() {
  shell({ title: 'Dashboard', sub: 'Owner overview', html: loading() });
  const [rep, bookings, dlq, health] = await Promise.all([api('/reports/income'), api('/bookings'), api('/admin/dlq'), fetch('/api/health').then(r => r.json())]);
  const by = rep.bookings_by_status, dead = dlq.filter(d => d.status === 'dead');
  shell({
    title: 'Dashboard', sub: 'Owner overview', html: `
   <div class="stat"><div class="card"><span class="mute">Pending approval</span><b>${by.pending || 0}</b></div><div class="card"><span class="mute">Active rentals</span><b>${by.active || 0}</b></div>
   <div class="card"><span class="mute">Income (paid)</span><b>${peso(rep.total_income)}</b></div><div class="card"><span class="mute">Avg rating</span><b>${rep.avg_rating ?? '–'} ★</b></div></div>
   <h2>Needs your attention</h2>${bookings.filter(b => b.status === 'pending' || b.payment_status === 'pending').slice(0, 5).map(bookingCard('#/a/booking/')).join('') || '<div class="note">All caught up ✔</div>'}
   <h2>System status</h2><div class="card col"><div class="row between"><span>Cache</span>${badge('ok', health.cache)}</div><div class="row between"><span>Message queue</span>${badge('ok', health.broker)}</div><div class="row between"><span>SMS</span>${badge('ok', health.sms)}</div><div class="row between"><span>GPS</span>${badge('ok', health.gps)}</div></div>
   <h2>Dead Letter Queue (${dead.length})</h2>${dlq.map(d => `<div class="card col"><div class="row between"><span class="mute">#${d.id} · ${esc(d.routing_key)} · ${d.retry_count} tries</span>${badge(d.status)}</div><div class="mute">${esc(d.error)}</div>${d.status === 'dead' ? `<button class="btn sec sm" data-act="dlq" data-id="${d.id}">Retry</button>` : ''}</div>`).join('') || '<div class="note">No failed messages.</div>'}`
  });
}
async function adminBookingsScreen() {
  shell({ title: 'Bookings', html: loading() });
  let list = await api('/bookings'); const f = S.filter || '';
  if (f) list = list.filter(b => b.status === f);
  shell({ title: 'Bookings', sub: 'Approve or reject', html: `<div class="chips">${['', 'pending', 'approved', 'active', 'completed', 'rejected'].map(t => `<button class="chip ${f === t ? 'on' : ''}" data-act="filter" data-t="${t}">${t ? label(t) : 'All'}</button>`).join('')}</div>${list.map(bookingCard('#/a/booking/')).join('') || '<div class="note">Nothing here.</div>'}` });
}
async function mapScreen() {
  const draw = async () => {
    const d = await api('/tracking/cars'), [la, lo] = d.home, W = 360, H = 260;
    const px = c => [W / 2 + (c.longitude - lo) / 0.12 * W, H / 2 - (c.latitude - la) / 0.09 * H];
    const pins = d.cars.filter(c => c.latitude != null).map((c, i) => { const [x, y] = px(c), bad = c.state !== 'on_time'; return `<g transform="translate(${Math.max(14, Math.min(W - 14, x))},${Math.max(18, Math.min(H - 6, y))})"><path d="M0 0C-9-10-12-16-12-22a12 12 0 0124 0c0 6-3 12-12 22z" fill="${bad ? '#d64545' : '#2e8b57'}"/><text y="-17" text-anchor="middle" fill="#fff" font-size="11" font-weight="700">${i + 1}</text></g>`; }).join('');
    shell({
      title: 'Live map', sub: 'Rented cars right now', html: `
     <svg class="map" viewBox="0 0 ${W} ${H}"><rect width="${W}" height="${H}" fill="#dfeceb"/><path d="M0 170Q120 130 200 160T360 120V150Q240 190 180 180T0 200z" fill="#bcd8e6"/><path d="M0 100H360M120 0V260M250 0V260" stroke="#fff" stroke-width="9"/><text x="14" y="22" font-size="12" fill="#0b3d4d" font-weight="700">Catarman, N. Samar</text>${pins}</svg>
     ${d.cars.map((c, i) => `<div class="card ${c.state !== 'on_time' ? 'alert' : ''} row between"><div><h3>${i + 1}. ${esc(c.car_name)}</h3><div class="mute">${esc(c.customer_name)} · due ${fd(c.end_date)}${c.speed != null ? ' · ' + c.speed + ' km/h' : ''}</div></div>${badge(c.state === 'on_time' ? 'ok' : 'late', label(c.state))}</div>`).join('') || '<div class="note">No cars are rented right now.</div>'}
     <div class="note">Updates every 10 seconds. Late or off-area cars send an SMS alert to the admin and customer.</div>`
    });
  };
  shell({ title: 'Live map', html: loading() }); await draw();
  S.timer = setInterval(() => draw().catch(() => { }), 10000);
}
async function reportsScreen() {
  shell({ title: 'Reports', html: loading() });
  const r = await api('/reports/income'), max = Math.max(1, ...r.popular_cars.map(p => p.n)), mx2 = Math.max(1, ...r.by_day.map(p => p.amt));
  shell({
    title: 'Reports', sub: 'Income and popular cars', html: `
   <div class="card"><span class="mute">Total income (confirmed)</span><div class="big">${peso(r.total_income)}</div></div>
   <div class="card col"><h3>Income – last 7 days</h3>${r.by_day.map(d => `<div><div class="row between mute"><span>${fd(d.d)}</span><span>${peso(d.amt)}</span></div><div class="bar" style="width:${d.amt / mx2 * 100}%"></div></div>`).join('') || '<div class="mute">No payments yet.</div>'}</div>
   <div class="card col"><h3>Most booked cars</h3>${r.popular_cars.map(p => `<div><div class="row between mute"><span>${esc(p.name)}</span><span>${p.n}</span></div><div class="bar" style="width:${p.n / max * 100}%;background:var(--amber)"></div></div>`).join('')}</div>
   <div class="card col"><h3>Bookings by status</h3>${Object.entries(r.bookings_by_status).map(([k, v]) => `<div class="row between">${badge(k)}<b>${v}</b></div>`).join('')}</div>`
  });
}

/* ---------- router ---------- */
const ROUTES = [
  [/^#\/login$/, () => authScreen('login')], [/^#\/register$/, () => authScreen('register')],
  [/^#\/forgot$/, () => forgotScreen()], [/^#\/reset\/([^\/]+)$/, m => resetScreen(m[1])],
  [/^#\/home$/, () => guard(['customer']) && homeScreen()], [/^#\/cars$/, () => guard(['customer']) && carsScreen()],
  [/^#\/car\/(\d+)$/, m => guard(['customer']) && carScreen(m[1])], [/^#\/book\/(\d+)$/, m => guard(['customer']) && bookScreen(m[1])],
  [/^#\/bookings$/, () => guard(['customer']) && bookingsScreen()], [/^#\/booking\/(\d+)$/, m => guard(['customer']) && bookingScreen(m[1], false)],
  [/^#\/profile$/, () => guard() && profileScreen()],
  [/^#\/d\/trips$/, () => guard(['driver']) && tripsScreen()],
  [/^#\/a\/dash$/, () => guard(['admin']) && dashScreen()], [/^#\/a\/bookings$/, () => guard(['admin']) && adminBookingsScreen()],
  [/^#\/a\/booking\/(\d+)$/, m => guard(['admin']) && bookingScreen(m[1], true)], [/^#\/a\/map$/, () => guard(['admin']) && mapScreen()],
  [/^#\/a\/reports$/, () => guard(['admin']) && reportsScreen()],
];
async function render() {
  clearInterval(S.timer);
  const h = location.hash || (S.user ? home() : '#/login');
  if (!location.hash) { location.hash = h; return; }
  for (const [rx, fn] of ROUTES) { const m = h.match(rx); if (m) { try { await fn(m); } catch (e) { toast(e.message, true); if (!$('#app').innerHTML) authScreen('login'); } return; } }
  location.hash = S.user ? home() : '#/login';
}
addEventListener('hashchange', render);

/* ---------- uploads (resize photos on the phone before sending) ---------- */
function readImage(file) {
  return new Promise((res, rej) => {
    const img = new Image(), url = URL.createObjectURL(file);
    img.onload = () => { const k = Math.min(1, 1000 / Math.max(img.width, img.height)), c = document.createElement('canvas'); c.width = img.width * k; c.height = img.height * k; c.getContext('2d').drawImage(img, 0, 0, c.width, c.height); URL.revokeObjectURL(url); res(c.toDataURL('image/jpeg', 0.8)); };
    img.onerror = () => rej(new Error('Could not read that photo.')); img.src = url;
  });
}
document.addEventListener('change', async e => {
  const t = e.target;
  if (t.dataset?.up) { try { const url = await readImage(t.files[0]); S.uploads[t.dataset.up] = url; t.parentElement.innerHTML = `<img src="${url}" alt="">✓ Photo attached (tap to change)<input type="file" accept="image/*" hidden data-up="${t.dataset.up}">`; } catch (er) { toast(er.message, true); } }
  if (t.name === 'pm') $('#receiptbox').hidden = t.value === 'cash';
});

/* ---------- actions ---------- */
const run = async (btn, fn, ok) => { if (btn) btn.disabled = true; try { const r = await fn(); if (ok) toast(ok); return r; } catch (e) { toast(e.message, true); if ($('#err')) $('#err').textContent = e.message; } finally { if (btn) btn.disabled = false; } };
const ACT = {
  back: () => history.back(), go: d => location.hash = d.to, logout: () => logout(),
  eye: (d, b) => { const i = b.previousElementSibling, show = i.type === 'password'; i.type = show ? 'text' : 'password'; b.innerHTML = show ? EYE.hide : EYE.show; b.setAttribute('aria-label', show ? 'Hide password' : 'Show password'); b.setAttribute('aria-pressed', show); i.focus(); },
  type: d => { S.carType = d.t; render(); }, filter: d => { S.filter = d.t; render(); },
  search: () => { const s = $('#start').value, e = $('#end').value; if (!s || !e || e < s) return toast('Please choose valid dates.', true); S.range = { start: s, end: e, type: $('input[name=rt]:checked').value }; location.hash = '#/cars'; },
  file: async d => { try { const u = await fileBlobUrl(d.path); const m = $('#modal'); m.hidden = false; m.innerHTML = `<img src="${u}" alt="Uploaded file">`; m.onclick = () => m.hidden = true; } catch (e) { toast(e.message, true); } },
  approve: (d, b) => run(b, async () => { const dr = $('#driver'); await api(`/bookings/${d.id}/approve`, { method: 'PATCH', body: dr ? { driver_id: +dr.value } : {} }); render(); }, 'Booking approved. SMS queued.'),
  reject: (d, b) => confirm('Reject this booking?') && run(b, async () => { await api(`/bookings/${d.id}/reject`, { method: 'PATCH' }); render(); }, 'Booking rejected.'),
  cancel: (d, b) => confirm('Cancel this booking?') && run(b, async () => { await api(`/bookings/${d.id}/cancel`, { method: 'PATCH' }); render(); }, 'Booking cancelled.'),
  payok: (d, b) => run(b, async () => { await api(`/payments/${d.id}/confirm`, { method: 'PATCH' }); render(); }, 'Payment confirmed.'),
  payno: (d, b) => run(b, async () => { await api(`/payments/${d.id}/reject`, { method: 'PATCH' }); render(); }, 'Payment rejected.'),
  pickup: (d, b) => run(b, async () => { await api(`/bookings/${d.id}/pickup`, { method: 'PATCH' }); render(); }, 'Rental started.'),
  return: (d, b) => run(b, async () => { await api(`/bookings/${d.id}/return`, { method: 'PATCH' }); render(); }, 'Car returned.'),
  dlq: (d, b) => run(b, async () => { await api(`/admin/dlq/${d.id}/retry`, { method: 'POST' }); render(); }, 'Message re-queued.'),
};
document.addEventListener('click', e => { const el = e.target.closest('[data-act]'); if (el && ACT[el.dataset.act]) { e.preventDefault(); ACT[el.dataset.act](el.dataset, el); } });

const FORMS = {
  async login(f, btn) { const r = await api('/login', { method: 'POST', body: { email: $('#email').value, password: $('#password').value } }); session(r); },
  async register(f) { const r = await api('/register', { method: 'POST', body: { full_name: $('#full_name').value, email: $('#email').value, phone: $('#phone').value, password: $('#password').value, consent: $('#consent').checked } }); session(r); },
  async forgot(f) { const r = await api('/forgot-password', { method: 'POST', body: { email: $('#email').value } }); toast(r.message || 'If this email is registered, a reset link was sent.'); },
  async reset(f) { if ($('#password').value !== $('#confirm').value) throw new Error('Passwords do not match.'); const r = await api('/reset-password', { method: 'POST', body: { token: f.dataset.token, password: $('#password').value } }); toast(r.message || 'Password reset. Please log in.'); location.hash = '#/login'; },
  async book(f) {
    if (!S.uploads.id) throw new Error('Please upload your ID and license.');
    const r = await api('/bookings', { method: 'POST', body: { car_id: +f.dataset.car, start_date: $('#start').value, end_date: $('#end').value, rental_type: $('input[name=rt]:checked').value, pickup_place: $('#pickup').value, id_data: S.uploads.id, accept_agreement: $('#agree').checked } });
    S.range = { start: $('#start').value, end: $('#end').value, type: $('input[name=rt]:checked').value };
    toast('Booking received. Please wait for approval.'); location.hash = '#/booking/' + r.booking_id;
  },
  async pay(f) { const m = $('input[name=pm]:checked').value; if (m !== 'cash' && !S.uploads.receipt) throw new Error('Please upload your receipt.'); await api(`/bookings/${f.dataset.id}/payment`, { method: 'POST', body: { method: m, reference_no: $('#ref').value, receipt_data: S.uploads.receipt } }); toast('Payment submitted.'); render(); },
  async rate(f) { await api('/ratings', { method: 'POST', body: { booking_id: +f.dataset.id, stars: +$('#stars').value, comment: $('#comment').value } }); toast('Thanks for your feedback!'); render(); },
};
function session(r) { S.token = r.token; S.user = r.user; localStorage.setItem('token', r.token); localStorage.setItem('user', JSON.stringify(r.user)); location.hash = home(); }
document.addEventListener('submit', async e => {
  const f = e.target.closest('[data-form]'); if (!f) return; e.preventDefault();
  const btn = f.querySelector('[type=submit]'); if (btn.disabled) return;  // double-click guard (UAT fix)
  btn.disabled = true; if ($('#err')) $('#err').textContent = '';
  try { await FORMS[f.dataset.form](f); } catch (er) { if ($('#err')) $('#err').textContent = er.message; toast(er.message, true); } finally { btn.disabled = false; }
});

render();

/* ADDED ONLY: forgot / reset submit handler */
document.addEventListener('submit', async (e) => {
  const form = e.target.closest('form[data-form]');
  if (!form) return;
  const kind = form.dataset.form;
  if (kind !== 'forgot' && kind !== 'reset') return;

  e.preventDefault();
  const err = form.parentElement.querySelector('#err') || document.querySelector('#err');
  const emailInput = form.querySelector('#email');
  const pwInput = form.querySelector('#password');
  const confirmInput = form.querySelector('#confirm');

  try {
    if (kind === 'forgot') {
      const email = emailInput.value.trim();
      const r = await fetch('/api/forgot-password', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({email})
      });
      if (!r.ok) throw new Error('Resource not found - ' + r.status);
      if (err) err.textContent = 'If this email is registered, a reset link was sent.';
      return;
    }

    if (kind === 'reset') {
      const token = form.dataset.token;
      const password = pwInput.value;
      const confirm = confirmInput.value;
      if (password !== confirm) {
        if (err) err.textContent = 'Passwords do not match.';
        return;
      }
      const r = await fetch('/api/reset-password', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({token, password})
      });
      if (!r.ok) throw new Error('Resource not found - ' + r.status);
      if (err) err.textContent = 'Password reset! Back to Log in.';
      setTimeout(() => { location.hash = '#/login'; }, 1200);
    }
  } catch (ex) {
    if (err) err.textContent = ex.message;
    console.error(ex);
  }
});

