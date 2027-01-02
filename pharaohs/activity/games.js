const RANK = ["2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A"];
const make = (tag, text, props) => Object.assign(document.createElement(tag), { textContent: text, ...props });
const div = (cls, ...kids) => { const d = make("div", "", { className: cls }); d.append(...kids); return d; };
const svg = (body, box = "0 0 200 140") => `<svg viewBox="${box}" preserveAspectRatio="xMidYMid slice">${body}</svg>`;
const stars = [[20,18],[55,40],[170,22],[142,55],[96,12],[184,84],[30,76],[120,30]].map(([x,y],i)=>`<circle class="tw" style="animation-delay:${i/3}s" cx="${x}" cy="${y}" r="1.4" fill="#fff"/>`).join("");
const ROCKET = `<path d="M-9 14q9 30 18 0z" fill="#ff7a2f"/><path d="M-5 14q5 18 10 0z" fill="#fff3b0"/><path d="M-12 2l-11 17h14zM12 2l11 17H9z" fill="#8f74d6"/><path d="M0-36C19-20 15 4 11 16h-22C-15 4-19-20 0-36z" fill="#f4ecff"/><path d="M0-36c7 6 10 11 11 15h-22c1-4 4-9 11-15z" fill="#b9a2ee"/><circle cy="-7" r="6.5" fill="#27232f" stroke="#b9a2ee" stroke-width="2.5"/>`;
const coin = (x, y, r, mark) => `<g transform="translate(${x} ${y})"><circle r="${r}" fill="#6a57a0"/><circle cy="-3" r="${r - 2}" fill="#b9a2ee"/><circle cy="-3" r="${r * .7}" fill="none" stroke="#6a57a0" stroke-width="2" stroke-dasharray="3 3"/>${mark === "t" ? `<path d="M-14-3h28M-8-13h16M-8 7h16" stroke="#3b2f5e" stroke-width="4"/>` : `<path d="M-17 7l-2-21 11 9 8-14 8 14 11-9-2 21z" fill="#3b2f5e"/>`}</g>`;
const card = (x, a, label, fill = "#f8f1ff") => `<g transform="translate(${x} 70) rotate(${a})"><rect x="-26" y="-40" width="52" height="80" rx="8" fill="${fill}" stroke="#b9a2ee" stroke-width="2.5"/><text y="11" text-anchor="middle" font-size="32" font-weight="700" fill="#3a1466">${label}</text></g>`;
const ART = {
  tomb: svg(`<rect width="600" height="180" fill="#211f2e"/><circle cx="110" cy="55" r="26" fill="#f6f0e1"/><circle cx="123" cy="47" r="24" fill="#211f2e"/><path d="M0 180q150-50 300-20t300-30v50z" fill="#2d2a3d"/><path d="M262 165v-65a38 38 0 0 1 76 0v65z" fill="#433c52"/><path class="pulse" d="M278 165v-62a22 22 0 0 1 44 0v62z" fill="#b9a2ee"/>`, "0 0 600 180"),
  crash: svg(`<rect width="200" height="140" fill="#211f2e"/>${stars}<path d="M0 132Q90 125 150 40" stroke="#ff7a2f" stroke-width="5" fill="none" stroke-linecap="round" stroke-dasharray="2 10"/><circle cx="30" cy="34" r="17" fill="#433c52"/><ellipse cx="30" cy="34" rx="28" ry="6" fill="none" stroke="#8f74d6" stroke-width="2"/><g class="bob"><g transform="translate(150 55) rotate(35) scale(1.15)">${ROCKET}</g></g>`),
  hilo: svg(`<rect width="200" height="140" fill="#22302e"/><ellipse cx="100" cy="74" rx="92" ry="58" fill="none" stroke="#b9a2ee" opacity=".35" stroke-width="2"/>${card(66, -14, "K")}${card(100, 0, "A")}${card(134, 14, "?", "#c9a2ff")}`),
  coin: svg(`<rect width="200" height="140" fill="#302633"/>${stars}${coin(68, 82, 36, "h")}${coin(138, 58, 30, "t")}`),
};
const GAMES = { crash: ["الصاروخ", "اسحب قبل ما ينفجر، لحد ×20"], hilo: ["أعلى ولا أقل", "كمّل السلسلة أو خد مكسبك"], coin: ["ملك ولا كتابة", "المكسب ×1.9"] };

