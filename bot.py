"""بطاقة الحزب الراتب اليومية لصفحتي الفيسبوك، ونشرها.

  python bot.py                  # يحسب ورد الغد (أو اليوم قبل 21:00) ويصنع البطاقتين في out/
  python bot.py --date 2027-01-01 --page sheikh
  python bot.py --post           # ينشر أيضاً إن وُجد التوكن، ولا يعيد نشر يوم نُشر

حزب الشهر: اليوم X من الشهر الهجري، الصباح الحزب 2X-1 والمساء 2X.
حزب الشيخ: دورة خمسة وثلاثين يوماً من 21 مارس 2026، كما في التطبيق (HizbRatib).
التاريخ الهجري من /hijri في الـ worker: فاتح كل شهر أكدته البلاغات.
"""
import argparse, datetime as dt, json, os, subprocess, sys, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
STATE = ROOT / "state" / "posted.json"
HIJRI_URL = os.environ.get("HIJRI_URL", "https://souss-audio-api.belfarnow-info.workers.dev/hijri")
FONTS = Path(os.environ.get("FONTS_DIR", ROOT / "fonts")).resolve()
# المغرب على توقيت غرينيتش طول السنة منذ 20 شتنبر 2026 (المرسوم 2.26.530)، رمضان كذلك.
# إن تغيّر التوقيت يوماً، يكفي تغيير MOROCCO_UTC_OFFSET في الـ workflow.
MOROCCO = dt.timezone(dt.timedelta(hours=float(os.environ.get("MOROCCO_UTC_OFFSET", "0"))))
ANCHOR = dt.date(2026, 3, 21)

AR_DAYS = ["الإثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
AR_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "ماي", "يونيو", "يوليوز", "غشت", "شتنبر", "أكتوبر", "نونبر", "دجنبر"]
HIJRI_MONTHS = ["محرم", "صفر", "ربيع الأول", "ربيع الآخر", "جمادى الأولى", "جمادى الآخرة",
                "رجب", "شعبان", "رمضان", "شوال", "ذو القعدة", "ذو الحجة"]
NAMES = {int(k): v for k, v in json.loads((ASSETS / "names.json").read_text("utf-8")).items()}

# الألوان: حزب الشهر بالعنابي (لون التطبيق)، وحزب الشيخ بالأزرق الثلجي
PALETTES = {
    "month": dict(canvas="#F4EBD7", surface="#FBF5E8", border="#E2D3B4", text="#3A2A1C", soft="#6E5B45",
                  brand="#7A1F2B", strong="#5E1520", on="#F7E7C4", frame="#B08A3E"),
    "sheikh": dict(canvas="#F4F8FC", surface="#FBFCFE", border="#C5D8E8", text="#142639", soft="#4E7FA6",
                   brand="#4E7FA6", strong="#1F3B57", on="#F4F8FC", frame="#7AA0BF"),
}
TITLES = {"month": "الحزب الراتب المسمى حزب الشهر القمري", "sheikh": "الحزب الراتب المسمى حزب الشيخ"}
PAGE_TAGS = {"month": "#حزب_الشهر #الحزب_الراتب", "sheikh": "#حزب_الشيخ #الحزب_الراتب"}


# ---------- الأيام ----------

def wird_day(now: dt.datetime) -> dt.date:
    """يوم الورد بتوقيت المغرب: من السابعة مساءً يُحضَّر ورد الغد (يُنشر 20:40، ويتبدل الورد في التاسعة)."""
    local = now.astimezone(MOROCCO)
    return local.date() + dt.timedelta(days=1 if local.hour >= 19 else 0)


POST_AT = (20, 40)  # ساعة نشر ورد الغد بتوقيت المغرب


def publish_time(now: dt.datetime, d: dt.date):
    """وقت النشر المبرمج (20:40 عشية يوم الورد)، أو None للنشر حالاً.
    فيسبوك يقبل البرمجة من 10 دقائق فما فوق، فإن تأخر التشغيل كثيراً نُشر حالاً."""
    at = dt.datetime.combine(d - dt.timedelta(days=1), dt.time(*POST_AT), MOROCCO)
    return at if at - now >= dt.timedelta(minutes=11) else None


