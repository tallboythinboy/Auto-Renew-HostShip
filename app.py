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


def click(sb, texts):
    """texts: str or list of candidate labels (multilingual)."""
    if isinstance(texts, str):
        texts = [texts]
    for _ in range(10):
        ok = sb.execute_script(
            "(function(ts){const e=[...document.querySelectorAll('a,button,div[role=button]')]"
            ".find(x=>ts.some(t=>(x.innerText||'').trim().includes(t))&&x.getBoundingClientRect().width>0&&!x.disabled);"
            "if(e){e.click();return true}return false})(" + json.dumps(texts) + ")"
        )
        log("点击", texts, ok)
        if ok:
            return True
        sb.sleep(1)
    return False


def read_state(sb):
    """Current panel state, tolerant of the panel language (zh/en/de)."""
    t = sb.get_text("body") or ""
    full = "Maximum 14 days reached" in t or "maximale" in t.lower() or "maximum von" in t.lower() or "已达上限" in t or "已满" in t or "Maximum von 14 Tagen" in t
    ok = ("已续期" in t) or ("增加了" in t) or ("verlängert" in t.lower()) or ("hinzugefügt" in t.lower()) or ("renewed" in t.lower())
    return {"full": full, "renewed": ok, "csrf": "CSRF token mismatch" in t or "token mismatch" in t.lower(),
            "text": t}


