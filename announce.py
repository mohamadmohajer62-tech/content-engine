import os, re, io, json, sys, time
import datetime as dt
import requests
import generate as g

STATE = "announced.json"
TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TG_CH = os.environ.get("TELEGRAM_CHANNEL_ID", "").strip()
BALE_TOKEN = os.environ.get("BALE_BOT_TOKEN", "").strip()
BALE_CH = os.environ.get("BALE_CHANNEL_ID", "").strip()
RUBIKA_TOKEN = os.environ.get("RUBIKA_BOT_TOKEN", "").strip()
RUBIKA_CH = os.environ.get("RUBIKA_CHANNEL_ID", "").strip()
RUBIKA_OWNER = os.environ.get("RUBIKA_OWNER_CHAT_ID", "").strip()     # اختیاری: چت شخصی شما برای حالت آزمایشی
EITAA_TOKEN = os.environ.get("EITAA_TOKEN", "").strip()
EITAA_CH = os.environ.get("EITAA_CHANNEL_ID", "").strip()
MAX_PER_RUN = 3
BRAND = "مجله رشد کسب‌وکار"
HANDLE = os.environ.get("CHANNEL_HANDLE", "@fcmo_mohajer").strip() or "@fcmo_mohajer"
SIG_NAME = "محمد مهاجر | استراتژیست رشد کسب‌وکار"
FOLLOW_GAP = int(os.environ.get("FOLLOW_GAP_MIN", "180") or 180) * 60      # فاصله‌ی پیام‌های پیاپی (دقیقه)
FOLLOW_MIN_GAP = int(os.environ.get("FOLLOW_MIN_GAP_MIN", "170") or 170) * 60   # حداقل فاصله بین دو پیام پیاپی، حتی اگر زمان‌بندی عقب افتاده باشد
TEST_FOLLOW_ID = os.environ.get("TEST_FOLLOW_ID", "").strip()               # آزمایش: فقط به چت شخصی شما
ASSESS_URL = getattr(g, "ASSESS_URL", "https://mohammadmohajer.ir/growth-assessment/")
CONSULT_URL = getattr(g, "CONSULT_URL", "https://mohammadmohajer.ir/request-a-consultation/")
PDF_BUTTONS = os.environ.get("PDF_BUTTONS", "0").strip() == "1"     # ۱ = سه کلید شیشه‌ای زیر پیام PDF مقاله (پیش‌فرض: بدون کلید)
BTN_ASSESS = "سنجش رایگان رشد کسب‌وکار"
BTN_CONSULT = "درخواست مشاوره"


def pdf_buttons(link, btn):
    """سه کلید شیشه‌ای پست PDF: مطالعه‌ی آنلاین (ردیف اول)، سنجش رشد و مشاوره (ردیف دوم)."""
    return [[{"text": btn, "url": link}],
            [{"text": BTN_ASSESS, "url": ASSESS_URL}, {"text": BTN_CONSULT, "url": CONSULT_URL}]]


STAGE_NAMES = {1: "پیام بلند محتوا", 2: "اقدامات امروز", 3: "نسخه‌ی PDF مقاله"}


def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def save_state(st):
    st["ids"] = st["ids"][-300:]
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)


def fetch_recent():
    r = g.wp("GET", g.WP + "/wp-json/wp/v2/posts", tries=4, auth=g.AUTH,
             params={"status": "publish", "per_page": 30, "orderby": "date", "order": "desc",
                     "context": "edit", "_fields": "id,link,title,excerpt,featured_media,tags,date_gmt"})
    if r.status_code != 200:
        sys.exit("دریافت مقاله‌ها ناموفق بود: %s" % r.status_code)
    out = []
    for p in r.json():
        t = p.get("title") or {}
        e = p.get("excerpt") or {}
        out.append({"id": p["id"], "link": p.get("link", ""),
                    "title": g.plain(t.get("raw") or t.get("rendered") or "", 300),
                    "excerpt": g.plain(e.get("raw") or e.get("rendered") or "", 2000),
                    "media": p.get("featured_media") or 0, "tags": p.get("tags") or [],
                    "date": p.get("date_gmt", "")})
    return out


def to_jpeg(raw):
    from PIL import Image
    im = Image.open(io.BytesIO(raw)).convert("RGB")
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=88)
    return buf.getvalue()


def cover_bytes(post_id, media_id):
    """خروجی: (بایت‌های JPEG یا None، آدرس تصویر برای ارسال مستقیم یا '')"""
    local = os.path.join("covers", "%s.jpg" % post_id)
    if os.path.exists(local):
        print("Cover from repo:", local)
        return open(local, "rb").read(), ""
    if not media_id:
        print("Cover: post has no featured image (featured_media=0).")
        return None, ""
    url = ""
    try:
        r = g.wp("GET", "%s/wp-json/wp/v2/media/%s" % (g.WP, media_id), tries=3, auth=g.AUTH, params={"_fields": "source_url"})
        print("Cover media lookup: HTTP", r.status_code)
        url = (r.json() or {}).get("source_url") or ""
    except Exception as e:
        print("Cover media lookup failed:", type(e).__name__)
    if not url:
        return None, ""
    try:
        resp = g.S.get(url, timeout=60)
        ctype = resp.headers.get("content-type", "")
        print("Cover download: HTTP %s | %s | %d bytes" % (resp.status_code, ctype, len(resp.content)))
        if resp.status_code == 200 and "image" in ctype:
            return to_jpeg(resp.content), url
    except Exception as e:
        print("Cover download failed:", type(e).__name__, str(e)[:100])
    return None, url


def tag_names(ids):
    if not ids:
        return []
    try:
        r = g.wp("GET", g.WP + "/wp-json/wp/v2/tags", tries=3, auth=g.AUTH,
                 params={"include": ",".join(str(i) for i in ids[:14]), "per_page": 20, "_fields": "name"})
        # برچسب‌های فنی step-1 تا step-17 هشتگ نشوند
        return [t["name"] for t in r.json() if not re.match(r"^(step-\d+|mm-posted)$", t["name"].strip())][:6]
    except Exception:
        return []


def short_excerpt(text, n=260):
    t = text.strip()
    if len(t) <= n:
        return t
    cut = t[:n]
    m = max(cut.rfind("."), cut.rfind("؟"), cut.rfind("!"))
    return cut[:m + 1] if m > 120 else cut.rsplit(" ", 1)[0] + "…"


def hashtags(names):
    tags = []
    for n in names[:4]:
        h = re.sub(r"[^\w\u200c]+", "_", n.strip()).strip("_")
        if h:
            tags.append("#" + h)
    return " ".join(tags)


def build_captions(p, names):
    tags = hashtags(names)
    sig_plain = "✍️ %s\n\n🆔️ %s" % (SIG_NAME, HANDLE)
    sig_html = "✍️ <b>%s</b>\n\n🆔️ %s" % (g.esc(SIG_NAME), g.esc(HANDLE))
    fixed = "%s\n\n\n\n🔗 مطالعه‌ی کامل مقاله:\n%s\n\n%s\n\n%s" % (p["title"], p["link"], tags, sig_plain)
    room = max(0, 960 - len(fixed))
    ex = short_excerpt(p["excerpt"], min(260, room)) if (p["excerpt"] and room > 60) else ""
    plain_cap = "%s\n\n%s\n\n🔗 مطالعه‌ی کامل مقاله:\n%s\n\n%s\n\n%s" % (p["title"], ex, p["link"], tags, sig_plain)
    html_cap = "<b>%s</b>\n\n%s\n\n🔗 مطالعه‌ی کامل مقاله:\n%s\n\n%s\n\n%s" % (
        g.esc(p["title"]), g.esc(ex), g.esc(p["link"]), g.esc(tags), sig_html)
    return plain_cap.strip(), html_cap.strip()


