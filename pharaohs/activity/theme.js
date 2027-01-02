// طبقة تصميم الأركيد: رسومات وستايل وأصوات
(() => {
const S = (w, h, body) => `<svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="xMidYMid slice">${body}</svg>`;
const bg = (w, h, a, b) => { const id = "g" + a.slice(1) + w; return `<defs><radialGradient id="${id}" cx=".5" cy=".35" r=".8"><stop stop-color="${a}"/><stop offset="1" stop-color="${b}"/></radialGradient></defs><rect width="${w}" height="${h}" fill="url(#${id})"/>`; };
const floor = (w, h) => `<g stroke="#b9a2ee" opacity=".22" fill="none"><path d="M0 ${h - 34}H${w}M0 ${h - 22}H${w}M0 ${h - 6}H${w}"/>${Array.from({ length: 13 }, (_, i) => `<path d="M${w / 2 + (i - 6) * w / 30} ${h - 34}L${w / 2 + (i - 6) * w / 8} ${h}"/>`).join("")}</g>`;
const dots = (w) => [[.08, 20], [.2, 52], [.36, 16], [.66, 30], [.8, 12], [.93, 56]].map(([x, y], i) => `<circle class="tw" style="animation-delay:${i / 3}s" cx="${x * w}" cy="${y}" r="1.8" fill="#f6f0e1"/>`).join("");
const pc = (x, a, fill, t) => `<g transform="translate(${x} 78) rotate(${a})"><rect x="-27" y="-40" width="54" height="80" rx="8" fill="#f6f0e1"/><rect x="-23" y="-36" width="46" height="72" rx="6" fill="${fill}"/><ellipse rx="16" ry="28" transform="rotate(28)" fill="#f6f0e1"/><text y="10" text-anchor="middle" font-size="28" font-weight="700" fill="#25212d">${t}</text></g>`;
const chip = (x, y, c) => `<g transform="translate(${x} ${y})"><circle r="15" fill="${c}"/><circle r="11" fill="none" stroke="#f6f0e1" stroke-width="4" stroke-dasharray="5 6"/></g>`;

ART.crash = S(200, 140, `${bg(200, 140, "#3a2f66", "#17142a")}${dots(200)}<path d="M8 128Q95 118 138 58" stroke="#f29a72" stroke-width="7" fill="none" stroke-linecap="round" opacity=".7"/><circle cx="38" cy="38" r="17" fill="#7c6bb5"/><ellipse cx="38" cy="38" rx="30" ry="7" fill="none" stroke="#b9a2ee" stroke-width="2" transform="rotate(-18 38 38)"/><g class="bob"><g transform="translate(146 50) rotate(38) scale(1.15)">${ROCKET}</g></g>`);
ART.coin = S(200, 140, `${bg(200, 140, "#5a3559", "#1d1522")}${dots(200)}${floor(200, 140)}<g class="bob">${coin(76, 70, 38, "h")}</g>${coin(140, 52, 25, "t")}`);
ART.hilo = S(200, 140, `${bg(200, 140, "#23564f", "#121f20")}${pc(62, -14, "#4a8fe0", "K")}${pc(138, 14, "#8f74d6", "?")}${pc(100, 0, "#e85d64", "A")}`);
ART.cards = S(600, 180, `${bg(600, 180, "#3d2f5e", "#191624")}${dots(600)}${floor(600, 180)}<g transform="translate(200 12)">${pc(20, -24, "#e85d64", "7")}${pc(60, -12, "#f2b23e", "2")}${pc(100, 0, "#4fbb7f", "+2")}${pc(140, 12, "#4a8fe0", "5")}${pc(180, 24, "#25212d", "★")}</g>${chip(90, 120, "#8f74d6")}${chip(116, 138, "#4fbb7f")}${chip(500, 112, "#e85d64")}`);
ART.tomb = S(600, 180, `${bg(600, 180, "#33406a", "#151725")}${dots(600)}<circle cx="110" cy="50" r="26" fill="#f6f0e1"/><circle cx="123" cy="42" r="24" fill="#2b3459"/>${floor(600, 180)}<path d="M246 148V76a54 54 0 0 1 108 0v72z" fill="#433c52"/><path class="pulse" d="M262 148V78a38 38 0 0 1 76 0v70z" fill="#b9a2ee"/><circle cx="300" cy="88" r="12" fill="#25212d"/><path d="M294 94h12l5 28h-22z" fill="#25212d"/>`);

// أصوات مولّدة من غير ملفات
let ac, mute = false;
try { mute = localStorage.getItem("mute") === "1"; } catch {}
function tone(notes, type = "triangle") {
  if (mute) return;
  try {
    ac ||= new AudioContext(); ac.resume();
    notes.forEach((f, i) => { const o = ac.createOscillator(), g = ac.createGain(), t = ac.currentTime + i * .08;
      o.type = type; o.frequency.value = f; g.gain.setValueAtTime(.05, t); g.gain.exponentialRampToValueAtTime(.001, t + .14);
      o.connect(g).connect(ac.destination); o.start(t); o.stop(t + .15); });
  } catch {}
}
addEventListener("pointerdown", (e) => e.target.closest("button:not(:disabled)") && tone([420]), true);
const oldResult = result;
result = (text, won) => { tone(won ? [523, 659, 784, 1047] : [220, 165], won ? "triangle" : "sawtooth"); oldResult(text, won); };

lobby = (s) => {
  const snd = make("button", mute ? "🔇" : "🔊", { className: "snd", title: "الصوت", onclick: () => { mute = !mute; try { localStorage.setItem("mute", mute ? "1" : "0"); } catch {} snd.textContent = mute ? "🔇" : "🔊"; } });
  return [div("marquee", make("img", "", { src: "logo.png", alt: "" }), div("", make("h1", "الأركيد"), make("small", `في الصالة: ${s.players.length}`)), snd),
    div("grid",
      poster("hero", "cards", "ورق الألوان", "من 2 لـ 8 لاعبين", openCards),
      poster("hero", "tomb", "المقبرة", "تعاون وخيانة لحد 8 لاعبين", () => { game = "tomb"; draw(); }),
      ...Object.entries(GAMES).map(([k, [t, d]]) => poster(k === "coin" ? "last" : "", k, t, d, () => openGame(k))))];
};

document.head.append(make("style", `
:root{--ink:#16141f;--panel:#221f2e;--line:#3d374f;--lav:#b9a2ee;--pearl:#f6f0e1}
body{background-color:var(--ink)}
.marquee{display:flex;align-items:center;gap:14px;text-align:right;padding:16px 20px;margin-bottom:16px;border-radius:22px;background:var(--panel);border:1px solid var(--line);position:relative}
.marquee::before,.marquee::after{content:"";position:absolute;inset-inline:22px;height:6px;background:radial-gradient(circle,var(--pearl) 2.5px,transparent 3px) 0/22px 6px;animation:bulbs 1.6s steps(2) infinite}
.marquee::before{top:4px}.marquee::after{bottom:4px}@keyframes bulbs{to{background-position:22px 0}}
.marquee img{width:50px;height:50px}.marquee h1{font-size:34px;line-height:1.2}.marquee small{color:#aaa0bd}.marquee .snd{margin-inline-start:auto}
.grid{gap:14px}
button.poster{background:var(--panel);border:1px solid var(--line);border-radius:22px;padding:7px}
button.poster:hover{border-color:var(--lav);box-shadow:0 14px 30px #0006}
.poster svg{border-radius:16px}.hero svg{height:190px}.poster .cap{padding:10px 8px 5px}.poster b,.hero b{color:var(--pearl);font-size:21px}.poster small{color:#aaa0bd}
#g{background:var(--ink)}
.bar2,.dock{background:var(--panel);border:1px solid var(--line);border-radius:22px;padding:10px}
#st{border:8px solid var(--panel);outline:1px solid var(--line);border-radius:28px;box-shadow:inset 0 0 40px #0008;background:#17142a}
.bal{background:var(--pearl);color:#25212d;font-variant-numeric:tabular-nums}
.chips button{border-radius:30px;border:3px dashed #6a5e8c}.chips button.on{border-color:var(--pearl);background:#8f74d6}
.acts button{background:#433c65;box-shadow:0 6px 0 #25213a;border-radius:18px}.acts button.main{background:var(--lav);box-shadow:0 6px 0 #6a57a0}
.acts button:active:not(:disabled){transform:translateY(5px);box-shadow:0 1px 0 #25213a}
.g{background:#433c65;border:0;border-radius:50%;box-shadow:0 8px 0 #25213a}.g:hover{background:#524a7a}.g:active{transform:translateY(6px);box-shadow:0 2px 0 #25213a}
.box,.rule,.chair{background:var(--panel)}.box{border-radius:22px;padding:16px}.bar{height:14px;background:var(--panel);border:1px solid var(--line)}
@media(max-width:560px){.hero svg{height:140px}.marquee h1{font-size:27px}}
@media(prefers-reduced-motion:reduce){.marquee::before,.marquee::after{animation:none}}`));
})();
