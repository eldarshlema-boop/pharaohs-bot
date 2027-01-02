"use strict";
/* ═════════ أيقونة التبويب: بتفضل موجودة دايمًا ═════════ */
const FAV_V = "6";
function ensureFavicon() {
  const want = [["icon", "/favicon.ico", "16x16 32x32 48x48", ""], ["icon", "/static/favicon.svg", "any", "image/svg+xml"],
    ["icon", "/static/favicon-32.png", "32x32", "image/png"], ["apple-touch-icon", "/static/apple-touch-icon.png", "180x180", ""]];
  want.forEach(([rel, href, sizes, type]) => {
    const full = href + "?v=" + FAV_V;
    let l = [...document.head.querySelectorAll("link")].find((x) => x.rel === rel && x.getAttribute("href") && x.getAttribute("href").split("?")[0] === href);
    if (!l) { l = document.createElement("link"); l.rel = rel; if (type) l.type = type; l.sizes = sizes; document.head.append(l); }
    if (l.getAttribute("href") !== full) l.setAttribute("href", full);
  });
}
ensureFavicon();
addEventListener("pageshow", ensureFavicon);
document.addEventListener("visibilitychange", () => { if (!document.hidden) ensureFavicon(); });
new MutationObserver(ensureFavicon).observe(document.head, { childList: true });
const $ = (id) => document.getElementById(id);
const nf = new Intl.NumberFormat("en-US");
const TYPE_LABEL = { custom: "نص الحالة", playing: "يلعب", watching: "يشاهد", listening: "يستمع إلى", competing: "يتنافس في" };
const PRES_LABEL = { online: "متصل", idle: "نائم", dnd: "مشغول" };
const INTERVAL_LABEL = { 60: "كل دقيقة", 120: "كل دقيقتين", 300: "كل 5 دقايق", 600: "كل 10 دقايق", 1800: "كل 30 دقيقة", 3600: "كل ساعة" };
const ST_ERR = { text: "اكتب نص للحالة (من 1 لـ 128 حرف).", type: "نوع الحالة غلط.", presence: "الحالة غلط.", limit: "وصلت للحد الأقصى (25 حالة).",
  need_two: "التدوير محتاج حالتين على الأقل.", notfound: "الحالة مش موجودة.", interval: "المدة غلط." };
const STATUS = [["online", "متصل"], ["idle", "نائم"], ["invisible", "غير متصل"], ["default", "الافتراضي"]];
let state = { guilds: [], gid: null, overview: null, data: null };

/* ═════════ FX: أنيميشن ═════════ */
const RMQ = matchMedia("(prefers-reduced-motion: reduce)"); let RM = RMQ.matches;
if (RMQ.addEventListener) RMQ.addEventListener("change", (e) => (RM = e.matches));
const retrigger = (el, cls) => { if (!el || RM) return; el.classList.remove(cls); void el.offsetWidth; el.classList.add(cls); };

/* شريط التحميل (بيظهر بس لو الطلب أطول من 240ms) */
const fxBar = (() => { const d = document.createElement("div"); d.className = "fx-bar"; document.body.append(d); return d; })();
let fxPending = 0, fxBarT = 0;
const barOn = () => { if (++fxPending === 1) fxBarT = setTimeout(() => fxBar.classList.add("on"), 240); };
const barOff = () => { if (--fxPending <= 0) { fxPending = 0; clearTimeout(fxBarT); fxBar.classList.remove("on"); } };

/* عدّاد الأرقام */
const kcache = {};
function countUp(el, text, ck) {
  const m = RM ? null : text.match(/\d[\d,]*(?:\.\d+)?/);
  if (!m) { el.textContent = text; return; }
  const to = parseFloat(m[0].replace(/,/g, "")), dec = (m[0].split(".")[1] || "").length, from = kcache[ck] ?? 0;
  kcache[ck] = to;
  if (from === to) { el.textContent = text; return; }
  const pre = text.slice(0, m.index), post = text.slice(m.index + m[0].length), fmt = (n) => (dec ? n.toFixed(dec) : nf.format(Math.round(n)));
  el.textContent = pre + fmt(from) + post;
  const t0 = performance.now() + 250, dur = 1300;
  const step = (now) => {
    const p = Math.min(1, Math.max(0, (now - t0) / dur)), e = p === 1 ? 1 : 1 - Math.pow(2, -10 * p);
    el.textContent = pre + fmt(from + (to - from) * e) + post;
    if (p < 1) requestAnimationFrame(step); else el.textContent = text;
  };
  requestAnimationFrame(step);
}

/* دخول عناصر القايمة بالتتابع (بس لما العدد يتغيّر أو force) */
function fxList(el, force) {
  if (RM || !el) return;
  const n = el.children.length;
  if (!force && el._n === n) return;
  el._n = n;
  [...el.children].forEach((c, i) => c.style.setProperty("--i", Math.min(i, 14)));
  el.classList.remove("fx-li"); void el.offsetWidth; el.classList.add("fx-li");
  clearTimeout(el._ft); el._ft = setTimeout(() => el.classList.remove("fx-li"), 1000 + Math.min(n, 14) * 45);
}

/* ظهور الكروت بالتتابع أول ما تدخل الشاشة */
const fxIO = typeof IntersectionObserver === "function" ? new IntersectionObserver((entries) => {
  let i = 0;
  entries.forEach((e) => {
    if (!e.isIntersecting) return;
    const el = e.target; fxIO.unobserve(el);
    el.style.setProperty("--d", i++ * 70 + "ms");
    el.classList.remove("fx-wait"); el.classList.add("fx-in");
    el.addEventListener("animationend", (ev) => { if (ev.target === el) el.classList.remove("fx-in"); });
  });
}, { threshold: 0.05, rootMargin: "0px 0px -3% 0px" }) : null;
function reveal(root) {
  if (RM || !fxIO || !root) return;
  root.querySelectorAll(".kpi,.card,.gcard,.sec").forEach((el) => { el.classList.remove("fx-in"); el.classList.add("fx-wait"); fxIO.observe(el); });
}

/* توهّج يتبع الماوس + ميلان 3D للكروت */
(() => {
  let raf = 0, ev = null, last = null;
  const SEL = ".card,.kpi,.gcard,.login-card", TILT = ".kpi,.gcard";
  const reset = (el) => { el.style.setProperty("--rx", "0deg"); el.style.setProperty("--ry", "0deg"); };
  const tick = () => {
    raf = 0; const e = ev, t = e.target.closest ? e.target.closest(SEL) : null;
    if (last && last !== t) reset(last);
    last = t; if (!t) return;
    const r = t.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    t.style.setProperty("--mx", x + "px"); t.style.setProperty("--my", y + "px");
    if (t.matches(TILT)) { t.style.setProperty("--rx", ((0.5 - y / r.height) * 7).toFixed(2) + "deg"); t.style.setProperty("--ry", ((x / r.width - 0.5) * 9).toFixed(2) + "deg"); }
  };
  document.addEventListener("pointermove", (e) => { if (RM || e.pointerType === "touch") return; ev = e; if (!raf) raf = requestAnimationFrame(tick); }, { passive: true });
  document.documentElement.addEventListener("mouseleave", () => { if (last) { reset(last); last = null; } });
})();

/* ريبل الضغط */
document.addEventListener("pointerdown", (e) => {
  if (RM) return;
  const el = e.target.closest ? e.target.closest(".btn,.seg button,.gcard") : null;
  if (!el || el.disabled) return;
  const r = el.getBoundingClientRect(), s = Math.max(r.width, r.height) * 2.2, d = document.createElement("span");
  d.className = "fx-rip"; d.style.width = d.style.height = s + "px";
  d.style.left = e.clientX - r.left - s / 2 + "px"; d.style.top = e.clientY - r.top - s / 2 + "px";
  el.append(d); d.addEventListener("animationend", () => d.remove());
});

/* غبار ذهبي طايف في الخلفية */
(() => {
  if (RM) return;
  const cv = document.createElement("canvas"); cv.id = "fxDust";
  const glow = document.querySelector(".bg-glow"); if (glow) glow.after(cv); else document.body.prepend(cv);
  const cx = cv.getContext("2d"); if (!cx) return;
  const sprite = (rgb) => { const s = document.createElement("canvas"); s.width = s.height = 32; const g = s.getContext("2d"), gr = g.createRadialGradient(16, 16, 0, 16, 16, 16);
    gr.addColorStop(0, `rgba(${rgb},1)`); gr.addColorStop(0.35, `rgba(${rgb},.45)`); gr.addColorStop(1, `rgba(${rgb},0)`); g.fillStyle = gr; g.fillRect(0, 0, 32, 32); return s; };
  const SP = [sprite("255,213,74"), sprite("167,139,250"), sprite("125,211,252")];
  let W = 0, H = 0, run = true, t = 0; const P = [];
  const spawn = (init) => ({ x: Math.random() * W, y: init ? Math.random() * H : H + 20, r: 2 + Math.random() * 5, vy: 0.12 + Math.random() * 0.34, vx: (Math.random() - 0.5) * 0.12, ph: Math.random() * 6.28, sp: SP[Math.random() < 0.6 ? 0 : 1 + ((Math.random() * 2) | 0)], a: 0.25 + Math.random() * 0.5 });
  const resize = () => {
    const dpr = Math.min(devicePixelRatio || 1, 2); W = innerWidth; H = innerHeight; cv.width = W * dpr; cv.height = H * dpr; cx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const n = W < 700 ? 20 : 44; while (P.length < n) P.push(spawn(true)); P.length = n;
  };
  const frame = () => {
    if (!run) return; t += 0.016; cx.clearRect(0, 0, W, H);
    for (const p of P) {
      p.y -= p.vy; p.x += p.vx + Math.sin(t + p.ph) * 0.15;
      if (p.y < -20) Object.assign(p, spawn(false));
      cx.globalAlpha = p.a * (0.55 + 0.45 * Math.sin(t * 1.6 + p.ph)); const s = p.r * 4; cx.drawImage(p.sp, p.x - s / 2, p.y - s / 2, s, s);
    }
    requestAnimationFrame(frame);
  };
  let rt = 0; addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(resize, 150); });
  document.addEventListener("visibilitychange", () => { run = !document.hidden; if (run) requestAnimationFrame(frame); });
  resize(); requestAnimationFrame(frame);
})();

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) if (kid != null) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  return el;
}
const clear = (el) => { while (el.firstChild) el.removeChild(el.firstChild); return el; };
function toast(msg, bad) {
  const t = $("toast"); t.textContent = msg; t.className = "toast"; void t.offsetWidth; t.className = "toast show" + (bad ? " bad" : "");
  clearTimeout(toast.t); toast.t = setTimeout(() => (t.className = "toast"), 2600);
}
async function api(path, body) {
  const opt = { credentials: "same-origin", headers: { "X-Requested-With": "pharaohs-dash" } };
  if (body !== undefined) { opt.method = "POST"; opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  barOn();
  try {
    const r = await fetch(path, opt);
    if (r.status === 401 && path !== "/api/login") { showLogin(); throw new Error("auth"); }
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw Object.assign(new Error(data.error || "error"), { status: r.status });
    return data;
  } finally { barOff(); }
}
const fmtUp = (s) => { const d = Math.floor(s / 86400), hh = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60); return (d ? d + " يوم " : "") + (hh ? hh + " س " : "") + m + " د"; };
const fmtBytes = (b) => (b > 1048576 ? (b / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1024)) + " KB");

/* ───── الدخول ───── */
function showLogin() { $("app").classList.add("hidden"); $("login").classList.remove("hidden"); clearLoginErr(); $("pw").focus(); }
function clearLoginErr() { $("loginErr").classList.remove("show"); $("pwField").classList.remove("bad"); }
function loginErr(msg) {
  const e = $("loginErr"), card = $("loginForm");
  e.textContent = msg; e.classList.add("show"); $("pwField").classList.add("bad");
  card.classList.remove("shake"); void card.offsetWidth; card.classList.add("shake");   // يهزّ الكارت مرة
}
async function doLogin() {
  const btn = $("loginBtn"), pw = $("pw").value;
  if (!pw) return loginErr("اكتب كلمة السر.");
  btn.disabled = true; btn.textContent = "بيدخل…"; clearLoginErr();
  try { await api("/api/login", { password: pw }); $("pw").value = ""; await boot(); }
  catch (e) { loginErr(e.status === 429 ? "محاولات كتير، استنى 5 دقايق وجرّب تاني." : "كلمة السر غلط."); $("pw").select(); }
  btn.disabled = false; btn.textContent = "دخول";
}
$("loginForm").addEventListener("submit", (ev) => { ev.preventDefault(); doLogin(); });
$("pw").addEventListener("input", clearLoginErr);
$("pwToggle").addEventListener("click", () => {
  const field = $("pwField"), show = !field.classList.contains("reveal");
  field.classList.toggle("reveal", show); $("pw").type = show ? "text" : "password";
  $("pwToggle").setAttribute("aria-label", show ? "إخفاء كلمة السر" : "إظهار كلمة السر"); $("pw").focus();
});
$("logout").addEventListener("click", async () => { try { await api("/api/logout", {}); } catch (_) {} showLogin(); });

/* ───── الأقسام ───── */
function kpi(label, value, color) {
  const b = h("b", {}), el = h("div", { class: "kpi" }, h("small", {}, label), b);
  el.style.setProperty("--c", color);
  countUp(b, String(value).replace(/ /g, "\u00A0"), (state.gid || "bot") + "|" + label);   // مسافة لا تنكسر: "جنيه" متنزلش سطر لوحدها
  fitKpi(b); return el;
}
/* لو الرقم + العملة أعرض من الكارت، نصغّر الخط بدل ما يتكسر على سطرين */
function fitKpi(b) {
  const run = () => {
    b.style.fontSize = "";
    const box = b.parentElement; if (!box || !box.clientWidth) return;
    const avail = box.clientWidth - 44, base = parseFloat(getComputedStyle(b).fontSize);
    const need = b.scrollWidth; if (need <= avail) return;
    b.style.fontSize = Math.max(15, Math.floor(base * avail / need * 10) / 10) + "px";
  };
  requestAnimationFrame(() => { run(); if (window.ResizeObserver && !b._ro) { b._ro = new ResizeObserver(run); b._ro.observe(b.parentElement); } });
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(run);
  clearTimeout(b._ft); b._ft = setTimeout(run, 1700);   // بعد ما العدّاد يخلص
}

function renderBot() {
  const o = state.overview, b = o.bot;
  $("botName").textContent = b.name;
  if (b.avatar) { const a = $("brandIcon"); a.replaceWith(h("img", { id: "brandIcon", class: "brand-av", src: b.avatar, alt: "" })); }
  const br = document.querySelector(".brand"); if (br) { br.dataset.sub = b.name; }
  const pres = { online: ["", "متصل"], idle: ["idle", "نائم"], invisible: ["off", "غير متصل"], default: ["", "تلقائي"] }[b.presence] || ["", ""];
  clear($("pills")).append(
    h("span", { class: "pill" }, h("i", { class: "dot " + (b.powered ? pres[0] : "bad") }), b.powered ? "البوت شغّال • " + pres[1] : "البوت متوقف"),
    h("span", { class: "pill" }, ico("clock"), " " + fmtUp(b.uptime_s)),
    h("span", { class: "pill" }, ico("signal"), " " + (b.ping_ms ?? "-") + " ms"));
  clear($("botKpis")).append(
    kpi("السيرفرات", nf.format(b.guilds), "var(--violet)"), kpi("إجمالي الأعضاء", nf.format(b.members), "var(--blue)"),
    kpi("الأوامر", nf.format(b.commands), "var(--gold)"), kpi("حجم الداتابيز", fmtBytes(b.db_bytes), "var(--green)"),
    kpi("مفاتيح AI الجاهزة", o.ai.enabled ? o.ai.keys.filter((k) => k.state === "ready").length + " من " + o.ai.keys.length : "متوقف", "var(--red)"));
  const cur = b.custom_status ? null : b.presence;
  const seg = clear($("statusBtns"));
  STATUS.forEach(([k, label]) => seg.append(h("button", { class: k === cur ? "on" : "", onclick: () => setStatus(k) }, label)));
  $("statusNote").textContent = !b.powered ? "البوت متوقف (^sp)، الحالة هتتطبّق لما يشتغل."
    : b.custom_status ? "حالة مخصّصة شغّالة: " + (b.custom_status.type === "custom" ? "" : TYPE_LABEL[b.custom_status.type] + " ") + b.custom_status.text
    : "«غير متصل» بيخلي البوت يظهر أوفلاين وهو لسه بيرد على الأوامر.";
  const pv = o.ai.provider || {};
  $("aiProvider").textContent = o.ai.enabled ? "المزوّد: " + pv.name + " • الموديل: " + pv.model : "";
  $("newKey").placeholder = "الصق مفتاح " + (pv.name || "API") + " جديد هنا";
  const keys = $("aiKeys"), prevTop = keys.scrollTop; clear(keys);
  const names = { ready: "جاهز", cooldown: "واقف مؤقتًا", dead: "غير صالح" };
  if (!o.ai.enabled || !o.ai.keys.length) keys.append(h("li", { class: "muted" }, "الذكاء الاصطناعي غير مفعّل"));
  o.ai.keys.forEach((k) => keys.append(h("li", {}, h("span", {}, "مفتاح #" + k.n + " ", h("code", {}, "…" + k.tail), k.source === "panel" ? h("small", { class: "muted" }, " (من اللوحة)") : null),
    h("span", { class: "end" }, h("span", { class: "tag " + k.state }, names[k.state] + (k.state === "cooldown" ? " • " + Math.ceil(k.resume_in / 60) + " د" : "")),
      h("button", { class: "rm", type: "button", onclick: () => removeKey(k) }, "حذف")))));
  const active = o.ai.keys.find((k) => k.state === "ready");
  { const cnt = $("aiCount"), tot = o.ai.enabled ? o.ai.keys.length : 0, ok = o.ai.keys.filter((k) => k.state === "ready").length;
    cnt.classList.toggle("hidden", !tot); cnt.textContent = ok + " / " + tot + " شغّال";
    cnt.classList.toggle("bad", tot > 0 && ok === 0); cnt.classList.toggle("warn", ok > 0 && ok < tot); }
  if (o.ai.keys.length && !active) keys.append(h("li", { class: "muted small" }, "كل المفاتيح واقفة: البوت مش هيرد بالـ AI لحد ما واحد يرجع."));
  keys.scrollTop = prevTop; scrollHints(keys); fxList(keys);
  $("foot").textContent = b.footer.replace("𓂀", "").trim() + " • بداية الأسبوع: " + o.week_start;
}

function barChart(el, rows, key, color, label) {
  clear(el);
  if (!rows.length) return el.append(h("div", { class: "empty" }, "لا توجد بيانات بعد"));
  const W = 600, H = 230, pad = 36, max = Math.max(...rows.map((r) => r[key]), 1), bw = (W - pad * 2) / rows.length;
  const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  const add = (tag, a, txt) => { const n = document.createElementNS(NS, tag); for (const k in a) n.setAttribute(k, a[k]); if (txt != null) n.textContent = txt; svg.append(n); return n; };
  const defs = document.createElementNS(NS, "defs"), lg = document.createElementNS(NS, "linearGradient");
  lg.setAttribute("id", "g"); lg.setAttribute("x1", "0"); lg.setAttribute("x2", "0"); lg.setAttribute("y1", "0"); lg.setAttribute("y2", "1");
  [["0", "#a78bfa"], ["1", "#6d4de0"]].forEach(([o, c]) => { const st = document.createElementNS(NS, "stop"); st.setAttribute("offset", o); st.setAttribute("stop-color", c); lg.append(st); });
  defs.append(lg); svg.append(defs);
  [0.25, 0.5, 0.75, 1].forEach((f) => add("line", { x1: pad, x2: W - pad, y1: H - 30 - (H - 70) * f, y2: H - 30 - (H - 70) * f, stroke: "rgba(255,255,255,.07)" }));
  rows.forEach((r, i) => {
    const bh = Math.max(3, ((H - 70) * r[key]) / max), x = pad + i * bw + bw * 0.18, y = H - 30 - bh;
    const rect = add("rect", { x, y, width: bw * 0.64, height: bh, rx: 6, fill: color, opacity: 0.9 }); rect.style.setProperty("--i", i);
    add("title", {}, nf.format(r[key]) + " " + label);
    rect.append(svg.lastChild);
    add("text", { x: x + bw * 0.32, y: y - 6, fill: "#e7e2ff", "font-size": 12, "text-anchor": "middle" }, r[key] >= 1000 ? (r[key] / 1000).toFixed(1) + "k" : r[key]).style.setProperty("--i", i);
    add("text", { x: x + bw * 0.32, y: H - 10, fill: "#9a95c0", "font-size": 11, "text-anchor": "middle" }, (r.week || r.day).slice(5));
  });
  el.append(svg);
}

function renderBoard(ol, rows, unit) {
  clear(ol);
  if (!rows.length) return ol.append(h("li", { class: "muted" }, "لا توجد بيانات"));
  rows.forEach((r, i) => ol.append(h("li", {}, h("span", { class: "n" }, i + 1), h("img", { src: r.avatar, alt: "" }), h("span", { class: "nm" }, r.name), h("span", { class: "v" }, nf.format(r.value) + " " + unit))));
  fxList(ol, true);
}

const LOG_DUP = /^(logs?[_-])?(messages|joins|invites|members|voice|server)$/i;   // دي بتتظبط من صفحة «السجلات»
function renderSettings(d) {
  const box = clear($("settings"));
  const list = d.settings.filter((s) => !LOG_DUP.test(s.kind || ""));
  if (!list.length) return box.append(h("p", { class: "muted" }, "لا توجد إعدادات"));
  list.forEach((s) => {
    let sel = [...s.selected];
    const chips = h("div", { class: "chips" });
    const pick = h("select", {});
    const draw = () => {
      clear(chips);
      sel.forEach((id) => { const c = d.channels.find((x) => x.id === id); chips.append(h("span", { class: "chip" }, "# " + (c ? c.name : id), h("button", { title: "إزالة", onclick: () => { sel = sel.filter((x) => x !== id); draw(); } }, ico("x")))); });
      if (!sel.length) chips.append(h("span", { class: "muted small" }, "غير محدد"));
      clear(pick).append(h("option", { value: "" }, s.multi ? "+ إضافة روم…" : "اختار الروم…"));
      d.channels.filter((c) => ((s.multi && !s.text_only) || c.type === "text") && !sel.includes(c.id)).forEach((c) => pick.append(h("option", { value: c.id }, (c.type === "forum" ? "(فورم) " : "# ") + c.name)));
    };
    pick.addEventListener("change", () => { if (!pick.value) return; sel = s.multi ? [...sel, pick.value].slice(0, 10) : [pick.value]; draw(); });
    const save = h("button", { class: "btn primary", onclick: async () => {
      save.disabled = true;
      try { await api(`/api/guild/${d.id}/channels`, { kind: s.kind, ids: sel }); toast("اتحفظ"); } catch (e) { toast("فشل الحفظ", true); }
      save.disabled = false; } }, "حفظ");
    draw();
    box.append(h("div", { class: "set" }, h("label", {}, s.label), chips, h("div", { class: "row" }, pick, save)));
  });
}

function setView(name) {
  $("viewGeneral").classList.toggle("hidden", name !== "general");
  $("viewGuild").classList.toggle("hidden", name !== "guild");
  $("app").classList.toggle("in-guild", name === "guild");   // صفحة السيرفر: من غير هيدر، والتابات من أول الصفحة
  const cur = name === "general" ? "home" : state.gid;
  document.querySelectorAll(".g").forEach((b) => b.classList.toggle("on", b.dataset.id === cur));
  window.scrollTo({ top: 0, behavior: "instant" });
  retrigger($("title"), "fx-sheen"); retrigger($("title").parentElement, "fx-slide"); retrigger($("pills"), "fx-slide");
}
function showGeneral() {
  state.gid = null; state.data = null; history.replaceState(null, "", location.pathname);
  setView("general");
  document.title = "لوحة تحكم الفراعنة"; ensureFavicon();
  $("title").textContent = "التحكم العام"; $("subtitle").textContent = "حالة البوت والمفاتيح وكل السيرفرات";
  reveal($("viewGeneral"));
}
function renderGuildCards() {
  const box = clear($("guildCards"));
  if (!state.guilds.length) return box.append(h("p", { class: "muted" }, "البوت مش في أي سيرفر"));
  state.guilds.forEach((g) => box.append(h("button", { class: "gcard", type: "button", onclick: () => openGuild(g.id) },
    g.icon ? h("img", { src: g.icon, alt: "" }) : h("div", { class: "ph" }, g.name.slice(0, 1)),
    h("div", {}, h("span", {}, g.name), h("small", {}, nf.format(g.members) + " عضو")))));
}
const openGuild = (id) => loadGuild(id).catch(() => toast("تعذّر تحميل السيرفر", true));

async function loadGuild(id) {
  state.gid = id;
  Object.keys(kcache).forEach((k) => { if (k.startsWith(id + "|")) delete kcache[k]; });
  const d = (state.data = await api("/api/guild/" + id));
  setView("guild");
  $("gName").textContent = ""; document.title = "\u2066" + d.name + "\u2069 | الفراعنة"; ensureFavicon();   // الاسم بيظهر في القايمة الجانبية بس (مش مكرر هنا)
  const cur = state.overview.bot.currency;
  clear($("guildKpis")).append(kpi("أعضاء السيرفر", nf.format(d.members), "var(--blue)"), kpi("مسجّلين في البوت", nf.format(d.registered), "var(--violet)"),
    kpi("إجمالي الخبرة", nf.format(d.xp_total) + " XP", "var(--gold)"), kpi("إجمالي الثروة", nf.format(d.wealth) + " " + cur, "var(--green)"),
    kpi("الرسايل المحسوبة", nf.format(d.messages), "var(--red)"));
  barChart($("chartXp"), d.weekly, "xp", "url(#g)", "XP");
  barChart($("chartEco"), d.economy, "inflow", "#38bdf8", cur);
  renderBoard($("topXp"), d.top_xp, "XP"); renderBoard($("topWealth"), d.top_wealth, cur);
  renderSettings(d);
  renderVideo(d.video);
  renderTickets(d.tickets);
  state.mod = null; buildNav(d);
  { const ok = [...document.querySelectorAll("#subNav .sn")].some((b) => b.dataset.t === state.tab); showTab(ok ? state.tab : "overview"); }
  reveal($("viewGuild"));
}

