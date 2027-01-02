const HUE = { r: "#e85d64", g: "#4fbb7f", b: "#4a8fe0", y: "#f2b23e", w: "#25212d" };
const SYM = { S: "⊘", R: "⇄", D: "+2", W: "✦", F: "+4" };
let table = null, cs = null, lastTop = "";
const act = (a, extra) => send({ op: "c", a, ...extra });
function face(code, color) {
  const [k, v] = code, t = SYM[v] || v, ink = HUE[color || k];
  const oval = k === "w" && !color
    ? `<clipPath id="o"><ellipse cx="40" cy="60" rx="27" ry="44" transform="rotate(28 40 60)"/></clipPath><g clip-path="url(#o)"><path fill="${HUE.r}" d="M0 0h40v60H0z"/><path fill="${HUE.b}" d="M40 0h40v60H40z"/><path fill="${HUE.y}" d="M0 60h40v60H0z"/><path fill="${HUE.g}" d="M40 60h40v60H40z"/></g>`
    : `<ellipse cx="40" cy="60" rx="27" ry="44" transform="rotate(28 40 60)" fill="#f6f0e1"/>`;
  const txt = (x, y, s, fill, a = "middle") => `<text x="${x}" y="${y}" text-anchor="${a}" font-size="${s}" font-weight="700" fill="${fill}" stroke="#25212d" stroke-width="${s / 9}" paint-order="stroke">${t}</text>`;
  return `<svg viewBox="0 0 80 120"><rect x="1" y="1" width="78" height="118" rx="10" fill="#f6f0e1"/><rect x="5" y="5" width="70" height="110" rx="7" fill="${ink}"/>${oval}${txt(40, 74, 40, k === "w" ? "#f6f0e1" : ink)}${txt(9, 21, 14, "#f6f0e1", "start")}${txt(71, 110, 14, "#f6f0e1", "end")}</svg>`;
}
const BACK = `<svg viewBox="0 0 80 120"><rect x="1" y="1" width="78" height="118" rx="10" fill="#f6f0e1"/><rect x="5" y="5" width="70" height="110" rx="7" fill="#8f74d6"/><ellipse cx="40" cy="60" rx="27" ry="44" transform="rotate(28 40 60)" fill="#25212d"/><image href="logo.png" x="20" y="40" width="40" height="40"/></svg>`;
document.head.append(make("style", `
#g.uno{max-width:none;display:grid;grid-template-columns:minmax(0,1fr) 260px;grid-template-rows:minmax(0,1fr);gap:12px;align-content:stretch}
#g.uno>*{max-width:none}.main2{display:flex;flex-direction:column;gap:10px;min-width:0;min-height:0}
.chat{display:flex;flex-direction:column;background:#27232f;border-radius:20px;padding:10px;min-height:0}.log{flex:1;overflow:auto;font-size:14px;text-align:right}.log b{color:#b9a2ee}.chat form{display:flex;gap:6px}.chat input{flex:1;min-width:0;font:inherit;background:#1b1822;color:#fff;border:1px solid #433c52;border-radius:12px;padding:8px}.chat button{margin:0}
.head{display:flex;align-items:center;justify-content:center;gap:16px}.head b{font-size:38px;color:#b9a2ee}.fan{display:flex;direction:ltr}.fan svg{width:44px;margin-left:-16px;animation:bob 3s ease-in-out infinite}.fan svg:nth-child(2){animation-delay:.3s}.fan svg:nth-child(3){animation-delay:.6s}.fan svg:nth-child(4){animation-delay:.9s}
.rules{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}.rule{background:#27232f;border-radius:18px;padding:10px;font-size:13px;color:#c9b3e8;border-top:3px solid #8f74d6}.rule b{display:block;font-size:17px;color:#fff}
.rule button{margin:3px;padding:4px 10px;font-size:13px;border-radius:20px;box-shadow:none}.rule button.on{background:#b9a2ee;color:#27232f;border-color:#b9a2ee}
.chairs{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}.chair{border:2px dashed #433c52;border-radius:18px;padding:8px 4px;min-height:96px;display:flex;flex-direction:column;align-items:center;justify-content:center;color:#8b72aa;font-size:13px}
.chair.full{border-style:solid;background:#332e3f;color:#fff;animation:drop .35s}.av{width:46px;height:46px;border-radius:50%;border:2px solid #b9a2ee;background:#433c52 center/cover;display:grid;place-content:center;font-size:20px;font-weight:700}
.seats{display:flex;gap:8px;justify-content:center;flex-wrap:wrap}.seat{display:flex;align-items:center;gap:6px;background:#27232f;border:2px solid #433c52;border-radius:30px;padding:3px 10px;font-size:13px}.seat .av{width:28px;height:28px;font-size:13px}.seat.on{border-color:#b9a2ee;box-shadow:0 0 18px #b9a2ee88}
.felt{flex:1;min-height:180px;border-radius:50%/36%;background:radial-gradient(#14705c,#08322c 75%);border:6px solid #433c52;display:flex;align-items:center;justify-content:center;gap:26px;position:relative;direction:ltr}
.felt>div svg,.pile svg{width:92px;filter:drop-shadow(0 8px 10px #0009)}.felt i{position:absolute;bottom:10%;width:90px;height:8px;border-radius:8px}
button.pile{all:unset;cursor:pointer}.drop{animation:drop .35s ease-out}@keyframes drop{from{transform:translateY(-60px) rotate(-20deg) scale(1.2);opacity:0}}
.hand{display:flex;direction:ltr;overflow-x:auto;padding:16px 6px 4px;min-height:140px;flex-shrink:0}.hand>:first-child{margin-left:auto}.hand>:last-child{margin-right:auto}
.hand button{all:unset;flex:0 0 72px;margin-right:-16px;transition:transform .15s;filter:brightness(.55)}.hand button svg{width:78px;display:block}.hand button.ok{filter:none;cursor:pointer;transform:translateY(-12px)}
.mate{display:flex;justify-content:center;gap:2px;direction:ltr;flex-wrap:wrap}.mate svg{width:28px}
.pick{position:fixed;inset:0;z-index:8;background:#000a;display:flex;flex-wrap:wrap;align-content:center;justify-content:center;gap:12px}.pick button{width:110px;height:110px;border-radius:24px}
@media(max-width:640px){#g.uno{grid-template-columns:1fr;grid-template-rows:auto 200px}.rules{grid-template-columns:1fr}.chairs{grid-template-columns:repeat(2,1fr)}}`));
let main2, logBox, chatCount = -1;
function openCards() {
  const root = div("uno"); root.id = "g"; table = root; lastTop = "";
  main2 = div("main2", make("p", "بنفتح الترابيزة…"), make("button", "رجوع", { onclick: closeCards }));
  logBox = div("log");
  const input = make("input", "", { placeholder: "اكتب… بيتبعت للروم", maxLength: 200 });
  const form = make("form", "", { onsubmit: (e) => { e.preventDefault(); if (input.value.trim()) act("chat", { text: input.value }); input.value = ""; } });
  form.append(input, make("button", "ابعت"));
  const chat = div("chat", make("b", "شات الروم"), logBox, form);
  const toggle = make("button", "💬", { className: "chatbtn", title: "الشات", onclick: () => { chat.classList.toggle("open"); toggle.classList.remove("new"); } });
  root.append(main2, chat, toggle);
  chatCount = -1;
  document.body.append(root);
  clearInterval(cs); cs = setInterval(() => { const el = document.getElementById("tl"); if (el && el.dataset.t > 0) el.textContent = `⏳ ${--el.dataset.t}`; }, 1000);
  act("sync");
}
function closeCards() { act("leave"); clearInterval(cs); table.remove(); table = null; }
function picker(items) {
  const p = div("pick", ...items.map(([text, style, fn]) => make("button", text, { style, onclick: () => { p.remove(); fn(); } })));
  p.onclick = (e) => e.target === p && p.remove();
  table.append(p);
}
function choose(i, code, s) {
  if (code[0] === "w") return picker(["r", "g", "b", "y"].map((c) => ["", "background:" + HUE[c], () => act("play", { i, color: c })]));
  if (s.opts.seven && code[1] === "7" && s.hand.length > 1) return picker(s.others.map((n, target) => [n, "", () => act("play", { i, target })]));
  act("play", { i });
}
const avatar = (p) => { const a = make("span", p.img ? "" : p.name[0], { className: "av" }); if (p.img) a.style.backgroundImage = `url(${p.img})`; return a; };
function onCards(s) {
  if (!table) return;
  logBox.replaceChildren(...s.chat.map(([n, t]) => { const p = make("p", " " + t); p.prepend(make("b", n + ":")); return p; }));
  logBox.scrollTop = logBox.scrollHeight;
  const key = JSON.stringify(s.chat.at(-1) ?? "");
  if (chatCount !== -1 && chatCount !== key) table.querySelector(".chat:not(.open) ~ .chatbtn")?.classList.add("new");
  chatCount = key;
  const btn = (text, a, main, off) => make("button", text, { className: main ? "main" : "", disabled: !!off, onclick: () => act(a) });
  const clock = make("span", s.phase === "play" ? `⏳ ${s.time}` : "", { id: "tl", className: "bal" });
  clock.dataset.t = s.time;
  const fan = div("fan"); fan.innerHTML = face("r7") + face("yS") + face("gR") + face("wF");
  const out = [div("bar2", make("button", "رجوع", { onclick: closeCards }), div("head", make("b", "ورق الألوان"), fan), clock)];
  const msg = make("div", s.msg, { className: "msg" }), acts = div("acts");
  if (s.phase === "play") {
    const felt = div("felt" + (s.dir < 0 ? " rev" : "")), draw = make("button", "", { className: "pile", title: "اسحب ورقة", onclick: () => s.mine && !s.drawn && act("draw") });
    draw.innerHTML = BACK;
    const top = div(s.top !== lastTop ? "drop" : "top"); lastTop = s.top;
    top.innerHTML = face(s.top, s.color);
    const ring = div("ring"); ring.style.borderColor = HUE[s.color];
    felt.append(ring, draw, top);
    const hand = div("hand", ...s.hand.map((c, i) => {
      const ok = s.can.includes(i), b = make("button", "", { className: ok ? "ok" : "", disabled: !ok, onclick: () => choose(i, c, s) });
      b.style.setProperty("--a", (i - (s.hand.length - 1) / 2) * Math.min(5, 36 / s.hand.length) + "deg");
      b.innerHTML = face(c);
      return b;
    }));
    const foes = div("foes", ...s.players.filter((p) => !p.me).map((p) => {
      const backs = div("backs"); backs.innerHTML = BACK.repeat(Math.min(p.n, 7));
      return div("foe" + (p.turn ? " on" : ""), avatar(p), make("span", p.name), div("count", backs, make("b", p.n)));
    }));
    const mate = div("mate"); mate.innerHTML = s.mate.map((c) => face(c)).join("");
    if (s.mine) acts.append(s.pend ? btn(`اسحب ${s.pend}`, "draw") : s.drawn ? btn("عدّي الدور", "pass") : btn("اسحب ورقة", "draw"));
    if (s.challenge) acts.append(btn("تحدّاه", "challenge"));
    if (s.catch) acts.append(btn("امسكه", "catch", true));
    const last = make("button", "آخر ورقة!", { className: "last", disabled: !s.call, onclick: () => act("call") });
    msg.textContent = s.mine ? "دورك — " + s.msg : s.msg;
    out.push(foes, msg, felt, mate, hand, div("foot", acts, last));
  } else {
    const opt = (label, k, v) => make("button", label, { className: (v ? s.opts[k] === v : s.opts[k]) ? "on" : "", disabled: !s.host, onclick: () => act("opt", { k, v }) });
    const rule = (title, ...kids) => div("rule", make("b", title), ...kids);
    out.push(div("rules",
      rule("طابق", make("span", "نفس اللون أو الرقم أو الرمز، والجوكر على أي ورقة. معندكش؟ اسحب.")),
      rule("آخر ورقة!", make("span", "اعلن وإنت عندك ورقتين. نسيت؟ أي حد يمسكك. شاكك في +4؟ تحدّاه.")),
      rule("قوانين الترابيزة", ...[10, 15, 20, 30].map((t) => opt(`${t}ث`, "time", t)), opt("تكديس +2/+4", "stack"), opt("7 تبدّل و0 تلف", "seven"), opt("فرق", "teams"))),
      div("chairs", ...Array.from({ length: 8 }, (_, i) => {
        const p = s.players[i];
        return p ? div("chair full", avatar(p), make("span", p.name), make("small", i ? "✓ جاهز" : "👑 صاحب الترابيزة"))
          : make("button", "＋ كرسي فاضي", { className: "chair", disabled: s.seated, onclick: () => act("join") });
      })), msg);
    if (s.host) acts.append(btn(s.players.length < 2 ? "محتاجين لاعبين" : "ابدأ الماتش", "start", true, s.players.length < 2), btn("إلغاء", "cancel"));
    else acts.append(s.seated ? btn("قوم", "leave") : btn("اقعد", "join", true));
    acts.append(make("button", "ادعُ صحابك", { onclick: () => window.hallSdk?.commands.openInviteDialog().catch(() => {}) }));
    out.push(acts);
  }
  main2.replaceChildren(...out);
}
document.head.append(make("style", ".bal:empty{visibility:hidden}button.chair:disabled{opacity:.7}.chair{border-color:#433c52!important}.chair.full{border-color:#8f74d6!important}"));
document.head.append(make("style", `
#g.uno{display:block;padding:12px;overflow:hidden}#g.uno .main2{height:100%;max-width:1000px;margin:auto;overflow:auto}
.head b{font-size:22px;color:#ece7f2}.fan{display:none}.bal{background:#332e3f;color:#ece7f2}
.chat{position:fixed;top:0;bottom:0;left:0;width:min(280px,85vw)!important;z-index:7;display:none;border-radius:0 20px 20px 0}.chat.open{display:flex}
.chatbtn{position:fixed;left:12px;top:64px;z-index:8;width:46px!important;margin:0;padding:8px}.chat.open~.chatbtn{left:min(292px,calc(85vw + 8px))}.chatbtn.new{border-color:#e85d64}
.foes{display:flex;justify-content:center;gap:18px;flex-wrap:wrap}.foe{display:flex;flex-direction:column;align-items:center;gap:4px;font-size:13px;opacity:.65}.foe.on{opacity:1}.foe.on .av{outline:3px solid #b9a2ee;outline-offset:3px}
.count{display:flex;align-items:center;gap:6px;direction:ltr}.backs{display:flex;padding-left:12px}.backs svg{width:20px;margin-left:-12px}
.av{border-color:#f6f0e1}
.felt{background:none;border:0;border-radius:0;min-height:190px}
.ring{position:absolute;width:250px;height:250px;border-radius:50%;border:6px dashed;opacity:.35;animation:spin 30s linear infinite}.rev .ring{animation-direction:reverse}@keyframes spin{to{transform:rotate(360deg)}}
.felt>div:not(.ring),.pile{position:relative}.felt svg{filter:none}.pile svg{box-shadow:5px 5px 0 #6a57a0;border-radius:12px}
.hand{min-height:160px;padding:24px 10px 0}.hand button{transform:rotate(var(--a));transform-origin:50% 130%;filter:brightness(.6)}.hand button.ok{transform:translateY(-14px) rotate(var(--a))}.hand button.ok:hover,.hand button.ok:focus-visible{transform:translateY(-24px) rotate(var(--a))}
.foot{display:flex;align-items:center;gap:12px}.foot .acts{flex:1;margin:0}.foot .last{flex:0 0 86px;height:86px;border-radius:50%;margin:0;padding:6px;font-weight:700}.foot .last:enabled{background:#b9a2ee;color:#1b1822}
.rule{border-top:0}.chair{border-width:1px}
@media(prefers-reduced-motion:reduce){.ring,.drop,.chair.full{animation:none}}`));