def hint(err):
    e = (err or "").lower()
    if "chat not found" in e:
        return "شناسه‌ی کانال اشتباه است یا ربات در کانال نیست (کانال عمومی: @نام_کاربری، کانال خصوصی: شناسه‌ی عددی)."
    if "not enough rights" in e or "have no rights" in e or "can't post" in e or "need administrator" in e:
        return "ربات مدیر کانال است ولی اجازه‌ی «ارسال پیام» ندارد."
    if "not a member" in e or "forbidden" in e or "kicked" in e:
        return "ربات باید مدیر (Administrator) همان کانال باشد."
    if "unauthorized" in e or "invalid token" in e or "401" in e:
        return "توکن ربات اشتباه است."
    if "parse entities" in e:
        return "قالب‌بندی کپشن مشکل دارد."
    return ""


def small_jpeg(jpg):
    """نسخه‌ی کوچک‌تر عکس برای وقتی که آپلود نسخه‌ی اصلی در سرور پیام‌رسان خطا می‌دهد."""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(jpg)).convert("RGB")
        im.thumbnail((1100, 1100))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=78, optimize=True)
        return buf.getvalue()
    except Exception as e:
        print("small_jpeg failed:", type(e).__name__)
        return None


def send_bot_api(name, base, token, chat, jpg, plain_cap, html_cap, link, photo_url="", button=True, btn_text="مطالعه‌ی مقاله"):
    """تلگرام و بله: عکس + کپشن + دکمه‌ی لینک. زنجیره‌ی جایگزین: آپلود عکس ← آپلود نسخه‌ی کوچک ← ارسال با آدرس عکس ← فقط متن.
    خروجی: (موفق؟، متن خطا یا توضیح)"""
    markup = json.dumps({"inline_keyboard": [[{"text": btn_text, "url": link}]]}) if button else None
    use_html = (name == "Telegram")
    cap = html_cap if use_html else plain_cap
    plans = []
    if jpg:
        plans.append(("sendPhoto", "upload", jpg))
        sm = small_jpeg(jpg)
        if sm and len(sm) < len(jpg):
            plans.append(("sendPhoto", "upload-small", sm))
    if photo_url:
        plans.append(("sendPhoto", "url", photo_url))
    plans.append(("sendMessage", "text", None))
    last_err, had_image = "", bool(jpg or photo_url)
    for method, kind, payload in plans:
        for with_markup in ((True, False) if markup else (False,)):
            d = {"chat_id": chat}
            files = None
            if with_markup:
                d["reply_markup"] = markup
            if method == "sendPhoto":
                d["caption"] = cap
                if kind == "url":
                    d["photo"] = payload
                else:
                    files = {"photo": ("cover.jpg", payload, "image/jpeg")}
            else:
                d["text"] = cap
            if use_html:
                d["parse_mode"] = "HTML"
            try:
                r = requests.post((base % token) + method, data=d, files=files, timeout=90)
            except Exception as e:
                last_err = type(e).__name__
                print("%s %s/%s error: %s" % (name, method, kind, last_err))
                continue
            print("%s %s/%s (markup=%s): %s %s" % (name, method, kind, with_markup, r.status_code, "" if r.status_code == 200 else r.text[:200]))
            if r.status_code == 200:
                return True, ("(بدون تصویر؛ آپلود عکس در %s خطا داد)" % name) if (kind == "text" and had_image) else ""
            last_err = r.text[:200]
        if kind.startswith("upload"):
            time.sleep(4)          # خطای ۵۰۰ آپلود معمولاً موقتی است؛ کمی صبر قبل از روش بعدی
    return False, last_err


def eitaa_call(token, method, data, files=None):
    """ایتایار: موفقیت یعنی ok=true در JSON (نه فقط کد ۲۰۰)."""
    try:
        r = requests.post("https://eitaayar.ir/api/%s/%s" % (token, method), data=data, files=files, timeout=120)
        try:
            j = r.json()
        except Exception:
            j = {}
        ok = bool(j.get("ok")) if isinstance(j, dict) else False
        print("Eitaa %s: HTTP %s ok=%s %s" % (method, r.status_code, ok, "" if ok else r.text[:200]))
        return ok, ("" if ok else r.text[:200])
    except Exception as e:
        print("Eitaa %s error: %s" % (method, type(e).__name__))
        return False, type(e).__name__


def rubika_call(token, method, payload, timeout=60):
    """روبیکا (botapi.rubika.ir/v3): موفقیت یعنی HTTP 200 و status=OK. اتصال ۱۲ ثانیه فرصت دارد و تا ۳ بار تکرار می‌شود
    (از بعضی سرورهای گیت‌هاب گاهی ConnectTimeout می‌دهد). خروجی: (ok، data یا متن خطا)."""
    last = ""
    for attempt in range(3):
        try:
            r = requests.post("https://botapi.rubika.ir/v3/%s/%s" % (token, method), json=payload, timeout=(12, timeout))
            try:
                j = r.json()
            except Exception:
                j = {}
            ok = r.status_code == 200 and isinstance(j, dict) and str(j.get("status", "OK")).upper() == "OK"
            print("Rubika %s: HTTP %s ok=%s %s" % (method, r.status_code, ok, "" if ok else r.text[:200]))
            return ok, (j.get("data") or {}) if ok else r.text[:200]
        except (requests.exceptions.ConnectTimeout, requests.exceptions.ConnectionError) as e:
            last = type(e).__name__
            print("Rubika %s connect error (try %d/3): %s" % (method, attempt + 1, last))
            time.sleep(4)
        except Exception as e:
            print("Rubika %s error: %s" % (method, type(e).__name__))
            return False, type(e).__name__
    return False, last


def send_rubika_text(token, chat, text):
    ok, d = rubika_call(token, "sendMessage", {"chat_id": chat, "text": text[:4000]})
    return ok, ("" if ok else str(d))


def send_rubika_file(token, chat, data, filename, mime, ftype, caption):
    """آپلود فایل در روبیکا: requestSendFile ← آپلود به upload_url ← sendFile. اگر شکست بخورد، فقط متن می‌فرستد."""
    last = ""
    for attempt in range(2):
        ok, d = rubika_call(token, "requestSendFile", {"type": ftype})
        url = d.get("upload_url") if ok and isinstance(d, dict) else ""
        if not url:
            last = str(d)
            time.sleep(3)
            continue
        try:
            r = requests.post(url, files={"file": (filename, data, mime)}, timeout=240)
            j = r.json() if r.status_code == 200 else {}
            fid = (j.get("data") or {}).get("file_id") if isinstance(j, dict) else None
            print("Rubika upload: HTTP %s file_id=%s" % (r.status_code, "yes" if fid else "no"))
        except Exception as e:
            print("Rubika upload error:", type(e).__name__)
            fid = None
        if fid:
            ok, d = rubika_call(token, "sendFile", {"chat_id": chat, "file_id": fid, "text": caption[:1000]})
            if ok:
                return True, ""
            last = str(d)
        time.sleep(3)
    ok, err = send_rubika_text(token, chat, caption)
    return ok, ("(بدون فایل؛ آپلود در روبیکا خطا داد)" if ok else (err or last))


def send_eitaa(token, chat, jpg, plain_cap, title):
    err = ""
    if jpg:
        for method in ("sendFile", "sendDocument"):
            ok, err = eitaa_call(token, method, {"chat_id": chat, "caption": plain_cap, "title": title[:60]},
                                 {"file": ("cover.jpg", jpg, "image/jpeg")})
            if ok:
                return True, ""
    ok, err2 = eitaa_call(token, "sendMessage", {"chat_id": chat, "text": plain_cap, "title": title[:60]})
    return ok, ("" if ok else (err2 or err))


# ---------------------------------------------------------------- پیام‌های پیاپی بعد از معرفی مقاله
def post_full(post_id):
    r = g.wp("GET", "%s/wp-json/wp/v2/posts/%s" % (g.WP, post_id), tries=3, auth=g.AUTH, timeout=90,
             params={"context": "edit", "_fields": "id,link,title,content"})
    if r.status_code != 200:
        return None
    j = r.json()
    t, c = j.get("title") or {}, j.get("content") or {}
    html = c.get("raw") or c.get("rendered") or ""
    return {"id": post_id, "link": j.get("link", ""), "html": html,
            "title": g.plain(t.get("raw") or t.get("rendered") or "", 300), "text": g.plain(html, 7000)}


