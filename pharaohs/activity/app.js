const m = document.getElementById("m");
const el = (tag, text, props) => Object.assign(document.createElement(tag), { textContent: text ?? "" }, props);
const box = (cls, ...kids) => { const d = el("div", "", { className: cls }); d.append(...kids); return d; };
let ws, game = "hall", state;
const send = (o) => ws.send(JSON.stringify(o));

function draw() {
  const s = state;
  if (!s) return;
  const hall = game === "hall";
  if (hall) return m.replaceChildren(...lobby(s));
  const out = [el("h1", hall ? "صالة الفراعنة" : "المقبرة")];
  const chips = () => box("", ...s.players.map((p) => el("span", p.name, { className: "chip" })));
  if (s.phase !== "play") out.unshift(el("img", "", { src: "logo.png", className: "logo", alt: "" }));
  if (s.phase !== "play") {
    if (s.msg) out.push(box("box", el("h2", s.msg)));
    out.push(box("box", el("p", "كل واحد عنده رموز يدوسها، وعنده خطوات تخص غيره. قولوها في الفويس بالترتيب. من 4 لاعبين بيظهر «ملعون» عايزكم تتدفنوا."),
      chips()));
    out.push(el("button", "رجوع للصالة", { onclick: () => { game = "hall"; draw(); } }));
    out.push(s.host === s.me ? el("button", "ابدأ", { onclick: () => send({ op: "start" }) }) : el("p", "مستنيين صاحب الأوضة يبدأ…"));
  } else {
    const sand = el("div", "", { className: "sand" });
    sand.style.width = Math.min(100, s.time / 1.5) + "%";
    const bar = box("bar", sand);
    out.push(el("p", `الأوضة ${s.level}/${s.levels} • القفل ${s.step + 1}/${s.total} • ⏳ ${s.time}ث`), bar, el("p", s.msg));
    if (s.cursed) out.push(box("box curse", el("b", "انت الملعون 😈 ضيّع وقتهم من غير ما تتكشف"), el("p", "الترتيب: " + s.order.join(" "))));
    out.push(box("box", el("b", "خطوات معاك (قولها):"), ...s.clues.map(([n, g]) => el("p", `القفل ${n} ← ${g}`))));
    out.push(box("", ...(s.mine.length ? s.mine.map((g) => el("button", g, { className: "g", onclick: () => send({ op: "press", s: g }) })) : [el("p", "بتتفرج المرة دي")])));
    if (s.court) out.push(box("box", el("p", "⚖ محكمة واحدة: لو الأغلبية اتهمت حد"), ...s.players.filter((p) => p.id !== s.me).map((p) => el("button", "اتهم " + p.name, { onclick: () => send({ op: "vote", t: p.id }) }))));
  }
  m.replaceChildren(...out);
}

(async () => {
  const { id } = await (await fetch("config")).json();
  const sdk = new window.DiscordSDK(id);
  await sdk.ready();
  window.hallSdk = sdk;
  const { code } = await sdk.commands.authorize({ client_id: id, response_type: "code", prompt: "none", scope: ["identify"] });
  const r = await (await fetch("token", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code }) })).json();
  if (!r.session) throw new Error(r.error || "فشل الدخول");
  await sdk.commands.authenticate({ access_token: r.access_token });
  const open = () => {
    ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}${location.pathname.replace(/[^/]*$/, "")}ws?s=${r.session}&i=${sdk.instanceId}`);
    ws.onmessage = (e) => { const d = JSON.parse(e.data); if (d.c) return onCards(d.c); if (d.g) return onGame(d.g); if (d.hello) game = d.hello; else state = d; draw(); };
    ws.onclose = () => setTimeout(open, 2000);
  };
  open();
})().catch((e) => { m.textContent = "المقبرة مقفولة: " + e.message; });