const KEY_ERR = { format: "شكل المفتاح غلط (لازم من 20 حرف بدون مسافات).", invalid: "المفتاح غير صالح أو منتهي.", duplicate: "المفتاح ده مضاف قبل كده.", limit: "وصلت للحد الأقصى من المفاتيح.", unavailable: "الذكاء الاصطناعي مش متاح." };
async function refreshOverview() { state.overview = await api("/api/overview"); renderBot(); }
async function addKey(ev) {
  ev.preventDefault();
  const input = $("newKey"), btn = $("addKey"), key = input.value.trim();
  if (!key) return;
  btn.disabled = true;
  try { await api("/api/ai/keys", { key }); input.value = ""; await refreshOverview(); { const ul = $("aiKeys"); ul.scrollTo({ top: ul.scrollHeight, behavior: "smooth" }); } toast("اتضاف المفتاح"); }
  catch (e) { toast(KEY_ERR[e.message] || "فشلت الإضافة", true); }
  btn.disabled = false;
}
async function removeKey(k) {
  const note = k.source === "env" ? "\nالمفتاح ده جاي من ملف .env، وهيفضل متشال حتى بعد إعادة التشغيل." : "";
  if (!confirm("تحذف المفتاح …" + k.tail + " ؟" + note)) return;
  try { await api("/api/ai/keys/remove", { id: k.id }); await refreshOverview(); toast("اتحذف المفتاح"); }
  catch (e) { toast("فشل الحذف", true); }
}
$("keyForm").addEventListener("submit", addKey);
$("resetKeys").addEventListener("click", async () => {
  try { const r = await api("/api/ai/keys/reset", {}); await refreshOverview(); toast(r.released ? "اتفكّ " + r.released + " مفتاح" : "مفيش مفاتيح واقفة"); }
  catch (e) { toast("فشل إعادة التفعيل", true); }
});

/* ───── حالات البوت المخصّصة ───── */
state.st = { items: [], active: null, rotate: false, interval: 300 }; state.editId = null;
function fillSelect(el, map) { clear(el); Object.entries(map).forEach(([k, v]) => el.append(h("option", { value: k }, v))); }
fillSelect($("stType"), TYPE_LABEL); fillSelect($("stPresence"), PRES_LABEL); fillSelect($("stInterval"), INTERVAL_LABEL);

function resetStForm() {
  state.editId = null; $("stText").value = ""; $("stType").value = "custom"; $("stPresence").value = "online";
  $("stSave").textContent = "إضافة"; $("stCancel").classList.add("hidden");
}
function renderStatuses() {
  const st = state.st, ul = $("stList"), stTop = ul.scrollTop; clear(ul);
  $("stRotate").checked = st.rotate; $("stInterval").value = String(st.interval);
  if (!st.items.length) ul.append(h("li", { class: "muted" }, "مفيش حالات مخصّصة. ضيف أول حالة من تحت."));
  st.items.forEach((it) => ul.append(h("li", { class: it.id === st.active ? "on" : "" },
    h("span", { class: "stt" }, it.type === "custom" ? null : TYPE_LABEL[it.type] + " ", h("b", {}, it.text), h("small", {}, PRES_LABEL[it.presence])),
    h("span", { class: "end" },
      it.id === st.active ? h("span", { class: "tag cur" }, "شغّالة") : h("button", { class: "rm go", type: "button", onclick: () => stCall("/api/statuses/activate", { id: it.id }, "اتفعّلت الحالة") }, "تفعيل"),
      h("button", { class: "rm ed", type: "button", onclick: () => editStatus(it) }, "تعديل"),
      h("button", { class: "rm", type: "button", onclick: () => deleteStatus(it) }, "حذف")))));
  if (st.active) ul.append(h("li", { class: "muted small" }, h("button", { class: "rm", type: "button", onclick: () => stCall("/api/statuses/activate", { id: null }, "رجع للحالة الافتراضية") }, "إيقاف الحالة المخصّصة")));
  ul.scrollTop = stTop; scrollHints(ul); fxList(ul);
}
async function loadStatuses() { try { state.st = await api("/api/statuses"); renderStatuses(); } catch (_) {} }
async function stCall(path, body, okMsg) {
  try { const d = await api(path, body); state.st = d; renderStatuses(); await refreshOverview(); if (okMsg) toast(okMsg); return true; }
  catch (e) { toast(ST_ERR[e.message] || "فشلت العملية", true); renderStatuses(); return false; }
}
function editStatus(it) {
  state.editId = it.id; $("stType").value = it.type; $("stText").value = it.text; $("stPresence").value = it.presence;
  $("stSave").textContent = "حفظ التعديل"; $("stCancel").classList.remove("hidden"); $("stText").focus();
}
function deleteStatus(it) {
  if (!confirm("تحذف الحالة «" + it.text + "» ؟")) return;
  stCall("/api/statuses/delete", { id: it.id }, "اتحذفت الحالة").then((ok) => { if (ok && state.editId === it.id) resetStForm(); });
}
$("stForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const body = { type: $("stType").value, text: $("stText").value, presence: $("stPresence").value }, btn = $("stSave");
  btn.disabled = true;
  const editing = state.editId;
  const ok = editing ? await stCall("/api/statuses/edit", { ...body, id: editing }, "اتحفظ التعديل") : await stCall("/api/statuses/add", body, "اتضافت الحالة");
  if (ok) resetStForm();
  btn.disabled = false;
});
$("stCancel").addEventListener("click", resetStForm);
const saveRotation = () => stCall("/api/statuses/rotation", { rotate: $("stRotate").checked, interval: Number($("stInterval").value) }, "اتحفظ إعداد التدوير");
$("stRotate").addEventListener("change", saveRotation); $("stInterval").addEventListener("change", saveRotation);

function renderTickets(t) {
  const sec = $("tkSection");
  if (!t) { sec.classList.add("hidden"); return; }
  sec.classList.remove("hidden");
  clear($("tkKpis")).append(kpi("مفتوحة دلوقتي", nf.format(t.open), "var(--green)"), kpi("إجمالي التذاكر", nf.format(t.total), "var(--violet)"),
    kpi("متوسط التقييم", t.avg_rating ? t.avg_rating + " / 5 (" + nf.format(t.rated) + ")" : "—", "var(--gold)"));
  const types = clear($("tkTypes"));
  if (!t.by_type.length) types.append(h("span", { class: "muted small" }, "لسه مفيش تذاكر"));
  t.by_type.forEach((x) => types.append(h("span", { class: "chip" }, x.label + " • " + nf.format(x.n))));
  fxList($("tkTypes"), true);
  const rec = clear($("tkRecent"));
  if (!t.recent.length) rec.append(h("li", { class: "muted" }, "لسه مفيش تذاكر"));
  t.recent.forEach((r) => rec.append(h("li", {}, h("span", {}, "#" + String(r.number).padStart(4, "0") + " " + r.type_label + " • " + r.user),
    h("span", { class: "tag " + (r.status === "open" ? "on" : "off") }, (r.status === "open" ? "مفتوحة" : "مقفولة") + (r.rating ? " • " + r.rating + "/5" : "")))));
  fxList(rec, true); scrollHints(rec);
  $("tkNote").textContent = (t.published ? "اللوحة منشورة" : "اللوحة لسه متنشرتش") + " • " + t.types + " نوع • التحكم الكامل في اللوحة والأنواع تحت، أو من ديسكورد: /ticket setup";
}

const VID_REASON = { not_loaded: "ميزة التضمين مش محمّلة في البوت (VideoEmbed مش متسجّل في bot.py).", env_off: "الميزة متقفلة من .env (VIDEO_EMBED_ENABLED=0)." };
function renderVideo(v) {
  const tag = $("vidState"), btn = $("vidToggle"), note = $("vidNote");
  $("vidOut").classList.add("hidden");
  if (!v.available) { tag.className = "tag off"; tag.textContent = "غير متاحة"; btn.classList.add("hidden"); note.textContent = VID_REASON[v.reason] || ""; return; }
  btn.classList.remove("hidden");
  tag.className = "tag " + (v.enabled ? "on" : "off"); tag.textContent = v.enabled ? "شغّالة في السيرفر ده" : "متوقفة في السيرفر ده";
  btn.textContent = v.enabled ? "إيقاف" : "تشغيل"; btn.onclick = () => toggleVideo(!v.enabled);
  note.textContent = v.ffmpeg ? "ffmpeg موجود: الفيديوهات بتتحمّل بجودة أحسن." : "ffmpeg مش موجود على الاستضافة: الفيديوهات بتتحمّل بأقل جودة جاهزة.";
}
async function toggleVideo(on) {
  try { const r = await api(`/api/guild/${state.gid}/video`, { enabled: on }); renderVideo(r.video); toast(on ? "اتشغّل التضمين" : "اتوقف التضمين"); }
  catch (e) { toast("فشل التغيير", true); }
}
$("vidForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const url = $("vidUrl").value.trim(), btn = $("vidTest"), out = $("vidOut");
  if (!url || !state.gid) return;
  btn.disabled = true; btn.textContent = "بيختبر…"; out.classList.remove("hidden"); out.textContent = "بيجرّب اللينك، ممكن ياخد لحد دقيقة…";
  try { const r = await api("/api/video/test", { gid: state.gid, url }); out.textContent = r.result; }
  catch (e) { out.textContent = e.status === 429 ? "في اختبار شغّال دلوقتي، استنى لحد ما يخلص." : "فشل الاختبار."; }
  btn.disabled = false; btn.textContent = "اختبر";
});

async function setStatus(k) {
  try { await api("/api/status", { status: k }); state.overview = await api("/api/overview"); renderBot(); retrigger($("statusBtns").querySelector(".on"), "pop"); await loadStatuses(); toast("اتغيّرت حالة البوت"); }
  catch (e) { toast("فشل تغيير الحالة", true); }
}

async function boot() {
  try { state.overview = await api("/api/overview"); } catch (e) { return; }
  $("login").classList.add("hidden"); $("app").classList.remove("hidden");
  renderBot();
  state.guilds = await api("/api/guilds");
  const nav = clear($("guildList"));
  state.guilds.forEach((g, i) => { const btn = h("button", { class: "g", type: "button", "data-id": g.id, "data-tip": g.name, "data-sub": nf.format(g.members) + " عضو", "aria-label": g.name, onclick: () => openGuild(g.id) },
    g.icon ? h("img", { src: g.icon, alt: "", draggable: "false" }) : h("div", { class: "ph" }, g.name.slice(0, 1)));
    btn.style.setProperty("--i", i); nav.append(btn); });
  renderGuildCards();
  await loadStatuses();
  loadLevels();
  loadBio();
  { const [hg, ht] = location.hash.slice(1).split("/"); if (ht) state.tab = ht; const gid = state.gid || hg;
    if (gid && state.guilds.some((g) => g.id === gid)) await loadGuild(gid); else showGeneral(); }
}
$("homeBtn").addEventListener("click", showGeneral);
boot();
setInterval(async () => { if ($("app").classList.contains("hidden")) return; try { state.overview = await api("/api/overview"); renderBot(); } catch (_) {} }, 30000);


/* ───── Tooltip الشريط الجانبي ───── */
(() => {
  const tip = document.createElement("div"); tip.className = "rail-tip"; tip.setAttribute("role", "tooltip");
  const tb = document.createElement("b"), ts = document.createElement("small"); tip.append(tb, ts); document.body.append(tip);
  const side = document.querySelector(".side");
  function show(el) {
    if (matchMedia("(max-width:860px)").matches || !el.dataset.tip) return;
    tb.textContent = el.dataset.tip; ts.textContent = el.dataset.sub || ""; ts.style.display = el.dataset.sub ? "" : "none";
    const r = el.getBoundingClientRect(), sr = side.getBoundingClientRect(), rtl = getComputedStyle(document.documentElement).direction === "rtl";
    tip.classList.remove("show"); tip.style.visibility = "hidden"; tip.style.opacity = 0;
    const tw = tip.offsetWidth, th = tip.offsetHeight, gap = 14;
    const left = rtl ? sr.left - gap - tw : sr.right + gap;
    tip.classList.toggle("at-left", rtl); tip.classList.toggle("at-right", !rtl);
    tip.style.setProperty("--tx", rtl ? "8px" : "-8px");
    tip.style.left = Math.max(8, left) + "px"; tip.style.top = Math.min(innerHeight - th - 8, Math.max(8, r.top + r.height / 2 - th / 2)) + "px";
    tip.style.visibility = ""; tip.style.opacity = ""; requestAnimationFrame(() => tip.classList.add("show"));
  }
  const hide = () => tip.classList.remove("show");
  side.addEventListener("mouseover", (e) => { const el = e.target.closest("[data-tip]"); if (el) show(el); });
  side.addEventListener("mouseout", (e) => { if (e.target.closest("[data-tip]")) hide(); });
  side.addEventListener("focusin", (e) => { const el = e.target.closest("[data-tip]"); if (el) show(el); });
  side.addEventListener("focusout", hide);
  side.addEventListener("click", hide);
  document.querySelector(".guilds").addEventListener("scroll", hide, { passive: true });
})();


/* ───── تلميح التمرير (تلاشي فوق/تحت) للقوائم الطويلة ───── */
function scrollHints(el) {
  if (!el._sh) {
    el._sh = () => { el.classList.toggle("can-up", el.scrollTop > 2); el.classList.toggle("can-down", el.scrollTop + el.clientHeight < el.scrollHeight - 2); };
    el.addEventListener("scroll", el._sh, { passive: true });
    if (window.ResizeObserver) new ResizeObserver(el._sh).observe(el);
  }
  requestAnimationFrame(el._sh);
}


/* ═════════ كيرسر احترافي: نقطة + حلقة بتلحقها بنعومة، وبتتغيّر حسب اللي تحتها ═════════ */
(() => {
  if (!matchMedia("(hover:hover) and (pointer:fine)").matches) return;           // موبايل/تاتش: مفيش كيرسر مخصّص
  const root = document.documentElement;
  const ring = document.createElement("div"), dot = document.createElement("div"), lbl = document.createElement("span");
  ring.className = "cur-ring"; dot.className = "cur-dot"; ring.append(lbl);
  ring.setAttribute("aria-hidden", "true"); dot.setAttribute("aria-hidden", "true");
  document.body.append(ring, dot);

  let x = -100, y = -100, rx = x, ry = y, shown = false, raf = 0, mode = "";
  const MODES = ["is-link", "is-text", "is-card", "is-danger", "is-disabled", "is-down", "is-drag"];
  const setMode = (m) => { if (m === mode) return; mode = m; MODES.slice(0, 5).forEach((c) => root.classList.toggle("cur-" + c, "cur-" + c === "cur-" + m)); };

  const pick = (t) => {
    if (!t || !t.closest) return "";
    if (t.closest("input:not([type=checkbox]):not([type=radio]):not([type=button]):not([type=submit]),textarea,[contenteditable=true],pre.vidout")) return "is-text";
    const el = t.closest("button,a,[role=button],select,label,.chk,.g,.gcard,.pw-eye,summary");
    if (el) {
      if (el.disabled || el.getAttribute("aria-disabled") === "true") return "is-disabled";
      if (el.matches("#logout,.rm:not(.go):not(.ed),.chip button")) return "is-danger";
      return "is-link";
    }
    if (t.closest(".kpi,.card,.board li")) return "is-card";
    return "";
  };

  const loop = () => {
    raf = 0;
    rx += (x - rx) * 0.2; ry += (y - ry) * 0.2;
    dot.style.transform = `translate3d(${x}px,${y}px,0)`;
    ring.style.transform = `translate3d(${rx}px,${ry}px,0)`;
    if (Math.abs(x - rx) > 0.1 || Math.abs(y - ry) > 0.1) raf = requestAnimationFrame(loop);
  };
  const kick = () => { if (!raf) raf = requestAnimationFrame(loop); };

  addEventListener("pointermove", (e) => {
    if (e.pointerType !== "mouse") return;
    x = e.clientX; y = e.clientY;
    if (!shown) { shown = true; rx = x; ry = y; root.classList.add("cur-on"); }
    setMode(pick(e.target)); kick();
  }, { passive: true });
  addEventListener("pointerdown", (e) => { if (e.pointerType === "mouse") root.classList.add("cur-down"); }, { passive: true });
  addEventListener("pointerup", () => root.classList.remove("cur-down"), { passive: true });
  addEventListener("dragend", () => root.classList.remove("cur-down"));
  root.addEventListener("mouseleave", () => { shown = false; root.classList.remove("cur-on", "cur-down"); });
  root.addEventListener("mouseenter", () => { if (x > -50) { shown = true; root.classList.add("cur-on"); } });
  addEventListener("blur", () => root.classList.remove("cur-down"));
  document.addEventListener("visibilitychange", () => { if (document.hidden) root.classList.remove("cur-down"); });
  /* لو القائمة اتحركت تحت الماوس من غير حركة */
  addEventListener("scroll", () => { const t = document.elementFromPoint(x, y); if (t) setMode(pick(t)); }, { passive: true, capture: true });
})();


/* ═════════ قايمة السيرفر (بنود) + قسم الإدارة ═════════ */
/* ═════════ أيقونات الموقع (SVG مخصوص بدل الإيموجي) ═════════ */
const ICONS = {
  overview: '<path class="f" d="M4 20v-9h4v9zM10 20V4h4v16zM16 20v-6h4v6z"/><path d="M4 20v-9h4v9M10 20V4h4v16M16 20v-6h4v6M3 20h18"/>',
  top: '<path class="f" d="M7 4h10v5a5 5 0 0 1-10 0z"/><path d="M7 4h10v5a5 5 0 0 1-10 0zM7 6H4v1a3 3 0 0 0 3 3M17 6h3v1a3 3 0 0 1-3 3M12 14v4M8 20h8M9.5 18h5"/>',
  channels: '<rect class="f" x="3" y="4" width="18" height="16" rx="4"/><rect x="3" y="4" width="18" height="16" rx="4"/><path d="M10.2 8.5 9.2 15.5M14.8 8.5l-1 7M7.8 10.6h8.6M7.4 13.4h8.6"/>',
  video: '<rect class="f" x="3" y="5" width="18" height="14" rx="4"/><rect x="3" y="5" width="18" height="14" rx="4"/><path d="M10.5 9.5v5l4.2-2.5z"/>',
  tickets: '<path class="f" d="M3 8.5A1.5 1.5 0 0 1 4.5 7h15A1.5 1.5 0 0 1 21 8.5V10a2 2 0 0 0 0 4v1.5a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 15.5V14a2 2 0 0 0 0-4z"/><path d="M3 8.5A1.5 1.5 0 0 1 4.5 7h15A1.5 1.5 0 0 1 21 8.5V10a2 2 0 0 0 0 4v1.5a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 15.5V14a2 2 0 0 0 0-4zM14.5 8v1.4M14.5 11.3v1.4M14.5 14.6V16"/>',
  "mod-cases": '<path class="f" d="M7 3h7l5 5v11a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/><path d="M7 3h7l5 5v11a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM14 3v5h5M8.5 13h7M8.5 16.5h5"/>',
  "mod-auto": '<rect class="f" x="4" y="8" width="16" height="12" rx="4"/><rect x="4" y="8" width="16" height="12" rx="4"/><path d="M12 8V5.4M2.5 13v2M21.5 13v2M9.5 17h5"/><circle cx="12" cy="4.2" r="1.2"/><circle cx="9" cy="13" r="1"/><circle cx="15" cy="13" r="1"/>',
  "mod-raid": '<path class="f" d="M12 3l7 3v5.5c0 4.3-2.9 7.7-7 9.5-4.1-1.8-7-5.2-7-9.5V6z"/><path d="M12 3l7 3v5.5c0 4.3-2.9 7.7-7 9.5-4.1-1.8-7-5.2-7-9.5V6zM12 8.5v4M12 15.6h.01"/>',
  "mod-set": '<circle class="f" cx="14" cy="6" r="2"/><circle class="f" cx="9" cy="12" r="2"/><circle class="f" cx="16" cy="18" r="2"/><path d="M4 6h8M16 6h4M4 12h3M11 12h9M4 18h10M18 18h2"/><circle cx="14" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="16" cy="18" r="2"/>',
  warn: '<path class="f" d="M12 3.5 21.5 20h-19z"/><path d="M12 3.5 21.5 20h-19zM12 10v4.5M12 17.4h.01"/>',
  timeout: '<path class="f" d="M4 10v4h3.5L12 18V6L7.5 10z"/><path d="M4 10v4h3.5L12 18V6L7.5 10zM16 9.5l5 5M21 9.5l-5 5"/>',
  untimeout: '<path class="f" d="M4 10v4h3.5L12 18V6L7.5 10z"/><path d="M4 10v4h3.5L12 18V6L7.5 10zM16 9a4 4 0 0 1 0 6M18.5 6.5a8 8 0 0 1 0 11"/>',
  kick: '<path d="M10 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h4M15 8l4 4-4 4M19 12H9"/>',
  ban: '<circle class="f" cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="9"/><path d="M5.6 5.6l12.8 12.8"/>',
  tempban: '<path d="M6 3h12M6 21h12M7 3c0 5 5 6 5 9s-5 4-5 9M17 3c0 5-5 6-5 9s5 4 5 9"/>',
  softban: '<path class="f" d="M12.5 8.5 6 15c-1 1-2.5 3.5-2 5 1.5.5 4-1 5-2l6.5-6.5z"/><path d="M14 4l6 6M12.5 8.5 6 15c-1 1-2.5 3.5-2 5 1.5.5 4-1 5-2l6.5-6.5M8 13l3 3"/>',
  unban: '<rect class="f" x="5" y="11" width="14" height="10" rx="3"/><rect x="5" y="11" width="14" height="10" rx="3"/><path d="M8 11V8a4 4 0 0 1 7.5-2M12 15v2.5"/>',
  note: '<path class="f" d="M4 20l1-4L16.5 4.5a2.1 2.1 0 0 1 3 3L8 19z"/><path d="M4 20l1-4L16.5 4.5a2.1 2.1 0 0 1 3 3L8 19zM14.5 6.5l3 3"/>',
  bolt: '<path class="f" d="M13 3 5 13.5h6L10 21l8-10.5h-6z"/><path d="M13 3 5 13.5h6L10 21l8-10.5h-6z"/>',
  mail: '<rect class="f" x="3" y="5" width="18" height="14" rx="3"/><rect x="3" y="5" width="18" height="14" rx="3"/><path d="M3.5 7.5 12 13l8.5-5.5"/>',
  link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
  at: '<circle class="f" cx="12" cy="12" r="4"/><circle cx="12" cy="12" r="4"/><path d="M16 8v5a2.5 2.5 0 0 0 5 0v-1a9 9 0 1 0-3.5 7.1"/>',
  caps: '<path d="M4 7V5h11v2M9.5 5v14M8 19h3M15 11h5M17.5 11v8"/>',
  badword: '<path class="f" d="M5 5h14a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-7l-4 3.5V17H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2z"/><path d="M5 5h14a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-7l-4 3.5V17H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2zM9.5 8.5l5 5M14.5 8.5l-5 5"/>',
  shortcuts: '<path class="f" d="M5 4h14a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-7l-4.5 3.5V17H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z"/><path d="M5 4h14a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-7l-4.5 3.5V17H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zM13 7.5l-2 6"/>',
  lock: '<rect class="f" x="5" y="11" width="14" height="10" rx="3"/><rect x="5" y="11" width="14" height="10" rx="3"/><path d="M8 11V8a4 4 0 0 1 8 0v3M12 15v2.5"/>',
  unlock: '<rect class="f" x="5" y="11" width="14" height="10" rx="3"/><rect x="5" y="11" width="14" height="10" rx="3"/><path d="M8 11V8a4 4 0 0 1 7.5-2M12 15v2.5"/>',
  addrole: '<circle class="f" cx="9.5" cy="8" r="3.5"/><circle cx="9.5" cy="8" r="3.5"/><path d="M3 20a6.5 6.5 0 0 1 12.3-2.9M18 14v6M15 17h6"/>',
  removerole: '<circle class="f" cx="9.5" cy="8" r="3.5"/><circle cx="9.5" cy="8" r="3.5"/><path d="M3 20a6.5 6.5 0 0 1 12.3-2.9M15 17h6"/>',
  nick: '<rect class="f" x="3" y="6" width="18" height="12" rx="3"/><rect x="3" y="6" width="18" height="12" rx="3"/><path d="M7 14.5l.5-2.2 5-5a1.3 1.3 0 0 1 1.9 1.9l-5 5zM15.5 15h2"/>',
  purge: '<path class="f" d="M6 8h12l-1 11.2a2 2 0 0 1-2 1.8H9a2 2 0 0 1-2-1.8z"/><path d="M4 8h16M9 8V5.5A1.5 1.5 0 0 1 10.5 4h3A1.5 1.5 0 0 1 15 5.5V8M6 8l1 11.2a2 2 0 0 0 2 1.8h6a2 2 0 0 0 2-1.8L18 8M10.5 11.5v5M13.5 11.5v5"/>',
  cmd: '<rect class="f" x="3" y="4" width="18" height="16" rx="4"/><rect x="3" y="4" width="18" height="16" rx="4"/><path d="M7.5 10l3 2.5-3 2.5M13 15h3.5"/>',
  search: '<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.2-4.2"/>',
  trend: '<path d="M3 17l6-6 4 4 8-8M15 7h6v6"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  shield: '<path d="M12 3l8 3v6c0 4.5-3.2 8-8 9-4.8-1-8-4.5-8-9V6z"/><path d="M9 12l2 2 4-4"/>',
  repeat: '<path d="M17 2l4 4-4 4M3 11V9a3 3 0 0 1 3-3h15M7 22l-4-4 4-4M21 13v2a3 3 0 0 1-3 3H3"/>',
  emoji: '<circle cx="12" cy="12" r="9"/><path d="M8.5 14.5a4.5 4.5 0 0 0 7 0M9 9.5h.01M15 9.5h.01"/>',
  roles: '<circle class="f" cx="12" cy="9" r="5.5"/><circle cx="12" cy="9" r="5.5"/><path d="M8.8 13.6 7 21l5-2.6 5 2.6-1.8-7.4M10 9l1.6 1.6L14.4 7.6"/>',
  line: '<rect class="f" x="3" y="10" width="18" height="4" rx="2"/><rect x="3" y="10" width="18" height="4" rx="2"/><path d="M7 5.5h10M7 18.5h10"/>',
  up: '<path d="M12 19V6M6.5 11.5 12 6l5.5 5.5"/>',
  down: '<path d="M12 5v13M6.5 12.5 12 18l5.5-5.5"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  warn: '<path class="f" d="M12 3.5 22 20H2z"/><path d="M12 3.5 22 20H2zM12 10v4.5M12 17.2h.01"/>',
  signal: '<path d="M5 18v-3M10 18v-6M15 18V9M20 18V5"/>'
};
function ico(name, cls) {
  const d = new DOMParser().parseFromString('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" aria-hidden="true">' + (ICONS[name] || "") + "</svg>", "image/svg+xml");
  const el = document.importNode(d.documentElement, true);
  el.setAttribute("class", "ico" + (cls ? " " + cls : ""));
  return el;
}

const TABS = [["عام", [["overview", "overview", "نظرة عامة"], ["top", "top", "المتصدرين"]]],
  ["الإعدادات", [["commands", "cmd", "الأوامر"], ["channels", "channels", "الرومات"], ["video", "video", "تضمين الفيديو"], ["tickets", "tickets", "التذاكر"], ["shortcuts", "shortcuts", "الاختصارات"], ["line", "line", "الخط"], ["autoroles", "roles", "الرولات التلقائية"]]],
  ["الإدارة", [["mod-cases", "mod-cases", "الحالات والسجل"], ["mod-auto", "mod-auto", "الأتوماود"], ["mod-raid", "mod-raid", "ضد الريد"], ["slowmode", "clock", "الوضع البطيء"], ["mod-set", "mod-set", "إعدادات الإدارة"], ["admin-cmds", "shield", "الأوامر الإدارية"]]]];
