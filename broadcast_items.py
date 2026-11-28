"""
ارسال تست‌های سنجش، محصولات آنلاین و ابزارها به کانال‌های تلگرام، بله و ایتا (همان مسیر ارسال مقاله‌ها).
ورودی: لینک صفحه‌ی همان مورد در سایت. عنوان، توضیح و تصویر از خودِ صفحه (تگ‌های اوپن‌گراف رنک مث) خوانده می‌شود؛
پس هرچه در سئوی صفحه نوشته‌اید، همان در کانال‌ها می‌آید.
گزارش موفقیت یا خطای هر کانال به چت شخصی شما (تلگرام و بله) می‌رود.
TEST_OWNER=1 -> فقط به چت شخصی شما می‌فرستد (آزمایش) و چیزی ثبت نمی‌کند.
"""
import os, re, sys, json, time
import html as H
from urllib.parse import urlparse, urlencode, parse_qsl, urlunparse
import generate as g
import announce as a

STATE = "announced_items.json"
KIND = os.environ.get("ITEM_KIND", "").strip().lower()
URLS = os.environ.get("ITEM_URLS", "")
NOTE = os.environ.get("ITEM_NOTE", "").strip()
TEST_OWNER = os.environ.get("TEST_OWNER", "0").strip().lower() in ("1", "true", "yes")
FORCE = os.environ.get("FORCE", "0").strip().lower() in ("1", "true", "yes")
MAX_URLS = 5
REPEAT_DAYS = 7          # ارسال دوبارهٔ همان لینک در این مدت، بدون FORCE انجام نمی‌شود

KINDS = {
    "test":    {"icon": "🎯", "head": "سنجش رایگان", "cta": "🔗 شروع سنجش:", "btn": "شروع سنجش", "name": "تست"},
    "product": {"icon": "🛒", "head": "محصول آنلاین", "cta": "🔗 مشاهده و دریافت:", "btn": "مشاهده‌ی محصول", "name": "محصول"},
    "tool":    {"icon": "🧰", "head": "ابزار رایگان", "cta": "🔗 دریافت ابزار:", "btn": "دریافت ابزار", "name": "ابزار"},
    "other":   {"icon": "📌", "head": "", "cta": "🔗 مشاهده:", "btn": "مشاهده", "name": "مورد"},
}
SITE_HOST = urlparse(g.WP).netloc.lower().replace("www.", "")


def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"items": {}}


def save_state(st):
    items = st.get("items", {})
    if len(items) > 300:        # فقط ۳۰۰ مورد آخر نگه داشته شود
        for k in sorted(items, key=lambda k: items[k].get("t", 0))[:len(items) - 300]:
            del items[k]
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)


