"""إعدادات تضمين الفيديوهات (تيك توك، إنستجرام، X، فيسبوك، ريديت، شورتس...).

كل القيم ليها متغير بيئة (.env) اختياري، والباقي ثوابت تعدّلها هنا.
"""
from __future__ import annotations

import os
import re


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default


def _bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw not in ("0", "false", "no", "off")


VIDEO_EMBED_ENABLED = _bool_env("VIDEO_EMBED_ENABLED", True)       # False = الميزة كلها متقفلة
VIDEO_MAX_MB = max(1, _int_env("VIDEO_MAX_MB", 10))                # أقصى حجم فيديو يترفع (لو السيرفر بوستات أكتر بنستخدم حدّه)
VIDEO_MAX_DURATION = _int_env("VIDEO_MAX_DURATION", 900)           # أطول فيديو بيتحمّل (ثواني)؛ الأطول بيظهر ككارت من غير فيديو
VIDEO_TIMEOUT = _int_env("VIDEO_TIMEOUT", 60)                      # أقصى وقت للتحميل بـ yt-dlp (ثواني)؛ بعده الفيديو بيتلغي وبيتحط ❌
VIDEO_FAST_TIMEOUT = _int_env("VIDEO_FAST_TIMEOUT", 15)            # أقصى وقت لكل مسار سريع (تيك توك المباشر / tikwm) قبل ما ننتقل للي بعده
VIDEO_TIKTOK_NATIVE = _bool_env("VIDEO_TIKTOK_NATIVE", True)       # تيك توك: قراءة الصفحة مباشرة (الأسرع)
VIDEO_TIKWM = _bool_env("VIDEO_TIKWM", True)                       # تيك توك: احتياطي عن طريق API tikwm.com المجاني (خدمة خارجية)
VIDEO_PARALLEL = max(1, _int_env("VIDEO_PARALLEL", 2))             # كام فيديو يتحمّلوا في نفس الوقت
VIDEO_USER_COOLDOWN = _int_env("VIDEO_USER_COOLDOWN", 6)           # ثواني بين لينكات نفس العضو
VIDEO_MAX_LINKS = _int_env("VIDEO_MAX_LINKS", 2)                   # أقصى عدد لينكات يتعالجوا في الرسالة الواحدة
VIDEO_SUPPRESS_ORIGINAL = _bool_env("VIDEO_SUPPRESS_ORIGINAL", True)   # يشيل معاينة ديسكورد الأصلية للينك (لو عنده Manage Messages)
VIDEO_YOUTUBE_ALL = _bool_env("VIDEO_YOUTUBE_ALL", False)          # False = يوتيوب شورتس بس (ديسكورد بيعرض فيديوهات يوتيوب العادية كويس)
VIDEO_COOKIES_FILE = os.getenv("VIDEO_COOKIES_FILE", "").strip()   # (اختياري) ملف cookies.txt لإنستجرام/فيسبوك/X لو طلبوا تسجيل دخول
VIDEO_TRANSCRIBE_MODEL = os.getenv("VIDEO_TRANSCRIBE_MODEL", "whisper-1").strip()   # موديل تفريغ الصوت (لو الفيديو ملوش ترجمة جاهزة)
VIDEO_TRANSCRIBE_MAX_MB = 24                                       # أقصى حجم صوت يتبعت للتفريغ
VIDEO_VIEW_TIMEOUT = 3600                                          # الأزرار بتفضل شغالة كام ثانية بعد الرد
VIDEO_CAPTION_CHARS = 350                                          # أقصى طول للكابشن في الكارت

# منصات إضافية بأي اسم دومين: VIDEO_EXTRA_DOMAINS=kwai.com,likee.video (أي لينك منهم بيتجرّب)
VIDEO_EXTRA_DOMAINS = tuple(d.strip().lower() for d in re.split(r"[\s,;]+", os.getenv("VIDEO_EXTRA_DOMAINS", "")) if d.strip())

# (دومينات, الاسم, إيموجي, لون, regex للمسار أو None = أي مسار)
# بنفلتر بالمسار عشان مانحمّلش صفحات مش فيديو (بروفايل، الصفحة الرئيسية...)
VIDEO_SITES: tuple[tuple[tuple[str, ...], str, str, int, str | None], ...] = (
    (("tiktok.com",), "تيك توك", "🎵", 0x25F4EE, None),
    (("instagram.com", "instagr.am"), "إنستجرام", "📸", 0xE1306C, r"^/(?:[^/]+/)?(?:reels?|p|tv)/"),
    (("twitter.com", "x.com", "fxtwitter.com", "vxtwitter.com", "fixupx.com"), "X", "🐦", 0x1D9BF0, r"/status/\d+"),
    (("facebook.com", "fb.watch", "fb.com"), "فيسبوك", "📘", 0x1877F2, r"^/(?:reel|watch|share/[vr]|video\.php|videos|[^/]+/videos)|^/[A-Za-z0-9_-]+/?$"),
    (("reddit.com",), "ريديت", "👽", 0xFF4500, r"^/(?:(?:r|u|user)/[^/]+/)?(?:comments|s)/"),
    (("redd.it", "v.redd.it"), "ريديت", "👽", 0xFF4500, None),
    (("youtube.com", "youtu.be"), "يوتيوب", "▶️", 0xFF0000, None),   # المسار بيتفلتر في الكود (شورتس بس إلا لو VIDEO_YOUTUBE_ALL)
    (("clips.twitch.tv",), "تويتش", "🎮", 0x9146FF, None),
    (("twitch.tv",), "تويتش", "🎮", 0x9146FF, r"/clip/"),
    (("kick.com",), "كيك", "🟢", 0x53FC18, r"/clips?/"),
    (("snapchat.com",), "سناب شات", "👻", 0xFFFC00, r"/spotlight/|/story/|/t/"),
    (("threads.net", "threads.com"), "ثريدز", "🧵", 0x888888, r"/post/"),
    (("pinterest.com",), "بنترست", "📌", 0xE60023, r"/pin/"),
    (("pin.it", "dai.ly", "b23.tv"), "لينك قصير", "🔗", 0x9332E1, None),
    (("vimeo.com",), "فيميو", "🎬", 0x1AB7EA, r"^/(?:channels/[^/]+/)?\d+"),
    (("dailymotion.com",), "ديلي موشن", "📺", 0x0066DC, r"/video/"),
    (("streamable.com",), "ستريمبل", "📹", 0x0F90FA, r"^/[a-z0-9]+$"),
    (("bilibili.com",), "بيلي بيلي", "📺", 0x00A1D6, r"/video/"),
    (("medal.tv",), "ميدال", "🏅", 0xFFB300, r"/clips?/"),
)

VIDEO_DEFAULT_COLOR = 0x9332E1

# ───── اختصارات التشغيل/الإيقاف في الشات (لأونر البوت أو أدمن/Manage Server) — بتتطبّق على السيرفر اللي اتكتبت فيه ─────
VIDEO_ON_CMDS = ("^vn", "تشغيل الفيديو", "شغل الفيديو")        # تشغيل تضمين الفيديوهات
VIDEO_OFF_CMDS = ("^vs", "ايقاف الفيديو", "اقفل الفيديو")        # إيقاف تضمين الفيديوهات
VIDEO_ON_GIF = "media/video_on.gif"                              # الـ GIF اللي بيتبعت لما الميزة تتشغّل (مسار نسبي من فولدر المشروع)
VIDEO_OFF_GIF = "media/video_off.gif"                            # الـ GIF اللي بيتبعت لما الميزة تتوقّف