state.tab = "overview"; state.mod = null;
(() => { const vg = $("viewGuild"), body = h("div", { class: "gbody" }); [...vg.children].forEach((c) => body.append(c)); vg.append(h("nav", { id: "subNav", class: "subnav", "aria-label": "أقسام السيرفر" }), body); })();
function buildNav(d) {
  const g = state.guilds.find((x) => x.id === d.id) || d, nav = clear($("subNav"));
  nav.append(h("div", { class: "sn-g" }, g.icon ? h("img", { src: g.icon, alt: "" }) : h("div", { class: "ph" }, d.name.slice(0, 1)), h("div", {}, h("b", {}, d.name), h("small", {}, nf.format(d.members) + " عضو"))));
  nav.append(h("button", { class: "sn-search", type: "button", "aria-label": "بحث سريع", onclick: () => window.openPalette && window.openPalette() }, ico("search"), h("span", {}, "بحث سريع"), h("kbd", {}, "Ctrl K")));
  nav.style.setProperty("--sn-bg", g.icon ? "url(" + JSON.stringify(g.icon) + ")" : "none"); nav.classList.toggle("has-bg", !!g.icon);
  let closed = []; try { closed = JSON.parse(localStorage.getItem("snClosed") || "[]"); } catch (_) {}
  TABS.forEach(([grp, items]) => {
    const inner = h("div", { class: "sn-in" }), wrap = h("div", { class: "sn-grp" + (closed.includes(grp) ? " closed" : "") }, inner), cnt = { n: 0 };
    items.forEach(([k, ic, lb]) => { if (k === "tickets" && !d.tickets) return; cnt.n++; inner.append(h("button", { class: "sn" + (k.startsWith("mod") ? " mod" : ""), type: "button", "data-t": k, onclick: () => showTab(k) }, h("i", {}, ico(ic)), lb)); });
    if (!cnt.n) return;
    const head = h("button", { class: "sn-h", type: "button", "aria-expanded": String(!wrap.classList.contains("closed")), onclick: () => {
      const c = wrap.classList.toggle("closed"); head.setAttribute("aria-expanded", String(!c));
      try { const cur = new Set(JSON.parse(localStorage.getItem("snClosed") || "[]")); c ? cur.add(grp) : cur.delete(grp); localStorage.setItem("snClosed", JSON.stringify([...cur])); } catch (_) {} } },
      h("span", {}, grp), ico("chev", "sn-chev"));
    nav.append(head, wrap);
  });
}
function showTab(k) {
  if (ft.data && ft.gid !== state.gid) ft.data = null;
  if (tk.data && tk.gid !== state.gid) tk.data = null;
  if (ln.data && ln.gid !== state.gid) ln.data = null;
  if ((ftDirty() || tkDirty() || lnDirty()) && !confirm("في تعديلات لسه متحفظتش. تسيبها وتكمّل؟")) return;
  if (!FT[k]) ft.data = null;
  if (k !== "tickets") tk.data = null;
  if (k !== "line") ln.data = null;
  state.tab = k;
  document.querySelectorAll("#subNav .sn").forEach((b) => b.classList.toggle("on", b.dataset.t === k));
  { const on = document.querySelector("#subNav .sn.on"), g = on && on.closest(".sn-grp"); if (g && g.classList.contains("closed")) { g.classList.remove("closed"); g.previousElementSibling.setAttribute("aria-expanded", "true"); } if (on) on.scrollIntoView({ block: "nearest", behavior: RM ? "instant" : "smooth" }); }
  document.querySelectorAll("#viewGuild [data-pane]").forEach((e) => e.classList.toggle("pane-off", !e.dataset.pane.split(" ").includes(k)));
  const it = TABS.flatMap((g) => g[1]).find((i) => i[0] === k), grp = TABS.find((g) => g[1].some((i) => i[0] === k));
  $("title").textContent = FT[k] ? FT[k].title : it ? it[2] : "السيرفر"; $("subtitle").textContent = grp ? grp[0] : "";
  if (k.startsWith("mod")) renderMod(); else $("modPane").dataset.t = "";
  if (k === "shortcuts") renderShortcuts(); else $("scPane").dataset.t = "";
  if (k === "commands") renderCommands(); else $("cmPane").dataset.t = "";
  if (k === "admin-cmds") renderCommands("admin"); else $("adPane").dataset.t = "";
  if (k === "autoroles") renderAutoRoles(); else $("arPane").dataset.t = "";
  if (k === "slowmode") renderSlowmode(); else $("smPane").dataset.t = "";
  if (FT[k]) renderFeature(k); else $("ftPane").dataset.t = "";
  if (k === "tickets") renderTkEditor(); else $("tkPane").dataset.t = "";
  if (k === "line") renderLine(); else $("lnPane").dataset.t = "";
  history.replaceState(null, "", "#" + state.gid + "/" + k);
  retrigger(document.querySelector(".gbody"), "fx-slide"); window.scrollTo({ top: 0, behavior: "instant" });
}
const ACT_OPT = [["", "كل الإجراءات"], ["warn", "تحذير"], ["timeout", "كتم"], ["kick", "طرد"], ["ban", "حظر"], ["tempban", "حظر مؤقت"], ["unban", "فك حظر"], ["note", "ملاحظة"]];
const PUN_OPT = [["none", "حذف فقط"], ["warn", "تحذير"], ["timeout", "كتم"]];
const RULES = [["spam", "bolt", "سبام", "رسايل كتير في وقت قصير أو تكرار نفس الرسالة"], ["invites", "mail", "روابط الدعوات", "أي رابط دعوة لسيرفر تاني"], ["links", "link", "الروابط", "أي رابط خارج الدومينات المسموحة"],
  ["mentions", "at", "المنشن الجماعي", "منشن لناس كتير في رسالة واحدة"], ["caps", "caps", "الحروف الكبيرة", "رسايل كلها حروف إنجليزي كبيرة"], ["badwords", "badword", "الكلمات الممنوعة", "كلمات بتحددها بنفسك"]];
const dirty = () => { const m = state.mod; if (m && m.bar) m.bar.classList.toggle("hidden", JSON.stringify(m.s) === m.snap); };
const sw = (on, fn) => { const b = h("button", { class: "sw" + (on ? " on" : ""), type: "button", role: "switch", "aria-checked": String(on), onclick: () => { on = !on; b.classList.toggle("on", on); b.setAttribute("aria-checked", String(on)); fn(on); dirty(); } }); return b; };
const mrow = (t, sub, ...c) => h("div", { class: "mrow" }, h("div", {}, h("b", {}, t), sub ? h("small", {}, sub) : null), h("span", { class: "end" }, ...c));
const num = (v, lo, hi, fn) => { const i = h("input", { class: "num", type: "number", min: lo, max: hi, value: v, dir: "ltr" }); i.oninput = () => { fn(Math.min(hi, Math.max(lo, +i.value || lo))); dirty(); }; return i; };
const sel = (opts, v, fn) => { const s = h("select", { class: "sel" }, ...opts.map(([k, l]) => h("option", { value: k, selected: String(k) === String(v) }, l))); s.onchange = () => { fn(s.value); dirty(); }; return s; };
function chipsEd(list, opts, lab, ph, after) {
  const box = h("div", {}), draw = () => {
    clear(box); const c = h("div", { class: "chips" });
    list.forEach((v, i) => c.append(h("span", { class: "chip" }, lab(v), h("button", { type: "button", onclick: () => { list.splice(i, 1); dirty(); draw(); if (after) after(); } }, ico("x")))));
    if (!list.length) c.append(h("span", { class: "muted small" }, "—")); box.append(c);
    if (opts) { const s = h("select", {}, h("option", { value: "" }, ph), ...opts.filter((o) => !list.includes(o[0])).map((o) => h("option", { value: o[0] }, o[1]))); s.onchange = () => { if (s.value) { list.push(s.value); dirty(); draw(); if (after) after(); } }; box.append(s); }
    else { const i = h("input", { class: "inp", placeholder: ph, maxlength: 60 }); i.onkeydown = (e) => { if (e.key !== "Enter") return; e.preventDefault(); const v = i.value.trim().toLowerCase(); if (v && !list.includes(v)) { list.push(v); dirty(); draw(); if (after) after(); } }; box.append(i); }
  }; draw(); return box;
}
/* ═════════ الرقابة التلقائية (أوتومود): كروت + نافذة تعديل لكل قاعدة ═════════ */
const AM_RULES = [
  ["spam", "bolt", "إزعاج بالرسائل", "رسايل كتير في وقت قصير أو تكرار نفس الرسالة"],
  ["badwords", "badword", "الكلمات الممنوعة", "كلمات بتحددها بنفسك"],
  ["repeat", "repeat", "تكرار النص", "حروف أو كلمات متكررة في رسالة واحدة"],
  ["links", "link", "الروابط", "أي رابط خارج الدومينات المسموحة"],
  ["invites", "mail", "روابط الدعوات", "أي رابط دعوة لسيرفر تاني"],
  ["mentions", "at", "المنشن الجماعي", "منشن لناس كتير في رسالة واحدة"],
  ["emoji", "emoji", "إزعاج الإيموجي", "رسالة فيها إيموجي كتير"],
  ["caps", "caps", "الحروف الكبيرة", "رسايل أغلبها حروف إنجليزي كبيرة"],
];
function amSummary(k, r) {
  const d = { spam: () => `${r.max_msgs} رسالة / ${r.seconds}ث`, mentions: () => `${r.max}+ منشن`, caps: () => `${r.pct}%+`, emoji: () => `${r.max}+ إيموجي`,
    repeat: () => `${r.max_chars} حرف · ${r.max_words} كلمة`, badwords: () => `${r.words.length} كلمة`, links: () => `${r.allow.length} دومين مسموح` }[k];
  const p = r.punish === "timeout" ? `حذف + كتم ${Math.round(r.timeout / 60)} د` : r.punish === "warn" ? "حذف + تحذير" : "حذف فقط";
  return [d ? d() : "", p].filter(Boolean).join(" • ");
}
function amEditor(am, k, name, icon, done) {
  const r = am.rules[k], body = h("div", { class: "am-body" });
  const draw = () => {
    clear(body);
    body.append(mrow("العقوبة", "بتتنفّذ بعد حذف الرسالة", sel(PUN_OPT, r.punish, (v) => { r.punish = v; draw(); })));
    if (r.punish === "timeout") body.append(mrow("مدة الكتم (دقيقة)", null, num(Math.round(r.timeout / 60), 1, 40320, (n) => (r.timeout = n * 60))));
    if (k === "spam") body.append(mrow("عدد الرسايل", null, num(r.max_msgs, 2, 30, (n) => (r.max_msgs = n))), mrow("خلال (ثانية)", null, num(r.seconds, 2, 60, (n) => (r.seconds = n))));
    if (k === "mentions") body.append(mrow("عدد المنشن", "الرسالة اللي فيها العدد ده أو أكتر بتتحذف", num(r.max, 2, 30, (n) => (r.max = n))));
    if (k === "caps") body.append(mrow("النسبة %", "نسبة الحروف الكبيرة (بعد 12 حرف على الأقل)", num(r.pct, 30, 100, (n) => (r.pct = n))));
    if (k === "emoji") body.append(mrow("عدد الإيموجي", "الرسالة اللي فيها العدد ده أو أكتر بتتحذف", num(r.max, 2, 50, (n) => (r.max = n))));
    if (k === "repeat") body.append(mrow("حرف متكرر", "نفس الحرف ورا بعض كذا مرة", num(r.max_chars, 4, 50, (n) => (r.max_chars = n))), mrow("كلمة متكررة", "نفس الكلمة ورا بعض كذا مرة", num(r.max_words, 2, 30, (n) => (r.max_words = n))));
    if (k === "links") body.append(h("div", { class: "set" }, h("label", {}, "دومينات مسموحة"), chipsEd(r.allow, null, (v) => v, "اكتب دومين واضغط Enter")));
    if (k === "badwords") body.append(h("div", { class: "set" }, h("label", {}, "الكلمات"), chipsEd(r.words, null, (v) => v, "اكتب كلمة واضغط Enter")));
  };
  draw();
  const onKey = (e) => { if (e.key === "Escape") close(); };
  const close = () => { ov.remove(); document.removeEventListener("keydown", onKey); done(); };
  const ov = h("div", { class: "am-ov", role: "dialog", "aria-modal": "true", "aria-label": name, onclick: (e) => { if (e.target === ov) close(); } },
    h("div", { class: "am-modal" }, h("div", { class: "am-mh" }, h("span", { class: "am-ico" }, ico(icon)), h("h4", {}, name), h("button", { class: "am-x", type: "button", "aria-label": "إغلاق", onclick: close }, ico("x"))),
      body, h("div", { class: "am-mf" }, h("button", { class: "btn primary", type: "button", onclick: close }, "تم"))));
  document.addEventListener("keydown", onKey); document.body.append(ov);
}
function renderAutoMod(box, m, ch, cn, rl, rn) {
  const am = m.s.automod; am.images_only = am.images_only || []; am.youtube_only = am.youtube_only || [];
  const rules = AM_RULES.filter(([k]) => am.rules[k]), count = h("span", { class: "pill" });
  const upd = () => { count.textContent = rules.filter(([k]) => am.rules[k].on).length + " من " + rules.length + " شغّالة"; };
  const grid = h("div", { class: "am-grid full" + (am.enabled ? "" : " am-off") });
  rules.forEach(([k, ic, name, desc]) => {
    const r = am.rules[k], sum = h("small", { class: "am-sum" }, amSummary(k, r));
    const c = h("article", { class: "am-tile" + (r.on ? " is-on" : "") },
      h("div", { class: "am-top" }, h("span", { class: "am-ico" }, ico(ic)), sw(r.on, (v) => { r.on = v; c.classList.toggle("is-on", v); upd(); })),
      h("b", {}, name), h("p", { class: "muted small" }, desc), sum,
      h("button", { class: "btn am-edit", type: "button", onclick: () => amEditor(am, k, name, ic, () => { sum.textContent = amSummary(k, r); }) }, "تعديل الرقابة"));
    grid.append(c);
  });
  upd();
  box.append(h("article", { class: "card full am-head" },
    h("div", { class: "am-title" }, h("span", { class: "am-ico" }, ico("mod-auto")), h("div", {}, h("h4", {}, "الرقابة التلقائية"),
      h("small", { class: "muted" }, "بيحذف المخالفات وينفّذ العقوبة تلقائي. الإدارة (صلاحية إدارة الرسائل) مستثناة دايمًا، والبوت محتاج صلاحية «إدارة الرسائل»."))),
    h("div", { class: "am-master" }, count, sw(am.enabled, (v) => { am.enabled = v; grid.classList.toggle("am-off", !v); }))), grid);
  const fld = (label, hint, el) => h("div", { class: "set" }, h("label", {}, label), el, hint ? h("p", { class: "muted small" }, hint) : null);
  const pair = h("div", { class: "am-pair" }), drawPair = () => {
    clear(pair).append(
      fld("رومات صور فقط", "أي رسالة من غير صورة (أو GIF) بتتحذف.", chipsEd(am.images_only, ch.filter((c) => !am.youtube_only.includes(c[0])), cn, "+ إضافة روم…", drawPair)),
      fld("رومات يوتيوب فقط", "أي رسالة من غير لينك يوتيوب بتتحذف.", chipsEd(am.youtube_only, ch.filter((c) => !am.images_only.includes(c[0])), cn, "+ إضافة روم…", drawPair)));
  };
  drawPair();
  box.append(h("article", { class: "card full am-lists" }, h("h4", {}, "الاستثناءات والرومات الخاصة"),
    fld("تخطي الرومات", "الرقابة مش بتشتغل في الرومات دي.", chipsEd(am.exempt_channels, ch, cn, "+ إضافة روم…")),
    fld("تخطي الرولات", "أعضاء الرتب دي مستثنيين من الرقابة.", chipsEd(am.exempt_roles, rl, rn, "+ إضافة رتبة…")),
    state.data && state.data.tickets ? mrow("السماح بالروابط في رومات التذاكر", "قاعدة «الروابط» متحذفش اللينكات جوه أي تذكرة (العميل والسابورت). روابط الدعوات لسه ممنوعة.", sw(!!am.allow_links_tickets, (v) => { am.allow_links_tickets = v; })) : null,
    pair));
}
async function renderMod() {
  const box = $("modPane"), gid = state.gid; box.dataset.t = state.tab;
  if (!state.mod) {
    clear(box).append(h("article", { class: "card" }, h("p", { class: "muted" }, "بيحمّل بيانات الإدارة…")));
    try { const r = await api(`/api/guild/${gid}/mod`); if (state.gid !== gid) return; if (!r.available) throw 0;
      state.mod = { s: r.settings, roles: r.roles, stats: r.stats, snap: JSON.stringify(r.settings), page: 0, flt: { action: "", user: "" } };
      state.mod.bar = h("div", { class: "savebar hidden" }, h("span", {}, ico("warn"), " في تعديلات لسه متحفظتش"), h("span", { class: "end" },
        h("button", { class: "btn ghost", type: "button", onclick: () => { state.mod.s = JSON.parse(state.mod.snap); renderMod(); dirty(); } }, "تراجع"),
        h("button", { class: "btn primary", type: "button", onclick: saveMod }, "حفظ التغييرات")));
    } catch (e) { return clear(box).append(h("article", { class: "card" }, h("h4", {}, "الإدارة مش موصّلة بالداشبورد"), h("p", { class: "muted small" }, "كوج Moderation لازم يكون شغّال، ومسارات /api/guild/…/mod متوصّلة في dashboard.py (utils/mod_dashboard.py → mount)."))); }
  }
  if (state.tab !== box.dataset.t || state.gid !== gid) return;
  const m = state.mod, t = state.tab, ch = (state.data.channels || []).filter((c) => c.type === "text").map((c) => [c.id, "# " + c.name]);
  const rl = m.roles.map((r) => [r.id, r.name]), rn = (id) => (m.roles.find((r) => r.id === id) || { name: id }).name, cn = (id) => { const c = (state.data.channels || []).find((x) => x.id === id); return c ? "# " + c.name : id; };
  clear(box);
  if (t === "mod-cases") await renderCases(box);
  else if (t === "mod-auto") {
    renderAutoMod(box, m, ch, cn, rl, rn);
  } else if (t === "mod-raid") {
    const r = m.s.raid;
    box.append(h("article", { class: "card full" }, h("h4", {}, ico("mod-raid"), "الحماية من الريد"), mrow("تشغيل الحماية", "لو دخل عدد كبير في وقت قصير بيتفعّل «وضع الريد» والداخلين بيتعاقبوا.", sw(r.on, (v) => (r.on = v))),
      mrow("عدد الدخول", "اللي يعتبر ريد", num(r.joins, 3, 100, (n) => (r.joins = n))), mrow("خلال (ثانية)", null, num(r.seconds, 3, 120, (n) => (r.seconds = n))),
      mrow("الإجراء على الداخلين", null, sel([["kick", "طرد"], ["timeout", "كتم"], ["ban", "حظر"]], r.action, (v) => (r.action = v))),
      mrow("مدة وضع الريد (دقيقة)", null, num(r.duration_min, 1, 1440, (n) => (r.duration_min = n))), mrow("أقل عمر للحساب (يوم)", "0 = مقفول. الأحدث بيتطرد.", num(r.min_account_age_days, 0, 365, (n) => (r.min_account_age_days = n))),
      mrow("قفل الشاتات تلقائي", "وقت الريد بس، وبيتفتح بعده.", sw(r.lockdown, (v) => (r.lockdown = v)))));
  } else {
    const s = m.s, th = s.warn_thresholds;
    box.append(h("article", { class: "card" }, h("h4", {}, ico("mod-set"), "عام"), h("div", { class: "set" }, h("label", {}, "قناة سجل الإدارة"), sel([["", "غير محدد"], ...ch], s.log_channel_id || "", (v) => (s.log_channel_id = v || null))),
      h("div", { class: "set" }, h("label", {}, "رتب الإدارة"), chipsEd(s.mod_roles, rl, rn, "+ إضافة رتبة…"), h("p", { class: "muted small" }, "الرتب دي تقدر تستخدم أوامر المشرفين العاديين (تحذير، كتم، طرد، مسح).")),
      mrow("إشعار العضو في الخاص", null, sw(s.dm_on_action, (v) => (s.dm_on_action = v))), mrow("عمر التحذير (يوم)", "0 = مبينتهيش", num(s.warn_decay_days, 0, 365, (n) => (s.warn_decay_days = n)))));
    const c = h("article", { class: "card" }, h("h4", {}, ico("trend"), "التصعيد التلقائي"), h("p", { class: "muted small" }, "لما عدد التحذيرات النشطة يوصل لرقم، بيتنفّذ الإجراء تلقائي."));
    th.forEach((r, i) => { const row = mrow(r.count + " تحذيرات", null, sel([["timeout", "كتم"], ["kick", "طرد"], ["ban", "حظر"]], r.action, (v) => { r.action = v; r.seconds = v === "timeout" ? r.seconds || 3600 : null; renderMod(); }));
      if (r.action === "timeout") row.querySelector(".end").prepend(num(Math.round((r.seconds || 3600) / 60), 1, 40320, (n) => (r.seconds = n * 60)), h("small", { class: "muted" }, "دقيقة"));
      row.querySelector(".end").append(h("button", { class: "rm", type: "button", onclick: () => { th.splice(i, 1); dirty(); renderMod(); } }, "حذف")); c.append(row); });
    c.append(h("button", { class: "btn wide", type: "button", onclick: () => { let n = 1; while (th.some((r) => r.count === n)) n++; th.push({ count: n, action: "timeout", seconds: 3600 }); th.sort((a, b) => a.count - b.count); dirty(); renderMod(); } }, "+ إضافة حد"));
    box.append(c);
  }
  if (t !== "mod-cases") box.append(m.bar); dirty();
}
/* ═════════ الاختصارات الكلامية ═════════ */
const SC_MATCH = [["exact", "الرسالة كلها = الاختصار"], ["starts", "الرسالة تبدأ بالاختصار"], ["contains", "الرسالة فيها الاختصار"]];
const SC_MODE = [["reply", "رد على رسالة العضو"], ["send", "رسالة جديدة في الروم"]];
const SC_VARS = [["{user}", "منشن العضو"], ["{name}", "اسم العضو"], ["{server}", "اسم السيرفر"], ["{channel}", "الروم"]];
const SC_ERR = { trigger: "اكتب الاختصار.", trigger_long: "الاختصار طويل (أقصى 50 حرف).", response: "اكتب الرد.", response_long: "الرد طويل (أقصى 1500 حرف).", duplicate: "الاختصار ده موجود قبل كده.", limit: "وصلت للحد الأقصى من الاختصارات.", notfound: "مش موجود.", forbidden: "مالكش صلاحية على السيرفر ده." };
async function renderShortcuts() {
  const box = $("scPane"), gid = state.gid; box.dataset.t = "1";
  clear(box).append(h("article", { class: "card full" }, h("p", { class: "muted" }, "بيحمّل الاختصارات…")));
  let data;
  try { data = await api(`/api/guild/${gid}/shortcuts`); if (state.gid !== gid || state.tab !== "shortcuts") return; if (!data.available) throw 0; }
  catch (e) { if (state.gid !== gid || state.tab !== "shortcuts") return; return clear(box).append(h("article", { class: "card full" }, h("h4", {}, ico("shortcuts"), "الاختصارات مش موصّلة"), h("p", { class: "muted small" }, "كوج TextShortcuts لازم يكون شغّال في bot.py، ومسارات shortcuts متوصّلة في dashboard.py."))); }
  const blank = () => ({ id: null, kind: "reply", trigger: "", response: "", match: "exact", mode: "reply", delete_trigger: false, cooldown: 5, enabled: true });
  let f = blank();
  const fail = (e) => toast(SC_ERR[e.message] || "فشلت العملية", true);
  function draw() {
    clear(box);
    const items = data.items.filter((i) => i.kind === "reply"), on = items.filter((i) => i.enabled).length, uses = items.reduce((a, i) => a + i.uses, 0);
    box.append(h("div", { class: "kpis full" }, kpi("الاختصارات", nf.format(items.length), "var(--violet)"), kpi("المفعّل منها", nf.format(on), "var(--green)"), kpi("مرات الاستخدام", nf.format(uses), "var(--gold)")));
    const trig = h("input", { class: "inp", maxlength: data.max_trigger, placeholder: "مثلاً: السلام عليكم", value: f.trigger }); trig.oninput = () => (f.trigger = trig.value);
    const resp = h("textarea", { class: "inp ta", maxlength: data.max_response, placeholder: "الرد اللي البوت هيكتبه…" }, f.response); resp.oninput = () => (f.response = resp.value);
    const vars = h("div", { class: "chips" }, SC_VARS.map(([v, l]) => h("button", { class: "chip sc-var", type: "button", title: l, onclick: () => { const a = resp.selectionStart ?? resp.value.length; resp.setRangeText(v, a, resp.selectionEnd ?? a, "end"); f.response = resp.value; resp.focus(); } }, v + " ", h("small", { class: "muted" }, l))));
    const save = h("button", { class: "btn primary", type: "button", onclick: async () => {
      save.disabled = true;
      try { data = await api(`/api/guild/${gid}/shortcuts/save`, { ...f, kind: "reply" }); toast(f.id ? "اتعدّل الاختصار" : "اتضاف الاختصار"); f = blank(); draw(); } catch (e) { save.disabled = false; fail(e); }
    } }, f.id ? "حفظ التعديل" : "إضافة الاختصار");
    box.append(h("article", { class: "card full" }, h("h4", {}, ico("shortcuts"), f.id ? "تعديل اختصار" : "اختصار جديد"),
      h("p", { class: "muted small" }, "اكتب كلمة أو جملة، ولما أي عضو يكتبها في السيرفر البوت هيرد بالنص اللي تحدده. مفيش فرق بين الحروف الكبيرة والصغيرة ولا التشكيل. أوامر الإدارة بالكلام (حظر، قفل، تايم اوت…) في تاب «الأوامر الإدارية»."),
      h("div", { class: "set" }, h("label", {}, "الاختصار"), trig), h("div", { class: "set" }, h("label", {}, "الرد"), resp, vars),
      mrow("طريقة المطابقة", null, sel(SC_MATCH, f.match, (v) => (f.match = v))), mrow("طريقة الرد", null, sel(SC_MODE, f.mode, (v) => (f.mode = v))),
      mrow("مسح رسالة العضو", "البوت يمسح الرسالة اللي فيها الاختصار (محتاج صلاحية إدارة الرسائل).", sw(f.delete_trigger, (v) => (f.delete_trigger = v))),
      mrow("فاصل التكرار (ثواني)", "أقل مدة بين رد وتاني في نفس الروم. 0 = من غير فاصل.", num(f.cooldown, 0, 300, (v) => (f.cooldown = v))),
      h("div", { class: "pager" }, f.id ? h("button", { class: "btn ghost", type: "button", onclick: () => { f = blank(); draw(); } }, "إلغاء التعديل") : null, save)));
    const list = h("div", {});
    if (!items.length) list.append(h("p", { class: "muted" }, "لسه مفيش اختصارات. ضيف أول واحد من فوق."));
    items.forEach((it) => list.append(h("div", { class: "cs sc" + (it.enabled ? "" : " off") }, h("div", { class: "ic a-reply" }, ico("shortcuts")),
      h("div", {}, h("b", {}, h("span", { class: "sc-t", dir: "auto" }, it.trigger), " ", h("small", { class: "muted" }, SC_MATCH.find((m) => m[0] === it.match)[1] + " • " + SC_MODE.find((m) => m[0] === it.mode)[1] + " • " + nf.format(it.uses) + " استخدام")), h("div", { class: "rs", dir: "auto" }, it.response)),
      h("span", { class: "end" }, sw(it.enabled, async (v) => { try { await api(`/api/guild/${gid}/shortcuts/toggle`, { id: it.id, enabled: v }); it.enabled = v; draw(); } catch (e) { fail(e); draw(); } }),
        h("button", { class: "rm ed", type: "button", onclick: () => { f = { ...it }; draw(); window.scrollTo({ top: 0, behavior: "smooth" }); } }, "تعديل"),
        h("button", { class: "rm", type: "button", onclick: async () => { if (!confirm("تمسح الاختصار «" + it.trigger + "»؟")) return; try { await api(`/api/guild/${gid}/shortcuts/delete`, { id: it.id }); data.items = data.items.filter((x) => x.id !== it.id); toast("اتمسح الاختصار"); draw(); } catch (e) { fail(e); } } }, "حذف")))));
    box.append(h("article", { class: "card full" }, h("h4", {}, "كل الاختصارات"), list)); fxList(list, true);
  }
  draw();
}