document.head.append(make("style", `
body{background:#1b1822}#m{max-width:860px;padding:14px}.web{opacity:.08}
.top{display:flex;align-items:center;gap:12px;text-align:right;margin-bottom:14px}.top img{width:52px;height:52px}.top b{font-size:28px;color:#b9a2ee}.top span{margin-inline-start:auto;color:#c9b3e8;font-size:15px}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}
button.poster{margin:0;padding:0;overflow:hidden;position:relative;border:0;border-radius:20px;background:#27232f;text-align:right;box-shadow:none;display:flex;flex-direction:column}
button.poster:hover{box-shadow:0 0 0 3px #b9a2ee,0 16px 36px #0009;transform:translateY(-4px)}
.poster svg{width:100%;height:150px;display:block}.poster.hero{grid-column:1/-1}.hero svg{height:230px}
.poster .cap{padding:10px 14px 12px}.poster b{display:block;font-size:20px}.poster small{color:#b9a3d1;font-size:13px}.hero b{font-size:30px;color:#b9a2ee}
.tw{animation:tw 2s ease-in-out infinite}@keyframes tw{50%{opacity:.15}}.bob{animation:bob 2.6s ease-in-out infinite}@keyframes bob{50%{transform:translate(4px,-7px)}}.pulse{animation:tw 3s infinite}
#g{position:fixed;inset:0;z-index:5;display:flex;flex-direction:column;gap:10px;padding:12px;background:#1b1822;overflow:auto}
#g>*{width:100%;max-width:760px;margin-inline:auto}
.bar2{display:flex;align-items:center;justify-content:space-between;gap:8px}.bar2 b{font-size:22px}.bar2 button{margin:0;padding:8px 14px}.bal{background:#b9a2ee;color:#27232f;border-radius:30px;padding:7px 16px;font-weight:700;min-width:90px}
#st{position:relative;flex:1;min-height:250px;border-radius:24px;overflow:hidden;border:2px solid #433c52;display:flex;align-items:center;justify-content:center}
#st svg{position:absolute;inset:0;width:100%;height:100%}
.big{position:relative;z-index:1;align-self:flex-start;margin-top:8px;direction:ltr;font-size:clamp(52px,12vw,92px);font-weight:700;text-shadow:none}
.win .big{color:#6fcf97}.lose .big{color:#ff4d75}.lose{border-color:#ff4d75!important}.win{border-color:#b9a2ee!important}
.msg{min-height:24px;font-weight:700}
.dock{background:#27232f;border-radius:24px;padding:12px}
.chips{display:flex;gap:8px;justify-content:center}.chips button{flex:1;margin:0;padding:8px 0;border-radius:12px;box-shadow:none}.chips button.on{background:#8f74d6;border-color:#e2bfff}
.acts{display:flex;gap:10px;margin-top:10px}.acts button{flex:1;margin:0;padding:15px 4px;font-size:21px;font-weight:700;border:0;border-radius:16px;box-shadow:0 5px 0 #0007;background:#433c52}
.acts button.main{background:#b9a2ee;color:#27232f}button:disabled{opacity:.35;pointer-events:none}
@media(max-width:560px){.grid{grid-template-columns:1fr 1fr}.poster.last{grid-column:1/-1}.poster svg{height:110px}.hero svg{height:170px}}
@media(prefers-reduced-motion:reduce){.tw,.bob,.pulse{animation:none}}`));

function poster(cls, art, title, desc, fn) {
  const b = make("button", "", { className: "poster " + cls, onclick: fn });
  b.innerHTML = ART[art];
  b.append(div("cap", make("b", title), make("small", desc)));
  return b;
}
function lobby(s) {
  return [div("top", make("img", "", { src: "logo.png", alt: "" }), make("b", "الصالة"), make("span", `في الصالة: ${s.players.length}`)),
    div("grid", poster("hero", "tomb", "المقبرة", "تعاون وخيانة لحد 8 لاعبين، والملعون بيظهر من 4", () => { game = "tomb"; draw(); }),
      poster("hero", "hilo", "ورق الألوان", "لعبة ورق الألوان أونلاين، من 2 لـ 8 لاعبين", openCards),
      ...Object.entries(GAMES).map(([k, [t, d]]) => poster(k === "coin" ? "last" : "", k, t, d, () => openGame(k))))];
}