def hijri_of(cal: dict, d: dt.date):
    """{y, m, day, confirmed} أو None إن لم يُعرف (بعد اليوم الثلاثين ولا خبر)."""
    keys = sorted(cal.get("months", {}))
    for i in range(len(keys) - 1, -1, -1):
        start = dt.date.fromisoformat(cal["months"][keys[i]]["start"])
        if d < start:
            continue
        day = (d - start).days + 1
        y, m = map(int, keys[i].split("-"))
        confirmed = cal["months"][keys[i]].get("confirmed", True) is not False
        while day > 30:  # لا يزيد الشهر على ثلاثين: بعده يبدأ الشهر الموالي بلا حاجة إلى بلاغ
            day -= 30
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        return dict(y=y, m=m, day=day, confirmed=confirmed)
    return None


def sheikh_of(d: dt.date):
    """قراءتا اليوم في دورة حزب الشيخ: (الصباح، المساء)، كل واحدة ("h", رقم) أو ("kahf",) أو ("three",)."""
    idx = (d - ANCHOR).days % 35
    week, pos = divmod(idx, 7)
    hz = lambda slot: ((9 + 12 * week + slot - 1) % 60) + 1
    if pos == 5:
        return ("h", hz(10)), ("kahf",)
    if pos == 6:
        return ("three",), ("h", hz(11))
    return ("h", hz(2 * pos)), ("h", hz(2 * pos + 1))


def date_line(d: dt.date, h) -> str:
    g = f"{AR_DAYS[d.weekday()]} {d.day} {AR_MONTHS[d.month - 1]} {d.year}"
    return g + (f"  /  {h['day']} {HIJRI_MONTHS[h['m'] - 1]} {h['y']}" if h else "")


def readings(page: str, d: dt.date, h):
    if page == "month":
        if not h or not h["confirmed"]:
            return None
        return ("h", 2 * h["day"] - 1), ("h", 2 * h["day"])
    return sheikh_of(d)


def label(it) -> str:
    if it[0] == "h":
        return f"الحزب {it[1]} — {NAMES[it[1]]}"
    return "سورة الكهف" if it[0] == "kahf" else "سورة يس — سورة الدخان — سورة الواقعة"


def image_of(it) -> Path:
    if it[0] == "h":
        return ASSETS / "hizb" / f"{it[1]:02d}.jpg"
    return ASSETS / "surah" / ("kahf.jpg" if it[0] == "kahf" else "friday3.jpg")


# ---------- البطاقة ----------

SUN = ('<svg width=44 height=44 viewBox="-30 -30 60 60"><circle r=11 fill="#fff"/>'
       + "".join(f'<rect x=-2.5 y=-27 width=5 height=9 rx=2.5 fill="#fff" transform="rotate({a})"/>' for a in range(0, 360, 45))
       + "</svg>")
MOON = ('<svg width=44 height=44 viewBox="-30 -30 60 60"><mask id=mm><rect x=-30 y=-30 width=60 height=60 fill=white />'
        '<circle cx=9 cy=-7 r=17 fill=black /></mask><circle r=20 fill="#fff" mask="url(#mm)"/>'
        '<polygon points="17,-22 19.5,-15 27,-15 21,-10.5 23,-3.5 17,-8 11,-3.5 13,-10.5 7,-15 14.5,-15" fill="#fff"/></svg>')