/* ═════════ الوضع البطيء (Slow mode) ═════════ */
const SM_PRESETS = [0, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 21600];
const SM_ERR = { no_perm: "البوت مالوش صلاحية «إدارة الرومات» في الروم ده.", notfound: "الروم مش موجود.", failed: "ديسكورد رفض تعديل الروم.", delay: "المدة لازم تبقى من 0 لـ 21600 ثانية.", channels: "اختار رومات (لحد 25 في الطلب)." };
const smFmt = (s) => { if (!s) return "إيقاف"; const hh = Math.floor(s / 3600), mm = Math.floor((s % 3600) / 60), ss = s % 60; return [hh && hh + " س", mm && mm + " د", ss && ss + " ث"].filter(Boolean).join(" "); };
async function renderSlowmode() {
  const box = $("smPane"), gid = state.gid; box.dataset.t = "1";
  const live = () => state.gid === gid && state.tab === "slowmode";
  clear(box).append(h("article", { class: "card full" }, h("p", { class: "muted" }, "بيحمّل الرومات…")));
  let data;
  try { data = await api(`/api/guild/${gid}/slowmode`); if (!live()) return; if (!data.available) throw 0; }
  catch (e) { if (!live()) return; return clear(box).append(h("article", { class: "card full" }, h("h4", {}, ico("clock"), "الوضع البطيء مش موصّل"), h("p", { class: "muted small" }, "كوج Slowmode لازم يكون شغّال في bot.py، ومسارات slowmode متوصّلة في dashboard.py و web_internal.py."))); }
  const rows = data.channels, picked = new Set(), ui = { q: "", f: "all", bulk: 10 };
  let busy = false;
  const smSelect = (cur, fn) => {
    const vals = SM_PRESETS.includes(cur) ? SM_PRESETS : [...SM_PRESETS, cur].sort((a, b) => a - b);
    const s = h("select", { class: "sel", "aria-label": "مدة الوضع البطيء" }, ...vals.map((v) => h("option", { value: v, selected: v === cur }, smFmt(v))));
    s.onchange = () => fn(+s.value); return s;
  };
  const kpis = h("div", { class: "kpis full" }), list = h("div", { class: "sm-list full" });
  const drawKpis = () => {
    const on = rows.filter((c) => c.delay > 0), mx = Math.max(0, ...rows.map((c) => c.delay));
    clear(kpis).append(kpi("رومات بوضع بطيء", nf.format(on.length), "var(--gold)"), kpi("إجمالي الرومات", nf.format(rows.length), "var(--violet)"), kpi("أطول مدة", mx ? smFmt(mx) : "—", "var(--green)"));
  };
  async function applyTo(ids, delay) {
    if (busy || !ids.length) return; busy = true; let ok = 0, bad = null;
    try {
      for (let i = 0; i < ids.length; i += 10) {
        const r = await api(`/api/guild/${gid}/slowmode/set`, { channels: ids.slice(i, i + 10), delay });
        for (const x of r.results) { if (x.ok) { ok++; const c = rows.find((y) => y.id === x.id); if (c) c.delay = x.delay; } else bad = bad || x.error; }
      }
    } catch (e) { bad = bad || e.message; }
    busy = false;
    if (ok) toast(ids.length === 1 ? `اتضبط الوضع البطيء: ${smFmt(delay)}` : `اتضبط الوضع البطيء (${smFmt(delay)}) على ${nf.format(ok)} روم`);
    if (bad) toast(SM_ERR[bad] || "فشل تعديل بعض الرومات", true);
    if (live()) { drawKpis(); drawList(); }
  }
  const bulkBtn = h("button", { class: "btn primary", type: "button" }, "");
  const refreshBulk = () => { bulkBtn.textContent = `تطبيق على المحدد (${nf.format(picked.size)})`; bulkBtn.disabled = !picked.size; };
  const chips = h("div", { class: "cm-chips" });
  const drawChips = () => clear(chips).append(...SM_PRESETS.map((v) => h("button", { class: "cm-f" + (ui.bulk === v ? " on" : ""), type: "button", onclick: () => { ui.bulk = v; drawChips(); } }, smFmt(v))));
  const custom = h("input", { class: "num", type: "number", min: 0, max: data.max, placeholder: "ثواني", dir: "ltr", "aria-label": "مدة مخصصة بالثواني" });
  custom.oninput = () => { const n = Math.floor(+custom.value); if (custom.value !== "" && n >= 0 && n <= data.max) { ui.bulk = n; drawChips(); } };
  bulkBtn.onclick = () => applyTo([...picked], ui.bulk);
  let visible = [];
  const selAll = h("button", { class: "btn ghost sm", type: "button", onclick: () => { visible.forEach((c) => picked.add(c.id)); drawList(); } }, "تحديد الكل");
  const selNone = h("button", { class: "btn ghost sm", type: "button", onclick: () => { picked.clear(); drawList(); } }, "إلغاء التحديد");
  const offAll = h("button", { class: "btn ghost sm", type: "button", onclick: () => { const on = rows.filter((c) => c.delay > 0 && c.can_edit).map((c) => c.id); if (!on.length) return toast("مفيش رومات بوضع بطيء."); applyTo(on, 0); } }, "إيقاف الوضع البطيء في كل الرومات");
  function rowEl(c) {
    const cb = h("input", { type: "checkbox", "aria-label": "تحديد " + c.name }); cb.checked = picked.has(c.id); cb.onchange = () => { cb.checked ? picked.add(c.id) : picked.delete(c.id); refreshBulk(); };
    return h("div", { class: "sm-row" }, cb, h("span", { class: "nm", dir: "auto" }, (c.type === "voice" ? "(صوت) " : "# ") + c.name),
      h("span", { class: "sm-badge" + (c.delay ? " on" : "") }, c.delay ? smFmt(c.delay) : "مفيش"),
      c.can_edit ? smSelect(c.delay, (v) => applyTo([c.id], v)) : h("small", { class: "muted" }, "مفيش صلاحية"));
  }
  function drawList() {
    const y = window.scrollY; clear(list); const q = ui.q.trim().toLowerCase();
    visible = rows.filter((c) => (ui.f === "all" || (ui.f === "on" ? c.delay > 0 : c.delay === 0)) && (!q || c.name.toLowerCase().includes(q) || (c.category || "").toLowerCase().includes(q)));
    const cats = new Map(); visible.forEach((c) => { const k = c.category || ""; if (!cats.has(k)) cats.set(k, []); cats.get(k).push(c); });
    cats.forEach((items, name) => {
      const cbAll = h("input", { type: "checkbox", "aria-label": "تحديد كل رومات " + (name || "بدون كاتيجوري") }); cbAll.checked = items.every((c) => picked.has(c.id));
      cbAll.onchange = () => { items.forEach((c) => (cbAll.checked ? picked.add(c.id) : picked.delete(c.id))); drawList(); };
      list.append(h("article", { class: "card full sm-cat" }, h("header", {}, cbAll, h("h4", {}, name || "بدون كاتيجوري", " ", h("small", { class: "muted" }, nf.format(items.length)))), ...items.map(rowEl)));
    });
    if (!visible.length) list.append(h("article", { class: "card full" }, h("p", { class: "muted" }, "مفيش رومات مطابقة.")));
    refreshBulk(); window.scrollTo({ top: y, behavior: "instant" });
  }
  const q = h("input", { class: "inp", type: "search", placeholder: "ابحث عن روم أو كاتيجوري…", "aria-label": "بحث" }); q.oninput = () => { ui.q = q.value; drawList(); };
  const FIL = [["all", "كل الرومات"], ["on", "بوضع بطيء"], ["off", "من غير وضع بطيء"]];
  const fl = h("div", { class: "cm-chips" }), drawFl = () => clear(fl).append(...FIL.map(([k, l]) => h("button", { class: "cm-f" + (ui.f === k ? " on" : ""), type: "button", onclick: () => { ui.f = k; drawFl(); drawList(); } }, l)));
  drawFl(); drawChips(); drawKpis();
  clear(box);
  box.append(h("article", { class: "card full" }, h("h4", {}, ico("clock"), "الوضع البطيء"),
      h("p", { class: "muted small" }, "بيحدد أقل وقت بين رسالتين من نفس العضو في الروم. أعضاء الإدارة (إدارة الرسائل أو الرومات) مستثنيين منه. اختار مدة من القايمة جنب أي روم وهتتطبق فورًا."),
      data.can_manage ? null : h("div", { class: "ar-warn" }, ico("warn"), " البوت مالوش صلاحية «إدارة الرومات» (Manage Channels)، فمش هيقدر يغيّر الوضع البطيء.")),
    kpis,
    h("article", { class: "card full sm-bulk" }, h("h4", {}, "تطبيق على أكتر من روم"), h("p", { class: "muted small" }, "حدد الرومات بالمربعات، اختار المدة وبعدين «تطبيق»."),
      chips, h("div", { class: "sm-custom" }, h("small", { class: "muted" }, "أو مدة مخصصة (ثانية):"), custom),
      h("div", { class: "sm-acts" }, bulkBtn, selAll, selNone, offAll)),
    h("div", { class: "cm-bar full" }, h("div", { class: "cm-search" }, ico("search"), q), fl), list);
  drawList();
}

/* ═════════ الرولات التلقائية (رتب للأعضاء الجداد / البوتات / رابط دعوة محدد) ═════════ */
const AR_ERR = { invite: "لينك أو كود الدعوة شكله غلط.", duplicate: "نفس الدعوة متكررة في أكتر من قاعدة.", invite_roles: "اختار رتبة واحدة على الأقل لكل رابط دعوة.", notfound: "السيرفر مش موجود.", forbidden: "مالكش صلاحية على السيرفر ده." };
async function renderAutoRoles() {
  const box = $("arPane"), gid = state.gid; box.dataset.t = "1";
  const live = () => state.gid === gid && state.tab === "autoroles";
  clear(box).append(h("article", { class: "card full" }, h("p", { class: "muted" }, "بيحمّل الرولات التلقائية…")));
  let data;
  try { data = await api(`/api/guild/${gid}/autoroles`); if (!live()) return; if (!data.available) throw 0; }
  catch (e) { if (!live()) return; return clear(box).append(h("article", { class: "card full" }, h("h4", {}, ico("roles"), "الرولات التلقائية مش موصّلة"), h("p", { class: "muted small" }, "كوج AutoRoles لازم يكون شغّال في bot.py، ومسارات autoroles متوصّلة في dashboard.py و web_internal.py."))); }
  const fail = (e) => toast(AR_ERR[e.message] || (typeof API_ERR !== "undefined" && API_ERR[e.message]) || "فشلت العملية", true);
  const mk = (d) => ({ enabled: d.enabled, member: [...d.member_roles], bots: [...d.bot_roles], inv: d.invite_roles.map((r) => ({ code: r.code, roles: [...r.roles] })) });
  let s = mk(data), snap = JSON.stringify(s);
  const saveBtn = h("button", { class: "btn primary", type: "button" }, "حفظ التغييرات"), resetBtn = h("button", { class: "btn ghost", type: "button" }, "تراجع");
  const bar = h("div", { class: "ar-bar hidden" }, h("span", {}, "في تغييرات لسه ما اتحفظتش"), h("span", { class: "end" }, resetBtn, saveBtn));
  const warn = h("div", {});
  const refreshWarn = () => {
    clear(warn);
    if (!data.can_manage_roles) warn.append(h("div", { class: "ar-warn" }, ico("warn"), " البوت مالوش صلاحية «إدارة الرتب» (Manage Roles) في السيرفر، فمش هيقدر يدّي أي رتبة."));
    const bad = [...new Set([...s.member, ...s.bots, ...s.inv.flatMap((r) => r.roles)])].map((id) => data.roles.find((x) => x.id === id)).filter((r) => r && !r.ok);
    if (bad.length) warn.append(h("div", { class: "ar-warn" }, ico("warn"), " الرتب دي أعلى من رتبة البوت أو مساوية لها، فمش هيقدر يدّيها: " + bad.map((r) => r.name).join("، ") + ". ارفع رتبة البوت فوقها من إعدادات السيرفر."));
  };
  const touch = () => { bar.classList.toggle("hidden", JSON.stringify(s) === snap); refreshWarn(); };
  function picker(list, ph) {
    const wrap = h("div", { class: "ar-pick" }), name = (id) => (data.roles.find((x) => x.id === id) || { name: id }).name;
    const drawP = () => {
      clear(wrap); const c = h("div", { class: "chips" });
      list.forEach((id, i) => { const r = data.roles.find((x) => x.id === id), off = r && !r.ok;
        c.append(h("span", { class: "chip" + (off ? " warn" : ""), title: off ? "الرتبة دي أعلى من رتبة البوت" : "" }, (off ? "(!) " : "") + name(id), h("button", { type: "button", "aria-label": "حذف", onclick: () => { list.splice(i, 1); touch(); drawP(); } }, ico("x")))); });
      if (!list.length) c.append(h("span", { class: "muted small" }, "مفيش رتب"));
      wrap.append(c);
      if (list.length < data.limits.roles) {
        const sl = h("select", { class: "sel" }, h("option", { value: "" }, ph), ...data.roles.filter((r) => !list.includes(r.id)).map((r) => h("option", { value: r.id }, (r.ok ? "" : "(!) ") + r.name)));
        sl.onchange = () => { if (sl.value) { list.push(sl.value); touch(); drawP(); } }; wrap.append(sl);
      } else wrap.append(h("small", { class: "muted" }, "وصلت للحد الأقصى (" + data.limits.roles + " رتبة)."));
    };
    drawP(); return wrap;
  }
  function draw() {
    clear(box); refreshWarn();
    box.append(h("article", { class: "card full" }, h("h4", {}, ico("roles"), "الرولات التلقائية"),
      h("p", { class: "muted small" }, "البوت بيدّي الرتب دي لأي عضو جديد أول ما يدخل السيرفر. البوت لازم يكون معاه صلاحية «إدارة الرتب» ورتبته أعلى من الرتب اللي هيدّيها."),
      mrow("تفعيل الرولات التلقائية", "لو اتقفلت مفيش حد هياخد رتبة تلقائي (الإعدادات بتفضل محفوظة).", sw(s.enabled, (v) => { s.enabled = v; touch(); })), warn));
    box.append(h("article", { class: "card full" }, h("h4", {}, "الرولات التلقائية للأعضاء"), h("p", { class: "muted small" }, "بتتدّي لكل عضو (مش بوت) يدخل السيرفر."), picker(s.member, "+ إضافة رتبة…")));
    box.append(h("article", { class: "card full" }, h("h4", {}, "الرولات التلقائية للبوتات"), h("p", { class: "muted small" }, "بتتدّي لأي بوت يتضاف للسيرفر."), picker(s.bots, "+ إضافة رتبة…")));
    const inv = h("div", { class: "ar-inv" });
    const drawInv = () => {
      clear(inv);
      if (!s.inv.length) inv.append(h("p", { class: "muted small" }, "مفيش قواعد لسه. اضغط «أضف» وحط لينك الدعوة والرتبة."));
      s.inv.forEach((r, i) => {
        const code = h("input", { class: "inp", dir: "ltr", list: "arInvites", placeholder: "discord.gg/xxxx أو الكود", value: r.code, maxlength: 80, "aria-label": "رابط الدعوة" });
        code.oninput = () => { r.code = code.value.trim(); touch(); };
        inv.append(h("div", { class: "ar-rule" }, h("div", { class: "ar-rule-h" }, code, h("button", { class: "btn ghost sm", type: "button", onclick: () => { s.inv.splice(i, 1); touch(); drawInv(); } }, "حذف")), picker(r.roles, "+ رتبة للرابط ده…")));
      });
    };
    drawInv();
    const list = h("datalist", { id: "arInvites" }, ...(data.vanity ? [h("option", { value: "vanity" }, "الرابط المخصّص للسيرفر")] : []),
      ...data.invites.map((i) => h("option", { value: i.code }, [i.channel ? "#" + i.channel : "", i.inviter || "", nf.format(i.uses) + " استخدام"].filter(Boolean).join(" • "))));
    box.append(h("article", { class: "card full" }, h("h4", {}, "إضافة رتبة لرابط دعوة محدد"),
      h("p", { class: "muted small" }, "اللي يدخل السيرفر من اللينك ده بيتضاف له الرتبة (غير رتب الأعضاء العادية). اكتب الكود أو اللينك كامل، أو اختار من الدعوات الشغّالة. اكتب vanity للرابط المخصّص."),
      data.invites_ok ? null : h("div", { class: "ar-warn" }, ico("warn"), " البوت محتاج صلاحية «إدارة السيرفر» (Manage Server) عشان يعرف العضو دخل من أنهي دعوة. من غيرها القواعد دي مش هتشتغل."),
      inv, list,
      h("div", { class: "pager" }, h("button", { class: "btn", type: "button", onclick: () => { if (s.inv.length >= data.limits.invites) return toast("وصلت للحد الأقصى (" + data.limits.invites + " قاعدة).", true); s.inv.push({ code: "", roles: [] }); touch(); drawInv(); } }, "+ أضف"))));
    box.append(bar);
  }
  saveBtn.onclick = async () => {
    saveBtn.disabled = true;
    try {
      data = await api(`/api/guild/${gid}/autoroles/save`, { enabled: s.enabled, member_roles: s.member, bot_roles: s.bots, invites: s.inv.filter((r) => r.code || r.roles.length) });
      s = mk(data); snap = JSON.stringify(s); toast("اتحفظت الرولات التلقائية"); if (live()) { bar.classList.add("hidden"); draw(); }
    } catch (e) { fail(e); }
    saveBtn.disabled = false;
  };
  resetBtn.onclick = () => { s = mk(data); draw(); touch(); };
  draw();
}

/* ═════════ صفحة الأوامر (تشغيل/إيقاف + رتب ورومات + اختصارات الإدارة بالكلام) ═════════ */
const CM_FILTERS = [["all", "الكل"], ["on", "مفعّلة"], ["off", "معطّلة"], ["custom", "معدّلة"]];
const CM_USAGE = { lock: "{t} [#الروم] [السبب]", unlock: "{t} [#الروم] [السبب]", warn: "{t} @العضو [السبب]", timeout: "{t} @العضو 10m [السبب]", untimeout: "{t} @العضو [السبب]", kick: "{t} @العضو [السبب]", ban: "{t} @العضو [7d] [السبب]", unban: "{t} ID العضو [السبب]", addrole: "{t} @العضو اسم الرتبة", removerole: "{t} @العضو اسم الرتبة", nick: "{t} @العضو الاسم الجديد", purge: "{t} [العدد] [@عضو]" };
const ADMIN_GROUPS = [["التحكم في الشات", ["lock", "unlock", "purge"]], ["العقوبات والإشراف", ["warn", "timeout", "untimeout", "kick", "ban", "unban"]], ["الرتب والأسماء", ["addrole", "removerole", "nick"]]];
async function renderCommands(mode = "slash") {
  const admin = mode === "admin", tabKey = admin ? "admin-cmds" : "commands", box = $(admin ? "adPane" : "cmPane"), gid = state.gid; box.dataset.t = "1";
  const live = () => state.gid === gid && state.tab === tabKey;
  clear(box).append(h("article", { class: "card full" }, h("p", { class: "muted" }, "بيحمّل الأوامر…")));
  let data;
  try { data = await api(`/api/guild/${gid}/commands`); if (!live()) return; if (!data.available) throw 0; }
  catch (e) { if (!live()) return; return clear(box).append(h("article", { class: "card full" }, h("h4", {}, ico("cmd"), "صفحة الأوامر مش موصّلة"), h("p", { class: "muted small" }, "كوج CommandSettings لازم يكون شغّال في bot.py، ومسارات /commands متوصّلة في dashboard.py."))); }
  const ui = { q: "", f: "all", g: admin ? "admin" : state.cmGroup || "", open: null }, drafts = {};
  const grpOf = (c) => c.group || (c.items[0] && c.items[0].type === "text" ? "admin" : "other");   // لو الباك إند قديم ومفيهوش groups
  const groupDefs = data.groups && data.groups.length ? data.groups : [{ id: "admin", label: "الأوامر الإدارية" }, { id: "other", label: "كل الأوامر" }];
  const inGroup = (g) => data.categories.filter((c) => grpOf(c) === g);
  const groups = groupDefs.filter((g) => (admin ? g.id === "admin" : g.id !== "admin") && inGroup(g.id).length);   // الإدارية تاب لوحدها، والباقي في تاب «الأوامر»
  if (!groups.some((g) => g.id === ui.g)) ui.g = groups[0] ? groups[0].id : "";
  const scopeCats = () => groups.flatMap((g) => inGroup(g.id));
  const gbox = h("div", { class: "cm-groups full", role: "tablist", "aria-label": "أقسام الأوامر" });
  const all = () => (ui.q.trim() || admin ? scopeCats() : inGroup(ui.g)).flatMap((c) => c.items);
  const fail = (e) => toast(SC_ERR[e.message] || "فشلت العملية", true);
  const roleOpts = data.roles.map((r) => [r.id, r.name]);
  const chOpts = data.channels.map((c) => [c.id, (c.type === "category" ? "(كاتيجوري) " : c.type === "voice" ? "(صوتي) " : "# ") + c.name]);
  const labOf = (opts) => (id) => (opts.find((o) => o[0] === id) || [id, id])[1];
  const kpis = h("div", { class: "kpis full" }), bar = h("div", { class: "cm-bar full" }), listBox = h("div", { class: "cm-list" });
  const drawKpis = () => { const it = all(), on = it.filter((i) => i.enabled).length; clear(kpis).append(kpi("عدد الأوامر", nf.format(it.length), "var(--violet)"), kpi("المفعّلة", nf.format(on), "var(--green)"), kpi("المعطّلة", nf.format(it.length - on), "var(--red)"), kpi("المعدّلة", nf.format(it.filter((i) => i.custom).length), "var(--gold)")); };
  const reload = async () => { data = await api(`/api/guild/${gid}/commands`); if (live()) { drawGroups(); drawKpis(); drawBar(); drawList(); } };
  function shEd(it) {
    const wrap = h("div", {}), ex = it.name;
    const redraw = () => {
      clear(wrap); const c = h("div", { class: "chips" });
      it.shortcuts.forEach((s) => c.append(h("span", { class: "chip" }, s.trigger, h("button", { type: "button", title: "حذف", onclick: async () => { try { await api(`/api/guild/${gid}/shortcuts/delete`, { id: s.id }); it.shortcuts = it.shortcuts.filter((x) => x.id !== s.id); redraw(); } catch (e) { fail(e); } } }, ico("x")))));
      if (!it.shortcuts.length) c.append(h("span", { class: "muted small" }, "مفيش اختصارات لسه"));
      const i = h("input", { class: "inp", placeholder: "اكتب اختصار واضغط Enter (مثلاً: " + ex + ")", maxlength: 50 });
      i.onkeydown = async (e) => {
        if (e.key !== "Enter") return; e.preventDefault(); const v = i.value.trim(); if (!v) return;
        try { const r = await api(`/api/guild/${gid}/shortcuts/save`, { trigger: v, kind: it.kind, response: "", match: "starts", mode: "reply", delete_trigger: false, cooldown: 5, enabled: true });
          it.shortcuts = r.items.filter((x) => x.kind === it.kind).map((x) => ({ id: x.id, trigger: x.trigger, enabled: x.enabled })); redraw(); toast("اتضاف الاختصار"); } catch (err) { fail(err); }
      };
      wrap.append(c, i);
    };
    redraw(); return wrap;
  }
  function editor(it) {
    const d = (drafts[it.key] ||= { allow_roles: [...it.allow_roles], deny_roles: [...it.deny_roles], allow_channels: [...it.allow_channels], deny_channels: [...it.deny_channels], reply_ttl: it.reply_ttl });
    const mk = (title, sub, list, opts, ph) => h("div", { class: "set" }, h("label", {}, title), h("small", { class: "muted" }, sub), chipsEd(list, opts, labOf(opts), ph));
    const grid = h("div", { class: "cm-grid" }, mk("رتب مسموحة", "لو حددت رتب، الأمر بيشتغل لأصحابها بس", d.allow_roles, roleOpts, "+ إضافة رتبة…"), mk("رتب ممنوعة", "أصحاب الرتب دي مايقدروش يستخدموا الأمر", d.deny_roles, roleOpts, "+ إضافة رتبة…"),
      mk("رومات مسموحة", "لو حددت، الأمر بيشتغل فيها بس (الكاتيجوري بتشمل رومّاتها)", d.allow_channels, chOpts, "+ إضافة روم…"), mk("رومات ممنوعة", "الأمر مبيشتغلش في الرومات دي", d.deny_channels, chOpts, "+ إضافة روم…"));
    const extra = it.type === "slash"
      ? mrow("حذف الرد تلقائيًا بعد (ثواني)", "0 = الرد مايتحذفش. من 3 لـ 600 ثانية.", num(d.reply_ttl, 0, 600, (v) => (d.reply_ttl = v)))
      : h("div", { class: "set" }, h("label", {}, "الاختصارات"), h("small", { class: "muted" }, "الكلمات اللي لما الإدارة تكتبها في أول رسالتها البوت ينفّذ الأمر. الصيغة: " + CM_USAGE[it.kind].replace("{t}", "الاختصار")), shEd(it));
    const save = h("button", { class: "btn primary sm", type: "button", onclick: async () => {
      save.disabled = true;
      try { const r = await api(`/api/guild/${gid}/commands/save`, { key: it.key, enabled: it.enabled, ...d }); Object.assign(it, r); delete drafts[it.key]; toast("اتحفظت إعدادات الأمر"); drawKpis(); drawList(); } catch (e) { save.disabled = false; fail(e); }
    } }, "حفظ");
    const reset = h("button", { class: "btn ghost sm", type: "button", onclick: async () => { try { const r = await api(`/api/guild/${gid}/commands/reset`, { key: it.key }); Object.assign(it, r); delete drafts[it.key]; toast("رجع للإعدادات الافتراضية"); drawKpis(); drawList(); } catch (e) { fail(e); } } }, "إعادة للافتراضي");
    return h("div", { class: "cm-edit" }, grid, extra, h("p", { class: "muted small" }, "صاحب السيرفر ومعاه صلاحية أدمن بيتخطّوا قيود الرتب والرومات (مش التعطيل)."), h("div", { class: "cm-act" }, reset, save));
  }
  function row(it) {
    const open = ui.open === it.key;
    return h("div", { class: "cm" + (it.enabled ? "" : " off") + (open ? " open" : "") },
      h("div", { class: "cm-head" }, h("div", { class: "ic a-" + (it.kind || "reply") }, ico(it.type === "text" ? it.kind : "cmd")),
        h("div", { class: "cm-info" }, h("b", { dir: "auto" }, it.name, it.type === "text" ? h("span", { class: "tag" }, "بالكلام") : null, it.custom ? h("span", { class: "tag gold" }, "معدّل") : null), h("small", { class: "muted", title: it.desc }, it.desc)),
        h("span", { class: "end" }, sw(it.enabled, async (v) => { try { const r = await api(`/api/guild/${gid}/commands/save`, { key: it.key, enabled: v, allow_roles: it.allow_roles, deny_roles: it.deny_roles, allow_channels: it.allow_channels, deny_channels: it.deny_channels, reply_ttl: it.reply_ttl }); Object.assign(it, r); } catch (e) { fail(e); } drawKpis(); drawList(); }),
          h("button", { class: "btn ghost sm", type: "button", "aria-expanded": String(open), onclick: () => { ui.open = open ? null : it.key; delete drafts[it.key]; drawList(); } }, open ? "إغلاق" : "تعديل"))),
      open ? editor(it) : null);
  }
  async function setEnabled(it, v) {
    try { const r = await api(`/api/guild/${gid}/commands/save`, { key: it.key, enabled: v, allow_roles: it.allow_roles, deny_roles: it.deny_roles, allow_channels: it.allow_channels, deny_channels: it.deny_channels, reply_ttl: it.reply_ttl }); Object.assign(it, r); } catch (e) { fail(e); }
    drawKpis(); drawList();
  }
  function card(label, all, rows) {
    const keys = all.map((i) => i.key), allOn = all.every((i) => i.enabled);
    return h("article", { class: "card full cm-cat" }, h("header", {}, h("h4", {}, label, " ", h("small", { class: "muted" }, nf.format(all.length))),
      h("span", { class: "end cm-master" }, h("small", { class: "muted" }, "تشغيل/إيقاف القسم كله"), sw(allOn, async (v) => { try { await api(`/api/guild/${gid}/commands/bulk`, { keys, enabled: v }); await reload(); } catch (e) { fail(e); drawList(); } }))), ...rows.map(row));
  }
  function drawList() {   // بيحافظ على مكان السكرول بعد كل إعادة رسم (فتح/قفل أمر، تشغيل/إيقاف…)
    const y = window.scrollY; drawListRaw();
    const back = () => window.scrollTo({ top: y, behavior: "instant" }); back(); requestAnimationFrame(back);
  }
  function drawListRaw() {
    clear(listBox); const q = ui.q.trim().toLowerCase(); let shown = 0;
    const pass = (it) => (ui.f === "all" || (ui.f === "on" && it.enabled) || (ui.f === "off" && !it.enabled) || (ui.f === "custom" && it.custom))
      && (!q || (it.name + " " + it.desc + " " + it.key + " " + (it.shortcuts || []).map((s) => s.trigger).join(" ")).toLowerCase().includes(q));
    if (q && groups.length > 1) listBox.append(h("p", { class: "muted small cm-hint" }, "نتائج البحث من كل الأقسام"));
    (q || admin ? scopeCats() : inGroup(ui.g)).forEach((c) => {
      const rows = c.items.filter(pass); if (!rows.length) return;
      if (c.items[0].type === "text") {   // أوامر الإدارة بالكلام: متقسّمة لمجموعات فرعية (شات / عقوبات / رتب)
        const known = ADMIN_GROUPS.flatMap((g) => g[1]);
        [...ADMIN_GROUPS, ["أوامر أخرى", c.items.filter((i) => !known.includes(i.kind)).map((i) => i.kind)]].forEach(([label, kinds]) => {
          const all = c.items.filter((i) => kinds.includes(i.kind)), part = all.filter(pass); if (!part.length) return;
          shown += part.length; listBox.append(card(label, all, part));
        });
        return;
      }
      shown += rows.length; listBox.append(card(c.label, c.items, rows));
    });
    if (!shown) listBox.append(h("article", { class: "card full" }, h("p", { class: "muted" }, "مفيش أوامر مطابقة.")));
  }
  function drawGroups() {
    clear(gbox).append(...groups.map((g) => { const its = inGroup(g.id).flatMap((c) => c.items);
      return h("button", { class: "cm-g" + (ui.g === g.id ? " on" : ""), type: "button", role: "tab", "aria-selected": String(ui.g === g.id),
        onclick: () => { ui.g = state.cmGroup = g.id; ui.q = ""; drawGroups(); drawKpis(); drawBar(); drawList(); } }, g.label, h("small", {}, nf.format(its.length))); }));
  }
  function drawBar() {
    const q = h("input", { class: "inp", type: "search", placeholder: "ابحث عن أمر أو وصف أو اختصار…", value: ui.q, "aria-label": "بحث" }); q.oninput = () => { ui.q = q.value; drawKpis(); drawList(); };
    const fl = h("div", { class: "cm-chips" }, CM_FILTERS.map(([k, l]) => h("button", { class: "cm-f" + (ui.f === k ? " on" : ""), type: "button", onclick: () => { ui.f = k; drawBar(); drawList(); } }, l)));
    clear(bar).append(h("div", { class: "cm-search" }, ico("search"), q), fl);
  }
  clear(box).append(...(admin ? [] : [gbox]), kpis, bar, listBox); drawGroups(); drawKpis(); drawBar(); drawList();
}