// ───── شاشة اللعبة ─────
let cur, ui, timer, fly = 0, bet = 100;
const play = (a, extra) => send({ op: "g", a, bet, ...extra });
function scene(html) { ui.art.innerHTML = html; }
const show = (inner) => scene(svg(inner, "0 0 200 140").replace("slice", "meet"));

function openGame(name) {
  cur = name; fly = 0;
  const art = div(""); art.style.display = "contents";
  ui = { coins: make("span", "…", { className: "bal" }), art, big: div("big"), msg: div("msg"), acts: div("acts"), chips: div("chips") };
  ui.stage = div("", art, ui.big); ui.stage.id = "st";
  ui.chips.append(...[10, 50, 100, 500, 1000].map((v) => make("button", v, { className: v === bet ? "on" : "", onclick: (e) => {
    bet = v; [...ui.chips.children].forEach((c) => c.classList.toggle("on", c === e.target)); } })));
  const root = div("", div("bar2", make("button", "رجوع", { onclick: () => { clearInterval(timer); fly = 0; cur = null; root.remove(); } }), make("b", GAMES[name][0]), ui.coins),
    ui.stage, ui.msg, div("dock", ui.chips, ui.acts));
  root.id = "g";
  document.body.append(root);
  scene(name === "crash" ? svg(`<rect width="200" height="140" fill="#211f2e"/>${stars}<path d="M0 140l34-26 30 26zM140 140l38-34 30 34z" fill="#36304a"/>`) : ART[name]);
  idle();
  send({ op: "g", a: "sync" });
}
function buttons(...list) {
  ui.acts.replaceChildren(...list.map(([text, fn, main, off]) => make("button", text, { onclick: fn, className: main ? "main" : "", disabled: !!off })));
}
function lock(v) { [...ui.chips.children].forEach((c) => (c.disabled = v)); }
function idle() {
  lock(false);
  if (cur === "crash") buttons(["إطلاق الصاروخ", () => play("crash"), true]);
  if (cur === "hilo") buttons(["وزّع الورق", () => play("hilo"), true]);
  if (cur === "coin") buttons(["ملك", () => play("coin", { pick: "h" }), true], ["كتابة", () => play("coin", { pick: "t" }), true]);
}
function result(text, won) { ui.msg.textContent = text; ui.stage.className = won ? "win" : "lose"; idle(); }

// ───── المؤثرات ─────
const calm = matchMedia("(prefers-reduced-motion:reduce)").matches;
const cv = make("canvas", "", { style: "position:fixed;inset:0;z-index:9;pointer-events:none" });
document.body.append(cv);
const cx = cv.getContext("2d"), parts = [], rnd = (a, b) => a + Math.random() * (b - a);
const FIRE = ["#fff3b0", "#b9a2ee", "#ff7a2f", "#ff3b6b"], GOLDS = ["#b9a2ee", "#f6f0e1", "#c66bff"];
function emit(x, y, n, colors, v, grav, life = 60, size = 5) {
  for (let i = 0; !calm && i < n && parts.length < 450; i++)
    parts.push({ x, y, vx: rnd(-v, v), vy: rnd(-v, v), g: grav, t: life, life, r: rnd(1, size), c: colors[i % colors.length] });
}
const ship = make("div", "", { style: "position:fixed;z-index:8;width:90px;height:90px;pointer-events:none;display:none" });
ship.innerHTML = svg(`<g transform="rotate(40)">${ROCKET}</g>`, "-45 -45 90 90");
document.body.append(ship);
let at = [0, 0];
(function tick(now) {
  if (cv.width !== innerWidth || cv.height !== innerHeight) { cv.width = innerWidth; cv.height = innerHeight; }
  cx.clearRect(0, 0, cv.width, cv.height);
  ship.style.display = fly && cur === "crash" ? "block" : "none";
  if (fly && cur === "crash") {
    const b = ui.stage.getBoundingClientRect(), p = Math.min(1, (now - fly) / 12000);
    at = [b.left + 45 + p * (b.width - 100) + rnd(-2, 2), b.bottom - 45 - p ** .7 * (b.height - 90) + rnd(-2, 2)];
    ship.style.left = at[0] - 45 + "px"; ship.style.top = at[1] - 45 + "px";
    emit(at[0] - 22, at[1] + 24, 4, FIRE, 1.6, .08, 32, 6);
  }
  for (let i = parts.length - 1; i >= 0; i--) {
    const q = parts[i];
    q.x += q.vx; q.y += q.vy; q.vy += q.g;
    if (--q.t <= 0) { parts.splice(i, 1); continue; }
    cx.globalAlpha = q.t / q.life; cx.fillStyle = q.c;
    cx.beginPath(); cx.arc(q.x, q.y, q.r, 0, 7); cx.fill();
  }
  requestAnimationFrame(tick);
})(0);
const anim = (node, frames, ms) => !calm && node?.animate(frames, { duration: ms, easing: "cubic-bezier(.2,.8,.2,1)" });
function gold(delay) {
  setTimeout(() => { const b = ui.stage.getBoundingClientRect(); emit(b.left + b.width / 2, b.top + b.height / 2, 200, GOLDS, 9, .2, 90, 7); }, delay);
}

