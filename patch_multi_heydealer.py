# -*- coding: utf-8 -*-
"""patch_multi_heydealer.py — логин HeyDealer (ручной флоу, как в diag) с
немедленным сохранением сессии и сбором мульти-отчёта в одном запуске.
Нужен из-за AWS WAF: ensure_session периодически не получает sessionid,
а ручной флоу проходит."""
import json
import logging
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

import build_multi_report as b
import heydealer_scraper

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("patch_multi_heydealer")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
ROOT = Path(__file__).resolve().parent
SESSION = ROOT / "heydealer_dealer_session.json"
CREDS = json.loads((ROOT / "credentials.json").read_text(encoding="utf-8"))["heydealer"]


def login_and_save() -> bool:
    with sync_playwright() as p:
        br = p.chromium.launch(headless=True)
        ctx = br.new_context(user_agent=UA)
        pg = ctx.new_page()
        pg.goto("https://dealer.heydealer.com", wait_until="domcontentloaded", timeout=45000)
        time.sleep(4)
        pg.evaluate(
            "() => { const btn = Array.from(document.querySelectorAll('button'))"
            ".find(b => b.offsetParent !== null && (b.innerText||'').trim() === '로그인');"
            " if (btn) btn.click(); }")
        time.sleep(3)
        pg.click('input[type="text"]', timeout=8000)
        pg.keyboard.type(CREDS["id"], delay=30)
        pg.click('input[type="password"]', timeout=8000)
        pg.keyboard.type(CREDS["password"], delay=30)
        time.sleep(1)
        pg.keyboard.press("Enter")
        time.sleep(7)
        ok = "sessionid" in [c["name"] for c in ctx.cookies()]
        if ok:
            ctx.storage_state(path=str(SESSION))
            logger.info("sessionid получен, сессия сохранена")
        else:
            logger.error("sessionid НЕ получен (WAF/капча?)")
        br.close()
        return ok


if __name__ == "__main__":
    if not login_and_save():
        raise SystemExit("логин не удался")
    data = json.loads((ROOT / "multi_report" / "collected.json").read_text(encoding="utf-8"))
    rates = {**data["rates"], "_source": data.get("rates_source")}
    hk, hc, he, herr = b.collect_source("heydealer", heydealer_scraper.search_target_model,
                                        b.classify_heydealer, rates, confirm_login=False)
    data["kept"] = [c for c in data["kept"] if c.get("source") != "heydealer"] + b._sort(hk)
    data["needs_check"] = [c for c in data["needs_check"] if c.get("source") != "heydealer"] + b._sort(hc)
    data["excluded"] = [e for e in data["excluded"] if e.get("source") != "heydealer"] + he
    data["sources"]["heydealer"] = {"error": herr}
    (ROOT / "multi_report" / "collected.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    logger.info(f"heydealer kept {len(hk)} check {len(hc)} excl {len(he)} err: {herr}")
    for c in hk:
        logger.info(f"  KEPT: {c.get('_query_model')} {c.get('year')} {c.get('mileage_km')}км {c.get('price')}")