async function renderCases(box) {
  const m = state.mod, st = m.stats, gid = state.gid;
  box.append(h("div", { class: "kpis full" }, kpi("حالات آخر 7 أيام", nf.format(st.week), "var(--violet)"), kpi("آخر 30 يوم", nf.format(st.month), "var(--blue)"), kpi("إجمالي الحالات", nf.format(st.total), "var(--gold)"), kpi("تحذيرات نشطة", nf.format(st.warns), "var(--red)")));
  const list = h("div", {}), pg = h("div", { class: "pager" }), f = m.flt;
  const user = h("input", { class: "inp", placeholder: "ID العضو (اختياري)", dir: "ltr", value: f.user, inputmode: "numeric" });
  const go = () => { f.user = user.value.trim(); m.page = 0; load(); }; user.onkeydown = (e) => { if (e.key === "Enter") go(); };
  box.append(h("article", { class: "card full" }, h("h4", {}, "سجل الحالات"), h("div", { class: "filters" }, sel(ACT_OPT, f.action, (v) => { f.action = v; m.page = 0; load(); }), user, h("button", { class: "btn primary", type: "button", onclick: go }, "بحث")), list, pg));
  async function act(c, op, extra, okMsg) { try { await api(`/api/guild/${gid}/mod/case`, { op, case_id: c.case_id, ...extra }); toast(okMsg); if (op !== "reason") { const r = await api(`/api/guild/${gid}/mod`); m.stats = r.stats; } load(); } catch (e) { toast("فشلت العملية", true); } }
  async function load() {
    try {
      const r = await api(`/api/guild/${gid}/mod/cases`, { action: f.action, user: f.user, page: m.page }); clear(list); clear(pg);
      if (!r.items.length) list.append(h("p", { class: "muted" }, "مفيش حالات مطابقة."));
      r.items.forEach((c) => list.append(h("div", { class: "cs" + (c.stateful && !c.active ? " off" : "") }, h("div", { class: "ic a-" + c.action }, ico(c.action)),
        h("div", {}, h("b", {}, "#" + c.case_id + " " + c.label + " ", h("small", { class: "muted" }, (c.name || c.user_id) + " • " + new Date(c.created_at * 1000).toLocaleString("ar-EG", { dateStyle: "medium", timeStyle: "short" }))), h("div", { class: "rs" }, c.reason || "—")),
        h("span", { class: "end" }, c.action === "warn" && c.active ? h("button", { class: "rm go", type: "button", onclick: () => act(c, "unwarn", {}, "اتلغى التحذير") }, "إلغاء") : null,
          h("button", { class: "rm ed", type: "button", onclick: () => { const t = prompt("السبب الجديد:", c.reason); if (t && t.trim()) act(c, "reason", { reason: t.trim() }, "اتعدّل السبب"); } }, "السبب"),
          h("button", { class: "rm", type: "button", onclick: () => { if (confirm("تمسح الحالة #" + c.case_id + " نهائيًا؟")) act(c, "delete", {}, "اتمسحت الحالة"); } }, "حذف")))));
      fxList(list, true); const pages = Math.max(1, Math.ceil(r.total / r.size));
      pg.append(h("button", { class: "btn", type: "button", disabled: m.page <= 0, onclick: () => { m.page--; load(); } }, "السابق"), h("span", { class: "muted small" }, (m.page + 1) + " / " + pages + " • " + nf.format(r.total) + " حالة"), h("button", { class: "btn", type: "button", disabled: m.page >= pages - 1, onclick: () => { m.page++; load(); } }, "التالي"));
    } catch (e) { clear(list).append(h("p", { class: "muted" }, "تعذّر تحميل الحالات.")); }
  }
  await load();
}
async function saveMod() {
  const m = state.mod; if (!m) return; const btn = m.bar.querySelector(".primary"); btn.disabled = true;
  try { const r = await api(`/api/guild/${state.gid}/mod/settings`, { settings: m.s }); m.s = r.settings; m.roles = r.roles; m.stats = r.stats; m.snap = JSON.stringify(m.s); toast("اتحفظت إعدادات الإدارة"); renderMod(); }
  catch (e) { toast("فشل الحفظ", true); } btn.disabled = false;
}

/* ═════════════════════════════════════════════════════════════════════════════
   ميزات جديدة: الترحيب • السجلات • البوستات • رومات مؤقتة • الألوان • فويس أونلاين • النسخ الاحتياطي
   + بحث سريع (Ctrl+K) + حماية من ضياع التعديلات
   كل ميزة بتكلّم:  GET  /api/guild/{gid}/feature/{key}
                    POST /api/guild/{gid}/feature/{key}/save | toggle | action
   (الباك إند: شوف FEATURES_API.md)
   ═════════════════════════════════════════════════════════════════════════════ */
Object.assign(ICONS, {
  chev: '<path d="M6 15l6-6 6 6"/>',
  welcome: '<circle class="f" cx="10" cy="8" r="4"/><circle cx="10" cy="8" r="4"/><path d="M3 20a7 7 0 0 1 14 0M19 8v6M16 11h6"/>',
  logs: '<path class="f" d="M6 3h9l4 4v14H6z"/><path d="M6 3h9l4 4v14H6zM14 3v5h5M9 12h7M9 16h7"/>',
  boosts: '<path class="f" d="M6 4h12l4 6-10 11L2 10z"/><path d="M6 4h12l4 6-10 11L2 10zM2 10h20M9 4l-2 6 5 11 5-11-2-6"/>',
  tempvoice: '<rect class="f" x="9" y="3" width="6" height="11" rx="3"/><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3M9 21h6"/>',
  colors: '<path class="f" d="M12 3a9 9 0 1 0 0 18c1.5 0 2-1 1.6-2-.5-1.3.3-2.5 1.8-2.5H17a4 4 0 0 0 4-4C21 6.5 17 3 12 3z"/><path d="M12 3a9 9 0 1 0 0 18c1.5 0 2-1 1.6-2-.5-1.3.3-2.5 1.8-2.5H17a4 4 0 0 0 4-4C21 6.5 17 3 12 3z"/><circle cx="7.5" cy="11" r="1"/><circle cx="10" cy="7" r="1"/><circle cx="15" cy="7.5" r="1"/>',
  voice247: '<path d="M4 15v-3a8 8 0 0 1 16 0v3"/><rect class="f" x="3" y="14" width="4" height="6" rx="1.5"/><rect x="3" y="14" width="4" height="6" rx="1.5"/><rect class="f" x="17" y="14" width="4" height="6" rx="1.5"/><rect x="17" y="14" width="4" height="6" rx="1.5"/>',
  honeypot: '<path class="f" d="M12 3l8 3v6c0 4.5-3.2 8-8 9-4.8-1-8-4.5-8-9V6z"/><path d="M12 3l8 3v6c0 4.5-3.2 8-8 9-4.8-1-8-4.5-8-9V6zM12 8v5M12 16v.5"/>',
  backup: '<ellipse class="f" cx="12" cy="6" rx="8" ry="3"/><ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v6c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/>',
});

const FT_V = ["{user}", "{username}", "{avatar}", "{server}", "{channel}", "{count}", "{memberCount}", "{&اسم الرتبة}", "{#اسم الروم}", "{everyone}", "{here}"];
const FT_ERR = { no_perm: "البوت مالوش صلاحية كافية لده.", channel: "اختار روم صالح.", notfound: "العنصر مش موجود.", forbidden: "مالكش صلاحية على السيرفر ده.", invalid: "في قيمة غلط في الإعدادات.",
  limit: "وصلت للحد الأقصى.", unavailable: "الميزة مش شغّالة دلوقتي.", not_saved: "احفظ التعديلات الأول.", busy: "في عملية شغّالة، جرّب بعد شوية.", too_large: "الصورة كبيرة، الحد الأقصى 4MB.", bad_image: "الملف لازم يكون صورة PNG أو JPG أو GIF أو WebP." };
const ftErr = (e) => (e && e.message === "auth" ? "" : FT_ERR[e && e.message] || "فشلت العملية");

const FT = {
  welcome: { icon: "welcome", title: "الترحيب والوداع", short: "الترحيب", desc: "رسالة ترحيب للأعضاء الجداد ورسالة وداع لما حد يمشي.",
    actions: [["test", "جرّب رسالة الترحيب"]],
    fields: [
      { t: "head", label: "الترحيب" },
      { t: "channel", key: "channel", label: "روم الترحيب", kind: "text" },
      { t: "text", key: "message", label: "رسالة الترحيب", multi: 1, vars: FT_V, max: 1500 },
      { t: "toggle", key: "embed", label: "إرسال كـ Embed", sub: "الرسالة بتظهر جوه كارت منسّق بصورة العضو." },
      { t: "image", key: "image", label: "صورة مع الترحيب", sub: "بتتبعت مع كل رسالة ترحيب (جوه الكارت لو الـ Embed شغّال). PNG / JPG / GIF / WebP حتى 4MB." },
      { t: "toggle", key: "dm", label: "رسالة خاصة للعضو", sub: "البوت يبعت للعضو الجديد في الخاص كمان." },
      { t: "text", key: "dm_message", label: "نص الرسالة الخاصة", multi: 1, vars: FT_V, max: 1500, show: (s) => s.dm },
      { t: "number", key: "delete_after", label: "حذف رسالة الترحيب بعد (ثانية)", sub: "0 = متتحذفش.", min: 0, max: 3600 },
      { t: "head", label: "الوداع" },
      { t: "toggle", key: "leave_on", label: "تفعيل رسالة الوداع" },
      { t: "channel", key: "leave_channel", label: "روم الوداع", kind: "text", show: (s) => s.leave_on },
      { t: "text", key: "leave_message", label: "رسالة الوداع", multi: 1, vars: FT_V, max: 1500, show: (s) => s.leave_on },
    ] },
  logs: { icon: "logs", title: "سجلات السيرفر", short: "السجلات", desc: "سجّل كل اللي بيحصل في السيرفر في روم مخصوص: حذف وتعديل الرسايل، دخول وخروج الأعضاء، والصوت.",
    actions: [["test", "ابعت رسالة تجريبية"]],
    fields: [
      { t: "channel", key: "channel", label: "الروم الافتراضي للسجلات", kind: "text", sub: "أي حدث ملوش روم مخصوص بيتسجّل هنا." },
      { t: "toggle", key: "ignore_bots", label: "تجاهل البوتات", sub: "مفيش سجل لأفعال البوتات." },
      { t: "multichan", key: "ignored_channels", label: "رومات مستثناة", kind: "text", sub: "اللي يحصل في الرومات دي متسجّلش." },
      { t: "head", label: "الرسايل" },
      { t: "channel", key: "routes.messages", label: "روم مخصوص للرسايل", kind: "text" },
      { t: "toggle", key: "events.message_delete", label: "حذف رسالة" }, { t: "toggle", key: "events.message_edit", label: "تعديل رسالة" }, { t: "toggle", key: "events.message_bulk", label: "حذف رسايل بالجملة" },
      { t: "head", label: "الأعضاء" },
      { t: "channel", key: "routes.members", label: "روم مخصوص للأعضاء", kind: "text" },
      { t: "toggle", key: "events.member_join", label: "دخول عضو" }, { t: "toggle", key: "events.member_leave", label: "خروج عضو" }, { t: "toggle", key: "events.member_ban", label: "حظر / فك حظر" },
      { t: "toggle", key: "events.member_nick", label: "تغيير الاسم" }, { t: "toggle", key: "events.member_roles", label: "تغيير الرتب" }, { t: "toggle", key: "events.member_timeout", label: "الكتم (Timeout)" },
      { t: "head", label: "الرومات والرتب" },
      { t: "channel", key: "routes.server", label: "روم مخصوص للسيرفر", kind: "text" },
      { t: "toggle", key: "events.channel_change", label: "إنشاء / حذف / تعديل روم" }, { t: "toggle", key: "events.role_change", label: "إنشاء / حذف / تعديل رتبة" },
      { t: "head", label: "الدعوات" },
      { t: "channel", key: "routes.invites", label: "روم مخصوص للدعوات", kind: "text", sub: "مين دخل بأنهي دعوة، وإنشاء ومسح الدعوات." },
      { t: "toggle", key: "events.invite_join", label: "دخول عضو بدعوة" }, { t: "toggle", key: "events.invite_create", label: "إنشاء دعوة" }, { t: "toggle", key: "events.invite_delete", label: "مسح / انتهاء دعوة" },
      { t: "head", label: "الصوت" },
      { t: "channel", key: "routes.voice", label: "روم مخصوص للصوت", kind: "text" },
      { t: "toggle", key: "events.voice_join", label: "دخول روم صوتي" }, { t: "toggle", key: "events.voice_leave", label: "خروج من روم صوتي" }, { t: "toggle", key: "events.voice_move", label: "الانتقال بين الرومات الصوتية" },
    ] },
  boosts: { icon: "boosts", title: "رسايل البوست", short: "البوستات", desc: "شكر تلقائي لأي حد يعمل Boost للسيرفر، وهدية رتبة اختيارية.",
    actions: [["test", "جرّب رسالة البوست"]],
    fields: [
      { t: "channel", key: "channel", label: "روم الشكر", kind: "text" },
      { t: "text", key: "message", label: "رسالة الشكر", multi: 1, vars: ["{user}", "{username}", "{avatar}", "{server}", "{channel}", "{count}", "{memberCount}", "{boosts}", "{level}", "{&اسم الرتبة}", "{#اسم الروم}", "{everyone}", "{here}"], max: 1500 },
      { t: "toggle", key: "embed", label: "إرسال كـ Embed" },
      { t: "role", key: "reward_role", label: "رتبة هدية للبوستر", sub: "اختياري — بتتشال لو البوست خلص." },
      { t: "number", key: "delete_after", label: "حذف الرسالة بعد (ثانية)", sub: "0 = متتحذفش.", min: 0, max: 86400 },
    ] },
  tempvoice: { icon: "tempvoice", title: "الرومات الصوتية المؤقتة", short: "رومات مؤقتة", desc: "العضو يدخل روم «الإنشاء» فيتعمل له روم صوتي خاص بيه، ويتحذف لما يفضى.",
    fields: [
      { t: "channel", key: "creator", label: "روم الإنشاء", kind: "voice", sub: "أي عضو يدخله هيتعمل له روم." },
      { t: "channel", key: "category", label: "الكاتيجوري", kind: "category", sub: "الرومات الجديدة بتتعمل جواها." },
      { t: "text", key: "name", label: "اسم الروم", vars: ["{user}", "{count}"], max: 60, sub: "مثال: روم {user}" },
      { t: "number", key: "limit", label: "حد الأعضاء الافتراضي", sub: "0 = من غير حد.", min: 0, max: 99 },
      { t: "toggle", key: "delete_empty", label: "حذف الروم لما يفضى" },
      { t: "toggle", key: "owner_perms", label: "صلاحيات إدارة الروم لصاحبه", sub: "يقدر يغيّر الاسم والحد ويقفل الروم." },
      { t: "role", key: "required_role", label: "رتبة مطلوبة للإنشاء", sub: "اختياري — فاضي = الكل." },
    ] },
  colors: { icon: "colors", title: "ألوان الأعضاء", short: "الألوان", desc: "رتب ألوان يختار منها الأعضاء لون اسمهم بنفسهم.",
    actions: [["publish", "إرسال / تحديث لوحة الألوان"]],
    fields: [
      { t: "channel", key: "panel_channel", label: "روم لوحة الألوان", kind: "text", sub: "البوت هيبعت رسالة فيها أزرار الألوان." },
      { t: "toggle", key: "single", label: "لون واحد بس لكل عضو", sub: "اختيار لون جديد بيشيل القديم." },
      { t: "colors", key: "colors", label: "قايمة الألوان", max: 50, sub: "لحد 50 لون. كل 25 لون بيتبعتوا في رسالة لوحدها (حد ديسكورد للزراير)." },
    ] },
  voice247: { icon: "voice247", title: "فويس أونلاين", short: "فويس أونلاين", desc: "خلّي البوت قاعد في روم صوتي 24 ساعة ويرجع لوحده لو اتفصل.",
    actions: [["rejoin", "ادخل الروم دلوقتي"]],
    fields: [
      { t: "channel", key: "channel", label: "الروم الصوتي", kind: "voice" },
      { t: "toggle", key: "self_deaf", label: "البوت يكون Deafened", sub: "أخف على الاستهلاك." },
      { t: "toggle", key: "self_mute", label: "البوت يكون Muted" },
    ] },
  honeypot: { icon: "honeypot", title: "مصيدة المخترقين", short: "مصيدة المخترقين", desc: "روم فخ: أي حد يبعت فيه أي رسالة (أدمن أو عضو أو بوت) بيتحذف كلامه ويتطرد فورًا.",
    actions: [["publish", "إرسال / تحديث رسالة المصيدة"]],
    fields: [
      { t: "channel", key: "channel", label: "روم المصيدة", kind: "text", sub: "لازم الأعضاء يقدروا يكتبوا فيه، وأي رسالة هنا = طرد. متستخدمش روم عادي." },
      { t: "text", key: "message", label: "رسالة المصيدة", multi: 1, vars: ["{server}", "{channel}", "{count}", "{&اسم الرتبة}", "{#اسم الروم}", "{everyone}", "{here}"], max: 1500, sub: "بتتبعت في الروم بزرار «إرسال / تحديث» بعد الحفظ." },
      { t: "toggle", key: "embed", label: "إرسال كـ Embed" },
    ] },
  backup: { icon: "backup", title: "النسخ الاحتياطي", short: "النسخ الاحتياطي", desc: "نسخة من هيكل السيرفر (الرومات والرتب والصلاحيات) تقدر ترجع لها وقت الكوارث.", custom: renderBackup },
};

