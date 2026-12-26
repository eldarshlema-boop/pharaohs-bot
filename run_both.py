"""بيشغّل البوتين من نفس الكود: كل توكن في عملية لوحده، بنفس قاعدة البيانات.

حطه في الفولدر اللي فيه .env وفولدر pharaohs، وشغّله: python run_both.py
في .env زوّد:  DISCORD_TOKEN2=توكن_البوت_التاني
اختياري:       DASHBOARD_PORT2=8081
البوتين بيستخدموا نفس قاعدة البيانات (نفس DB_PATH).
"""
import os
import subprocess
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

START = "import asyncio; from pharaohs.bot import main; asyncio.run(main())"


def main() -> int:
    token2 = os.getenv("DISCORD_TOKEN2", "").strip()
    if not token2:
        print("حط DISCORD_TOKEN2 في ملف .env الأول.")
        return 1

    port1 = os.getenv("DASHBOARD_PORT") or os.getenv("SERVER_PORT") or "8080"
    port2 = os.getenv("DASHBOARD_PORT2") or ("8081" if port1 != "8081" else "8082")
    first = dict(os.environ, DASHBOARD_PORT=port1, DASHBOARD_PEER_URL=f"http://127.0.0.1:{port2}")
    second = dict(os.environ, DISCORD_TOKEN=token2, DASHBOARD_PORT=port2,
                  DASHBOARD_HOST="127.0.0.1", DASHBOARD_PEER_URL="", DASHBOARD_SECURE_COOKIE="0")

    procs = [subprocess.Popen([sys.executable, "-c", START], cwd=ROOT, env=env) for env in (first, second)]
    try:
        while all(p.poll() is None for p in procs):   # لو واحد وقع بنقفل التاني عشان الاستضافة تعيد التشغيل
            time.sleep(2)
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()
        for p in procs:
            try:
                p.wait(20)
            except subprocess.TimeoutExpired:
                p.kill()
    return next((p.returncode for p in procs if p.returncode), 0)


if __name__ == "__main__":
    sys.exit(main())