def ask_json(prompt, max_tokens=900):
    try:
        out = g.ask(prompt + "\n\nفقط یک JSON معتبر بده؛ بدون توضیح و بدون بک‌تیک.", max_tokens,
                    "You write Persian channel posts for a business-growth strategist. Reply with strict JSON only.", min_len=10)
    except SystemExit:
        return None
    m = re.search(r"\{.*\}", out, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\u2190-\u21FF\u2300-\u23FF\u2460-\u27BF\u2900-\u297F\u2B00-\u2BFF\uFE0E\uFE0F\u200d]")
POINT_EMOJIS = ["🔹", "📌", "💡", "🎯", "🧭"]


def strip_emoji(t):
    """همه‌ی ایموجی‌ها از متن حذف می‌شود؛ ایموجی فقط توسط کد و فقط اول پاراگراف نکته‌ها گذاشته می‌شود."""
    t = EMOJI_RE.sub("", str(t or ""))
    t = re.sub(r"[ \t]{2,}", " ", t)
    return re.sub(r"\s+([.،؛:!؟?])", r"\1", t).strip()


def build_long(intro, points, outro):
    """چیدمان قطعی پیام بلند: مقدمه، هر نکته در پاراگراف جدا با ایموجی اول سطر، جمع‌بندی؛ بین همه خط خالی."""
    paras = [strip_emoji(intro)]
    for i, pt in enumerate(points):
        paras.append("%s %s" % (POINT_EMOJIS[i % len(POINT_EMOJIS)], strip_emoji(pt)))
    paras.append(strip_emoji(outro))
    return "\n\n".join(x for x in paras if x)