/* ── حالة الصفحة الحالية + أدوات صغيرة ── */
const ft = { key: null, gid: null, data: null, s: null, snap: "", bar: null, box: null };
const ftNorm = () => { FT[ft.key].fields.forEach((f) => { if ((f.t === "multichan" || f.t === "colors") && !Array.isArray(getp(ft.s, f.key))) setp(ft.s, f.key, []); }); ft.snap = JSON.stringify(ft.s); };
const ftDirty = () => !!ft.data && JSON.stringify(ft.s) !== ft.snap;
const ftMark = () => { if (ft.bar) ft.bar.classList.toggle("hidden", !ftDirty()); };
const getp = (o, p) => p.split(".").reduce((a, k) => (a == null ? a : a[k]), o);
const setp = (o, p, v) => { const ks = p.split("."), l = ks.pop(); let c = o; ks.forEach((k) => (c = c[k] == null ? (c[k] = {}) : c[k])); c[l] = v; };
const ftSample = (t) => String(t).replace(/\{&([^{}]+)}/g, (_, n) => "@" + n.trim()).replace(/\{#([^{}]+)}/g, (_, n) => "#" + n.trim().replace(/^#/, "")).replace(/\{(user|username|avatar|server|count|memberCount|boosts|level|channel|everyone|here)}/g, (_, k) => ({ user: "@فرعون", username: "فرعون", avatar: "https://cdn.discordapp.com/avatar.png", server: (state.data && state.data.name) || "السيرفر", count: "1,250", memberCount: "1,250", boosts: "14", level: "2", channel: "عام", everyone: "@everyone", here: "@here" })[k]);
const ftChannels = (kind) => { const all = (ft.data && ft.data.channels) || (state.data && state.data.channels) || []; const ok = { text: ["text"], voice: ["voice", "stage"], category: ["category"] }[kind] || ["text"]; return all.filter((c) => ok.includes(c.type)); };
const ftChOpts = (kind) => ftChannels(kind).map((c) => [c.id, (kind === "voice" ? "(صوت) " : kind === "category" ? "(كاتيجوري) " : "# ") + c.name]);
const ftRoleOpts = () => ((ft.data && ft.data.roles) || []).map((r) => [r.id, r.name]);

function ftPick(opts, v, ph, fn) {
  if (v && !opts.some((o) => String(o[0]) === String(v))) opts = [...opts, [v, "غير موجود (" + v + ")"]];
  const s = h("select", { class: "sel ft-sel" }, h("option", { value: "" }, ph), ...opts.map(([k, l]) => h("option", { value: k, selected: String(k) === String(v == null ? "" : v) }, l)));
  s.onchange = () => fn(s.value); return s;
}
function ftMulti(list, opts, ph) {
  const box = h("div", {}), draw = () => {
    clear(box); const c = h("div", { class: "chips" });
    list.forEach((v, i) => c.append(h("span", { class: "chip" }, (opts.find((o) => o[0] === v) || [v, v])[1], h("button", { type: "button", title: "إزالة", onclick: () => { list.splice(i, 1); ftMark(); draw(); } }, ico("x")))));
    if (!list.length) c.append(h("span", { class: "muted small" }, "—"));
    box.append(c, h("select", { class: "sel ft-sel", onchange: (e) => { const v = e.target.value; if (v) { list.push(v); ftMark(); draw(); } } }, h("option", { value: "" }, ph), ...opts.filter((o) => !list.includes(o[0])).map((o) => h("option", { value: o[0] }, o[1]))));
  }; draw(); return box;
}
function ftText(f, s) {
  const el = f.multi ? h("textarea", { class: "inp ft-ta", rows: 3, maxlength: f.max || 1000, dir: "auto" }) : h("input", { class: "inp", maxlength: f.max || 200, dir: "auto" });
  el.value = getp(s, f.key) || "";
  const pv = h("div", { class: "ft-pv" });
  const upd = () => { pv.textContent = el.value ? ftSample(el.value) : ""; pv.classList.toggle("hidden", !el.value || !f.vars); };
  el.oninput = () => { setp(s, f.key, el.value); upd(); ftMark(); };
  const vars = f.vars ? h("div", { class: "ft-vars" }, ...f.vars.map((x) => h("button", { type: "button", class: "cm-f", onclick: () => { const a = el.selectionStart == null ? el.value.length : el.selectionStart, b = el.selectionEnd == null ? a : el.selectionEnd; el.setRangeText(x, a, b, "end"); el.dispatchEvent(new Event("input")); el.focus(); } }, x))) : null;
  upd(); return h("div", { class: "ft-txt" }, el, vars, pv);
}
const FT_PRESETS = ["#ef4444", "#f97316", "#facc15", "#22c55e", "#14b8a6", "#38bdf8", "#6366f1", "#a855f7", "#ec4899", "#f1f5f9"];
function ftColors(f, s) {
  if (!Array.isArray(getp(s, f.key))) setp(s, f.key, []);
  const list = getp(s, f.key), box = h("div", { class: "ft-colors" });
  const draw = () => {
    clear(box);
    list.forEach((c, i) => {
      const pick = h("input", { type: "color", value: c.hex || "#8b5cf6", "aria-label": "اللون" }), nm = h("input", { class: "inp", maxlength: 32, placeholder: "اسم اللون", value: c.name || "", dir: "auto" });
      pick.oninput = () => { c.hex = pick.value; ftMark(); }; nm.oninput = () => { c.name = nm.value; ftMark(); };
      box.append(h("div", { class: "ft-col" }, pick, nm, h("button", { class: "rm", type: "button", onclick: () => { list.splice(i, 1); ftMark(); draw(); } }, "حذف")));
    });
    if (!list.length) box.append(h("p", { class: "muted small" }, "لسه مفيش ألوان — اضغط على لون جاهز تحت أو اضغط «إضافة لون»."));
    const full = list.length >= (f.max || 25), add = (hex) => { if (list.length >= (f.max || 25)) return toast("وصلت للحد الأقصى (" + (f.max || 25) + " لون).", true); list.push({ name: "لون " + (list.length + 1), hex }); ftMark(); draw(); };
    box.append(h("div", { class: "ft-pre" }, ...FT_PRESETS.map((hx) => { const b = h("button", { type: "button", title: hx, "aria-label": "إضافة " + hx, onclick: () => add(hx) }); b.style.background = hx; return b; })),
      h("button", { class: "btn ghost sm", type: "button", disabled: full, onclick: () => add("#8b5cf6") }, "+ إضافة لون"));
  }; draw(); return box;
}

function ftImage(f, s) {
  const gid = ft.gid, has = !!getp(s, f.key), box = h("div", { class: "ft-img" });
  const input = h("input", { type: "file", accept: "image/png,image/jpeg,image/gif,image/webp", class: "hidden", "aria-label": "اختيار صورة" });
  const keep = (v) => { setp(ft.s, f.key, v); try { const sn = JSON.parse(ft.snap); sn[f.key] = v; ft.snap = JSON.stringify(sn); } catch (e) { /* ignore */ } if (ft.data) ft.data.settings = Object.assign({}, ft.data.settings, { [f.key]: v }); ft.imgv = Date.now(); ftDraw(); };
  const send = async (op, body, btn) => {
    if (btn) btn.disabled = true;
    try { const r = await api(`/api/guild/${gid}/feature/${ft.key}/action`, Object.assign({ op }, body || {})); if (ft.gid !== gid) return; toast((r && r.message) || "تم"); keep((r && r.image) || ""); }
    catch (e) { const m = ftErr(e); if (m) toast(m, true); if (btn) btn.disabled = false; }
  };
  input.onchange = () => {
    const file = input.files && input.files[0]; input.value = "";
    if (!file) return;
    if (!/^image\/(png|jpe?g|gif|webp)$/.test(file.type)) return toast(FT_ERR.bad_image, true);
    if (file.size > 4 * 1048576) return toast(FT_ERR.too_large, true);
    const rd = new FileReader();
    rd.onerror = () => toast("معرفتش أقرا الملف", true);
    rd.onload = () => send("image_set", { data: String(rd.result).split(",")[1] || "" }, pick);
    rd.readAsDataURL(file);
  };
  const pick = h("button", { class: "btn", type: "button", onclick: () => input.click() }, has ? "تغيير الصورة" : "اختار صورة");
  box.append(input);
  if (has) {
    const im = h("img", { class: "ft-img-pv", alt: "معاينة صورة الترحيب", src: `/api/guild/${gid}/welcome-image?v=${ft.imgv || 0}` });
    im.onerror = () => { im.replaceWith(h("small", { class: "muted" }, "مقدرتش أعرض المعاينة")); };
    box.append(im);
  }
  box.append(h("div", { class: "ft-img-acts" }, pick, has ? h("button", { class: "rm", type: "button", onclick: (e) => { if (confirm("تحذف صورة الترحيب؟")) send("image_remove", {}, e.currentTarget); } }, "حذف") : null));
  return box;
}

function ftField(f, s, redraw) {
  const row = (ctrl, blk) => { const r = mrow(f.label, f.sub, ctrl); if (blk) r.classList.add("blk"); return r; };
  const set = (v) => { setp(s, f.key, v); ftMark(); };
  switch (f.t) {
    case "head": return h("h5", { class: "ft-h" }, f.label);
    case "toggle": return row(sw(!!getp(s, f.key), (v) => { set(v); redraw(); }));
    case "channel": { const o = ftChOpts(f.kind); return row(ftPick(o, getp(s, f.key), o.length ? "— غير محدد —" : "مفيش رومات من النوع ده", (v) => set(v || null))); }
    case "multichan": { if (!Array.isArray(getp(s, f.key))) setp(s, f.key, []); return row(ftMulti(getp(s, f.key), ftChOpts(f.kind), "+ إضافة روم…"), true); }
    case "role": return row(ftPick(ftRoleOpts(), getp(s, f.key), "— غير محدد —", (v) => set(v || null)));
    case "number": { const v = getp(s, f.key); return row(num(v == null ? 0 : v, f.min, f.max, (n) => set(n))); }
    case "text": return row(ftText(f, s), true);
    case "colors": return row(ftColors(f, s), true);
    case "image": return row(ftImage(f, s), true);
  }
  return h("span", {});
}

function ftOff(def, k) {
  return h("article", { class: "card full" }, h("h4", {}, ico(def.icon), def.title + " مش موصّل"),
    h("p", { class: "muted small" }, "الميزة دي محتاجة مسارات ", h("code", {}, `/api/guild/{gid}/feature/${k}`), " في dashboard.py. الشرح الكامل في ملف FEATURES_API.md."));
}

async function renderFeature(k) {
  const box = $("ftPane"), gid = state.gid, def = FT[k]; box.dataset.t = k;
  const live = () => state.gid === gid && state.tab === k;
  ft.box = box; ft.data = null;
  clear(box).append(h("article", { class: "card full" }, h("p", { class: "muted" }, "بيحمّل " + def.title + "…")));
  if (def.custom) return def.custom(box, gid, live, def);
  let d;
  try { d = await api(`/api/guild/${gid}/feature/${k}`); if (!live()) return; if (!d.available) throw 0; }
  catch (e) { if (!live()) return; return clear(box).append(ftOff(def, k)); }
  Object.assign(ft, { key: k, gid, data: d, s: JSON.parse(JSON.stringify(d.settings || {})) }); ftNorm();
  ftDraw();
}

function ftDraw() {
  const k = ft.key, def = FT[k], d = ft.data, s = ft.s, box = ft.box, y = window.scrollY, on = d.enabled !== false;
  const redraw = def.fields.some((f) => f.show) ? () => setTimeout(() => { if (ft.data === d && ft.key === k) ftDraw(); }, 150) : () => {};
  clear(box);
  box.append(h("article", { class: "card full ft-head" }, h("div", { class: "ft-hd" }, h("span", { class: "ft-ic" }, ico(def.icon)), h("div", {}, h("h4", {}, def.title), h("p", { class: "muted small" }, def.desc))),
    h("span", { class: "ft-state" }, h("small", { class: "muted" }, on ? "شغّالة" : "معطّلة"), sw(on, (v) => ftToggle(v)))));
  if (d.info && d.info.length) box.append(h("div", { class: "kpis full" }, ...d.info.map(([l, v, c]) => kpi(l, v, c || "var(--violet)"))));
  if (d.warn) box.append(h("div", { class: "ar-warn" }, ico("warn"), " " + d.warn));
  const body = h("article", { class: "card full ft-body" + (on ? "" : " off") }, ...def.fields.filter((f) => !f.show || f.show(s)).map((f) => ftField(f, s, redraw)));
  if (def.actions) body.append(h("div", { class: "ft-acts" }, ...def.actions.map(([op, lb]) => h("button", { class: "btn", type: "button", onclick: (e) => ftAction(op, e.currentTarget) }, lb))));
  box.append(h("div", { class: "ft-wrap" }, body, on ? null : h("div", { class: "ft-lock" }, h("div", { class: "ft-lock-in" }, h("b", {}, "الميزة دي معطّلة"), h("button", { class: "btn ft-go", type: "button", onclick: () => ftToggle(true) }, "تفعيل")))));
  ft.bar = h("div", { class: "savebar hidden" }, h("span", {}, ico("warn"), " في تعديلات لسه متحفظتش"), h("span", { class: "end" },
    h("button", { class: "btn ghost", type: "button", onclick: () => { ft.s = JSON.parse(ft.snap); ftDraw(); } }, "تراجع"),
    h("button", { class: "btn primary", type: "button", onclick: ftSave }, "حفظ التغييرات")));
  box.append(ft.bar); ftMark(); window.scrollTo({ top: y, behavior: "instant" });
}
async function ftToggle(v) {
  const d = ft.data, k = ft.key;
  try { const r = await api(`/api/guild/${ft.gid}/feature/${k}/toggle`, { enabled: v }); if (ft.data !== d) return; d.enabled = r && r.enabled !== undefined ? r.enabled : v; toast(d.enabled ? "اتفعّلت الميزة" : "اتعطّلت الميزة"); }
  catch (e) { const m = ftErr(e); if (m) toast(m, true); }
  if (ft.data === d) ftDraw();
}
async function ftSave() {
  const d = ft.data, k = ft.key, btn = ft.bar.querySelector(".primary"); btn.disabled = true;
  try {
    const r = await api(`/api/guild/${ft.gid}/feature/${k}/save`, { settings: ft.s }); if (ft.data !== d) return;
    d.settings = r.settings || ft.s; if (r.info) d.info = r.info; ft.s = JSON.parse(JSON.stringify(d.settings)); ftNorm(); toast("اتحفظت الإعدادات"); ftDraw();
  } catch (e) { const m = ftErr(e); if (m) toast(m, true); btn.disabled = false; }
}
async function ftAction(op, btn) {
  if (ftDirty()) return toast(FT_ERR.not_saved, true);
  btn.disabled = true;
  try { const r = await api(`/api/guild/${ft.gid}/feature/${ft.key}/action`, { op }); toast((r && r.message) || "تم"); }
  catch (e) { const m = ftErr(e); if (m) toast(m, true); }
  btn.disabled = false;
}

/* ── النسخ الاحتياطي (شاشة مخصوصة) ── */
async function renderBackup(box, gid, live, def) {
  const P = (p) => `/api/guild/${gid}/feature/backup${p}`;
  let d; try { d = await api(P("")); if (!live()) return; if (!d.available) throw 0; } catch (e) { if (!live()) return; return clear(box).append(ftOff(def, "backup")); }
  const when = (t) => { const x = typeof t === "number" ? new Date(t * 1000) : new Date(t); return isNaN(x) ? String(t) : x.toLocaleString("ar-EG", { dateStyle: "medium", timeStyle: "short" }); };
  const note = h("input", { class: "inp", maxlength: 60, placeholder: "ملاحظة للنسخة (اختياري)", "aria-label": "ملاحظة للنسخة", dir: "auto" });
  const act = async (path, body, ok) => { try { await api(P(path), body); toast(ok); d = await api(P("")); if (live()) draw(); } catch (e) { const m = ftErr(e); if (m) toast(m, true); } };
  function draw() {
    const items = d.items || [], full = d.max && items.length >= d.max;
    clear(box).append(
      h("article", { class: "card full ft-head" }, h("div", { class: "ft-hd" }, h("span", { class: "ft-ic" }, ico(def.icon)), h("div", {}, h("h4", {}, def.title), h("p", { class: "muted small" }, def.desc)))),
      h("div", { class: "kpis full" }, kpi("النسخ المحفوظة", d.max ? items.length + " من " + d.max : nf.format(items.length), "var(--violet)"), kpi("آخر نسخة", items.length ? when(items[0].created) : "—", "var(--green)")),
      h("div", { class: "ar-warn" }, "النسخة بتحفظ الرومات والرتب والصلاحيات بس — مش الرسايل ولا الأعضاء. الاسترجاع بيضيف اللي ناقص ويعدّل الموجود."),
      h("article", { class: "card full" }, h("h4", {}, "نسخة جديدة"), h("div", { class: "bk-new" }, note,
        h("button", { class: "btn primary", type: "button", disabled: full, onclick: () => act("/create", { note: note.value.trim() }, "اتعملت النسخة") }, full ? "وصلت للحد الأقصى" : "إنشاء نسخة الآن")),
        mrow("نسخة تلقائية يوميًا", "البوت بيعمل نسخة كل يوم ويمسح الأقدم لما توصل للحد.", sw(!!d.auto, (v) => act("/save", { settings: { auto: v } }, v ? "اتفعّلت النسخة التلقائية" : "اتوقفت النسخة التلقائية")))),
      h("article", { class: "card full" }, h("h4", {}, "النسخ المحفوظة"), ...(items.length ? items.map((it) => h("div", { class: "bk-row" },
        h("div", {}, h("b", {}, it.note || "نسخة بدون ملاحظة"), h("small", { class: "muted" }, when(it.created) + " • " + nf.format(it.channels || 0) + " روم • " + nf.format(it.roles || 0) + " رتبة" + (it.by ? " • " + it.by : ""))),
        h("span", { class: "end" },
          h("button", { class: "btn sm", type: "button", onclick: () => { if (confirm("هترجّع السيرفر لنسخة «" + (it.note || when(it.created)) + "».\nده ممكن يعدّل رومات ورتب موجودة دلوقتي. متأكد؟")) act("/restore", { id: it.id }, "بدأ الاسترجاع"); } }, "استرجاع"),
          h("button", { class: "rm", type: "button", onclick: () => { if (confirm("تحذف النسخة دي؟")) act("/delete", { id: it.id }, "اتحذفت النسخة"); } }, "حذف")))) : [h("p", { class: "muted" }, "مفيش نسخ لسه.")])));
  }
  draw();
}

/* ── تركيب الأقسام في القايمة والصفحة ── */
TABS.splice(2, 0, ["الميزات", Object.entries(FT).map(([k, d]) => [k, d.icon, d.short || d.title])]);
(() => { const p = h("section", { id: "ftPane", class: "grid" }); p.dataset.pane = Object.keys(FT).join(" "); document.querySelector(".gbody").append(p); })();

/* ── التحكم الكامل في التذاكر: شكل اللوحة / البانر والصور (رفع أو لينك) / الأنواع / الإيموجي / الرولات والرومات / النشر ── */
const TK_ERR = {
  knowledge: "اكتب السؤال (لحد 300 حرف) والإجابة (لحد 4000 حرف).",
  title: "العنوان لازم يكون من 1 لـ 80 حرف.", description: "الوصف غلط: اللوحة من 1 لـ 1500 حرف، والنوع لحد 100 حرف.", color: "اللون لازم هيكس مثل #8B5CF6.",
  footer: "الفوتر أقصاه 100 حرف.", bad_url: "اللينك لازم يبدأ بـ http:// أو https:// ويكون لينك صورة مباشر.", number: "اكتب أرقام صحيحة.",
  brand: "الشعار أقصاه 100 حرف واللينك 200.",
  questions: "الأسئلة: لحد 10، وكل سؤال أقصاه 45 حرف.", accept_role: "رتبة القبول مينفعش تكون Administrator أو رتبة بوت.",
  role: "في رتبة مش موجودة في السيرفر.", channel: "اختار روم صالح.", label: "اسم النوع لازم يكون من 1 لـ 80 حرف.", welcome: "رسالة الترحيب أقصاها 1000 حرف.",
  bad_emoji: "الإيموجي مش صالحة: استخدم إيموجي عادية أو إيموجي من السيرفر.", limit: "وصلت للحد الأقصى من الأنواع.",
  no_perm: "البوت مالوش صلاحية كافية لده (الإرسال والإيمبد في الروم، أو إدارة الإيموجي).", no_types: "ضيف نوع تذكرة واحد على الأقل الأول.",
  no_panel: "مفيش لوحة منشورة أو مقدرتش أوصلها. انشرها الأول.", unavailable: "ديسكورد رفض الطلب، جرّب تاني.",
  emoji_name: "اسم الإيموجي لازم يكون حرفين على الأقل (إنجليزي وأرقام و _).", emoji_big: "صورة الإيموجي كبيرة (الحد 256KB). جرّب صورة أصغر.", emoji_limit: "السيرفر وصل للحد الأقصى من الإيموجي.",
};
const tkErr = (e) => (e && e.message === "auth" ? "" : TK_ERR[e && e.message] || FT_ERR[e && e.message] || "فشلت العملية");
const tk = { gid: null, data: null, s: null, snap: "", bar: null, box: null, pv: null, tf: null, imgv: 0 };
const tkClone = (o) => JSON.parse(JSON.stringify(o));
const tkDirty = () => !!tk.data && tk.gid === state.gid && JSON.stringify(tk.s) !== tk.snap;
const tkMark = () => { if (tk.bar) tk.bar.classList.toggle("hidden", !tkDirty()); tkPreview(); };
const tkCall = (path, body) => api(`/api/guild/${tk.gid}/tickets/${path}`, body);
const TK_UNI = ["🎫", "🛠️", "❓", "💬", "📩", "🚨", "⭐", "🎁", "🤝", "📢", "🧾", "🛒", "💰", "🔧", "📌", "🔒", "👑", "🎮", "📝", "🆘", "✅", "⚙️", "🎨", "🌟", "🛡️", "📞", "🐞", "💡", "📦", "🏆", "🔥", "💎", "📣", "🧩", "🚀", "❤️"];
const TK_EMO_RE = /^<(a?):(\w{2,32}):(\d{15,25})>$/;
const tkEmojiOk = (t) => !t || TK_EMO_RE.test(t) || ([...t].length <= 8 && !/[A-Za-z0-9\s]/.test(t));
const TK_OK_IMG = /^image\/(png|jpe?g|gif|webp)$/;

/* الإيموجي: مخصّصة (<:اسم:رقم>) بتتعرض كصورة، والعادية كنص */
function tkEmo(txt, big) {
  if (!txt) return ico("tickets", "tk-emo-d");   // مفيش إيموجي: أيقونة تذكرة للويب بدل إيموجي
  const m = TK_EMO_RE.exec(txt || "");
  if (m) return h("img", { class: "tk-emo" + (big ? " big" : ""), alt: ":" + m[2] + ":", src: `https://cdn.discordapp.com/emojis/${m[3]}.${m[1] ? "gif" : "webp"}?size=64&quality=lossless` });
  return h("span", { class: "tk-emo-t" }, txt || "");
}
function tkInsert(el, text) {
  const a = el.selectionStart == null ? el.value.length : el.selectionStart, b = el.selectionEnd == null ? a : el.selectionEnd;
  el.setRangeText(text, a, b, "end"); el.dispatchEvent(new Event("input")); el.focus();
}

/* منتقي الإيموجي: إيموجي السيرفر (بصورها) + عادية + رفع صورة وتحويلها لإيموجي جديدة في السيرفر */
function tkEmojiPicker(onPick, label) {
  const wrap = h("div", { class: "tk-emp" }), pop = h("div", { class: "tk-emp-pop hidden", role: "dialog", "aria-label": "اختيار إيموجي" });
  const btn = h("button", { class: "btn sm", type: "button", "aria-haspopup": "dialog", "aria-expanded": "false" }, label || "إيموجي");
  const onDoc = (e) => { if (!wrap.contains(e.target)) close(); }, onKey = (e) => { if (e.key === "Escape") close(); };
  const card = () => wrap.closest(".card");
  const close = () => {
    pop.classList.add("hidden"); btn.setAttribute("aria-expanded", "false"); const c = card(); if (c) c.style.zIndex = "";
    document.removeEventListener("mousedown", onDoc); document.removeEventListener("keydown", onKey);
  };
  const pick = (v) => { onPick(v); close(); };
  const draw = () => {
    const d = tk.data, em = d.emojis || [];
    clear(pop).append(h("h6", {}, "إيموجي السيرفر (" + em.length + ")"),
      em.length ? h("div", { class: "tk-egrid" }, ...em.map((e) => h("button", { type: "button", title: ":" + e.name + ":", onclick: () => pick(e.mention) }, h("img", { class: "tk-emo big", alt: e.name, src: e.url }))))
        : h("p", { class: "muted small" }, "مفيش إيموجي مخصّصة في السيرفر — ارفع صورة من تحت."));
    const own = h("input", { class: "inp", placeholder: "اكتب أو الصق إيموجي…", maxlength: 40, dir: "auto", "aria-label": "إيموجي" });
    const use = () => { const v = own.value.trim(); if (!v) return; if (!tkEmojiOk(v)) return toast(TK_ERR.bad_emoji, true); pick(v); };
    own.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); use(); } };
    pop.append(h("h6", {}, "إيموجي عادية"), h("div", { class: "tk-egrid" }, ...TK_UNI.map((u) => h("button", { type: "button", onclick: () => pick(u) }, u))),
      h("div", { class: "tk-emp-row" }, own, h("button", { class: "btn sm", type: "button", onclick: use }, "استخدم")));
    const name = h("input", { class: "inp", placeholder: "اسم الإيموجي (إنجليزي)", maxlength: 32, dir: "ltr", "aria-label": "اسم الإيموجي" });
    const file = h("input", { type: "file", accept: "image/png,image/jpeg,image/gif,image/webp", class: "hidden", "aria-label": "صورة الإيموجي" });
    file.onchange = () => {
      const f = file.files && file.files[0]; file.value = ""; if (!f) return;
      if (!TK_OK_IMG.test(f.type)) return toast(FT_ERR.bad_image, true);
      if (f.size > 4 * 1048576) return toast(FT_ERR.too_large, true);
      const nm = (name.value || f.name.replace(/\.[^.]+$/, "")).replace(/[^0-9A-Za-z_]/g, "_").slice(0, 32);
      if (nm.replace(/_/g, "").length < 2) return toast(TK_ERR.emoji_name, true);
      const gid = tk.gid, rd = new FileReader();
      rd.onerror = () => toast("معرفتش أقرا الملف", true);
      rd.onload = async () => {
        try {
          const r = await tkCall("emoji", { name: nm, data: String(rd.result).split(",")[1] || "" }); if (tk.gid !== gid) return;
          toast(r.message || "تم"); tk.data.emojis.push(r.emoji); if (!r.emoji.animated) tk.data.emoji_count++; pick(r.emoji.mention);
        } catch (e) { const m = tkErr(e); if (m) toast(m, true); }
      };
      rd.readAsDataURL(f);
    };
    pop.append(h("h6", {}, "ارفع صورة كإيموجي جديدة"), h("small", { class: "muted" }, "بتتضاف للسيرفر (" + d.emoji_count + "/" + d.emoji_limit + " ثابتة) وبتتصغّر تلقائي لو كبيرة."),
      h("div", { class: "tk-emp-row" }, name, file, h("button", { class: "btn sm", type: "button", onclick: () => file.click() }, "ارفع صورة")));
  };
  btn.onclick = () => {
    if (!pop.classList.contains("hidden")) return close();
    draw(); pop.classList.remove("hidden"); btn.setAttribute("aria-expanded", "true"); const c = card(); if (c) c.style.zIndex = "40";   // فوق الكروت اللي بعده
    document.addEventListener("mousedown", onDoc); document.addEventListener("keydown", onKey);
  };
  wrap.append(btn, pop); return wrap;
}

function tkMulti(list, opts, ph, onChange) {
  const box = h("div", {}), draw = () => {
    clear(box); const c = h("div", { class: "chips" });
    list.forEach((v, i) => c.append(h("span", { class: "chip" }, (opts.find((o) => String(o[0]) === String(v)) || [v, "(!) " + v])[1], h("button", { type: "button", title: "إزالة", onclick: () => { list.splice(i, 1); onChange(); draw(); } }, ico("x")))));
    if (!list.length) c.append(h("span", { class: "muted small" }, "—"));
    box.append(c, h("select", { class: "sel ft-sel", onchange: (e) => { const v = e.target.value; if (v) { list.push(v); onChange(); draw(); } } }, h("option", { value: "" }, ph), ...opts.filter((o) => !list.some((x) => String(x) === String(o[0]))).map((o) => h("option", { value: o[0] }, o[1]))));
  }; draw(); return box;
}
const tkRow = (label, sub, ctrl) => { const r = mrow(label, sub, ctrl); r.classList.add("blk"); return r; };
const tkChOpts = (kind) => tk.data.channels.filter((c) => c.type === kind).map((c) => [c.id, (kind === "category" ? "(كاتيجوري) " : "# ") + c.name]);
const tkRoleOpts = () => tk.data.roles.map((r) => [r.id, r.name]);
const tkVars = (el, vars) => h("div", { class: "ft-vars" }, ...vars.map((x) => h("button", { type: "button", class: "cm-f", onclick: () => tkInsert(el, x) }, x)));

/* مصدر معاينة الصورة: لينك > مرفوعة > تلقائي (المعاينة للينكات الخارجية مش متاحة لأن الداشبورد بيسمح بصور ديسكورد بس) */
function tkImgSrc(kind) {
  const s = tk.s, key = kind === "banner" ? "image" : "thumbnail", up = kind === "banner" ? s.banner_upload : s.thumb_upload, url = String(s[key] || "").trim();
  if (url) return /^https:\/\/(cdn|media)\.discordapp\.(com|net)\//i.test(url) ? { src: url, mode: "url" } : { src: "", mode: "ext" };
  if (up) return { src: `/api/guild/${tk.gid}/tickets/image/${kind}?v=${tk.imgv}`, mode: "upload" };
  if (s.auto_images) return kind === "banner" ? { src: `/api/guild/${tk.gid}/tickets/banner-preview?v=${tk.imgv}`, mode: "auto" } : { src: (state.data && state.data.icon) || "", mode: "auto" };
  return { src: "", mode: "none" };
}

