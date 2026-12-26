"""نسخة HTML من التذكرة (transcript): كل الرسايل بشكل مقروء، تتبعت للّوج وللعضو."""
from __future__ import annotations

import html
import re
from typing import Any

_URL = re.compile(r"(https?://[^\s<]+)")


def _fmt(text: str) -> str:
    t = html.escape(text or "")
    t = _URL.sub(r'<a href="\1" target="_blank" rel="noopener noreferrer">\1</a>', t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", t)
    return t.replace("\n", "<br>")


def build_transcript(guild_name: str, meta: dict[str, Any], messages: list[dict[str, Any]]) -> str:
    """meta: number, type, owner, claimed_by, opened, closed, reason.  messages: author, avatar, bot, time, content, attachments[(name,url)], embeds[str]."""
    rows = []
    for m in messages:
        atts = "".join(f'<div class="att">📎 <a href="{html.escape(u)}" target="_blank" rel="noopener noreferrer">{html.escape(n)}</a></div>' for n, u in m.get("attachments", []))
        embs = "".join(f'<div class="emb">{_fmt(e)}</div>' for e in m.get("embeds", []))
        bot = '<span class="tag">BOT</span>' if m.get("bot") else ""
        rows.append(
            f'<div class="msg"><img class="av" src="{html.escape(m.get("avatar", ""))}" alt="">'
            f'<div><div class="head"><b>{html.escape(m["author"])}</b>{bot}<span class="time">{html.escape(m["time"])}</span></div>'
            f'<div class="body">{_fmt(m.get("content", ""))}</div>{embs}{atts}</div></div>')
    info = "".join(f"<div><span>{html.escape(k)}</span><b>{html.escape(str(v))}</b></div>" for k, v in meta.items() if v not in (None, ""))
    return f"""<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>تذكرة #{html.escape(str(meta.get('رقم التذكرة', '')))} — {html.escape(guild_name)}</title><style>
body{{margin:0;background:#0f0e1d;color:#ece9fb;font:15px/1.6 "Segoe UI",Tahoma,sans-serif}}
.wrap{{max-width:860px;margin:0 auto;padding:28px 18px}}
h1{{margin:0 0 4px;color:#ffd54a;font-size:24px}}.sub{{color:#9a95c0;margin-bottom:18px}}
.info{{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px;margin-bottom:24px}}
.info div{{background:#1a1833;border:1px solid #2c2956;border-radius:12px;padding:10px 14px}}.info span{{display:block;color:#9a95c0;font-size:12px}}
.msg{{display:flex;gap:12px;padding:10px 12px;border-radius:12px}}.msg:hover{{background:#16142b}}
.av{{width:40px;height:40px;border-radius:50%;flex:none;background:#2c2956}}.head{{display:flex;gap:8px;align-items:center}}
.time{{color:#7b76a8;font-size:12px}}.tag{{background:#5865f2;color:#fff;border-radius:4px;font-size:10px;padding:1px 5px}}
.body{{word-break:break-word}}.att,.emb{{margin-top:6px;padding:8px 10px;background:#1a1833;border-right:3px solid #8b5cf6;border-radius:6px;font-size:14px}}
a{{color:#7dd3fc}}code{{background:#1f1d3b;padding:1px 5px;border-radius:5px}}
.foot{{margin-top:26px;text-align:center;color:#7b76a8;font-size:13px}}</style></head><body><div class="wrap">
<h1>🎫 نسخة التذكرة</h1><div class="sub">{html.escape(guild_name)} • {len(messages)} رسالة</div>
<div class="info">{info}</div>{''.join(rows) or '<p class="sub">مفيش رسايل.</p>'}
<div class="foot">اتولّدت تلقائيًا من بوت الفراعنة</div></div></body></html>"""
