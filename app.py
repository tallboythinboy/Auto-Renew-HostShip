import os, sys, json
from seleniumbase import SB


def log(*a):
    print("[*]", *a, flush=True)


def fail(msg):
    print("[!] FAIL:", msg, flush=True)
    sys.exit(1)


USERNAME = os.getenv("USERNAME", "")
PASSWORD = os.getenv("PASSWORD", "")
BASE = "https://panel.host-ship.com"


def click(sb, text):
    for _ in range(10):
        ok = sb.execute_script(
            "(function(t){const e=[...document.querySelectorAll('a,button')]"
            ".find(x=>(x.innerText||'').trim().includes(t)&&x.getBoundingClientRect().width>0&&!x.disabled);"
            "if(e){e.click();return true}return false})(" + json.dumps(text) + ")"
        )
        log("点击", text, ok)
        if ok:
            return True
        sb.sleep(1)
    return False


kwargs = dict(uc=True, headless=False, agent="desktop", locale_code="zh-CN",
              chromium_arg="--no-sandbox,--disable-dev-shm-usage,--disable-gpu")
if os.getenv("IS_PROXY", "false").lower() == "true":
    kwargs["proxy"] = os.getenv("PROXY_SERVER", "").strip() or "socks5://127.0.0.1:1080"
    log("代理", kwargs["proxy"])

with SB(**kwargs) as sb:
    sb.open(f"{BASE}/auth/login")
    sb.sleep(3)

    ck = os.getenv("COOKIE", "")
    if ck:
        for part in ck.split(";"):
            if "=" in part:
                n, v = part.strip().split("=", 1)
                try:
                    sb.add_cookie({"name": n, "value": v, "domain": "panel.host-ship.com", "path": "/"})
                except Exception as e:
                    log("cookie", n, e)
        sb.open(f"{BASE}/")
        sb.sleep(3)
        log("cookie登录", sb.get_current_url())

    # 1) 登录校验：没登录成功 → 直接失败
    if "/auth/login" in sb.get_current_url():
        for _ in range(12):
            try:
                sb.uc_gui_click_captcha()
            except Exception:
                pass
            sb.sleep(5)
            if sb.execute_script(
                "(()=>{const b=[...document.querySelectorAll('button')].find(x=>(x.innerText||'').trim()==='登录');return !!(b&&!b.disabled)})()"
            ):
                break
        sb.type('input[name="username"],input[type="text"],input[type="email"]', USERNAME)
        sb.type('input[type="password"]', PASSWORD)
        click(sb, "登录")
        sb.sleep(5)

    log("登录后", sb.get_current_url())
    if "/auth/login" in sb.get_current_url():
        fail("登录失败，仍停在登录页（COOKIE 过期或用户名/密码/验证码失败）")

    sb.open(f"{BASE}/")
    sb.sleep(3)
    log("服务器列表", sb.get_text("body")[:500])

    ids = sb.execute_script(
        "(()=>[...new Set([...document.querySelectorAll('a')].map(a=>a.href)"
        ".filter(h=>h.includes('/server/')).map(h=>h.split('/server/')[1].split('/')[0]))])()"
    )
    log("获取服务器", ids)

    # 2) 没有服务器 → 失败（不能静默成功）
    if not ids:
        fail("服务器列表为空（页面没找到任何 /server/ 链接）")

    renewed = []
    full = []
    for sid in ids:
        sb.open(f"{BASE}/server/{sid}")
        sb.sleep(3)
        txt0 = sb.get_text("body")
        log(sid, txt0[:500])

        clicked = click(sb, "Renew")
        sb.sleep(2)
        txt = sb.get_text("body")
        log(sid, "弹窗", txt[:500])

        if "Maximum 14 days reached" in txt:
            log(sid, "已满跳过")
            full.append(sid)
            continue
        if not clicked:
            # Renew 按钮都没点到，也看不到已满 → 失败
            fail(f"{sid}: 找不到可点击的 Renew 按钮，且页面没有 Maximum 14 days reached")

        if not click(sb, "增加"):
            fail(f"{sid}: 弹窗里找不到「增加」按钮")

        sb.sleep(3)
        after = sb.get_text("body")
        log(sid, "续期后", after[:500])
        if ("已续期" in after) or ("增加了" in after):
            log(sid, "续期成功")
            renewed.append(sid)
        elif "Maximum 14 days reached" in after:
            log(sid, "已满跳过")
            full.append(sid)
        else:
            fail(f"{sid}: 点完「增加」后页面没有出现续期成功/已达上限 字样，不知道成没成")

    log("汇总: 续期", renewed, "已满", full)
