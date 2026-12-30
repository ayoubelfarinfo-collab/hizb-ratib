"""يُشغَّل مرة واحدة على حاسوب صاحب الصفحتين.

يطلب توكن الحساب الطويل (من Access Token Tool ← Extend)، ويأخذ منه توكن كل صفحة،
ويضعهما في أسرار GitHub (FB_TOKEN_SHEIKH و FB_TOKEN_MONTH). لا يطبع أي توكن.
"""
import getpass, json, subprocess, sys, urllib.parse, urllib.request

REPO = "ayoubelfarinfo-collab/hizb-ratib"
GRAPH = "https://graph.facebook.com/v27.0"
PAGES = {"FB_TOKEN_SHEIKH": "الشيخ", "FB_TOKEN_MONTH": "الشهر"}


def get(path, **params):
    url = f"{GRAPH}/{path}?" + urllib.parse.urlencode(params)
    try:
        return json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "hizb-bot"}), timeout=60))
    except urllib.error.HTTPError as e:
        return json.load(e)


import os
TOKEN_FILE = next((p for p in (os.path.join(os.path.dirname(os.path.abspath(__file__)), "token.txt"),
                                os.path.expanduser(r"~\OneDrive\Desktop\token.txt"),
                                os.path.expanduser(r"~\Desktop\token.txt")) if os.path.exists(p)), "")
if TOKEN_FILE:  # صاحب الصفحتين لصقه في Notepad وحفظه هنا؛ يُحذف بعد القراءة
    user = open(TOKEN_FILE, encoding="utf-8-sig").read().strip().strip('"')
    os.remove(TOKEN_FILE)
else:
    user = getpass.getpass("الصق التوكن الطويل هنا (لن يظهر) ثم Entrée: ").strip().strip('"')
acc = get("me/accounts", fields="name,access_token", access_token=user)
if "data" not in acc:
    sys.exit("فيسبوك رفض التوكن: " + acc.get("error", {}).get("message", str(acc)))

for secret, word in PAGES.items():
    page = next((p for p in acc["data"] if word in p["name"]), None)
    if not page:
        sys.exit(f"لم أجد صفحة فيها «{word}». الصفحات: " + "، ".join(p["name"] for p in acc["data"]))
    info = get("debug_token", input_token=page["access_token"], access_token=page["access_token"]).get("data", {})
    exp = info.get("expires_at", None)
    r = subprocess.run(["gh", "secret", "set", secret, "-R", REPO], input=page["access_token"], text=True,
                       capture_output=True)
    if r.returncode:
        sys.exit(f"{secret}: لم يُحفظ في GitHub: {r.stderr.strip()}")
    print(f"✓ {secret} ← {page['name']}  (المدة: {'لا تنتهي' if exp == 0 else exp})")

print("تم. أخبر Claude: «سالا».")