function onGame(d) {
  if (!cur) return;
  ui.coins.textContent = d.coins.toLocaleString("en");
  if (d.e === "err") { fly = 0; ui.msg.textContent = d.msg; return; }
  if (cur === "crash") {
    if (d.e === "fly") {
      const start = performance.now();
      fly = start; lock(true); ui.stage.className = ""; ui.msg.textContent = "";
      buttons(["اسحب", () => play("cashout"), true]);
      clearInterval(timer);
      timer = setInterval(() => (ui.big.textContent = "×" + Math.exp(d.speed * (performance.now() - start) / 1000).toFixed(2)), 50);
    }
    if (d.e === "boom" || d.e === "cashed") { clearInterval(timer); fly = 0; }
    if (d.e === "boom") {
      ui.big.textContent = "×" + d.point.toFixed(2); emit(...at, 220, FIRE, 9, .12, 70, 9);
      anim(ui.stage, [0, -18, 16, -12, 8, 0].map((v) => ({ transform: `translateX(${v}px)` })), 550);
      result("الصاروخ انفجر", false);
    }
    if (d.e === "cashed") { ui.big.textContent = "×" + d.mult.toFixed(2); gold(0); result(`كسبت ${d.won}، وكان هينفجر عند ×${d.point.toFixed(2)}`, true); }
  }
  if (cur === "coin" && d.e === "coin") {
    lock(true); ui.stage.className = ""; ui.msg.textContent = "";
    show(coin(100, 72, 50, d.face));
    anim(ui.art.firstChild, [{ transform: "translateY(0) rotateX(0)" }, { transform: "translateY(-120px) rotateX(900deg)" }, { transform: "translateY(0) rotateX(1800deg)" }], 1100);
    ui.acts.querySelectorAll("button").forEach((b) => (b.disabled = true));
    setTimeout(() => { if (cur !== "coin") return; if (d.won) gold(0); result(d.won ? `كسبت ${d.won}` : "خسرت الجولة", d.won); }, 1100);
  }
  if (cur !== "hilo") return;
  if (d.card !== undefined) { show(card(100, 0, RANK[d.card])); anim(ui.art.firstChild, [{ transform: "rotateY(180deg) scale(.6)" }, { transform: "rotateY(0) scale(1)" }], 550); }
  if (d.e === "hilo") {
    lock(true); ui.stage.className = ""; ui.msg.textContent = `مكسبك ×${d.mult.toFixed(2)} (التعادل خسارة)`;
    buttons(["أعلى ▲", () => play("hi"), false, d.card === 12], ["أقل ▼", () => play("lo"), false, d.card === 0], ["اسحب", () => play("take"), true, d.mult <= 1]);
  }
  if (d.e === "lost") result("خسرت الجولة", false);
  if (d.e === "took") { gold(0); result(`كسبت ${d.won}`, true); }
}