def normalize_long(text):
    """اگر مدل به‌جای ساختار، یک متن پیوسته داد: متن را به جمله‌ها بشکن و همان چیدمان قطعی را بساز."""
    t = str(text or "").replace("\r", "").strip()
    sents = [strip_emoji(x) for x in re.split(r"(?<=[.!؟?])\s+|\n+", t) if strip_emoji(x)]
    if len(sents) < 5:
        return ""
    intro, outro, mid = sents[0], sents[-1], sents[1:-1]
    n = min(4, max(3, len(mid) // 2)) if len(mid) >= 6 else min(4, len(mid))
    size = -(-len(mid) // n)            # بالا گرد
    points = [" ".join(mid[i:i + size]) for i in range(0, len(mid), size)][:4]
    return build_long(intro, points, outro)


def gen_long(title, text):
    for _ in range(3):
        j = ask_json(
            "عنوان مقاله: %s\n\nمتن مقاله:\n%s\n\n"
            "از همین متن یک پیام بلند و جذاب برای کانال بنویس؛ اول‌شخص و صمیمی با صدای محمد مهاجر (استراتژیست رشد کسب‌وکار). "
            "خروجی سه بخش جدا باشد: intro یک پاراگراف کوتاه با یک جمله‌ی کنجکاوبرانگیز (۶۰ تا ۲۵۰ نویسه)؛ "
            "points فهرستی از ۳ یا ۴ نکته‌ی کلیدی خودِ مقاله، هر نکته یک پاراگراف مستقل ۱۲۰ تا ۴۰۰ نویسه؛ "
            "outro یک جمله‌ی دعوت به مطالعه‌ی کامل مقاله (۳۰ تا ۲۰۰ نویسه). "
            "در هیچ‌کدام ایموجی، بولد، هشتگ، شماره‌گذاری یا لینک ننویس؛ ایموجی‌ها را خود سیستم می‌گذارد. فقط از محتوای مقاله استفاده کن.\n"
            'خروجی: {"intro": "...", "points": ["...", "...", "..."], "outro": "..."}' % (title, text[:5500]), 1500)
        if not j:
            continue
        if isinstance(j.get("points"), list) and j.get("intro"):
            pts = [str(x).strip() for x in j["points"] if isinstance(x, str) and len(strip_emoji(x)) >= 60][:4]
            t = build_long(j.get("intro", ""), pts, j.get("outro", "")) if len(pts) >= 3 else ""
        else:                                  # قالب قدیمی {"text": "..."}
            t = normalize_long(j.get("text", ""))
        if 450 <= len(t) <= 3200 and g.latin_ratio(t) <= 0.12:
            return t
    return ""


def gen_actions(title, text):
    for _ in range(2):
        j = ask_json(
            "عنوان مقاله: %s\n\nمتن مقاله:\n%s\n\n"
            "برای پیام «اقدامات امروز» کانال بنویس: intro یک جمله‌ی کوتاه و انگیزه‌بخش (حداکثر ۱۱۰ نویسه)، و actions فهرستی از ۳ تا ۵ اقدام "
            "عملی و مشخص که مدیر همین امروز می‌تواند بر اساس این مقاله انجام دهد؛ هر اقدام یک جمله‌ی فعلی ۴۰ تا ۱۷۰ نویسه و قابل اجرا در یک روز. "
            "فقط بر پایه‌ی محتوای مقاله؛ بدون بولد، بدون شماره‌گذاری در متن.\n"
            'خروجی: {"intro": "...", "actions": ["...", "..."]}' % (title, text[:5500]), 900)
        if not j:
            continue
        intro = str(j.get("intro", "")).strip()
        acts = [a.strip() for a in (j.get("actions") or []) if isinstance(a, str) and 25 <= len(a.strip()) <= 230][:5]
        if len(acts) >= 3 and g.latin_ratio(" ".join(acts)) <= 0.12:
            return intro, acts
    return "", []


def compose(head, body, link):
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    sp = "✍️ %s\n\n🆔️ %s" % (SIG_NAME, HANDLE)
    sh = "✍️ <b>%s</b>\n\n🆔️ %s" % (g.esc(SIG_NAME), g.esc(HANDLE))
    # پیام‌های متنی (بلند و اقدامات امروز) عمداً لینک مقاله ندارند
    plain = "%s\n\n%s\n\n%s" % (head, body, sp)
    html = "<b>%s</b>\n\n%s\n\n%s" % (g.esc(head), g.esc(body), sh)
    return plain, html


def dest(owner=False):
    if owner:   # آزمایش: فقط چت شخصی شما
        d = [("Telegram", "https://api.telegram.org/bot%s/", TG_TOKEN, g.TG_CHAT), ("Bale", "https://tapi.bale.ai/bot%s/", BALE_TOKEN, g.BALE_CHAT),
             ("Rubika", None, RUBIKA_TOKEN, RUBIKA_OWNER)]
    else:
        d = [("Telegram", "https://api.telegram.org/bot%s/", TG_TOKEN, TG_CH), ("Bale", "https://tapi.bale.ai/bot%s/", BALE_TOKEN, BALE_CH),
             ("Eitaa", None, EITAA_TOKEN, EITAA_CH), ("Rubika", None, RUBIKA_TOKEN, RUBIKA_CH)]
    return [x for x in d if x[2] and x[3]]


def send_one_text(name, base, tok, chat, plain, html, link, title, button=False, btn_text="مطالعه‌ی مقاله", plain_alt=None):
    """ارسال یک پیام متنی به یک مقصد. ایتا و روبیکا کلید شیشه‌ای ندارند و متن جایگزین (plain_alt، با لینک) می‌گیرند."""
    if name == "Eitaa":
        return send_eitaa(tok, chat, None, plain_alt or plain, title)
    if name == "Rubika":
        return send_rubika_text(tok, chat, plain_alt or plain)
    return send_bot_api(name, base, tok, chat, None, plain, html, link, button=button, btn_text=btn_text)


def send_text_all(plain, html, link, title, owner=False, button=False, btn_text="مطالعه‌ی مقاله", plain_alt=None):
    res = {}
    for name, base, tok, chat in dest(owner):
        res[name] = send_one_text(name, base, tok, chat, plain, html, link, title, button, btn_text, plain_alt)[0]
    return res


def send_doc_bot_api(name, base, token, chat, data, filename, plain, html, link, btn="مطالعه‌ی آنلاین مقاله", buttons="default"):
    if buttons == "default":
        buttons = [[{"text": btn, "url": link}]]        # رفتار قبلی: یک کلید (مثلاً «مطالعه‌ی نشریه»)
    markup = json.dumps({"inline_keyboard": buttons}) if buttons else None
    use_html = (name == "Telegram") and len(html) <= 1000
    cap = html if use_html else plain[:1000]
    for with_markup in ((True, False) if markup else (False,)):
        d = {"chat_id": chat, "caption": cap}
        if use_html:
            d["parse_mode"] = "HTML"
        if with_markup:
            d["reply_markup"] = markup
        try:
            r = requests.post((base % token) + "sendDocument", data=d, files={"document": (filename, data, "application/pdf")}, timeout=240)
        except Exception as e:
            print("%s sendDocument error: %s" % (name, type(e).__name__))
            continue
        print("%s sendDocument (markup=%s): %s %s" % (name, with_markup, r.status_code, "" if r.status_code == 200 else r.text[:200]))
        if r.status_code == 200:
            return True
    # فایل آپلود نشد: پیام متنی با همان کلیدهای شیشه‌ای، تا مخاطب بی‌خبر نماند
    try:
        d = {"chat_id": chat, "text": cap + "\n\n(فایل PDF در این پیام‌رسان آپلود نشد.)"}
        if markup:
            d["reply_markup"] = markup
        if use_html:
            d["parse_mode"] = "HTML"
        r = requests.post((base % token) + "sendMessage", data=d, timeout=60)
        print("%s sendMessage (no file): %s" % (name, r.status_code))
        if r.status_code == 200:
            return True
    except Exception as e:
        print("%s sendMessage fallback error: %s" % (name, type(e).__name__))
    return False


def send_doc_all(data, filename, plain, html, link, title, owner=False, btn="مطالعه‌ی آنلاین مقاله", eitaa_plain=None, buttons="default"):
    res = {}
    for name, base, tok, chat in dest(owner):
        if name == "Eitaa":
            ok = False
            for method in ("sendFile", "sendDocument"):
                ok, _ = eitaa_call(tok, method, {"chat_id": chat, "caption": (eitaa_plain or plain)[:1000], "title": title[:60]},
                                   {"file": (filename, data, "application/pdf")})
                if ok:
                    break
            res[name] = ok
        elif name == "Rubika":
            res[name] = send_rubika_file(tok, chat, data, filename, "application/pdf", "File", (eitaa_plain or plain))[0]
        else:
            res[name] = send_doc_bot_api(name, base, tok, chat, data, filename, plain, html, link, btn, buttons)
    return res


def do_stage(post_id, stage, owner=False, late=0):
    """یک مرحله از سه پیام پیاپی. خروجی: (انجام شد یا رها شد؟، خلاصه‌ی نتیجه)."""
    p = post_full(post_id)
    if not p or not p["text"]:
        return False, "متن مقاله در دسترس نیست"
    title = p["title"]
    if stage == 1:
        body = gen_long(title, p["text"])
        if not body:
            return False, "مدل زبانی متن بلند معتبر نساخت"
        plain, html = compose("📖 " + title, body, p["link"])
        res = send_text_all(plain, html, p["link"], title, owner)
    elif stage == 2:
        intro, acts = gen_actions(title, p["text"])
        if not acts:
            return False, "مدل زبانی فهرست اقدامات معتبر نساخت"
        lines = "\n\n".join("%s) %s" % (g.fa(i + 1), a) for i, a in enumerate(acts))
        body = (intro + "\n\n" if intro else "") + lines
        plain, html = compose("✅ اقدامات امروز | " + title, body, p["link"])
        res = send_text_all(plain, html, p["link"], title, owner)
    else:
        m = re.search(r'href="([^"]+\.pdf)"', p["html"], re.I)
        if not m:
            return True, "این مقاله PDF ندارد؛ مرحله‌ی PDF رد شد"
        try:
            data = g.S.get(m.group(1), timeout=150).content
        except Exception as e:
            return False, "دانلود PDF ناموفق: " + type(e).__name__
        if data[:4] != b"%PDF":
            return False, "فایل PDF معتبر نبود"
        short = title[:120]
        body = "برای مطالعه‌ی آفلاین، نگهداری و ارسال برای همکارانتان."
        sp = "✍️ %s\n\n🆔️ %s" % (SIG_NAME, HANDLE)
        sh = "✍️ <b>%s</b>\n\n🆔️ %s" % (g.esc(SIG_NAME), g.esc(HANDLE))
        # فقط یک لینک، در انتهای پیام و قبل از امضا: تست سنجش رشد
        plain = "📄 نسخه‌ی PDF مقاله: %s\n\n%s\n\n🎯 تست رایگان سنجش رشد کسب‌وکار:\n%s\n\n%s" % (short, body, ASSESS_URL, sp)
        html = "<b>📄 نسخه‌ی PDF مقاله: %s</b>\n\n%s\n\n🎯 تست رایگان سنجش رشد کسب‌وکار:\n%s\n\n%s" % (g.esc(short), g.esc(body), g.esc(ASSESS_URL), sh)
        fname = (re.sub(r"[^\w\-]+", "-", title).strip("-")[:50] or "article") + ".pdf"
        res = send_doc_all(data, fname, plain, html, p["link"], title, owner,
                           buttons=(pdf_buttons(p["link"], "مطالعه‌ی آنلاین مقاله") if PDF_BUTTONS else None))
    line = " | ".join("%s %s" % (k, "✅" if v else "❌") for k, v in res.items()) or "هیچ مقصدی تنظیم نیست"
    ok = any(res.values())
    if not owner:
        g.notify("📨 %s ارسال شد:\n%s\n\n%s%s" % (STAGE_NAMES[stage], title, line,
                 ("\n⏱ تأخیر نسبت به زمان‌بندی: %d دقیقه" % late) if late >= 10 else ""))
    return ok, line


def process_follow(st):
    now = int(time.time())
    done_runs = 0
    for key, f in list(st.get("follow", {}).items()):
        if f.get("done", 0) >= 3:
            if now - f.get("t0", now) > 3 * 86400:
                del st["follow"][key]
            continue
        stage = f.get("done", 0) + 1
        # زمان‌بندی از لحظه‌ی اعلان (t0) حساب می‌شود، نه از ارسال قبلی؛ پس تأخیر اجراها روی هم جمع نمی‌شود.
        planned = f.get("t0", now) + stage * FOLLOW_GAP
        due = max(planned, f.get("last", now) + FOLLOW_MIN_GAP)
        if now < due or done_runs >= 3:
            continue
        late = (now - planned) // 60
        ok, info = do_stage(int(key), stage, late=late)
        done_runs += 1
        print("Follow-up %s stage %d: %s (%s) | late %d min" % (key, stage, "OK" if ok else "FAIL", info, late))
        if ok:
            f["done"], f["last"], f["tries"] = stage, now, 0
        else:
            f["tries"] = f.get("tries", 0) + 1
            if f["tries"] >= 3:
                f["done"], f["last"], f["tries"] = stage, now, 0
                g.notify("⚠️ مرحله‌ی «%s» برای مقاله‌ی %s بعد از ۳ تلاش انجام نشد و رد شد: %s" % (STAGE_NAMES[stage], key, info))
        save_state(st)


def run_test(post_id):
    """آزمایش بدون ارسال به کانال: هر سه پیام به چت شخصی شما (تلگرام و بله) می‌آید."""
    print("TEST: sending 3 follow-up messages for post", post_id, "to the owner chat only.")
    for stage in (1, 2, 3):
        ok, info = do_stage(post_id, stage, owner=True)
        print("Stage %d: %s | %s" % (stage, "OK" if ok else "FAIL", info))
    g.notify("🧪 آزمایش سه پیام پیاپی برای مقاله‌ی %s تمام شد (به کانال‌ها چیزی ارسال نشد)." % post_id)


IR_TZ = dt.timezone(dt.timedelta(hours=3, minutes=30))        # وقت تهران (ایران ساعت تابستانی ندارد)
QUIET_START = os.environ.get("QUIET_START", "22:00").strip()    # از این ساعت تا QUIET_END هیچ پیامی به کانال‌ها نمی‌رود
QUIET_END = os.environ.get("QUIET_END", "08:00").strip()


def _hm(t):
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def in_quiet_hours(now=None):
    """آیا الان (به وقت تهران) در ساعت سکوت هستیم؟ پیام‌های معوق در ساعت سکوت نگه داشته و صبح ارسال می‌شوند."""
    now = now or dt.datetime.now(IR_TZ)
    cur = now.hour * 60 + now.minute
    a, b = _hm(QUIET_START), _hm(QUIET_END)
    return (a <= cur < b) if a < b else (cur >= a or cur < b)


def log_run(st):
    """ثبت زمان هر اجرای زمان‌بندی‌شده؛ اگر گیت‌هاب اجراها را دیر می‌رساند (میانگین فاصله بیش از ۳۵ دقیقه به‌جای ۱۵)، یک‌بار در ۱۲ ساعت هشدار می‌دهد."""
    if os.environ.get("LATENESS_WARN", "0").strip() != "1":     # پیش‌فرض خاموش: ثبت زمان اجراها فایل وضعیت را هر ۱۰ دقیقه تغییر می‌داد
        return
    if os.environ.get("GITHUB_EVENT_NAME", "") not in ("schedule", "workflow_dispatch") or os.environ.get("FORCE_IDS", "").strip() or os.environ.get("TEST_FOLLOW_ID", "").strip():
        return
    now = int(time.time())
    runs = (st.get("runs") or [])[-11:] + [now]
    st["runs"] = runs
    if len(runs) >= 6:
        gaps = [(b - a) / 60 for a, b in zip(runs, runs[1:])]
        avg, worst = sum(gaps) / len(gaps), max(gaps)
        print("Scheduler check: average gap %.0f min, worst %.0f min over last %d runs (expected 15)." % (avg, worst, len(gaps)))
        if avg > 35 and now - st.get("warn_t", 0) > 12 * 3600:
            st["warn_t"] = now
            g.notify("⏱ اجراهای announce دیر می‌رسند: در %d اجرای اخیر فاصله‌ی دو اجرای announce به‌طور میانگین %.0f دقیقه "
                     "(بیشترین %.0f دقیقه) بوده، نه ۱۵ دقیقه. ارسال‌ها به همین اندازه عقب می‌افتند." % (len(gaps), avg, worst))


def retry_missed(st, posts):
    """مقصدهایی که در اعلان اولیه خطا دادند (مثلاً بله) در اجراهای بعدی، فقط برای همان مقصد، دوباره امتحان می‌شوند."""
    by_id = {str(p["id"]): p for p in posts}
    for key, m in list(st.get("missed", {}).items()):
        p = by_id.get(key)
        if not p:
            del st["missed"][key]
            continue
        names = m.get("names", [])
        jpg, photo_url = cover_bytes(p["id"], p["media"])
        plain_cap, html_cap = build_captions(p, tag_names(p["tags"]))
        for name in list(names):
            if name == "Bale" and BALE_TOKEN and BALE_CH:
                ok, note = send_bot_api("Bale", "https://tapi.bale.ai/bot%s/", BALE_TOKEN, BALE_CH, jpg, plain_cap, html_cap, p["link"], photo_url)
            elif name == "Telegram" and TG_TOKEN and TG_CH:
                ok, note = send_bot_api("Telegram", "https://api.telegram.org/bot%s/", TG_TOKEN, TG_CH, jpg, plain_cap, html_cap, p["link"], photo_url)
            elif name == "Eitaa" and EITAA_TOKEN and EITAA_CH:
                ok, note = send_eitaa(EITAA_TOKEN, EITAA_CH, jpg, plain_cap, p["title"])
            elif name == "Rubika" and RUBIKA_TOKEN and RUBIKA_CH:
                ok, note = (send_rubika_file(RUBIKA_TOKEN, RUBIKA_CH, jpg, "cover.jpg", "image/jpeg", "Image", plain_cap) if jpg
                            else send_rubika_text(RUBIKA_TOKEN, RUBIKA_CH, plain_cap))
            else:
                ok, note = True, ""
            if ok:
                names.remove(name)
                g.notify("🔁 ارسال دوباره‌ی مقاله در %s انجام شد:\n%s" % (name, p["title"]))
        m["tries"] = m.get("tries", 0) + 1
        if not names:
            del st["missed"][key]
        elif m["tries"] >= 4:
            g.notify("⚠️ مقاله‌ی «%s» بعد از ۴ تلاش دوباره در این مقصدها ارسال نشد: %s" % (p["title"], "، ".join(names)))
            del st["missed"][key]
        save_state(st)


# ---------------- حالت «یک پست بلند راهبردی» (پیش‌فرض) ----------------
POST_MODE = os.environ.get("POST_MODE", "single").strip().lower()          # single = یک پست در روز ، legacy = اعلان + ۳ پیام پیاپی
SEND_HOUR = int(os.environ.get("SEND_HOUR", "11") or 11)                    # ساعت ارسال به وقت تهران
POST_LINK = os.environ.get("POST_LINK", "1").strip() != "0"                 # لینک مقاله (کلید شیشته‌ای / خط آخر)
MIN_POST_GAP = int(os.environ.get("MIN_POST_GAP_MIN", "30") or 30) * 60
STRAT_KEYS = ("TITLE", "HOOK", "CONTEXT", "LISTHEAD", "EXPLAIN", "CLOSE")
POST_MODEL = os.environ.get("POST_MODEL", "").strip()                      # اختیاری: مدل قوی‌تر فقط برای این پست (مثلاً gpt-4o)
GROUP_TAGS = ["#تحلیل_بازار", "#برندینگ", "#قیمت_گذاری", "#جذب_مشتری", "#فروش", "#وفاداری_مشتری", "#سیستم_سازی", "#ابزار_رشد"]
OPEN_MODES = [
    "یک صحنه‌ی کوتاه از یک جلسه یا گفت‌وگو با یک مدیر شروع کن (صحنه را کلی و باورپذیر بنویس؛ نام آدم و شرکت و شهر و عدد دقیق نیاور).",
    "با یک برداشت شخصی خودت از سال‌ها کار با کسب‌وکارها شروع کن؛ چیزی که بارها دیده‌ای و حالا می‌خواهی روی آن تأمل کنی.",
    "مستقیم و بی‌مقدمه از یک مشکل ملموس و روزمره‌ی مدیر شروع کن، با یک جمله‌ی کوتاه و تیز.",
    "با یک پرسش غافلگیرکننده یا یک تناقض شروع کن که خواننده را وادار کند مکث کند.",
    "یک باور رایج و اشتباه را زیر سؤال ببر و از همان‌جا وارد بحث شو.",
]
BANNED = ("در دنیای امروز", "امروزه", "در این پست", "به طور کلی", "نکته‌ی مهم", "همان‌طور که می‌دانید", "بدون شک", "در دنیای پررقابت", "نکات کلیدی")


POSTED_SLUG = "mm-posted"


def posted_tag_id(create=False):
    """برچسب فنی mm-posted: بعد از ارسال روی خود مقاله ثبت می‌شود تا حتی اگر فایل وضعیت گیت‌هاب ذخیره نشد، پست تکراری نرود."""
    try:
        r = g.wp("GET", g.WP + "/wp-json/wp/v2/tags", tries=2, auth=g.AUTH, params={"slug": POSTED_SLUG, "_fields": "id"}, timeout=60)
        if r.status_code == 200 and r.json():
            return r.json()[0]["id"]
        if create:
            r = g.wp("POST", g.WP + "/wp-json/wp/v2/tags", tries=2, auth=g.AUTH, json={"name": POSTED_SLUG, "slug": POSTED_SLUG}, timeout=60)
            if r.status_code in (200, 201):
                return r.json()["id"]
            if r.status_code == 400 and "term_id" in r.text:
                return r.json()["data"]["term_id"]
    except Exception as e:
        print("posted tag error:", type(e).__name__)
    return None


def mark_posted(p):
    tid = posted_tag_id(create=True)
    if not tid:
        print("Could not create the posted marker tag; relying on the state file only.")
        return
    try:
        r = g.wp("POST", "%s/wp-json/wp/v2/posts/%s" % (g.WP, p["id"]), tries=3, auth=g.AUTH, timeout=90,
                 json={"tags": list(p.get("tags") or []) + [tid]})
        print("Posted marker: HTTP", r.status_code)
    except Exception as e:
        print("Posted marker failed:", type(e).__name__)


def parse_strategic(text):
    """برچسب‌ها (TITLE: ، L1: ، RX1: ...) را از خروجی مدل جدا می‌کند؛ خط‌های ادامه به برچسب قبلی می‌چسبند."""
    d, cur = {}, None
    for line in str(text).replace("\r", "").splitlines():
        m = re.match(r"^\s*(TITLE|HOOK|CONTEXT|LISTHEAD|EXPLAIN|CLOSE|GROUP|TOPIC|L[1-6]|RX[1-6])\s*[:：]\s*(.*)$", line)
        if m:
            cur = m.group(1)
            d[cur] = m.group(2).strip()
        elif cur and line.strip():
            d[cur] += " " + line.strip()
    return d


def hashtags_for(d):
    """یک هشتگ دسته (از فهرست ثابت) و حداکثر یک هشتگ موضوعی؛ جمعاً یک یا دو هشتگ."""
    grp = (d.get("GROUP") or "").strip().split()[:1]
    grp = grp[0] if grp and grp[0] in GROUP_TAGS else "#رشد_کسب_وکار"
    tags = [grp]
    topic = (d.get("TOPIC") or "").strip().split()[:1]
    if topic:
        t = topic[0] if topic[0].startswith("#") else "#" + topic[0]
        t = t.replace("‌", "_")
        if re.match(r"^#[\u0600-\u06FFa-zA-Z0-9_]{2,28}$", t) and t != grp:
            tags.append(t)
    return " ".join(tags)


def build_strategic(d):
    ls = [strip_emoji(d["L%d" % i]) for i in range(1, 7) if d.get("L%d" % i)]
    rx = [strip_emoji(d["RX%d" % i]) for i in range(1, 7) if d.get("RX%d" % i)]
    out = ["🔲⭕️ " + strip_emoji(d["TITLE"]), "", strip_emoji(d["HOOK"]), "", strip_emoji(d["CONTEXT"]), "", strip_emoji(d["LISTHEAD"])]
    out += ["%s) %s" % (g.fa(i + 1), t) for i, t in enumerate(ls)]
    out += ["", strip_emoji(d["EXPLAIN"]), "", "☑️⭕️ تجویز راهبردی: چه باید کرد؟"]
    for i, t in enumerate(rx):
        out += ["%s) %s" % (g.fa(i + 1), t), ""]
    out += [strip_emoji(d["CLOSE"]), "", hashtags_for(d)]
    return "\n".join(out)


STYLE_GUIDE = """راهنمای لحن (مهم‌ترین بخش):
- مثل یک استراتژیست رشد کسب‌وکار فکر کن، نه مثل یک نویسنده‌ی محتوا. محور حرف‌هایت «انتخاب‌ها و بده‌بستان‌ها»، «علت ریشه‌ای در برابر علامت»، «سیستم در برابر تلاش»، «منابع محدود»، «اندازه‌گیری» و «قاعده‌ی تصمیم» باشد.
- هر پاراگراف باید یک ادعای مشخص، یک مکانیزم (چرا) یا یک قاعده‌ی «اگر ... آن‌گاه ...» داشته باشد؛ جمله‌ای که در هر پست دیگری هم می‌تواند بیاید، ممنوع است.
- کلی‌گویی: «فروش مهم است و باید جدی گرفته شود.» ← مشخص: «بیشتر قراردادهایی که از دست می‌دهیم را ساعت اول جلسه نمی‌بازیم؛ قبل از ورود به اتاق باخته‌ایم، وقتی نمی‌دانستیم کجا باید بلند شویم و برویم.»
- کلی‌گویی: «مشتری را بشناسید.» ← مشخص: «سه مشتری آخری را که نخریدند بردارید و فقط یک سؤال بپرسید: در آخرین لحظه چه چیزی شما را نگه داشت؟»
- کلی‌گویی: «سیستم بسازید.» ← مشخص: «اگر برای یک کار سه بار توضیح دادید، دفعه‌ی چهارم باید یک برگه‌ی یک‌صفحه‌ای نوشته شود، نه یک توضیح دیگر.»
- جمله‌ها را ساده و گفتاری-نوشتاری بنویس؛ کوتاه و بلند را قاطی کن؛ «من» را در جای درست بیاور (برداشت، تجربه، مشاهده)؛ صمیمی ولی قاطع."""
BANNED = BANNED + ("مهم است که", "باید توجه کرد", "نقش مهمی", "یکی از مهم‌ترین", "به‌طور خلاصه", "نقش کلیدی")
THESIS_KEYS = "THESIS|BELIEF|WHY|CASE|CONCEPT|TERM|RULE|TRADE|Q1|Q2|Q3"


def parse_labeled(text, keys):
    d, cur = {}, None
    for line in str(text).replace("\r", "").splitlines():
        m = re.match(r"^\s*(%s)\s*[:：]\s*(.*)$" % keys, line)
        if m:
            cur = m.group(1)
            d[cur] = m.group(2).strip()
        elif cur and line.strip():
            d[cur] += " " + line.strip()
    return d


def _ask_model(model, prompt, max_tokens, min_len=150):
    old = g.MODEL
    if model:
        g.MODEL = model
    try:
        return g.ask(prompt, max_tokens, "You are a senior business-growth strategist writing in Persian in the first person. Follow the requested labelled formats exactly and avoid clichés.", min_len=min_len)
    except SystemExit:
        return ""
    finally:
        g.MODEL = old


def _valid_post(d):
    ls = [k for k in d if re.match(r"^L\d$", k)]
    rx = [k for k in d if re.match(r"^RX\d$", k)]
    ok = (all(len(strip_emoji(d.get(k, ""))) >= 25 for k in STRAT_KEYS)
          and 4 <= len(ls) <= 6 and 4 <= len(rx) <= 6
          and all(len(strip_emoji(d[k])) >= 15 for k in ls) and all(len(strip_emoji(d[k])) >= 50 for k in rx))
    post = build_strategic(d) if ok else ""
    if post and any(b in post for b in BANNED):
        print("Strategic post rejected: banned phrase.")
        return ""
    return post if (post and 1400 <= len(post) <= 3600 and g.latin_ratio(post) <= 0.1) else ""


def _labeled(d):
    order = ["TITLE", "HOOK", "CONTEXT", "LISTHEAD"] + sorted(k for k in d if re.match(r"^L\d$", k)) + ["EXPLAIN"] + \
            sorted(k for k in d if re.match(r"^RX\d$", k)) + ["CLOSE", "GROUP", "TOPIC"]
    return "\n".join("%s: %s" % (k, d[k]) for k in order if d.get(k))


def gen_strategic(title, text, mode=0):
    """سه مرحله: ۱) پیدا کردن ادعای مشخص و مکانیزم آن ۲) نوشتن پست از روی آن ۳) ویرایش سخت‌گیرانه‌ی جمله‌های کلی.
    اگر POST_MODEL (مثلاً gpt-4o) تنظیم شده باشد اول با آن امتحان می‌شود و در صورت خطا با مدل عادی."""
    opening = OPEN_MODES[mode % len(OPEN_MODES)]
    models = []
    for m in (POST_MODEL, g.MODEL):
        if m not in models:
            models.append(m)
    for model in models:
        # ---- مرحله ۱: ادعا و مکانیزم ----
        th = {}
        for _ in range(2):
            out = _ask_model(model, """عنوان مقاله: %s

متن مقاله (فقط منبع ایده):
%s

تو یک استراتژیست ارشد رشد کسب‌وکار هستی. از دل این مقاله «یک ادعای مشخص و قابل‌بحث» استخراج کن که خود مقاله شاید صریح نگفته باشد؛ ادعایی که یک مدیر کم‌تجربه با آن مخالف یا از آن غافل است، نه یک جمله‌ی بدیهی.
هر برچسب را در یک خط، دقیقاً به این شکل بنویس:
THESIS: ادعای اصلی در یک جمله‌ی تیز
BELIEF: باور رایجی که این ادعا آن را زیر سؤال می‌برد
WHY: مکانیزم؛ چرا ادعا درست است (۲ جمله، از زاویه‌ی سیستم، اقتصاد تصمیم، منابع یا انگیزه)
CASE: یک صحنه‌ی ترکیبی و باورپذیر از یک جلسه یا پروژه با جزئیات عملیاتی (۳ تا ۴ جمله؛ بدون نام آدم و شرکت و شهر و بدون عدد دقیق)
CONCEPT: یک نام کوتاه و ماندگار یا استعاره برای این پدیده (۲ تا ۴ کلمه)
TERM: یک اصطلاح تخصصی مرتبط با معادل انگلیسی در پرانتز و تعریف یک‌جمله‌ای
RULE: یک قاعده‌ی تصمیم به شکل «اگر ... آن‌گاه ...»
TRADE: یک بده‌بستان یا هزینه‌ی پنهان این تصمیم
Q1: یک سؤال تشخیصی که یک استراتژیست از مدیر می‌پرسد
Q2: ...
Q3: ...
فقط فارسی؛ عدد و آمار نساز.""" % (title, text[:6000]), 1100)
            th = parse_labeled(out, THESIS_KEYS)
            if all(len(th.get(k, "")) >= 20 for k in ("THESIS", "WHY", "CASE", "RULE", "CONCEPT")):
                break
            th = {}
        if not th:
            print("Thesis stage failed with model %s." % (model or "default"))
            continue
        # ---- مرحله ۲: نوشتن ----
        draft_post, draft = "", {}
        for _ in range(2):
            out = _ask_model(model, """مواد خام پست (از یک استراتژیست ارشد):
ادعا: %s
باور رایج: %s
مکانیزم: %s
صحنه: %s
نام مفهوم: %s
اصطلاح تخصصی: %s
قاعده‌ی تصمیم: %s
بده‌بستان: %s
سؤال‌های تشخیصی: %s | %s | %s

تو محمد مهاجر هستی، استراتژیست رشد کسب‌وکار، و با همین مواد یک «پست بلند راهبردی» برای کانال خودت می‌نویسی. اول‌شخص، طبیعی، حرفه‌ای و صمیمی؛ مثل وقتی که رودررو با یک مدیر حرف می‌زنی. خلاصه‌ی مقاله نیست؛ یک نگاه و تجویز است.

%s

شیوه‌ی شروع این بار: %s
پاراگراف دوم را با عبارت ثابت و تکراری شروع نکن. نام مفهوم را در متن به‌کار ببر و اصطلاح تخصصی را یک بار با معادل انگلیسی در پرانتز تعریف کن. در بخش تجویزها قاعده‌ی تصمیم و بده‌بستان را بیاور. این عبارت‌ها ممنوع‌اند: %s

هر برچسب را در یک خط جدا و دقیقاً به این شکل بنویس:
TITLE: عنوان کوتاه و جذاب (حداکثر ۹ کلمه)
HOOK: شروع پست به شیوه‌ی گفته‌شده (۲ تا ۴ جمله)
CONTEXT: ادامه و باز کردن مسئله و معرفی مفهوم (۳ تا ۴ جمله)
LISTHEAD: عنوان کوتاه فهرست نشانه‌ها (خبری یا پرسشی)
L1: عنوان کوتاه: توضیح یک جمله‌ای
L2: ...
L3: ...
L4: ...
L5: ...
EXPLAIN: ریشه‌ی ماجرا از نگاه استراتژیک (۳ تا ۴ جمله)
RX1: یک تجویز مشخص (۲ تا ۴ جمله)
RX2: ...
RX3: ...
RX4: ...
RX5: ...
CLOSE: ۲ جمله‌ی پایانی که با یک جمله‌ی ماندگار تمام شود
GROUP: دقیقاً یکی از این‌ها: %s
TOPIC: یک هشتگ موضوعی کوتاه با زیرخط (مثل #مذاکره_فروش)
قواعد: فقط فارسی؛ بدون ایموجی، بولد و لینک؛ عدد و آمار و نام واقعی نیاور.""" % (
                th.get("THESIS", ""), th.get("BELIEF", ""), th.get("WHY", ""), th.get("CASE", ""), th.get("CONCEPT", ""), th.get("TERM", ""),
                th.get("RULE", ""), th.get("TRADE", ""), th.get("Q1", ""), th.get("Q2", ""), th.get("Q3", ""),
                STYLE_GUIDE, opening, "، ".join("«%s»" % x for x in BANNED), " ".join(GROUP_TAGS)), 2500, 300)
            draft = parse_strategic(out)
            draft_post = _valid_post(draft)
            if draft_post:
                break
            print("Draft rejected (len=%d)." % len(draft_post))
        if not draft_post:
            continue
        # ---- مرحله ۳: ویراستار سخت‌گیر ----
        out = _ask_model(model, """این پیش‌نویس پست یک استراتژیست رشد کسب‌وکار است:

%s

تو ویراستار سخت‌گیر او هستی. کارهای زیر را انجام بده:
- هر جمله‌ی کلی، تعارفی یا قابل‌جابه‌جایی در هر پست دیگر را با جمله‌ای مشخص و مختص همین موضوع عوض کن.
- فعل‌های مبهم و عبارت‌های «باید»، «لازم است»، «مهم است» را به یک کار مشخص تبدیل کن.
- مطمئن شو هر تجویز یک دلیل یا یک مثال کوتاه دارد و لحن اول‌شخص و طبیعی است، نه شعاری.
- معنای ادعاها را عوض نکن، عدد یا نام جدید اضافه نکن، طول کلی را بیش از ۱۰ درصد زیاد نکن.
- این عبارت‌ها نباید بیایند: %s
خروجی را با همان برچسب‌ها (TITLE تا TOPIC، هر برچسب در یک خط) بنویس، بدون هیچ توضیح اضافه.""" % (_labeled(draft), "، ".join("«%s»" % x for x in BANNED)), 2600, 300)
        final = _valid_post(parse_strategic(out)) if out else ""
        return final or draft_post
    return ""


def finish_post(post, link):
    """دو متن نهایی: (۱) برای تلگرام و بله (لینک به‌صورت کلید شیشه‌ای)، (۲) برای ایتا و روبیکا (لینک در خط آخر)."""
    sig = "✍️ %s\n\n🆔️ %s" % (SIG_NAME, HANDLE)
    base = post + "\n\n" + sig
    alt = (post + "\n\n🔗 متن کامل مقاله و چک‌لیست اجرایی:\n" + link + "\n\n" + sig) if POST_LINK else base
    return base, alt


def send_strategic(p, post, owner=False, only=None):
    base, alt = finish_post(post, p["link"])
    html = g.esc(base)
    res, errs = {}, {}
    for name, b, tok, chat in dest(owner):
        if only and name not in only:
            continue
        ok, err = send_one_text(name, b, tok, chat, base, html, p["link"], p["title"], button=POST_LINK,
                                btn_text="مطالعه‌ی کامل مقاله", plain_alt=alt)
        res[name], errs[name] = ok, err
    return res, errs, base, alt


def run_test_single(post_id):
    """آزمایش: پست راهبردی فقط به چت شخصی شما می‌آید، نه به کانال‌ها."""
    full = post_full(post_id)
    if not full:
        sys.exit("مقاله پیدا نشد.")
    post = gen_strategic(full["title"], full["text"], post_id % len(OPEN_MODES))
    if not post:
        g.notify("🧪 آزمایش پست راهبردی: تولید متن موفق نبود؛ دوباره اجرا کنید.")
        return
    res, errs, _, _ = send_strategic({"link": full["link"], "title": full["title"]}, post, owner=True)
    line = " | ".join("%s %s" % (k, "✅" if v else "❌") for k, v in res.items()) or "چت شخصی تنظیم نیست"
    print("TEST single post:", line)
    g.notify("🧪 آزمایش پست راهبردی مقاله‌ی %s (فقط به شما):\n%s" % (post_id, line))


def retry_single(st):
    """مقصدی که خطا داد (مثلاً بله) در اجراهای بعدی دوباره امتحان می‌شود (تا ۴ بار)."""
    for key, m in list(st.get("missed_single", {}).items()):
        res, errs, _, _ = send_strategic({"link": m["link"], "title": m["title"]}, m["post"], only=m["names"])
        m["names"] = [n for n in m["names"] if not res.get(n)]
        m["tries"] = m.get("tries", 0) + 1
        if not m["names"]:
            del st["missed_single"][key]
            g.notify("🔁 ارسال دوباره‌ی پست راهبردی انجام شد:\n%s" % m["title"])
        elif m["tries"] >= 6:
            g.notify("⚠️ پست «%s» بعد از ۶ تلاش در این مقصدها ارسال نشد: %s" % (m["title"], "، ".join(m["names"])))
            del st["missed_single"][key]
        save_state(st)


def main_single(st, posts, force):
    now = dt.datetime.now(IR_TZ)
    st["follow"] = {}                                    # پیام‌های پیاپی قدیمی دیگر ارسال نمی‌شوند
    retry_single(st)
    if now.hour < SEND_HOUR and not force:
        print("Before %02d:00 Tehran; the strategic post waits until then." % SEND_HOUR)
        save_state(st)
        return
    if not force and time.time() - st.get("last_post", 0) < MIN_POST_GAP:
        print("A post was sent less than %d minutes ago; waiting." % (MIN_POST_GAP // 60))
        save_state(st)
        return
    ptag = posted_tag_id()
    for p in posts:                                      # علامت «ارسال‌شده» روی خود مقاله، حتی اگر در فایل وضعیت نباشد
        if ptag and ptag in (p.get("tags") or []) and p["id"] not in st["ids"] and p["id"] not in force:
            st["ids"].append(p["id"])
    new = [p for p in posts if p["id"] not in st["ids"] or p["id"] in force]
    new.sort(key=lambda p: p["date"])
    print("New published posts:", [p["id"] for p in new])
    for p in new[:1]:                                    # هر اجرا حداکثر یک پست
        key = str(p["id"])
        if p["id"] in force:
            st["attempts"][key] = 0
            if p["id"] in st["ids"]:
                st["ids"].remove(p["id"])
        full = post_full(p["id"])
        mode = (st.get("last_mode", -1) + 1 + (p["id"] % (len(OPEN_MODES) - 1))) % len(OPEN_MODES)   # هر بار با پست قبلی فرق می‌کند
        post = gen_strategic(p["title"], full["text"], mode) if full else ""
        if not post:
            st["attempts"][key] = st["attempts"].get(key, 0) + 1
            print("Strategic post generation failed (attempt %d)." % st["attempts"][key])
            if st["attempts"][key] >= 3:
                st["ids"].append(p["id"])
                g.notify("⚠️ پست راهبردی مقاله‌ی «%s» سه بار تولید نشد و ارسال نشد. با FORCE_IDS=%s می‌توانید دوباره امتحان کنید." % (p["title"], p["id"]))
            save_state(st)
            return
        st["last_mode"] = mode
        res, errs, _, _ = send_strategic(p, post)
        st["ids"].append(p["id"])
        if any(res.values()):
            save_state(st)                               # بلافاصله بعد از ارسال، پیش از هر کار دیگر
            mark_posted(p)
        failed = [k for k, v in res.items() if not v]
        if failed and any(res.values()):
            st.setdefault("missed_single", {})[key] = {"names": failed, "tries": 0, "post": post, "title": p["title"], "link": p["link"]}
        if any(res.values()):
            st["last_post"] = int(time.time())
        line = " | ".join("%s %s" % (k, "✅" if v else "❌") for k, v in res.items())
        details = "\n".join("• %s: %s" % (k, (hint(errs[k]) or errs[k][:120])) for k, v in res.items() if (not v) or errs.get(k))
        print("Strategic post %s: %s" % (p["id"], line))
        g.notify("📣 پست راهبردی مقاله در کانال‌ها ارسال شد:\n%s\n\n%s%s" % (p["title"], line, ("\n\n" + details) if details else ""))
        save_state(st)
    save_state(st)


def main():
    if TEST_FOLLOW_ID.isdigit():
        return run_test_single(int(TEST_FOLLOW_ID)) if POST_MODE == "single" else run_test(int(TEST_FOLLOW_ID))
    channels = [("Telegram", TG_TOKEN and TG_CH), ("Bale", BALE_TOKEN and BALE_CH), ("Eitaa", EITAA_TOKEN and EITAA_CH), ("Rubika", RUBIKA_TOKEN and RUBIKA_CH)]
    if not any(c[1] for c in channels):
        sys.exit("هیچ کانالی تنظیم نشده است (Secretهای کانال را بسازید).")
    posts = fetch_recent()
    st = load_state()
    if st is not None:
        log_run(st)
    if st is None:
        st = {"ids": [p["id"] for p in posts], "attempts": {}}
        save_state(st)
        print("Initialized with %d existing posts; nothing sent." % len(posts))
        g.notify("📣 اعلان خودکار کانال‌ها فعال شد. %d مقاله‌ی موجود علامت خورد و از این به بعد هر مقاله‌ی تازه‌منتشرشده ارسال می‌شود." % len(posts))
        return
    force = {int(x) for x in re.findall(r"\d+", os.environ.get("FORCE_IDS", ""))}
    if in_quiet_hours() and not force:
        print("Quiet hours (%s–%s Tehran): nothing sent; pending posts and follow-ups wait for the morning." % (QUIET_START, QUIET_END))
        save_state(st)
        return
    if POST_MODE == "single":
        return main_single(st, posts, force)
    new = [p for p in posts if p["id"] not in st["ids"] or p["id"] in force]
    for p in new:
        if p["id"] in force:
            st["attempts"][str(p["id"])] = 0
            if p["id"] in st["ids"]:
                st["ids"].remove(p["id"])
    new.sort(key=lambda p: p["date"])
    print("New published posts:", [p["id"] for p in new])
    for p in new[:MAX_PER_RUN]:
        names = tag_names(p["tags"])
        jpg, photo_url = cover_bytes(p["id"], p["media"])
        plain_cap, html_cap = build_captions(p, names)
        res, errs = {}, {}
        if TG_TOKEN and TG_CH:
            res["Telegram"], errs["Telegram"] = send_bot_api("Telegram", "https://api.telegram.org/bot%s/", TG_TOKEN, TG_CH, jpg, plain_cap, html_cap, p["link"], photo_url)
        if BALE_TOKEN and BALE_CH:
            res["Bale"], errs["Bale"] = send_bot_api("Bale", "https://tapi.bale.ai/bot%s/", BALE_TOKEN, BALE_CH, jpg, plain_cap, html_cap, p["link"], photo_url)
        if EITAA_TOKEN and EITAA_CH:
            res["Eitaa"], errs["Eitaa"] = send_eitaa(EITAA_TOKEN, EITAA_CH, jpg, plain_cap, p["title"])
        if RUBIKA_TOKEN and RUBIKA_CH:
            if jpg:
                res["Rubika"], errs["Rubika"] = send_rubika_file(RUBIKA_TOKEN, RUBIKA_CH, jpg, "cover.jpg", "image/jpeg", "Image", plain_cap)
            else:
                res["Rubika"], errs["Rubika"] = send_rubika_text(RUBIKA_TOKEN, RUBIKA_CH, plain_cap)
        key = str(p["id"])
        st["attempts"][key] = st["attempts"].get(key, 0) + 1
        if any(res.values()) or st["attempts"][key] >= 3:
            st["ids"].append(p["id"])
        failed = [k for k, v in res.items() if not v]
        if failed and any(res.values()):
            st.setdefault("missed", {})[key] = {"names": failed, "tries": 0}
        if any(res.values()):
            st.setdefault("follow", {})[key] = {"t0": int(time.time()), "last": int(time.time()), "done": 0, "tries": 0}
        line = " | ".join("%s %s" % (k, "✅" if v else "❌") for k, v in res.items())
        details = "\n".join("• %s: %s" % (k, (hint(errs[k]) or errs[k][:120])) for k, v in res.items() if (not v) or errs.get(k))
        print("Announced post %s: %s" % (p["id"], line))
        g.notify("📣 اعلان مقاله در کانال‌ها:\n%s\n\n%s%s" % (p["title"], line, ("\n\n" + details) if details else ""))
        save_state(st)
    retry_missed(st, posts)
    process_follow(st)
    save_state(st)


if __name__ == "__main__":
    main()