def fix_csrf(sb):
    """Panel renew API validates the meta csrf-token (X-CSRF-TOKEN), NOT the XSRF-TOKEN cookie.

    The panel uses plain window.fetch / XHR, so setting axios defaults does nothing.
    We patch fetch + XHR to inject X-CSRF-TOKEN from <meta name="csrf-token"> on same-origin
    non-GET requests.
    """
    try:
        v = sb.execute_script(
            "(function(){var m=document.querySelector('meta[name=csrf-token]');return m?m.content:''})()"
        ) or ""
        sb.execute_script(
            "(function(v){"
            "if(window.__csrfix) return 'already';"
            "window.__csrfix=true;"
            "var of=window.fetch;"
            "window.fetch=function(input,init){"
            "  init=init||{}; var m=(init&&init.method||'GET').toUpperCase();"
            "  if(m!=='GET'&&m!=='HEAD'){ init.headers=init.headers||{};"
            "    if(init.headers instanceof Headers){init.headers.set('X-CSRF-TOKEN',v);}else{init.headers['X-CSRF-TOKEN']=v;} }"
            "  return of.call(this,input,init);};"
            "var oo=XMLHttpRequest.prototype.open, os=XMLHttpRequest.prototype.send;"
            "XMLHttpRequest.prototype.open=function(m,u){this.__m=(m||'').toUpperCase(); return oo.apply(this,arguments);};"
            "XMLHttpRequest.prototype.send=function(){ if(this.__m!=='GET'){try{this.setRequestHeader('X-CSRF-TOKEN',v);}catch(e){}} return os.apply(this,arguments);};"
            "if(window.axios){window.axios.defaults.headers.common['X-CSRF-TOKEN']=v;}"
            "return 'patched';})(" + json.dumps(v) + ")"
        )
        log("csrf meta len", len(v))
    except Exception as e:
        log("fix_csrf err", e)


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
                # 旧 secret 里的 XSRF-TOKEN / session 可能已过期：带着它们会让 Laravel 解出
                # 旧 token → 每个 POST 都 419。只注入长期凭据，让服务器重新签发 session。
                if n in ("XSRF-TOKEN", "jexactyl_session", "laravel_session"):
                    log("跳过旧 cookie", n)
                    continue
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
    fix_csrf(sb)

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
        fix_csrf(sb)
        txt0 = sb.get_text("body")
        log(sid, txt0[:500])

        if any(k in txt0 for k in ("Maximum 14 days reached", "maximale", "maximum von", "已达到 14 天上限", "已达到14天上限", "已达上限", "已满")):
            log(sid, "已满跳过（打开页面即已满）")
            full.append(sid)
            continue

        clicked = click(sb, ["Renew", "Verlängern", "verlängern", "续期", "续订"])
        sb.sleep(2)
        txt = sb.get_text("body")
        log(sid, "弹窗", txt[:500])

        if any(k in txt for k in ("Maximum 14 days reached", "maximale", "maximum von", "已达到 14 天上限", "已达到14天上限", "已达上限", "已满")):
            log(sid, "已满跳过")
            full.append(sid)
            continue
        if not clicked:
            # Renew 按钮都没点到，也看不到已满 → 失败
            fail(f"{sid}: 找不到可点击的 Renew 按钮，且页面没有 Maximum 14 days reached")

        # 弹窗确认按钮：中文 / 德语 / 英语
        if not click(sb, ["增加", "hinzufügen", "verlängern", "Continue", "Confirm", "Add", "verlängern"]):
            fail(f"{sid}: 弹窗里找不到确认按钮（增加/hinzufügen/…）")

        sb.sleep(3)
        st = read_state(sb)
        after = st["text"]
        log(sid, "续期后", after[:500])
        # 无论 UI 是否报 CSRF，都直接用同页的 meta token + XSRF cookie 再 POST 一次（幂等：
        # 已到 14 天上限时返回 400 "cannot add more than 14 days"，视为已满）。
        if True:
            log(sid, "直接 POST renew API（meta token + XSRF cookie）")
            # seleniumbase execute_script 不 await promise → 用同步 XHR
            js = (
                "(function(){try{"
                "var sid=location.pathname.split('/').pop();"
                "var uuid=null;"
                "try{var ks=Object.keys(localStorage);"
                "for(var i=0;i<ks.length;i++){var k=ks[i]; if(k.indexOf(sid)>=0){var p=k.split(':'); var q=p[p.length-1];"
                " if(/^[0-9a-f-]{36}$/.test(q)){uuid=q;break;} }}}catch(e){}"
                "if(!uuid){try{var xh=new XMLHttpRequest(); xh.open('GET','/api/client/servers',false);"
                " xh.setRequestHeader('Accept','application/json'); xh.send();"
                " var j=JSON.parse(xh.responseText); var a=j.data||[];"
                " for(var i=0;i<a.length;i++){ if(a[i].attributes.identifier===sid){ uuid=a[i].attributes.uuid; break; } }"
                " }catch(e){} }"
                "if(!uuid){var UUIDS={'c642cca8':'c642cca8-3392-499b-bcf2-094c9f62cece'}; uuid=UUIDS[sid]||null;}"
                "if(!uuid) return 'no-uuid';"
                "var m=document.querySelector('meta[name=csrf-token]');"
                "if(!m) return 'no-meta';"
                "var xc='';try{xc=decodeURIComponent((document.cookie.match(/XSRF-TOKEN=([^;]+)/)||[])[1]||'');}catch(e){}"
                "if(!xc){try{var g=new XMLHttpRequest(); g.open('GET','/api/client/servers',false); g.setRequestHeader('Accept','application/json'); g.send(); xc=decodeURIComponent((document.cookie.match(/XSRF-TOKEN=([^;]+)/)||[])[1]||'');}catch(e){}}"
                "var x=new XMLHttpRequest();"
                "x.open('POST','/api/client/servers/'+uuid+'/renew',false);"
                "x.setRequestHeader('Content-Type','application/json');"
                "x.setRequestHeader('Accept','application/json');"
                "x.setRequestHeader('X-CSRF-TOKEN', m.content);"
                "if(xc) x.setRequestHeader('X-XSRF-TOKEN', xc);"
                "x.send('{}');"
                "return x.status+' '+String(x.responseText||'').slice(0,120);"
                "}catch(e){return 'err-'+e.message}})()"
            )
            res = sb.execute_script(js)
            log(sid, "POST renew:", res)
            if isinstance(res, str) and res.startswith("419"):
                log(sid, "419 → 重新加载页面后重试")
                sb.open(f"{BASE}/server/{sid}")
                sb.sleep(4)
                res = sb.execute_script(js)
                log(sid, "POST renew retry:", res)
            sb.sleep(2)
            st = read_state(sb)
            st["csrf"] = False if st.get("renewed") or st.get("full") else st.get("csrf", False)
            # 不管页面有没有「已续期」字样，只要 HTTP 200/204 → 视为成功
            if isinstance(res, str) and (res.startswith("200") or res.startswith("204")):
                st["renewed"] = True
            # 400 + "cannot add more than 14 days" → 已满（不是失败）
            if isinstance(res, str) and res.startswith("400") and ("14 days" in res or "14 Tagen" in res or "14 天" in res or "14 Tage" in res):
                st["full"] = True
            if st["csrf"]:
                fail(f"{sid}: 面板返回 CSRF token mismatch，直接 POST 也没成功: {res}")
        if st["renewed"]:
            log(sid, "续期成功")
            renewed.append(sid)
        elif st["full"]:
            log(sid, "已满跳过")
            full.append(sid)
        else:
            fail(f"{sid}: 点完确认按钮后页面没有出现续期成功/已达上限 字样，不知道成没成")

    log("汇总: 续期", renewed, "已满", full)