def clean_url(u):
    u = (u or "").strip()
    if not re.match(r"^https?://", u):
        return ""
    p = urlparse(u)
    if p.netloc.lower().replace("www.", "") != SITE_HOST:       # فقط صفحه‌های خود سایت
        return ""
    q = [(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith("utm_")]
    return urlunparse((p.scheme, p.netloc, p.path, "", urlencode(q), ""))


def meta(page, *names):
    for m in re.finditer(r"<meta\b[^>]*>", page, re.I):
        tag = m.group(0)
        k = re.search(r"(?:property|name)\s*=\s*[\"']([^\"']+)[\"']", tag, re.I)
        if not k or k.group(1).strip().lower() not in names:
            continue
        c = re.search(r"content\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", tag, re.I)
        if c:
            v = H.unescape((c.group(1) if c.group(1) is not None else c.group(2) or "").strip())
            if v:
                return v
    return ""


def clean_title(t):
    t = re.sub(r"\s+", " ", H.unescape(t or "")).strip()
    parts = re.split(r"\s+[\-–—|]\s+", t)
    # نام سایت و برند از انتهای عنوان حذف می‌شود (ممکن است چند بخش باشد)
    while len(parts) >= 2 and re.search(r"محمد مهاجر|mohammadmohajer|استراتژیست رشد", parts[-1], re.I):
        parts.pop()
    return " - ".join(parts).strip()


def read_page(url):
    r = g.wp("GET", url, tries=4, timeout=90)
    if r.status_code != 200:
        return None, "HTTP %s" % r.status_code
    page = r.text
    title = clean_title(meta(page, "og:title", "twitter:title"))
    if not title:
        m = re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
        title = clean_title(m.group(1)) if m else ""
    desc = meta(page, "og:description", "description", "twitter:description")
    img = meta(page, "og:image", "twitter:image")
    if not title:
        return None, "عنوان صفحه خوانده نشد"
    return {"title": title, "desc": re.sub(r"\s+", " ", desc).strip(), "img": img}, ""


def guess_kind(url):
    path = urlparse(url).path.lower()
    return "tool" if "/tool/" in path else "other"


def with_utm(url, channel, kind, slug):
    p = urlparse(url)
    q = dict(parse_qsl(p.query))
    q.update({"utm_source": channel, "utm_medium": "social", "utm_campaign": "%s-%s" % (kind, slug)})
    return urlunparse((p.scheme, p.netloc, p.path, "", urlencode(q), ""))


def slug_of(url):
    s = urlparse(url).path.strip("/").split("/")[-1] or "home"
    return re.sub(r"[^\w\-]+", "-", s)[:40]


def build(kind, item, url, channel):
    k = KINDS[kind]
    link = with_utm(url, channel, kind, slug_of(url))
    head = ("%s %s: %s" % (k["icon"], k["head"], item["title"])) if k["head"] else ("%s %s" % (k["icon"], item["title"]))
    sp = "✍️ %s\n\n🆔️ %s" % (a.SIG_NAME, a.HANDLE)
    sh = "✍️ <b>%s</b>\n\n🆔️ %s" % (g.esc(a.SIG_NAME), g.esc(a.HANDLE))
    n = 320
    while True:
        desc = a.short_excerpt(item["desc"], n) if item["desc"] else ""
        body = "\n\n".join(x for x in (NOTE, desc) if x)
        plain = "%s\n\n%s\n\n%s\n%s\n\n%s" % (head, body, k["cta"], link, sp) if body else "%s\n\n%s\n%s\n\n%s" % (head, k["cta"], link, sp)
        html = ("<b>%s</b>\n\n%s\n\n%s\n%s\n\n%s" % (g.esc(head), g.esc(body), g.esc(k["cta"]), g.esc(link), sh)) if body \
            else ("<b>%s</b>\n\n%s\n%s\n\n%s" % (g.esc(head), g.esc(k["cta"]), g.esc(link), sh))
        if len(html) <= 980 or n <= 60:
            break
        n -= 50
    return plain.strip(), html.strip(), link


def get_image(img_url):
    """خروجی: (بایت‌های JPEG یا None، آدرس تصویر)"""
    if not img_url:
        return None, ""
    try:
        r = g.S.get(img_url, timeout=60)
        ctype = r.headers.get("content-type", "")
        print("Image download: HTTP %s | %s | %d bytes" % (r.status_code, ctype, len(r.content)))
        if r.status_code == 200 and "image" in ctype:
            return a.to_jpeg(r.content), img_url
    except Exception as e:
        print("Image download failed:", type(e).__name__)
    return None, img_url


def send_one(kind, item, url):
    k = KINDS[kind]
    jpg, photo_url = get_image(item["img"])
    res, errs = {}, {}
    for name, base, tok, chat in a.dest(TEST_OWNER):
        plain, html, link = build(kind, item, url, name.lower())
        if name == "Eitaa":
            res[name], errs[name] = a.send_eitaa(tok, chat, jpg, plain, item["title"])
        else:
            res[name], errs[name] = a.send_bot_api(name, base, tok, chat, jpg, plain, html, link, photo_url, button=True, btn_text=k["btn"])
    return res, errs


def main():
    urls = []
    for u in re.split(r"[,\s]+", URLS):
        if not u:
            continue
        c = clean_url(u)
        if not c:
            g.notify("⚠️ لینک «%s» پذیرفته نشد؛ فقط لینک صفحه‌های همین سایت مجاز است." % u[:120])
            continue
        if c not in urls:
            urls.append(c)
    urls = urls[:MAX_URLS]
    if not urls:
        sys.exit("هیچ لینک معتبری داده نشد.")
    if not a.dest(TEST_OWNER):
        sys.exit("هیچ مقصدی تنظیم نیست (Secretهای کانال را بسازید).")
    st = load_state()
    any_fail, any_ok = False, False
    for i, url in enumerate(urls):
        kind = KIND if KIND in KINDS else guess_kind(url)
        prev = st["items"].get(url)
        if prev and not (FORCE or TEST_OWNER) and time.time() - prev.get("t", 0) < REPEAT_DAYS * 86400:
            g.notify("⏭ این لینک در %d روز اخیر ارسال شده و دوباره فرستاده نشد (برای ارسال مجدد، گزینه‌ی force را 1 کنید):\n%s" % (REPEAT_DAYS, url))
            continue
        item, err = read_page(url)
        if not item:
            g.notify("⚠️ صفحه خوانده نشد (%s):\n%s" % (err, url))
            any_fail = True
            continue
        print("Item [%s]: %s | desc %d chars | image %s" % (kind, item["title"], len(item["desc"]), "yes" if item["img"] else "no"))
        res, errs = send_one(kind, item, url)
        line = " | ".join("%s %s" % (k, "✅" if v else "❌") for k, v in res.items())
        details = "\n".join("• %s: %s" % (k, a.hint(errs.get(k)) or (errs.get(k) or "")[:120]) for k, v in res.items() if (not v) or errs.get(k))
        label = KINDS[kind]["name"]
        state_txt = "(فقط به چت شما)" if TEST_OWNER else ("در همه‌ی کانال‌ها ارسال شد" if all(res.values()) else "با خطا در بعضی کانال‌ها ارسال شد")
        g.notify("%s %s «%s» %s:\n%s\n\n%s%s" % ("🧪 آزمایش" if TEST_OWNER else "📣", label, item["title"], state_txt, url, line, ("\n\n" + details) if details else ""))
        if any(res.values()):
            any_ok = True
            if not TEST_OWNER:
                st["items"][url] = {"t": int(time.time()), "kind": kind, "res": {k: bool(v) for k, v in res.items()}}
                save_state(st)
        else:
            any_fail = True
        if i < len(urls) - 1:
            time.sleep(4)
    if any_fail and not any_ok:
        sys.exit("ارسال در هیچ کانالی موفق نبود.")


if __name__ == "__main__":
    main()
