import os, re, time, json, urllib.parse, urllib.request

st = os.environ.get("JOB_STATUS", "?")
try:
    log = open("run.log", encoding="utf-8", errors="ignore").read()
except OSError:
    log = ""

ok = ("续期 [" in log and "续期 []" not in log) or "增加了" in log or "verlängert" in log.lower()
full = "已满跳过" in log or "Maximum 14 days reached" in log
failm = re.search(r"\[!\] FAIL: (.+)", log)

if st == "success" and ok:
    head = "✅ HostShip 续期成功"
elif st == "success" and full:
    head = "⏳ HostShip 已满 14 天，今天跳过"
elif st == "success":
    head = "✅ HostShip 续期完成"
else:
    head = "❌ HostShip 续期失败"

lines = [head]
if failm:
    lines.append("❗ " + failm.group(1).strip()[:200])
m = re.search(r"汇总: 续期 (\S+) 已满 (\S*)", log)
if m:
    lines.append("🔁 已续期: " + (m.group(1) if m.group(1) != "[]" else "无"))
    lines.append("📦 已满: " + (m.group(2) if m.group(2) not in ("", "[]") else "无"))
m2 = re.search(r"到期\s*(\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec))", log)
if m2:
    lines.append("📅 到期: " + m2.group(1))
elif "已满跳过" in log or "Maximum 14 days reached" in log:
    lines.append("📅 已满 14 天上限，无需续期")
lines += ["—" * 12, "🕐 " + time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())]

msg = "\n".join(lines)
print(msg)
token, chat = os.environ.get("TG_BOT_TOKEN"), os.environ.get("TG_CHAT_ID")
if token and chat:
    data = urllib.parse.urlencode({"chat_id": chat, "text": msg}).encode()
    try:
        urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data=data, timeout=20).read()
    except Exception as e:
        print("TG send failed:", e)
