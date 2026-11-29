# -*- coding: utf-8 -*-
"""ابزار راه‌اندازی روبیکا. MODE=me (بررسی توکن) | updates (فهرست شناسه‌ی چت‌هایی که ربات دیده) | test (ارسال پیام آزمایشی به CHAT_ID).
توکن هرگز چاپ نمی‌شود."""
import os, sys, requests

TOKEN = os.environ.get("RUBIKA_BOT_TOKEN", "").strip()
MODE = os.environ.get("MODE", "me").strip().lower()
CHAT = os.environ.get("CHAT_ID", "").strip()
if not TOKEN:
    sys.exit("Secret با نام RUBIKA_BOT_TOKEN ساخته نشده است.")


def call(method, payload=None):
    r = requests.post("https://botapi.rubika.ir/v3/%s/%s" % (TOKEN, method), json=payload or {}, timeout=60)
    try:
        j = r.json()
    except Exception:
        j = {}
    print("%s: HTTP %s status=%s" % (method, r.status_code, j.get("status") if isinstance(j, dict) else "?"))
    if r.status_code != 200 or str(j.get("status", "")).upper() != "OK":
        print("  ", r.text[:300])
        return None
    return j.get("data") or {}


if MODE == "me":
    d = call("getMe")
    if d is not None:
        bot = d.get("bot", {})
        print("ربات:", bot.get("bot_title") or bot.get("title"), "| @%s" % bot.get("username"), "| شناسه:", bot.get("bot_id"))
elif MODE == "updates":
    d = call("getUpdates", {"limit": 100})
    seen = {}
    for u in (d or {}).get("updates", []):
        cid = u.get("chat_id") or (u.get("new_message") or {}).get("chat_id")
        if cid and cid not in seen:
            seen[cid] = u.get("type", "")
    if not seen:
        print("هنوز آپدیتی نیست. در کانال (یا گروه) که ربات در آن مدیر است یک پیام بفرستید و دوباره اجرا کنید.")
    for cid, t in seen.items():
        info = call("getChat", {"chat_id": cid}) or {}
        chat = info.get("chat", {})
        print("chat_id=%s | نوع=%s | عنوان=%s" % (cid, chat.get("chat_type"), chat.get("title") or chat.get("first_name")))
elif MODE == "test":
    if not CHAT:
        sys.exit("ورودی chat_id را پر کنید.")
    call("sendMessage", {"chat_id": CHAT, "text": "✅ تست اتصال ربات روبیکا از سیستم مقاله‌ی خودکار"})
else:
    sys.exit("MODE باید me یا updates یا test باشد.")