/* معاينة اللوحة (شكل رسالة ديسكورد) — بتتحدّث لحظيًا مع أي تعديل */
function tkBuildPreview() {
  const p = { title: h("div", { class: "tk-pv-title" }), desc: h("div", { class: "tk-pv-desc" }), types: h("div", { class: "tk-pv-types" }), foot: h("div", { class: "tk-pv-foot" }),
    thumb: h("img", { class: "tk-pv-thumb hidden", alt: "" }), banner: h("img", { class: "tk-pv-banner hidden", alt: "" }), bnote: h("div", { class: "tk-pv-note hidden" }), menu: h("div", { class: "tk-pv-menu" }) };
  p.embed = h("div", { class: "tk-pv-embed" }, p.thumb, p.title, p.desc, h("div", { class: "tk-pv-fname" }, "أنواع التذاكر"), p.types, p.banner, p.bnote, p.foot);
  p.root = h("div", { class: "tk-pv" }, h("div", { class: "tk-pv-hd" }, "معاينة اللوحة"), h("div", { class: "tk-pv-msg" }, p.embed,
    h("div", { class: "tk-pv-sel" }, h("span", {}, ico("tickets"), " اختار نوع التذكرة…"), h("span", { class: "tk-pv-car" }, ico("chev"))), p.menu),
    h("small", { class: "muted" }, "المعاينة تقريبية؛ البانر التلقائي بيتحدّث بعد الحفظ."));
  return p;
}
function tkPreview() {
  const p = tk.pv; if (!p || !tk.data) return;
  const s = tk.s, types = tk.data.types, col = /^#[0-9a-f]{6}$/i.test(s.color) ? s.color : "#8B5CF6";
  p.embed.style.setProperty("--c", col);
  p.title.textContent = s.title || "—"; p.desc.textContent = String(s.description || "").replace(/\{server\}/g, (state.data && state.data.name) || "السيرفر");
  clear(p.types);
  if (!types.length) p.types.append(h("span", { class: "muted small" }, "مفيش أنواع لسه"));
  types.forEach((t) => p.types.append(h("div", {}, tkEmo(t.emoji), " ", h("b", {}, t.label), t.description ? " — " + t.description : "")));
  clear(p.menu).append(...types.map((t) => h("div", { class: "tk-pv-opt" }, h("span", { class: "e" }, tkEmo(t.emoji)), h("span", {}, h("b", {}, t.label), t.description ? h("small", {}, t.description) : null))));
  p.menu.classList.toggle("hidden", !types.length);
  p.foot.textContent = s.footer || (state.data && state.data.name) || "";
  for (const [el, kind] of [[p.thumb, "thumb"], [p.banner, "banner"]]) {
    const i = tkImgSrc(kind);
    el.classList.toggle("hidden", !i.src);
    if (i.src && el.getAttribute("src") !== i.src) { el.removeAttribute("data-bad"); el.src = i.src; }
    el.onerror = () => el.classList.add("hidden");
  }
  const bi = tkImgSrc("banner"); p.bnote.classList.toggle("hidden", bi.mode !== "ext");
  p.bnote.textContent = "البانر لينك خارجي — بيظهر في ديسكورد بس مش في المعاينة دي.";
}

/* بلوك صورة (بانر كبير أو صورة صغيرة): رفع من الجهاز أو لينك مباشر */
function tkImgBlock(kind) {
  const banner = kind === "banner", key = banner ? "image" : "thumbnail", upKey = banner ? "banner_upload" : "thumb_upload", s = tk.s, gid = tk.gid;
  const box = h("div", { class: "ft-img tk-img" }), info = tkImgSrc(kind);
  const input = h("input", { type: "file", accept: "image/png,image/jpeg,image/gif,image/webp", class: "hidden", "aria-label": banner ? "رفع بانر" : "رفع صورة صغيرة" });
  const send = async (op, data, btn) => {
    if (btn) btn.disabled = true;
    try { const r = await tkCall("image", { kind, op, data }); if (tk.gid !== gid) return; tkAdopt(r); toast(r.message || "تم"); tkDraw(); }
    catch (e) { const m = tkErr(e); if (m) toast(m, true); if (btn) btn.disabled = false; }
  };
  const pick = h("button", { class: "btn", type: "button", onclick: () => input.click() }, s[upKey] ? "تغيير الصورة" : "ارفع صورة");
  input.onchange = () => {
    const f = input.files && input.files[0]; input.value = ""; if (!f) return;
    if (!TK_OK_IMG.test(f.type)) return toast(FT_ERR.bad_image, true);
    if (f.size > 4 * 1048576) return toast(FT_ERR.too_large, true);
    const rd = new FileReader(); rd.onerror = () => toast("معرفتش أقرا الملف", true);
    rd.onload = () => send("set", String(rd.result).split(",")[1] || "", pick); rd.readAsDataURL(f);
  };
  const cap = { upload: "صورة مرفوعة", url: "من اللينك", auto: banner ? "بانر تلقائي بيتولّد من عنوان اللوحة وأسماء الأنواع" : "لوجو السيرفر (تلقائي)", ext: "لينك خارجي — المعاينة مش متاحة هنا بس هيظهر في ديسكورد", none: "مفيش صورة" }[info.mode];
  box.append(input);
  if (info.src) { const im = h("img", { class: "ft-img-pv", alt: "معاينة", src: info.src }); im.onerror = () => im.replaceWith(h("small", { class: "muted" }, "مقدرتش أعرض المعاينة")); box.append(im); }
  box.append(h("small", { class: "muted" }, cap));
  const url = h("input", { class: "inp", placeholder: "أو حط لينك صورة مباشر https://…", maxlength: 500, dir: "ltr", value: s[key] || "", "aria-label": "لينك الصورة" });
  url.oninput = () => { s[key] = url.value.trim(); tkMark(); };
  box.append(h("div", { class: "ft-img-acts" }, pick, s[upKey] ? h("button", { class: "rm", type: "button", onclick: (e) => { if (confirm("تشيل الصورة المرفوعة؟")) send("remove", "", e.currentTarget); } }, "حذف المرفوعة") : null,
    s[key] ? h("button", { class: "rm", type: "button", onclick: () => { s[key] = ""; tkMark(); tkDraw(); } }, "مسح اللينك") : null), url);
  if (s[key] && s[upKey]) box.append(h("small", { class: "muted" }, "اللينك هيحل مكان الصورة المرفوعة بعد الحفظ."));
  return box;
}

/* دمج نتيجة عملية فورية (رفع/أنواع/نشر) من غير ما نمسح تعديلات لسه متحفظتش */
function tkAdopt(r) {
  const c = r.config, sn = JSON.parse(tk.snap); tk.imgv = Date.now();
  ["thumbnail", "image", "thumb_upload", "banner_upload"].forEach((k) => { tk.s[k] = c[k]; sn[k] = c[k]; });
  tk.snap = JSON.stringify(sn); tk.data = r;
}

/* بطاقة الأنواع */
function tkTypeForm() {
  const f = tk.tf, isNew = f.id == null, gid = tk.gid;
  const label = h("input", { class: "inp", maxlength: 80, value: f.label, placeholder: "مثال: الدعم الفني", "aria-label": "اسم النوع", dir: "auto" }); label.oninput = () => { f.label = label.value; };
  const desc = h("input", { class: "inp", maxlength: 100, value: f.description, placeholder: "وصف قصير بيظهر في القايمة (اختياري)", "aria-label": "الوصف", dir: "auto" }); desc.oninput = () => { f.description = desc.value; };
  const prev = h("span", { class: "tk-emo-pv" }, tkEmo(f.emoji));
  const emo = h("input", { class: "inp tk-emo-in", maxlength: 40, value: f.emoji, placeholder: "إيموجي أو <:اسم:رقم>", "aria-label": "إيموجي النوع", dir: "auto" });
  const setEmo = (v) => { f.emoji = v; emo.value = v; clear(prev).append(tkEmo(v)); };
  emo.oninput = () => { f.emoji = emo.value.trim(); clear(prev).append(tkEmo(f.emoji)); };
  const wel = h("textarea", { class: "inp ft-ta", rows: 3, maxlength: 1000, dir: "auto", placeholder: "اكتب مشكلتك بالتفصيل وفريق الدعم هيرد عليك…" }); wel.value = f.welcome; wel.oninput = () => { f.welcome = wel.value; };
  const qBox = h("div", {});
  const drawQ = () => {
    clear(qBox);
    f.questions.forEach((q, i) => {
      const text = h("input", { class: "inp", maxlength: 45, value: q.label, placeholder: "السؤال " + (i + 1), "aria-label": "السؤال " + (i + 1), dir: "auto" }); text.oninput = () => { q.label = text.value; };
      const long = h("input", { type: "checkbox" }); long.checked = q.long; long.onchange = () => { q.long = long.checked; };
      qBox.append(h("div", { class: "keyform" }, text, h("label", { class: "chk" }, long, h("span", {}, "إجابة طويلة")), h("button", { class: "rm", type: "button", onclick: () => { f.questions.splice(i, 1); drawQ(); } }, "حذف")));
    });
    if (f.questions.length < 10) qBox.append(h("button", { class: "btn sm", type: "button", onclick: () => { f.questions.push({ label: "", long: false }); drawQ(); } }, "+ سؤال"));
  };
  drawQ();
  const accept = h("select", { class: "sel" }, h("option", { value: "" }, "من غير رتبة"), ...tk.data.roles.map((r) => h("option", { value: r.id, selected: r.id === f.accept_role_id }, r.name)));
  accept.onchange = () => { f.accept_role_id = accept.value || null; };
  const save = h("button", { class: "btn primary", type: "button" }, isNew ? "إضافة النوع" : "حفظ النوع");
  save.onclick = async () => {
    if (!f.label.trim()) return toast(TK_ERR.label, true);
    if (!tkEmojiOk(f.emoji)) return toast(TK_ERR.bad_emoji, true);
    save.disabled = true;
    try {
      const r = await tkCall("type", { op: isNew ? "add" : "edit", id: f.id, label: f.label, description: f.description, emoji: f.emoji, welcome: f.welcome, role_ids: f.role_ids, questions: f.questions, accept_role_id: f.accept_role_id }); if (tk.gid !== gid) return;
      tkAdopt(r); tk.tf = null; toast(isNew ? "اتضاف النوع" : "اتحفظ النوع"); tkDraw();
    } catch (e) { const m = tkErr(e); if (m) toast(m, true); save.disabled = false; }
  };
  return h("div", { class: "tk-form" },
    h("div", { class: "tk-f2" }, h("div", {}, h("small", {}, "الاسم"), label), h("div", {}, h("small", {}, "الإيموجي"), h("div", { class: "tk-inline" }, prev, emo, tkEmojiPicker(setEmo)))),
    h("div", {}, h("small", {}, "الوصف"), desc),
    h("div", {}, h("small", {}, "رسالة الترحيب جوه التذكرة"), wel, tkVars(wel, ["{user}", "{staff}", "{type}", "{number}", "{server}"])),
    h("div", {}, h("small", {}, "رولات دعم خاصة بالنوع ده (فاضي = الرولات العامة)"), tkMulti(f.role_ids, tkRoleOpts(), "+ إضافة رتبة…", () => {})),
    h("div", {}, h("small", {}, "أسئلة التقديم (سيبها فاضية لو تذكرة عادية)"), qBox),
    h("div", {}, h("small", {}, "الرتبة اللي ياخدها لو اتقبل"), accept),
    h("div", { class: "ft-acts" }, save, h("button", { class: "btn ghost", type: "button", onclick: () => { tk.tf = null; tkDraw(); } }, "إلغاء")));
}
function tkTypesCard() {
  const d = tk.data, gid = tk.gid, types = d.types, full = types.length >= d.max_types;
  const run = async (body, ok) => { try { const r = await tkCall("type", body); if (tk.gid !== gid) return; tkAdopt(r); if (ok) toast(ok); tkDraw(); } catch (e) { const m = tkErr(e); if (m) toast(m, true); } };
  const card = h("article", { class: "card full" }, h("div", { class: "tk-ch" }, h("h4", {}, "أنواع التذاكر (" + types.length + "/" + d.max_types + ")"),
    h("span", { class: "end" }, h("button", { class: "btn sm primary", type: "button", disabled: full, onclick: () => { tk.tf = { id: null, label: "", description: "", emoji: "", welcome: "", role_ids: [], questions: [], accept_role_id: null }; tkDraw(); } }, full ? "وصلت للحد الأقصى" : "+ نوع جديد"))));
  if (tk.tf && tk.tf.id == null) card.append(tkTypeForm());
  if (!types.length && !tk.tf) card.append(h("p", { class: "muted" }, "مفيش أنواع لسه."), h("button", { class: "btn", type: "button", onclick: () => run({ op: "seed" }, "اتضافت أنواع جاهزة") }, "إضافة أنواع جاهزة"));
  types.forEach((t, i) => {
    const row = h("div", { class: "tk-type" }, h("div", { class: "tk-type-i" }, h("span", { class: "em" }, tkEmo(t.emoji, true)),
      h("div", {}, h("b", {}, t.label), t.description ? h("small", { class: "muted" }, t.description) : null,
        t.role_ids.length ? h("small", { class: "muted" }, "رولات خاصة: " + t.role_ids.map((id) => (tk.data.roles.find((r) => r.id === id) || { name: id }).name).join("، ")) : null)),
      h("span", { class: "end" },
        h("button", { class: "rm", type: "button", disabled: i === 0, title: "فوق", "aria-label": "تحريك لفوق", onclick: () => run({ op: "move", id: t.id, dir: -1 }) }, ico("up")),
        h("button", { class: "rm", type: "button", disabled: i === types.length - 1, title: "تحت", "aria-label": "تحريك لتحت", onclick: () => run({ op: "move", id: t.id, dir: 1 }) }, ico("down")),
        h("button", { class: "rm ed", type: "button", onclick: () => { tk.tf = { id: t.id, label: t.label, description: t.description, emoji: t.emoji, welcome: t.welcome, role_ids: [...t.role_ids], questions: t.questions.map((q) => ({ ...q })), accept_role_id: t.accept_role_id }; tkDraw(); } }, "تعديل"),
        h("button", { class: "rm", type: "button", onclick: () => { if (confirm("تحذف النوع «" + t.label + "»؟ (التذاكر القديمة هتفضل زي ما هي)")) run({ op: "delete", id: t.id }, "اتحذف النوع"); } }, "حذف")));
    card.append(row);
    if (tk.tf && tk.tf.id === t.id) card.append(tkTypeForm());
  });
  return card;
}

/* بطاقة تقديم الإدارة (ليها زرار حفظ لوحدها) */
function tkApplyCard() {
  const d = tk.data, gid = tk.gid;
  if (!d.apply) return h("article", { class: "card full" }, h("h4", {}, "تقديم للإدارة"), h("p", { class: "muted" }, "ملف cogs/tickets.py الجديد لسه متركبش أو البوت محتاج ريستارت."));
  if (!tk.ap || tk.apGid !== gid) { tk.ap = tkClone(d.apply); tk.apGid = gid; }
  const a = tk.ap;
  const on = h("input", { type: "checkbox" }); on.checked = a.enabled; on.onchange = () => { a.enabled = on.checked; };
  const channel = h("select", { class: "sel" }, h("option", { value: "" }, "روم اللوج بتاع التذاكر"), ...d.channels.filter((c) => c.type === "text").map((c) => h("option", { value: c.id, selected: c.id === a.channel_id }, "# " + c.name)));
  channel.onchange = () => { a.channel_id = channel.value || null; };
  const input = (key, type, max, label) => { const i = h("input", { class: "inp", type, maxlength: max, value: a[key], dir: "auto", "aria-label": label }); i.oninput = () => { a[key] = i.value; }; return h("div", {}, h("small", {}, label), i); };
  const qs = a.questions.map((q, n) => { const i = h("input", { class: "inp", maxlength: 45, value: q.label, dir: "auto", "aria-label": "السؤال " + (n + 1) }); i.oninput = () => { q.label = i.value; }; return h("div", {}, h("small", {}, "السؤال " + (n + 1) + (q.key === "age" ? " (إجابته رقم العمر)" : "")), i); });
  const save = h("button", { class: "btn primary", type: "button" }, "حفظ التقديم");
  save.onclick = async () => {
    save.disabled = true;
    try {
      const r = await tkCall("apply", { apply: a }); if (tk.gid !== gid) return;
      tkAdopt(r); tk.ap = null; toast("اتحفظت إعدادات التقديم"); tkDraw();
    } catch (e) { const m = tkErr(e); if (m) toast(m, true); save.disabled = false; }
  };
  return h("article", { class: "card full" }, h("h4", {}, "تقديم للإدارة"), h("div", { class: "tk-form" },
    h("label", { class: "chk" }, on, h("span", {}, "التقديم مفتوح")),
    h("div", {}, h("small", {}, "روم مراجعة الطلبات"), channel),
    ...qs,
    h("div", {}, h("small", {}, "رولات المراجعين (فاضي = الأدمن بس)"), tkMulti(a.reviewer_roles, tkRoleOpts(), "+ إضافة رتبة…", () => {})),
    h("div", {}, h("small", {}, "الرولات اللي ينفع تتدي للمقبول (فاضي = أي رول تحت رول المراجع)"), tkMulti(a.grant_roles, tkRoleOpts(), "+ إضافة رتبة…", () => {})),
    h("div", { class: "tk-f2" }, input("min_age", "number", 2, "أقل عمر (13-99)"), input("cooldown_days", "number", 3, "يقدّم تاني بعد الرفض بكام يوم")),
    h("div", { class: "tk-f2" }, input("tag", "text", 100, "شعار السيرفر"), input("link", "text", 200, "لينك السيرفر")),
    h("div", { class: "ft-acts" }, save)));
}

/* لوحات تذاكر إضافية: كل واحدة بعنوانها وأنواعها */
function tkExtraCard() {
  const d = tk.data, gid = tk.gid, list = d.extra_panels;
  if (!list) return h("article", { class: "card full" }, h("h4", {}, "لوحات تذاكر إضافية"), h("p", { class: "muted" }, "ملف cogs/tickets.py الجديد لسه متركبش أو البوت محتاج ريستارت."));
  if (!tk.xp || tk.xp.gid !== gid) tk.xp = { gid, channel_id: "", title: "", description: "", image: "", types: [] };
  const f = tk.xp;
  const field = (key, max, ph, tag) => { const i = h(tag || "input", { class: "inp" + (tag ? " ft-ta" : ""), maxlength: max, placeholder: ph, dir: "auto", "aria-label": ph }); i.value = f[key]; i.oninput = () => { f[key] = i.value; }; return i; };
  const boxes = d.types.map((t) => {
    const c = h("input", { type: "checkbox" }); c.checked = f.types.includes(t.id);
    c.onchange = () => { f.types = c.checked ? [...f.types, t.id] : f.types.filter((x) => x !== t.id); };
    return h("label", { class: "chk" }, c, h("span", {}, tkEmo(t.emoji), " ", t.label));
  });
  const send = async (body, btn, after) => {
    btn.disabled = true;
    try { const r = await tkCall("publish", body); if (tk.gid !== gid) return; tkAdopt(r); if (after) after(); toast(r.message || "تم"); tkDraw(); }
    catch (e) { const m = tkErr(e); if (m) toast(m, true); btn.disabled = false; }
  };
  const add = h("button", { class: "btn primary", type: "button" }, "نشر اللوحة الإضافية");
  add.onclick = () => {
    if (!f.channel_id) return toast("اختار الروم الأول.", true);
    if (!f.title.trim()) return toast("اكتب عنوان اللوحة.", true);
    if (!f.types.length) return toast("اختار نوع واحد على الأقل.", true);
    send({ op: "extra_add", channel_id: f.channel_id, title: f.title, description: f.description, image: f.image.trim(), types: f.types }, add, () => { tk.xp = null; });
  };
  const rows = list.map((p) => {
    const del = h("button", { class: "rm", type: "button" }, "مسح");
    del.onclick = () => { if (confirm("تمسح اللوحة دي من الديسكورد؟")) send({ op: "extra_remove", message_id: p.message_id }, del); };
    const names = d.types.filter((t) => p.types.includes(t.id)).map((t) => t.label).join("، ");
    return mrow(p.title, "# " + p.channel + " • " + (names || "مفيش أنواع"), h("div", { class: "tk-inline" },
      h("a", { class: "btn sm", href: p.url, target: "_blank", rel: "noopener noreferrer" }, "فتح"), del));
  });
  return h("article", { class: "card full" }, h("h4", {}, "لوحات تذاكر إضافية"), ...rows, h("div", { class: "tk-form" },
    h("div", {}, h("small", {}, "الروم"), ftPick(tkChOpts("text"), f.channel_id, "— اختار روم —", (v) => { f.channel_id = v; })),
    h("div", {}, h("small", {}, "عنوان اللوحة"), field("title", 200, "مثال: الشكاوى والبلاغات")),
    h("div", {}, h("small", {}, "الوصف (اختياري)"), field("description", 2000, "وصف اللوحة", "textarea")),
    h("div", {}, h("small", {}, "رابط صورة (اختياري)"), field("image", 500, "https://…")),
    h("div", {}, h("small", {}, "الأنواع اللي تظهر فيها"), ...boxes),
    h("div", { class: "ft-acts" }, add)));
}

/* مساعد التذاكر الذكي: إعداداته والمعلومات اللي متعلمها */
function tkAiCard() {
  const d = tk.data, gid = tk.gid, ai = d.ai;
  if (!ai) return h("article", { class: "card full" }, h("h4", {}, "مساعد التذاكر الذكي"), h("p", { class: "muted" }, "المساعد مش متحمّل في البوت."));
  if (!tk.ai || tk.ai.gid !== gid) tk.ai = { gid, enabled: ai.enabled, ask_role_id: ai.ask_role_id, ask_channel_id: ai.ask_channel_id, question: "", answer: "" };
  const f = tk.ai;
  const send = async (body, btn, after) => {
    btn.disabled = true;
    try { const r = await tkCall("ai", body); if (tk.gid !== gid) return; tkAdopt(r); if (after) after(); toast(r.message || "تم"); tkDraw(); }
    catch (e) { const m = tkErr(e); if (m) toast(m, true); btn.disabled = false; }
  };
  const save = h("button", { class: "btn primary", type: "button" }, "حفظ المساعد");
  save.onclick = () => send({ op: "save", enabled: f.enabled, ask_role_id: f.ask_role_id, ask_channel_id: f.ask_channel_id }, save);
  const q = h("input", { class: "inp", maxlength: 300, placeholder: "السؤال أو الموضوع", dir: "auto", "aria-label": "السؤال" });
  q.value = f.question; q.oninput = () => { f.question = q.value; };
  const a = h("textarea", { class: "inp ft-ta", maxlength: 4000, placeholder: "الإجابة", dir: "auto", "aria-label": "الإجابة" });
  a.value = f.answer; a.oninput = () => { f.answer = a.value; };
  const add = h("button", { class: "btn", type: "button" }, "علّمه المعلومة");
  add.onclick = () => {
    if (!f.question.trim() || !f.answer.trim()) return toast(TK_ERR.knowledge, true);
    send({ op: "add", question: f.question, answer: f.answer }, add, () => { f.question = ""; f.answer = ""; });
  };
  const rows = ai.knowledge.map((k) => {
    const del = h("button", { class: "rm", type: "button" }, "مسح");
    del.onclick = () => { if (confirm("تمسح المعلومة دي؟")) send({ op: "delete", id: k.id }, del); };
    return mrow(k.question, k.answer, del);
  });
  return h("article", { class: "card full" }, h("h4", {}, "مساعد التذاكر الذكي"),
    ai.has_key ? null : h("p", { class: "muted" }, "مفيش مفتاح AI شغال، فالمساعد مش هيرد."),
    mrow("تشغيل المساعد", "بيرد على صاحب التذكرة لحد ما إداري يستلم.", sw(!!f.enabled, (v) => { f.enabled = v; })),
    tkRow("رول المنشن الاحتياطي", "المساعد بيمنشن الرول المسؤول عن نوع التذكرة. ده بيتمنشن بس لو مفيش رولات دعم خالص.", ftPick(tkRoleOpts(), f.ask_role_id, "— رولات الدعم —", (v) => { f.ask_role_id = v || null; })),
    tkRow("روم الأسئلة", "فاضي = جوه التذكرة نفسها.", ftPick(tkChOpts("text"), f.ask_channel_id, "— جوه التذكرة —", (v) => { f.ask_channel_id = v || null; })),
    h("div", { class: "ft-acts" }, save),
    h("h4", {}, "المعلومات اللي متعلمها (" + ai.total + ")"), ...rows,
    h("div", { class: "tk-form" }, q, a, h("div", { class: "ft-acts" }, add)));
}

