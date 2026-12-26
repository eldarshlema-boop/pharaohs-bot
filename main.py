"""𓂀 بوت الفراعنة — نقطة التشغيل.   التشغيل:  python main.py

الكود كله في حزمة pharaohs/ (كل ميزة في ملف) — شوف README.md للخريطة.
"""
import asyncio

from pharaohs.logsetup import setup_logging

if __name__ == "__main__":
    setup_logging()
    from pharaohs.bot import main

    asyncio.run(main())
