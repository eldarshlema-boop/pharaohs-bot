# واجهة الميزات الجديدة (للباك إند — dashboard.py)

كل ميزة بتستخدم نفس الأربع مسارات. لو `GET` رجّع `{"available": false}` أو فشل، اللوحة بتعرض «الميزة مش موصّلة» بدل ما تكسر.

`key` ∈ `welcome | logs | boosts | tempvoice | colors | voice247 | honeypot | backup`

## GET `/api/guild/{gid}/feature/{key}`
```json
{ "available": true, "enabled": true,
  "settings": { ... },
  "channels": [{"id":"1","name":"عام","type":"text"}],   // type: text | voice | stage | category
  "roles":    [{"id":"r1","name":"بوستر"}],
  "info":     [["الحالة","متصل","var(--green)"]],         // اختياري: كروت أرقام فوق
  "warn":     "البوت مالوش صلاحية Manage Channels" }      // اختياري
```
لو `channels` مش موجودة، اللوحة بتاخدها من `/api/guild/{gid}` (لازم تحتوي رومات صوتية وكاتيجوري للميزات اللي محتاجاها).

## POST `…/{key}/toggle`  ← `{"enabled": true}`  →  `{"enabled": true}`
## POST `…/{key}/save`    ← `{"settings": {...}}` →  `{"settings": {...}, "info": [...]}`
## POST `…/{key}/action`  ← `{"op": "test"}`      →  `{"message": "اتبعتت الرسالة"}`
الأخطاء: HTTP 4xx بـ `{"error": "<code>"}` — الأكواد المفهومة: `no_perm, channel, notfound, forbidden, invalid, limit, unavailable, busy`.

## الإعدادات (settings) لكل ميزة
| key | الحقول | actions |
|---|---|---|
| welcome | `channel, message, embed, dm, dm_message, delete_after, leave_on, leave_channel, leave_message` | `test` |
| logs | `channel, ignore_bots, ignored_channels[], routes{messages,members,server,voice}, events{message_delete,message_edit,message_bulk,member_join,member_leave,member_ban,member_nick,member_roles,member_timeout,channel_change,role_change,voice_join,voice_leave,voice_move}` | `test` |
| boosts | `channel, message, embed, reward_role, delete_after` | `test` |
| tempvoice | `creator, category, name, limit, delete_empty, owner_perms, required_role` | — |
| colors | `panel_channel, single, colors[{name,hex}]` (حد أقصى 25) | `publish` |
| voice247 | `channel, self_deaf, self_mute` | `rejoin` |
| honeypot | `channel, message, embed` | `publish` (أي رسالة في الروم = حذفها وطرد صاحبها؛ محتاج Kick Members + Manage Messages) |

المتغيرات في الرسايل: `{user}` منشن • `{username}` الاسم • `{server}` • `{count}` عدد الأعضاء • `{boosts}` • `{level}`.

## النسخ الاحتياطي (شاشة مخصوصة)
- `GET …/feature/backup` → `{"available":true,"items":[{"id","created"(epoch ثواني أو ISO),"note","channels","roles","by"}],"max":5,"auto":false}` (الأحدث الأول)
- `POST …/backup/create` ← `{"note": "..."}`
- `POST …/backup/delete` ← `{"id": "..."}`
- `POST …/backup/restore` ← `{"id": "..."}`
- `POST …/backup/save` ← `{"settings": {"auto": true}}`

## ملاحظات
- كل المسارات لازم تتحقق إن اليوزر له صلاحية على `gid` (زي باقي المسارات).
- الحفظ لازم يتحقق من إن الرومات/الرتب تخص السيرفر ده.

## السماح بالروابط في رومات التذاكر
اللوحة بتبعت `settings.automod.allow_links_tickets` (bool) ضمن `POST /api/guild/{gid}/mod/settings` (الأتوماود ← الاستثناءات).
لما تكون `true`: قاعدة `links` في الأتوماود تتخطى أي روم تذكرة (الرومات اللي البوت فاتحها من نظام التذاكر)، وقاعدة `invites` تفضل شغّالة.
لازم الباك إند يحفظ المفتاح ويرجّعه في `GET …/mod`، ويطبّقه في الـ cog.
لو لسه المستخدم مش شايف الروابط تتبعت فعليًا: اتأكد كمان إن رتبة العميل في روم التذكرة عندها صلاحية Embed Links و Attach Files.
