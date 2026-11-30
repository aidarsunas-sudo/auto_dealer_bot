# -*- coding: utf-8 -*-
"""diag_heydealer_login.py — пошаговая диагностика логина HeyDealer:
что происходит после ввода логина/пароля (ошибка, капча, изменение формы)."""
import json
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
creds = json.loads(Path("credentials.json").read_text(encoding="utf-8"))["heydealer"]

with sync_playwright() as p:
    b = p.chromium.launch(headless=True)
    ctx = b.new_context(user_agent=UA)
    pg = ctx.new_page()
    pg.goto("https://dealer.heydealer.com", wait_until="domcontentloaded", timeout=45000)
    time.sleep(4)

    clicked = pg.evaluate(
        "() => { const btn = Array.from(document.querySelectorAll('button'))"
        ".find(b => b.offsetParent !== null && (b.innerText||'').trim() === '로그인');"
        " if (btn) { btn.click(); return true; } return false; }")
    print("клик по 로그인:", clicked)
    time.sleep(3)
    print("url:", pg.url)

    inputs = pg.evaluate(
        "() => Array.from(document.querySelectorAll('input')).map("
        "e => e.type + '|' + (e.placeholder||'') + '|' + (e.name||'') + '|' + (e.id||''))")
    print("инпуты:", inputs[:10])

    # пробуем ввести (как ensure_session: click + keyboard.type)
    try:
        pg.click('input[name="id"], input[type="text"]', timeout=5000)
        pg.keyboard.type(creds["id"], delay=30)
        pg.click('input[name="password"], input[type="password"]', timeout=5000)
        pg.keyboard.type(creds["password"], delay=30)
        time.sleep(1)
        pg.keyboard.press("Enter")
        time.sleep(6)
    except Exception as error:
        print("ввод не удался:", error)

    print("url после входа:", pg.url)
    body = pg.inner_text("body")
    print("로그아웃 в шапке:", "로그아웃" in body)
    # типичные сообщения об ошибке
    for marker in ("비밀번호", "아이디", "일치하지", "오류", "잠시", "캡차", "captcha", "봇"):
        if marker in body:
            i = body.find(marker)
            print(f"маркер '{marker}':", body[max(0, i-60):i+120].replace("\n", " | "))
    cookies = [c["name"] for c in ctx.cookies()]
    print("cookies:", cookies)
    b.close()