/* باقي البطاقات */
function tkHead() {
  const pub = tk.data.panel.published, gid = tk.gid;
  const target = { v: tk.data.panel.channel_id || "" };
  const pubBtn = h("button", { class: "btn primary", type: "button" }, pub ? "نشر لوحة جديدة" : "نشر اللوحة");
  pubBtn.onclick = async () => {
    if (tkDirty()) return toast(FT_ERR.not_saved, true);
    if (!target.v) return toast("اختار الروم الأول.", true);
    if (pub && !confirm("هتتنشر لوحة جديدة في الروم المختار واللوحة القديمة هتتمسح. تكمّل؟")) return;
    pubBtn.disabled = true;
    try { const r = await tkCall("publish", { channel_id: target.v }); if (tk.gid !== gid) return; tkAdopt(r); toast(r.message || "اتنشرت اللوحة"); tkDraw(); }
    catch (e) { const m = tkErr(e); if (m) toast(m, true); pubBtn.disabled = false; }
  };
  const refresh = h("button", { class: "btn", type: "button", onclick: async (e) => {
    if (tkDirty()) return toast(FT_ERR.not_saved, true);
    const b = e.currentTarget; b.disabled = true;
    try { const r = await tkCall("publish", { op: "refresh" }); if (tk.gid !== gid) return; tkAdopt(r); toast(r.message || "اتحدّثت اللوحة"); tkDraw(); }
    catch (er) { const m = tkErr(er); if (m) toast(m, true); b.disabled = false; }
  } }, "تحديث اللوحة المنشورة");
  return h("article", { class: "card full" },
    h("div", { class: "ft-head" }, h("div", { class: "ft-hd" }, h("span", { class: "ft-ic" }, ico("tickets")), h("div", {}, h("h4", {}, "التحكم في نظام التذاكر"),
      h("p", { class: "muted small" }, "اضبط شكل اللوحة والبانر والصور والأنواع والإيموجي من هنا وانشرها في أي روم. نفس الإعدادات بتتزامن مع /ticket setup في ديسكورد."))),
      h("span", { class: "ft-state" }, h("span", { class: "tag " + (pub ? "on" : "off") }, pub ? "اللوحة منشورة" : "اللوحة لسه متنشرتش"))),
    h("div", { class: "tk-pub" }, ftPick(tkChOpts("text"), target.v, "— اختار روم اللوحة —", (v) => { target.v = v; }), pubBtn, pub ? refresh : null,
      pub && tk.data.panel.url ? h("a", { class: "btn", href: tk.data.panel.url, target: "_blank", rel: "noopener noreferrer" }, "فتح في ديسكورد") : null),
    h("small", { class: "muted" }, "النشر والتحديث بيستخدموا الإعدادات المتحفظة بس — احفظ تعديلاتك الأول."));
}
function tkLookCard() {
  const s = tk.s;
  const title = h("input", { class: "inp", maxlength: 80, value: s.title, dir: "auto", "aria-label": "عنوان اللوحة" }); title.oninput = () => { s.title = title.value; tkMark(); };
  const desc = h("textarea", { class: "inp ft-ta", rows: 4, maxlength: 1500, dir: "auto", "aria-label": "وصف اللوحة" }); desc.value = s.description; desc.oninput = () => { s.description = desc.value; tkMark(); };
  const norm = (v) => (/^#[0-9a-f]{6}$/i.test(v) ? v.toLowerCase() : "#8b5cf6");
  const col = h("input", { type: "color", value: norm(s.color), "aria-label": "لون اللوحة" }), hex = h("input", { class: "inp tk-hex", value: s.color, maxlength: 7, dir: "ltr", "aria-label": "كود اللون" });
  const setC = (v, fromHex) => { s.color = v.toUpperCase(); if (!fromHex) hex.value = s.color; col.value = norm(v); tkMark(); };
  col.oninput = () => setC(col.value); hex.oninput = () => setC(hex.value.startsWith("#") ? hex.value : "#" + hex.value, true);
  const footer = h("input", { class: "inp", maxlength: 100, value: s.footer, placeholder: "فاضي = اسم السيرفر", dir: "auto", "aria-label": "الفوتر" }); footer.oninput = () => { s.footer = footer.value; tkMark(); };
  tk.pv = tkBuildPreview();
  const form = h("div", { class: "tk-fields" },
    h("h5", { class: "ft-h" }, "النص والألوان"),
    tkRow("عنوان اللوحة", "تقدر تضيف إيموجي في العنوان من الزرار.", h("div", { class: "tk-inline" }, title, tkEmojiPicker((v) => tkInsert(title, v)))),
    tkRow("وصف اللوحة", "{server} بيتبدّل باسم السيرفر.", h("div", { class: "ft-txt" }, desc, tkVars(desc, ["{server}"]))),
    tkRow("لون اللوحة", null, h("div", { class: "tk-inline" }, col, hex, ...FT_PRESETS.map((x) => { const b = h("button", { type: "button", class: "tk-sw", title: x, "aria-label": x, onclick: () => setC(x) }); b.style.background = x; return b; }))),
    tkRow("الفوتر", null, footer),
    h("h5", { class: "ft-h" }, "البانر الكبير"), tkRow("البانر", "الصورة الكبيرة تحت اللوحة. ارفعها من جهازك (PNG / JPG / GIF / WebP حتى 4MB) أو حط لينك مباشر.", tkImgBlock("banner")),
    h("h5", { class: "ft-h" }, "الصورة الصغيرة"), tkRow("الصورة الصغيرة (Thumbnail)", "بتظهر في ركن اللوحة. لو مفيش، بيستخدم لوجو السيرفر (لو الصور التلقائية شغّالة).", tkImgBlock("thumb")));
  const card = h("article", { class: "card full" }, h("h4", {}, "شكل اللوحة والصور"), h("div", { class: "tk-two" }, form, tk.pv.root));
  tkPreview(); return card;
}
function tkTeamCard() {
  const s = tk.s;
  return h("article", { class: "card full" }, h("h4", {}, "الفريق والرومات"),
    tkRow("رولات الدعم", "بتشوف كل التذاكر وتردّ عليها. الأدمن بيشوفها دايمًا.", tkMulti(s.staff_role_ids, tkRoleOpts(), "+ إضافة رتبة…", tkMark)),
    tkRow("كاتيجوري التذاكر", "رومات التذاكر بتتفتح جواها. فاضي = كاتيجوري «🎫 التذاكر» مخفية بتتعمل تلقائي.", ftPick(tkChOpts("category"), s.category_id, "— تلقائي —", (v) => { s.category_id = v || null; tkMark(); })),
    tkRow("روم اللوج", "بتتبعت فيه التذاكر الجديدة والمقفولة (مع نسخة HTML) والتقييمات.", ftPick(tkChOpts("text"), s.log_channel_id, "— مفيش —", (v) => { s.log_channel_id = v || null; tkMark(); })));
}
function tkOptionsCard() {
  const s = tk.s, t = (k) => sw(!!s[k], (v) => { s[k] = v; tkMark(); }), n = (k, lo, hi) => num(s[k], lo, hi, (v) => { s[k] = v; tkMark(); });
  return h("article", { class: "card full" }, h("h4", {}, "الخيارات"),
    mrow("نظام الاستلام", "الفريق يقدر «يستلم» التذكرة وبيظهر اسمه فيها.", t("claim")),
    mrow("تقييم بعد القفل", "العضو يقيّم الدعم من 1 لـ 5 نجوم في الخاص.", t("rating")),
    mrow("نسخة المحادثة بالخاص", "نسخة HTML من التذكرة تتبعت لصاحبها لما تتقفل.", t("dm_transcript")),
    mrow("صور تلقائية", "بانر اللوحة وكارت التذكرة بيتولّدوا تلقائي، ولوجو السيرفر كصورة صغيرة.", t("auto_images")),
    mrow("أقصى تذاكر مفتوحة للعضو", "من 1 لـ 10.", n("max_open", 1, 10)),
    mrow("مهلة حذف الروم بعد القفل (ثانية)", "من 0 لـ 300. خلال المهلة الفريق يقدر يعيد الفتح.", n("close_delay", 0, 300)),
    mrow("قفل تلقائي بعد (ساعة من غير نشاط)", "0 = معطّل. الحد 720.", n("inactive_hours", 0, 720)));
}

function tkDraw() {
  const box = tk.box, y = window.scrollY; if (!box || !tk.data) return;
  clear(box).append(tkHead(), tkLookCard(), tkTypesCard(), tkExtraCard(), tkAiCard(), tkApplyCard(), tkTeamCard(), tkOptionsCard());
  tk.bar = h("div", { class: "savebar hidden" }, h("span", {}, ico("warn"), " في تعديلات لسه متحفظتش"), h("span", { class: "end" },
    h("button", { class: "btn ghost", type: "button", onclick: () => { tk.s = JSON.parse(tk.snap); tkDraw(); } }, "تراجع"),
    h("button", { class: "btn primary", type: "button", onclick: tkSave }, "حفظ التغييرات")));
  box.append(tk.bar); tkMark(); window.scrollTo({ top: y, behavior: "instant" });
}
async function tkSave() {
  const gid = tk.gid, btn = tk.bar.querySelector(".primary"), cfg = tkClone(tk.s);
  if (!/^#[0-9a-f]{6}$/i.test(cfg.color)) return toast(TK_ERR.color, true);
  delete cfg.thumb_upload; delete cfg.banner_upload; btn.disabled = true;
  try {
    const r = await tkCall("save", { config: cfg }); if (tk.gid !== gid) return;
    tk.imgv = Date.now(); tk.data = r; tk.s = tkClone(r.config); tk.snap = JSON.stringify(r.config);
    toast(r.refreshed ? "اتحفظت الإعدادات واتحدّثت اللوحة المنشورة" : "اتحفظت الإعدادات"); tkDraw();
  } catch (e) { const m = tkErr(e); if (m) toast(m, true); btn.disabled = false; }
}
async function renderTkEditor() {
  const box = $("tkPane"), gid = state.gid; box.dataset.t = "tickets";
  const live = () => state.gid === gid && state.tab === "tickets";
  tk.box = box; tk.data = null; tk.tf = null; tk.ai = null;
  clear(box).append(h("article", { class: "card full" }, h("p", { class: "muted" }, "بيحمّل إعدادات التذاكر…")));
  let d; try { d = await api(`/api/guild/${gid}/tickets/config`); if (!live()) return; if (!d.available) throw 0; }
  catch (e) { if (!live()) return; return clear(box).append(h("article", { class: "card full" }, h("h4", {}, ico("tickets"), "التحكم في التذاكر مش موصّل"), h("p", { class: "muted small" }, "مسارات التذاكر مش متركّبة في البوت. تأكد إن cogs/tickets.py و cogs/dashboard.py اتحدّثوا واعمل ريستارت."))); }
  Object.assign(tk, { gid, data: d, s: tkClone(d.config), snap: JSON.stringify(d.config), imgv: Date.now() });
  tkDraw();
}
(() => { const p = h("section", { id: "tkPane", class: "grid" }); p.dataset.pane = "tickets"; document.querySelector(".gbody").append(p); })();

/* ═════════ الخط (صورة فاصلة): اختصار نصي + رومات تلقائية + أبعاد محدّدة + GIF — تاب لوحده، مالوش علاقة بالتذاكر ═════════ */
const ln = { gid: null, data: null, s: null, snap: "", box: null };
const lnDirty = () => !!ln.data && ln.gid === state.gid && JSON.stringify(ln.s) !== ln.snap;
const LN_ERR = { trigger_long: "الاختصار طويل (أقصى 30 حرف).", size: "الأبعاد برّه الحدود المسموحة.", color: "اللون لازم يكون HEX زي #8B5CF6.", too_heavy: "الصورة تقيلة (إطارات كتير أو أبعاد كبيرة). صغّر الأبعاد أو استخدم GIF أقصر.", out_large: "الخط بعد تغيير المقاس أكبر من 8MB. صغّر الأبعاد أو عدد الإطارات.", channel: "اختار روم نصي صالح.", no_perm: "البوت مالوش صلاحية إرسال الملفات في الروم ده." };
const lnErr = (e) => (e && e.message === "auth" ? "" : LN_ERR[e && e.message] || ftErr(e));
const lnCall = (path, body) => api(`/api/guild/${ln.gid}/line/${path}`, body);
const lnSize = (b) => (b > 1048576 ? (b / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1024)) + " KB");
const lnClone = (c) => ({ ...c, rooms: [...(c.rooms || [])].map(String) });
function lnDraw() {
  const box = ln.box, d = ln.data, s = ln.s, gid = ln.gid, lim = d.limits;
  if (!box || ln.gid !== state.gid) return;
  clear(box);
  const save = h("button", { class: "btn primary", type: "button" }, "حفظ التغييرات"), undo = h("button", { class: "btn ghost", type: "button" }, "تراجع");
  const note = h("small", { class: "muted" }, "في تعديلات لسه متحفظتش");
  const mark = () => { const dt = lnDirty(); save.disabled = !dt; undo.disabled = !dt; note.classList.toggle("hidden", !dt); };
  const err = (e) => { const m = lnErr(e); if (m) toast(m, true); };

  /* 1) التشغيل */
  box.append(h("article", { class: "card full" }, h("h4", {}, ico("line"), "الخط"),
    h("p", { class: "muted small" }, "صورة فاصلة بتتبعت بالاختصار النصي، أو تلقائي بعد كل رسالة في رومات تحدّدها. مالهاش علاقة بالتذاكر."),
    mrow("تشغيل الخط", "لو مقفول: الاختصار والرومات التلقائية يقفوا، وإعداداتك تفضل محفوظة.", sw(s.enabled, (v) => { s.enabled = v; mark(); }))));

  /* 2) شكل الخط: الصورة + الأبعاد */
  const im = d.image || {}, input = h("input", { type: "file", accept: "image/png,image/jpeg,image/gif,image/webp", class: "hidden", "aria-label": "رفع صورة الخط" });
  const send = async (op, data, btn) => {
    if (btn) btn.disabled = true;
    try { const r = await lnCall("image", { op, data }); if (ln.gid !== gid) return; ln.data = r; toast(r.message || "تم"); lnDraw(); }
    catch (e) { err(e); if (btn) btn.disabled = false; }
  };
  const pick = h("button", { class: "btn", type: "button", onclick: () => input.click() }, im.has_upload ? "تغيير الصورة / GIF" : "ارفع صورة أو GIF");
  input.onchange = () => {
    const f = input.files && input.files[0]; input.value = ""; if (!f) return;
    if (!/^image\/(png|jpe?g|gif|webp)$/.test(f.type)) return toast(FT_ERR.bad_image, true);
    if (f.size > lim.img_mb * 1048576) return toast("الملف كبير، الحد الأقصى " + lim.img_mb + "MB.", true);
    const rd = new FileReader(); rd.onerror = () => toast("معرفتش أقرا الملف", true);
    rd.onload = () => send("set", String(rd.result).split(",")[1] || "", pick); rd.readAsDataURL(f);
  };
  const pv = h("img", { alt: "معاينة الخط", src: `/api/guild/${gid}/line/preview?v=${d.imgv}` });
  pv.onerror = () => pv.replaceWith(h("small", { class: "muted" }, "مقدرتش أعرض المعاينة"));
  const cap = im.has_upload ? [(im.w && im.h ? im.w + "×" + im.h : ""), im.animated ? "GIF متحرك • " + im.frames + " إطار" : String(im.ext || "").toUpperCase(), lnSize(im.bytes)].filter(Boolean).join(" • ")
    : "خط سادة بلون الإعداد (مفيش صورة مرفوعة)";
  const wIn = num(s.width, lim.w[0], lim.w[1], (v) => { s.width = v; mark(); }), hIn = num(s.height, lim.h[0], lim.h[1], (v) => { s.height = v; mark(); });
  const col = h("input", { class: "ln-color", type: "color", value: s.color, "aria-label": "لون الخط السادة" });
  col.oninput = () => { s.color = col.value.toUpperCase(); mark(); };
  box.append(h("article", { class: "card full" }, h("h4", {}, "شكل الخط"), input,
    h("div", { class: "ft-img" }, h("div", { class: "ln-pv" }, pv), h("small", { class: "muted" }, cap),
      h("div", { class: "ft-img-acts" }, pick, im.has_upload ? h("button", { class: "rm", type: "button", onclick: (e) => { if (confirm("تشيل الصورة وترجع للخط السادة؟")) send("remove", "", e.currentTarget); } }, "حذف الصورة") : null)),
    h("div", { class: "set" }, h("label", {}, "الأبعاد (بكسل)"),
      h("div", { class: "ln-dims" }, h("label", {}, "العرض", wIn), h("label", {}, "الارتفاع", hIn), h("label", {}, "لون الخط السادة", col)),
      h("small", { class: "muted" }, `العرض ${lim.w[0]}–${lim.w[1]} • الارتفاع ${lim.h[0]}–${lim.h[1]}. أي صورة أو GIF بتتغيّر لنفس المقاس بالظبط (والـ GIF يفضل متحرك). المقاس الجديد بيتطبّق بعد «حفظ التغييرات»، والمعاينة فوق بتبيّن آخر نسخة محفوظة.`))));

  /* 3) الاختصار النصي */
  const trig = h("input", { class: "inp", maxlength: 30, value: s.trigger, placeholder: "خط", "aria-label": "كلمة الاختصار" });
  trig.oninput = () => { s.trigger = trig.value; mark(); };
  box.append(h("article", { class: "card full" }, h("h4", {}, ico("shortcuts"), "الاختصار النصي"),
    h("div", { class: "set" }, h("label", {}, "الكلمة"), trig, h("small", { class: "muted" }, "الرسالة كلها لازم تكون الكلمة دي بس، والبوت يبعت الخط. سيبها فاضية لو مش عايز اختصار.")),
    mrow("للإدارة بس", "الاختصار يشتغل لمن معاه إدارة الرسائل أو الإدارة. لو قفلته أي عضو يقدر يستخدمه.", sw(s.staff_only, (v) => { s.staff_only = v; mark(); })),
    mrow("مسح رسالة الاختصار", "البوت يمسح الكلمة ويبعت الخط مكانها (محتاج صلاحية إدارة الرسائل).", sw(s.delete_trigger, (v) => { s.delete_trigger = v; mark(); }))));

  /* 4) الرومات التلقائية */
  const names = new Map(d.channels.map((c) => [String(c.id), c.name]));
  const roomsBox = h("div", {}), drawRooms = () => {
    clear(roomsBox); const chips = h("div", { class: "chips" });
    s.rooms.forEach((id, i) => chips.append(h("span", { class: "chip" }, "#" + (names.get(String(id)) || id), h("button", { type: "button", title: "شيل", onclick: () => { s.rooms.splice(i, 1); mark(); drawRooms(); } }, ico("x")))));
    if (!s.rooms.length) chips.append(h("span", { class: "muted small" }, "مفيش رومات — الخط بيتبعت بالاختصار بس"));
    roomsBox.append(chips);
    if (s.rooms.length < lim.rooms) {
      const op = d.channels.filter((c) => !s.rooms.includes(String(c.id)));
      const sl = h("select", { class: "sel", "aria-label": "إضافة روم" }, h("option", { value: "" }, "+ ضيف روم…"), ...op.map((c) => h("option", { value: c.id }, "#" + c.name)));
      sl.onchange = () => { if (sl.value) { s.rooms.push(String(sl.value)); mark(); drawRooms(); } };
      roomsBox.append(sl);
    }
    if (s.rooms.length > 1) roomsBox.append(h("button", { class: "rm", type: "button", onclick: () => { if (confirm("تشيل كل الرومات؟")) { s.rooms = []; mark(); drawRooms(); } } }, "مسح الكل"));
  };
  drawRooms();
  box.append(h("article", { class: "card full" }, h("h4", {}, ico("channels"), "رومات الخط التلقائي"),
    h("div", { class: "set" }, h("label", {}, "الرومات (لحد " + lim.rooms + ")"), roomsBox,
      h("small", { class: "muted" }, "أي رسالة تتبعت في الرومات دي، البوت يبعت الخط بعدها على طول. محتاج صلاحية إرسال الرسايل وإرفاق الملفات في الروم."))));

  /* 5) تجربة */
  const tsel = h("select", { class: "sel", "aria-label": "روم التجربة" }, ...d.channels.map((c) => h("option", { value: c.id }, "#" + c.name)));
  if (s.rooms[0]) tsel.value = String(s.rooms[0]);
  const tbtn = h("button", { class: "btn", type: "button" }, "ابعت الخط دلوقتي");
  tbtn.onclick = async () => {
    tbtn.disabled = true;
    try { const r = await lnCall("test", { channel: tsel.value }); toast(r.message || "اتبعت"); } catch (e) { err(e); }
    tbtn.disabled = false;
  };
  box.append(h("article", { class: "card full" }, h("h4", {}, "تجربة"), h("div", { class: "ln-test" }, tsel, tbtn), h("small", { class: "muted" }, "بيبعت آخر نسخة محفوظة من الخط.")));

  /* 6) الحفظ */
  save.onclick = async () => {
    save.disabled = true;
    try { const r = await lnCall("save", { settings: s }); if (ln.gid !== gid) return; ln.data = r; ln.s = lnClone(r.config); ln.snap = JSON.stringify(r.config); toast(r.message || "اتحفظ"); lnDraw(); }
    catch (e) { err(e); mark(); }
  };
  undo.onclick = () => { ln.s = lnClone(JSON.parse(ln.snap)); lnDraw(); };
  box.append(h("article", { class: "card full" }, h("div", { class: "ft-img-acts" }, save, undo, note)));
  mark();
}
async function renderLine() {
  const box = $("lnPane"), gid = state.gid; box.dataset.t = "line";
  const live = () => state.gid === gid && state.tab === "line";
  ln.box = box; ln.data = null;
  clear(box).append(h("article", { class: "card full" }, h("p", { class: "muted" }, "بيحمّل إعدادات الخط…")));
  let d; try { d = await api(`/api/guild/${gid}/line`); if (!live()) return; if (!d.available) throw 0; }
  catch (e) { if (!live()) return; return clear(box).append(h("article", { class: "card full" }, h("h4", {}, ico("line"), "الخط مش موصّل"), h("p", { class: "muted small" }, "مسارات الخط مش متركّبة في البوت. تأكد إن cogs/line.py و cogs/dashboard.py اتحدّثوا واعمل ريستارت."))); }
  Object.assign(ln, { gid, data: d, s: lnClone(d.config), snap: JSON.stringify(d.config) });
  lnDraw();
}
(() => { const p = h("section", { id: "lnPane", class: "grid" }); p.dataset.pane = "line"; document.querySelector(".gbody").append(p); })();

/* ── بحث سريع Ctrl+K ── */
(() => {
  const norm = (t) => String(t || "").toLowerCase().replace(/[\u064B-\u0652\u0640]/g, "").replace(/[أإآ]/g, "ا").replace(/ة/g, "ه").replace(/ى/g, "ي");
  const inp = h("input", { class: "pal-in", placeholder: "ابحث عن قسم أو سيرفر…", autocomplete: "off", spellcheck: "false", "aria-label": "بحث سريع" }), list = h("ul", { class: "pal-list", role: "listbox" });
  const ov = h("div", { class: "pal hidden", role: "dialog", "aria-modal": "true", "aria-label": "بحث سريع" }, h("div", { class: "pal-box" }, h("div", { class: "pal-head" }, ico("search"), inp, h("kbd", {}, "Esc")), list,
    h("div", { class: "pal-ft" }, h("span", {}, h("kbd", {}, ico("up"), ico("down")), " تنقّل"), h("span", {}, h("kbd", {}, "Enter"), " فتح"), h("span", {}, h("kbd", {}, "Esc"), " إغلاق"))));
  document.body.append(ov);
  let items = [], idx = 0, prev = null;
  const build = () => {
    const out = [{ l: "التحكم العام", s: "البوت كله", ic: "overview", go: showGeneral }];
    state.guilds.forEach((g) => out.push({ l: g.name, s: "سيرفر", ic: "channels", go: () => openGuild(g.id) }));
    if (state.gid) TABS.forEach(([grp, its]) => its.forEach(([k, ic, lb]) => { if (k === "tickets" && !(state.data && state.data.tickets)) return; out.push({ l: lb, s: grp, ic, go: () => showTab(k) }); }));
    return out;
  };
  const draw = () => {
    const q = norm(inp.value.trim()); items = build().filter((i) => !q || norm(i.l + " " + i.s).includes(q)).slice(0, 40); idx = Math.min(idx, Math.max(0, items.length - 1)); clear(list);
    items.forEach((it, i) => list.append(h("li", { class: i === idx ? "on" : "", role: "option", onmouseenter: () => { idx = i; mark(); }, onclick: () => pick(i) }, ico(it.ic), h("span", {}, it.l), h("small", {}, it.s))));
    if (!items.length) list.append(h("li", { class: "muted" }, "مفيش نتايج"));
  };
  const mark = () => [...list.children].forEach((li, i) => li.classList.toggle("on", i === idx));
  const open = () => { prev = document.activeElement; idx = 0; inp.value = ""; ov.classList.remove("hidden"); draw(); inp.focus(); };
  window.openPalette = open;
  const close = () => { ov.classList.add("hidden"); if (prev && prev.focus) prev.focus(); };
  const pick = (i) => { const it = items[i]; if (!it) return; close(); it.go(); };
  inp.oninput = () => { idx = 0; draw(); };
  inp.onkeydown = (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); idx = Math.min(items.length - 1, idx + 1); mark(); list.children[idx] && list.children[idx].scrollIntoView({ block: "nearest" }); }
    else if (e.key === "ArrowUp") { e.preventDefault(); idx = Math.max(0, idx - 1); mark(); list.children[idx] && list.children[idx].scrollIntoView({ block: "nearest" }); }
    else if (e.key === "Enter") { e.preventDefault(); pick(idx); } else if (e.key === "Escape") close();
  };
  ov.addEventListener("mousedown", (e) => { if (e.target === ov) close(); });
  document.addEventListener("keydown", (e) => {
    if ($("app").classList.contains("hidden")) return;
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test((document.activeElement || {}).tagName || "");
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); ov.classList.contains("hidden") ? open() : close(); }
    else if (e.key === "/" && !typing && ov.classList.contains("hidden")) { e.preventDefault(); open(); }
  });
  const top = document.querySelector(".top");
  if (top) top.insertBefore(h("button", { class: "btn ghost pal-btn", type: "button", onclick: open, "aria-label": "بحث سريع" }, ico("search"), " بحث سريع ", h("kbd", {}, "Ctrl K")), $("pills"));
})();

/* ── تحذير قبل ضياع التعديلات ── */
addEventListener("beforeunload", (e) => { if (ftDirty() || tkDirty() || lnDirty()) { e.preventDefault(); e.returnValue = ""; } });


/* ───── المستويات وحماية الأونر ───── */
const LV_ERR = { stage_xp: "XP المراحل لازم كل مرحلة تبقى أكبر من اللي قبلها.", promo_tasks: "نقاط المهام لازم من 1 لـ 1000.", protected_ids: "فيه ID شكله غلط (أرقام بس، من 15 لـ 20 رقم) أو أكتر من 20." };
async function loadLevels() {
  const box = $("levelsBox"); if (!box) return;
  let d; try { d = await api("/api/levels"); } catch (_) { clear(box).append(h("p", { class: "muted small" }, "الميزة مش موصّلة")); return; }
  const field = (value, label) => h("input", { type: "number", min: "0", value, dir: "ltr", "aria-label": label });
  const reset = h("input", { type: "checkbox" }); reset.checked = d.monthly_reset;
  const xp = d.stages.map((n, i) => field(d.stage_xp[i], "XP " + n));
  xp[0].disabled = true;
  const tasks = d.stages.slice(1).map((n, i) => field(d.promo_tasks[i], "نقاط مهام " + n));
  const ids = h("input", { type: "text", dir: "ltr", value: d.protected_ids.join(", "), placeholder: "IDs بينها فاصلة", "aria-label": "IDs المحميين" });
  const save = h("button", { class: "btn primary wide", type: "button", onclick: async () => {
    save.disabled = true;
    try {
      await api("/api/levels", { monthly_reset: reset.checked, stage_xp: xp.map((i) => Number(i.value)), promo_tasks: tasks.map((i) => Number(i.value)), protected_ids: ids.value.split(/[\s,،]+/).filter(Boolean) });
      toast("اتحفظت الإعدادات");
    } catch (e) { toast(LV_ERR[e.message] || "فشل الحفظ", true); } finally { save.disabled = false; }
  } }, "حفظ");
  const row = (title, ...inputs) => h("div", { class: "keyform" }, h("b", { class: "lv-name" }, title), ...inputs);
  clear(box).append(
    h("label", { class: "chk" }, reset, h("span", {}, "تصفير المستويات أول كل شهر")),
    h("p", { class: "muted small" }, "لكل مرحلة: أقل XP، وبعده نقاط المهام المطلوبة للترقية ليها."),
    ...d.stages.map((n, i) => row(n, xp[i], i ? tasks[i - 1] : null)),
    h("p", { class: "muted small" }, "يوزرات البوت ميطردهمش ولا يحظرهم. المحميين دايمًا: " + d.fixed_ids.join(", ")),
    h("div", { class: "keyform" }, ids),
    save);
}


/* ───── نبذة البوت ───── */
async function loadBio() {
  const box = $("bioBox"); if (!box) return;
  let d; try { d = await api("/api/bio"); } catch (_) { clear(box).append(h("p", { class: "muted small" }, "ملف cogs/dashboard.py الجديد لسه متركبش أو البوت محتاج ريستارت.")); return; }
  const text = h("textarea", { class: "inp ft-ta", rows: 5, maxlength: 400, dir: "auto", "aria-label": "نبذة البوت" });
  text.value = d.custom || d.current;
  const send = async (bio, btn) => {
    btn.disabled = true;
    try { const r = await api("/api/bio", { bio }); text.value = r.custom || r.current; toast("اتحفظت النبذة"); }
    catch (_) { toast("فشل الحفظ", true); } finally { btn.disabled = false; }
  };
  const save = h("button", { class: "btn primary", type: "button" }, "حفظ");
  save.onclick = () => send(text.value, save);
  const reset = h("button", { class: "btn ghost", type: "button" }, "رجّع النص الأصلي");
  reset.onclick = () => send("", reset);
  clear(box).append(text, h("p", { class: "muted small" }, "أقصى طول 400 حرف. ديسكورد ممكن ياخد دقايق لحد ما التغيير يظهر."), h("div", { class: "keyform" }, save, reset));
}