def card_html(page: str, d: dt.date, h, slots) -> str:
    v = PALETTES[page]
    secs = ""
    for morning, it in zip((True, False), slots):
        grad = "linear-gradient(90deg,#C98A1A,#E0A93A)" if morning else "linear-gradient(90deg,#3B4A8C,#5A6AB0)"
        title = "حزب الصباح" if morning else "حزب المساء"
        secs += (f'<div class=sec><div class=chip style="background:{grad}">{SUN if morning else MOON}<span>{title}</span></div>'
                 f'<div class=hz>{label(it)}</div><div class=pan><img src="{image_of(it).as_uri()}"></div></div>')
    bold, medium = (FONTS / "IBMPlexSansArabic-Bold.ttf").as_uri(), (FONTS / "IBMPlexSansArabic-Medium.ttf").as_uri()
    return f"""<!DOCTYPE html><html dir=rtl lang=ar><head><meta charset=utf-8><style>
@font-face{{font-family:Plex;src:url({bold});font-weight:700}}
@font-face{{font-family:Plex;src:url({medium});font-weight:500}}
html,body{{margin:0;width:1080px;height:1350px;overflow:hidden}}
body{{background:{v['canvas']};font-family:Plex;color:{v['text']}}}
.band{{position:absolute;top:0;left:0;right:0;height:230px;background:linear-gradient(180deg,{v['brand']},{v['strong']});border-radius:0 0 46px 46px}}
.head{{position:absolute;top:0;left:0;right:0;height:230px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:6px;padding-bottom:10px;box-sizing:border-box;color:{v['on']};white-space:nowrap}}
.title{{font-weight:700;font-size:58px;line-height:1.25}}
.date{{font-weight:500;font-size:34px;opacity:.92}}
.card{{position:absolute;top:230px;left:34px;right:34px;bottom:34px;border:2px solid {v['border']};border-top:none;border-radius:0 0 36px 36px;padding-top:10px;display:flex;flex-direction:column;align-items:center;justify-content:space-evenly;padding-bottom:16px;box-sizing:border-box}}
.sec{{width:940px;display:flex;flex-direction:column;align-items:center}}
.chip{{display:flex;align-items:center;gap:14px;font-weight:700;font-size:44px;color:#fff;padding:6px 34px 10px 40px;border-radius:44px}}
.hz{{font-weight:500;font-size:30px;color:{v['soft']};margin:6px 0 12px}}
.pan{{background:{v['surface']};padding:14px;border-radius:18px;border:2px solid {v['frame']};box-shadow:0 6px 18px rgba(0,0,0,.10)}}
.pan img{{width:900px;max-height:350px;object-fit:contain;display:block;margin:auto;border-radius:8px}}
</style></head><body><div class=band></div><div class=head><div class=title>{TITLES[page]}</div><div class=date>{date_line(d, h)}</div></div><div class=card>{secs}</div></body></html>"""


def chrome() -> str:
    for c in (os.environ.get("CHROME"), "google-chrome", "chromium",
              r"C:\Program Files\Google\Chrome\Application\chrome.exe"):
        if c and (os.path.exists(c) or subprocess.run(["which", c], capture_output=True).returncode == 0):
            return c
    sys.exit("لا يوجد Chrome")


def render(html: str, out: Path):
    src = out.with_suffix(".html")
    src.write_text(html, "utf-8")
    subprocess.run([chrome(), "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
                    "--allow-file-access-from-files", "--force-device-scale-factor=1", "--window-size=1080,1350",
                    "--virtual-time-budget=3000", f"--screenshot={out}", src.as_uri()],
                   check=True, capture_output=True, timeout=120)
    if not out.exists() or out.stat().st_size < 50_000:
        sys.exit(f"البطاقة لم تُصنع: {out}")


def caption(page: str, d: dt.date, h, slots) -> str:
    return (f"{TITLES[page]}\n{date_line(d, h)}\n\nالصباح: {label(slots[0])}\nالمساء: {label(slots[1])}\n\n{PAGE_TAGS[page]}")


# ---------- النشر ----------

GRAPH = "https://graph.facebook.com/v27.0"  # أحدث نسخة (4 نونبر 2026)، حسب سجل تغييرات Meta
PAGE_NAMES = {"sheikh": "الشيخ", "month": "الشهر"}  # كلمة لا بد أن تكون في اسم الصفحة


def post_photo(page: str, token: str, img: Path, text: str, at: dt.datetime | None = None) -> str:
    import requests  # على الخادم وحده
    me = requests.get(f"{GRAPH}/me", params={"fields": "id,name", "access_token": token}, timeout=60).json()
    if "id" not in me:
        raise RuntimeError(f"التوكن لا يعمل: {me.get('error', {}).get('message', me)}")
    if PAGE_NAMES[page] not in me.get("name", ""):
        raise RuntimeError(f"توكن {page} يخص صفحة أخرى: «{me.get('name')}»، فلم يُنشر شيء")
    data = {"caption": text, "access_token": token}
    if at:  # فيسبوك ينشره وحده في وقته بالضبط
        data.update(published="false", scheduled_publish_time=str(int(at.timestamp())))
    r = requests.post(f"{GRAPH}/{me['id']}/photos", data=data,
                      files={"source": (img.name, img.read_bytes(), "image/png")}, timeout=120)
    body = r.json()
    if r.status_code != 200 or "id" not in body:
        raise RuntimeError(f"فيسبوك رفض المنشور: {body.get('error', {}).get('message', r.text[:300])}")
    when = f" (مبرمج {at.astimezone(MOROCCO):%Y-%m-%d %H:%M})" if at else ""
    return f"{me['name']}: {body.get('post_id', body['id'])}{when}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="يوم الورد YYYY-MM-DD (الافتراضي: ورد الغد بعد الثامنة ليلاً)")
    ap.add_argument("--page", choices=["sheikh", "month", "both"], default="both")
    ap.add_argument("--post", action="store_true", help="انشر في الفيسبوك")
    ap.add_argument("--out", default=str(ROOT / "out"))
    ap.add_argument("--calendar", help="ملف تقويم بدل /hijri (للتجربة)")
    ap.add_argument("--live", action="store_true", help="تشغيل الجدول: ينتظر اليوم الثلاثون بلاغ الهلال حتى 22:30")
    a = ap.parse_args()

    d = dt.date.fromisoformat(a.date) if a.date else wird_day(dt.datetime.now(dt.timezone.utc))
    cal = json.loads(Path(a.calendar).read_text("utf-8")) if a.calendar else \
        json.loads(urllib.request.urlopen(urllib.request.Request(HIJRI_URL, headers={"User-Agent": "hizb-bot/1.0"}),
                                          timeout=30).read().decode("utf-8"))
    h = hijri_of(cal, d)
    # ليلة التاسع والعشرين: قد يُعلن الشهر الجديد بعد المغرب. لا يُنشر اليوم الثلاثون قبل 22:30
    # حتى يصل البلاغ إلى /hijri؛ فإن لم يصل فالشهر ثلاثون يوماً
    now_local = dt.datetime.now(MOROCCO)
    # إن قال البلاغ «تعذرت الرؤية» فالشهر الموالي مسجَّل بعد غد، واليوم الثلاثون مؤكَّد: لا انتظار
    next_known = any(dt.date.fromisoformat(v["start"]) > d for v in cal.get("months", {}).values())
    wait30 = (a.post or a.live) and not a.date and h and h["day"] == 30 and not next_known and \
        now_local.date() < d and (now_local.hour, now_local.minute) < (22, 30)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    state = json.loads(STATE.read_text("utf-8")) if STATE.exists() else {}
    failed = False

    for page in (["sheikh", "month"] if a.page == "both" else [a.page]):
        slots = None if page == "month" and wait30 else readings(page, d, h)
        if not slots:
            # ملف SKIP: Make يقرؤه فلا ينشر شيئاً لهذه الصفحة
            (out / f"{d}-{page}.txt").write_text("SKIP", "utf-8")
            print(f"{page}: لا نشر ليوم {d}: " + ("اليوم الثلاثون ينتظر بلاغ الهلال حتى 22:30" if wait30
                                                   else "الشهر الهجري لم يُؤكَّد بعد"))
            continue
        img = out / f"{d}-{page}.png"
        render(card_html(page, d, h, slots), img)
        text = caption(page, d, h, slots)
        (out / f"{d}-{page}.txt").write_text(text, "utf-8")
        print(f"{page}: {img.name}\n{text}\n")
        if not a.post:
            continue
        if state.get(page) == str(d):
            print(f"{page}: نُشر من قبل ليوم {d}")
            continue
        token = os.environ.get(f"FB_TOKEN_{page.upper()}")
        if not token:
            print(f"{page}: لا توكن، صُنعت البطاقة ولم تُنشر")
            continue
        try:
            at = None if a.date else publish_time(now_local, d)
            print(f"{page}: نُشر {post_photo(page, token, img, text, at)}")
            state[page] = str(d)
        except Exception as e:  # الصفحة الأخرى تُنشر ولو فشلت هذه
            print(f"{page}: {e}", file=sys.stderr)
            failed = True

    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n", "utf-8")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
