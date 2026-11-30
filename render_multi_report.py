# -*- coding: utf-8 -*-
"""
render_multi_report.py — рендер report.html (+embed) из multi_report/collected.json
(см. build_multi_report.py).

Мульти-модельный отчёт: BMW 3 Series xDrive (белый салон — пометка),
Audi A4/A5 quattro, Maserati Ghibli Q4 / Levante — 2022-2023, ≤70 000 км,
без ДТП. Секции по моделям, сводная таблица, «требует проверки»,
«исключённые» с причинами.

Запуск:
    python render_multi_report.py [--embed-photos]
"""

import argparse
import base64
import csv
import io
import json
import logging
from datetime import datetime
from html import escape
from pathlib import Path

import requests

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("render_multi_report")

OUT_DIR = Path(__file__).resolve().parent / "multi_report"
PHOTOS_DIR = OUT_DIR / "photos"
DATA_PATH = OUT_DIR / "collected.json"
HTML_PATH = OUT_DIR / "report.html"
JSON_PATH = OUT_DIR / "data.json"
CSV_PATH = OUT_DIR / "data.csv"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
}
MAX_PHOTOS_PER_CAR = 5

SOURCE_LABELS = {
    "encar": ("Encar", "src-encar"),
    "heydealer": ("HeyDealer", "src-heydealer"),
    "kcar": ("KCar", "src-kcar"),
    "kbchachacha": ("KB ChaChaCha", "src-kb"),
    "sk": ("SK Auction", "src-sk"),
}

_COLOR_DISPLAY_RU = {
    "흰색": "белый", "화이트": "белый", "펄화이트": "жемчужно-белый", "알파인 화이트": "альпийский белый",
    "검정색": "чёрный", "검은색": "чёрный", "블랙": "чёрный", "블랙 사파이어": "чёрный сапфир",
    "파란색": "синий", "블루": "синий", "남색": "тёмно-синий",
    "회색": "серый", "쥐색": "серый", "그레이": "серый", "은회색": "серебристо-серый",
    "은색": "серебристый", "실버": "серебристый",
    "빨간색": "красный", "초록색": "зелёный", "갈색": "коричневый",
}


def display_color(raw: str | None) -> str:
    if not raw:
        return "не указан"
    return _COLOR_DISPLAY_RU.get(raw, raw)


def slugify(text) -> str:
    import re
    return re.sub(r"[^\w]+", "_", str(text or "").strip().lower()).strip("_") or "car"


def _resize_jpeg(content: bytes, max_width: int = 1200, quality: int = 82) -> bytes:
    if not HAS_PIL:
        return content
    try:
        img = Image.open(io.BytesIO(content)).convert("RGB")
        if img.width > max_width:
            ratio = max_width / img.width
            img = img.resize((max_width, int(img.height * ratio)))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality)
        return buf.getvalue()
    except Exception as error:
        logger.warning(f"Не удалось ужать фото: {error}")
        return content


def _to_data_uri(content: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(content).decode("ascii")


def download_photos_local(car: dict) -> list:
    photos = (car.get("photos") or [])[:MAX_PHOTOS_PER_CAR]
    if not photos:
        return []
    subdir = f"{car.get('source')}_{slugify(car.get('external_id'))}"
    dest_dir = PHOTOS_DIR / subdir
    dest_dir.mkdir(parents=True, exist_ok=True)
    local_paths = []
    for i, url in enumerate(photos, start=1):
        fname = f"{i:02d}.jpg"
        dest = dest_dir / fname
        if not dest.exists():
            try:
                r = requests.get(url, headers=HEADERS, timeout=30)
                r.raise_for_status()
                dest.write_bytes(r.content)
            except Exception as error:
                logger.warning(f"Не удалось скачать фото {url}: {error}")
                continue
        local_paths.append(f"photos/{subdir}/{fname}")
    return local_paths


def photos_to_embed(local_paths: list) -> list:
    data_uris = []
    for rel in local_paths:
        f = OUT_DIR / rel.replace("/", "\\")
        try:
            data_uris.append(_to_data_uri(_resize_jpeg(f.read_bytes())))
        except Exception as error:
            logger.warning(f"Не удалось встроить фото {f}: {error}")
    return data_uris


def format_money(value) -> str:
    if value is None:
        return "—"
    return f"{int(value):,}".replace(",", " ")


CARD_TEMPLATE = """
<div class="card">
  <div class="photo-strip" data-car="{car_idx}">
    {photos_html}
  </div>
  <div class="info">
    <div class="badge {source_class}">{source}</div>
    <h3><a href="{url}" target="_blank" rel="noopener">{title}</a></h3>
    <div class="row">📅 {year}{month} &nbsp;|&nbsp; 🛣 {mileage} &nbsp;|&nbsp; 🎨 {color} &nbsp;|&nbsp; ⚙ {transmission}</div>
    <div class="row">🔧 {cc_hp}</div>
    {interior_html}
    <div class="row condition {condition_class}">{condition_icon} {condition_note}</div>
    <div class="row price">💰 Цена на площадке: {price_krw}</div>
    <div class="row total">💵 В рублях по курсу ЦБ: {price_rub}</div>
    <details class="breakdown">
      <summary>🏁 «Под ключ» в Казани: <b>{pod_klyuch}</b> ₽ (раскладка по статьям)</summary>
      <table class="breakdown-table">
        <tr><td>Цена авто (инвойс)</td><td>{price_krw_num} ₩ → {car_price_rub} ₽</td></tr>
        <tr><td>Таможенный сбор (за оформление)</td><td>{fee_rub} ₽</td></tr>
        <tr><td>{ets_label}</td><td>{ets_rub} ₽</td></tr>
        <tr><td>Утильсбор</td><td>{util_rub} ₽</td></tr>
        <tr><td>Доставка + страховка (порт → Владивосток → Казань)</td><td>{logistics_rub} ₽</td></tr>
        <tr><td>Брокер, СБКТС/ЭПТС</td><td>{broker_rub} ₽</td></tr>
        <tr><td>Банковская комиссия</td><td>{bank_commission_rub} ₽</td></tr>
        <tr class="total-row"><td><b>Итого себестоимость</b></td><td><b>{total} ₽</b></td></tr>
        <tr><td>Комиссия Pick+ Auto</td><td>{margin_rub} ₽</td></tr>
        <tr class="total-row"><td><b>ИТОГО ПОД КЛЮЧ</b></td><td><b>{total_with_margin} ₽</b></td></tr>
      </table>
    </details>
    <div class="row"><a class="open-btn" href="{url}" target="_blank" rel="noopener">Открыть на площадке ({source}) →</a></div>
  </div>
</div>
"""


def render_card(car: dict, car_idx: int, local_photos: list) -> str:
    if local_photos:
        photos_html = "".join(
            f'<img src="{escape(p)}" data-full="{escape(p)}" data-idx="{i}" '
            f'class="lightbox-trigger" loading="lazy" alt="фото {i+1}" title="Клик — увеличить">'
            for i, p in enumerate(local_photos)
        )
    else:
        photos_html = '<div class="no-photo">нет фото</div>'

    source = car.get("source", "?")
    source_label, source_class = SOURCE_LABELS.get(source, (source, "src-other"))
    title = f"{car.get('_query_model') or (car.get('brand', '') + ' ' + car.get('model', ''))}"
    if car.get("trim"):
        title += f" — {car['trim']}"

    status = car.get("_condition_status", "unknown")
    condition_class = {"clean": "cond-clean", "minor_ok": "cond-minor"}.get(status, "cond-unknown")
    condition_icon = {"clean": "✅", "minor_ok": "⚠️"}.get(status, "❔")

    details = car.get("_price_details") or {}
    price_rub = car.get("_price_rub")
    price_rub_text = f"<b>{format_money(price_rub)} ₽</b>" if price_rub is not None else "цена не указана площадкой"
    price_krw_text = (format_money(car.get("price")) + " ₩") if car.get("price") else "не указана (торги)"
    pod_klyuch = details.get("total_with_margin_rub") or details.get("total_rub")
    pod_klyuch_text = format_money(pod_klyuch) if pod_klyuch else "не рассчитана"
    age_bucket = details.get("age_bucket")
    ets_label = {"u3": "Пошлина — ЕТС (до 3 лет: 48% от стоимости)",
                 "35": "Пошлина — ЕТС (3–5 лет: € за см³ × объём)",
                 "57": "Пошлина — ЕТС (5–7 лет: € за см³ × объём)",
                 "o7": "Пошлина — ЕТС (старше 7 лет: € за см³ × объём)"}.get(age_bucket, "Пошлина — ЕТС")
    interior_html = (f'<div class="row" style="color:#b26a00">🪑 {escape(car["_interior_note"])}</div>'
                     if car.get("_interior_note") else "")
    month = f".{car['month']:02d}" if car.get("month") else ""

    return CARD_TEMPLATE.format(
        car_idx=car_idx,
        photos_html=photos_html,
        source_class=source_class,
        source=escape(source_label),
        url=escape(car.get("url", "")),
        title=escape(title),
        year=escape(str(car.get("year") or "—")),
        month=month,
        mileage=f"{car['mileage_km']:,} км".replace(",", " ") if car.get("mileage_km") is not None else "—",
        color=escape(display_color(car.get("color"))),
        transmission=escape(car.get("transmission") or "не указано"),
        cc_hp=f"{car.get('cc') or '?'} см³ / {car.get('hp') or '?'} л.с. / {car.get('fuel_code') or '?'}",
        interior_html=interior_html,
        condition_class=condition_class,
        condition_icon=condition_icon,
        condition_note=escape(car.get("_condition_note", "")),
        price_krw=price_krw_text,
        price_rub=price_rub_text,
        price_krw_num=format_money(car.get("price")) if car.get("price") else "—",
        pod_klyuch=pod_klyuch_text,
        total=format_money(details.get("total_rub")),
        total_with_margin=format_money(details.get("total_with_margin_rub")),
        car_price_rub=format_money(details.get("car_price_rub")),
        logistics_rub=format_money(details.get("logistics_rub")),
        fee_rub=format_money(details.get("fee_rub")),
        ets_rub=format_money(details.get("ets_rub")),
        ets_label=escape(ets_label),
        util_rub=format_money(details.get("util_rub")),
        broker_rub=format_money(details.get("broker_rub")),
        bank_commission_rub=format_money(details.get("bank_commission_rub")),
        margin_rub=format_money(details.get("margin_rub")),
    )


LIGHTBOX_CSS = """
  .photo-strip { display: flex; gap: 2px; overflow-x: auto; background: #ddd; }
  .photo-strip img { width: 90px; height: 90px; object-fit: cover; flex: 0 0 auto; cursor: zoom-in; display: block; }
  .no-photo { padding: 30px; text-align: center; color: #999; width: 100%; background: #eee; }
  #lightbox { display: none; position: fixed; inset: 0; background: rgba(0,0,0,0.9); z-index: 1000;
              align-items: center; justify-content: center; flex-direction: column; }
  #lightbox.open { display: flex; }
  #lightbox img { max-width: 90vw; max-height: 78vh; object-fit: contain; }
  #lightbox .lb-counter { color: #fff; margin-top: 10px; font-size: 14px; }
  #lightbox .lb-arrow { position: absolute; top: 50%; transform: translateY(-50%); font-size: 40px;
                         color: #fff; cursor: pointer; user-select: none; padding: 20px; background: rgba(0,0,0,0.3); }
  #lightbox .lb-prev { left: 10px; }
  #lightbox .lb-next { right: 10px; }
  #lightbox .lb-close { position: absolute; top: 20px; right: 20px; font-size: 32px; color: #fff; cursor: pointer; }
  #lightbox .lb-open { position: absolute; bottom: 16px; left: 50%; transform: translateX(-50%);
                        color: #9ecbff; font-size: 13px; background: rgba(0,0,0,0.5); padding: 7px 12px;
                        border-radius: 8px; text-decoration: none; }
  #lightbox .lb-open:hover { color: #fff; text-decoration: underline; }
"""

LIGHTBOX_JS = """
(function() {
  var lb = document.getElementById('lightbox');
  var lbImg = document.getElementById('lb-img');
  var lbCounter = document.getElementById('lb-counter');
  var lbOpen = document.getElementById('lb-open');
  var currentGroup = [];
  var currentIdx = 0;

  function openLightbox(stripEl, idx) {
    var imgs = Array.prototype.slice.call(stripEl.querySelectorAll('img.lightbox-trigger'));
    currentGroup = imgs.map(function(im) { return im.getAttribute('data-full'); });
    currentIdx = idx;
    show();
    lb.classList.add('open');
  }
  function show() {
    lbImg.src = currentGroup[currentIdx];
    lbCounter.textContent = (currentIdx + 1) + ' / ' + currentGroup.length;
    if (lbOpen) lbOpen.href = currentGroup[currentIdx];
  }
  function next() { currentIdx = (currentIdx + 1) % currentGroup.length; show(); }
  function prev() { currentIdx = (currentIdx - 1 + currentGroup.length) % currentGroup.length; show(); }
  function close() { lb.classList.remove('open'); }

  document.querySelectorAll('.photo-strip').forEach(function(strip) {
    strip.querySelectorAll('img.lightbox-trigger').forEach(function(img, idx) {
      img.addEventListener('click', function() {
        openLightbox(strip, parseInt(img.getAttribute('data-idx'), 10));
      });
    });
  });
  document.querySelector('.lb-next').addEventListener('click', next);
  document.querySelector('.lb-prev').addEventListener('click', prev);
  document.querySelector('.lb-close').addEventListener('click', close);
  lb.addEventListener('click', function(e) { if (e.target === lb) close(); });
  document.addEventListener('keydown', function(e) {
    if (!lb.classList.contains('open')) return;
    if (e.key === 'Escape') close();
    if (e.key === 'ArrowRight') next();
    if (e.key === 'ArrowLeft') prev();
  });
})();
"""

PAGE_TEMPLATE = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<title>BMW 3 Series xDrive · Audi A4/A5 quattro · Maserati Q4 — 2022–2023, ≤70 000 км, без ДТП</title>
<style>
  body {{ font-family: -apple-system, Segoe UI, Arial, sans-serif; background: #f4f5f7; margin: 0; padding: 24px; color: #1a1a1a; }}
  h1 {{ margin-bottom: 4px; font-size: 23px; }}
  h2 {{ font-size: 19px; margin: 30px 0 10px; border-bottom: 2px solid #ddd; padding-bottom: 6px; }}
  h3.model {{ font-size: 17px; margin: 22px 0 8px; color: #1a5fb4; }}
  .generated {{ color: #888; font-size: 12px; margin-bottom: 8px; }}
  .stats {{ color: #444; font-size: 13px; margin-bottom: 16px; background: #fff; border-radius: 8px; padding: 12px 16px; overflow-x: auto; }}
  .stats table {{ border-collapse: collapse; }}
  .stats td {{ padding: 2px 10px 2px 0; }}
  .summary {{ background: #fff; border-radius: 10px; padding: 14px 16px; margin-bottom: 24px; overflow-x: auto; }}
  .summary table {{ border-collapse: collapse; width: 100%; font-size: 12px; }}
  .summary th, .summary td {{ border: 1px solid #e0e0e0; padding: 5px 8px; text-align: left; white-space: nowrap; }}
  .summary th {{ background: #f0f0f0; }}
  .notes {{ background: #fff8e1; border: 2px solid #f39c12; border-radius: 10px; padding: 14px 18px; font-size: 13px; color: #7d5a00; margin-bottom: 24px; }}
  .notes ul {{ margin: 6px 0 0 18px; padding: 0; }}
  .notes li {{ margin-bottom: 4px; }}
  .empty {{ background: #fff0f0; border: 1px solid #ffd7d7; border-radius: 8px; padding: 10px 14px; color: #cf222e; margin-bottom: 12px; font-size: 13px; }}
  .warn {{ background: #fff8e1; border: 1px solid #f39c12; border-radius: 8px; padding: 12px 16px; color: #7d5a00; margin-bottom: 16px; font-size: 13px; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(340px, 1fr)); gap: 16px; }}
  .card {{ background: #fff; border-radius: 10px; overflow: hidden; box-shadow: 0 1px 4px rgba(0,0,0,0.12); }}
  {lightbox_css}
  .info {{ padding: 12px 14px; }}
  .info h3 {{ margin: 6px 0; font-size: 15px; }}
  .info h3 a {{ color: #1a1a1a; text-decoration: none; }}
  .info h3 a:hover {{ text-decoration: underline; }}
  .badge {{ display: inline-block; font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 10px; color: #fff; }}
  .src-encar {{ background: #eb5757; }}
  .src-heydealer {{ background: #f2994a; }}
  .src-kcar {{ background: #2c3e50; }}
  .src-kb {{ background: #2f80ed; }}
  .src-sk {{ background: #0064ff; }}
  .src-other {{ background: #828282; }}
  .row {{ font-size: 13px; color: #333; margin: 4px 0; }}
  .price {{ color: #666; }}
  .total {{ font-weight: 700; font-size: 14px; color: #1a5fb4; }}
  .cond-clean {{ color: #1a7f37; }}
  .cond-minor {{ color: #b26a00; }}
  .cond-unknown {{ color: #999; }}
  .breakdown {{ margin: 6px 0; font-size: 12px; }}
  .breakdown summary {{ cursor: pointer; color: #1a5fb4; font-size: 13px; }}
  .breakdown-table {{ width: 100%; border-collapse: collapse; margin-top: 6px; font-size: 11px; color: #555; }}
  .breakdown-table td {{ padding: 2px 4px; border-bottom: 1px solid #f0f0f0; }}
  .breakdown-table .total-row td {{ border-top: 2px solid #ccc; color: #1a1a1a; }}
  a {{ color: #2f80ed; text-decoration: none; font-size: 13px; }}
  a:hover {{ text-decoration: underline; }}
  .open-btn {{ display: inline-block; margin-top: 6px; padding: 6px 10px; background: #2f80ed; color: #fff !important;
               border-radius: 6px; text-decoration: none; font-size: 12px; }}
  .open-btn:hover {{ background: #1a5fb4; }}
  .rejected-table {{ width: 100%; border-collapse: collapse; background: #fff; font-size: 12px; }}
  .rejected-table th, .rejected-table td {{ border: 1px solid #e0e0e0; padding: 6px 8px; text-align: left; }}
  .rejected-table th {{ background: #f0f0f0; }}
  .rates {{ font-size: 12px; color: #999; margin-top: 28px; }}
</style>
</head>
<body>
<h1>BMW 3 Series xDrive (белый салон) · Audi A4/A5 quattro · Maserati Ghibli Q4 / Levante</h1>
<div class="generated">2022–2023 г.в., пробег ≤ 70 000 км, без ДТП. Сформировано: {generated_at}. Клик по фото — галерея (стрелки/Esc). Источники: Encar, HeyDealer, K Car, KB ChaChaCha.</div>
<div class="stats">{stats_html}</div>
<h2 style="border:none;margin-top:0">Сводная таблица</h2>
<div class="summary">{summary_html}</div>
<div class="notes"><b>Примечания:</b><ul>{notes_html}</ul></div>
{model_blocks_html}
<h2>Требует проверки — статус не подтверждён данными площадок ({check_count} шт.)</h2>
<div class="warn">В основные списки не включены. Перед решением проверить вручную: 성능점검표 (окрасы/ДТП), страховую историю (보험처리 이력), юридическую чистоту.</div>
{check_html}
<h2>Исключённые — ДТП/страховые выплаты/окрасы/не полный привод ({excl_count} шт.)</h2>
{excl_html}
<div class="rates">Курсы ЦБ РФ ({rates_date}): {rates_text} · Сырые данные: data.json + data.csv рядом с отчётом</div>

<div id="lightbox">
  <span class="lb-close">×</span>
  <span class="lb-arrow lb-prev">‹</span>
  <img id="lb-img" src="" alt="">
  <span class="lb-arrow lb-next">›</span>
  <div class="lb-counter" id="lb-counter"></div>
  <a id="lb-open" class="lb-open" href="#" target="_blank" rel="noopener">Открыть в полном размере ↗</a>
</div>
<script>
{lightbox_js}
</script>
</body>
</html>
"""


def _cards(cars: list, car_idx: int, embed: bool) -> tuple:
    parts = []
    for c in cars:
        car_idx += 1
        local = download_photos_local(c)
        photos = photos_to_embed(local) if embed else local
        parts.append(render_card(c, car_idx, photos))
    return "".join(parts), car_idx


def _excluded_table(items: list) -> str:
    if not items:
        return '<div class="empty">Исключённых нет.</div>'
    rows = []
    for it in items:
        label = SOURCE_LABELS.get(it.get("source"), (it.get("source"), ""))[0]
        rows.append(
            f"<tr><td>{escape(label)}</td><td>{escape(str(it.get('model') or '—'))}</td>"
            f"<td>{escape(str(it.get('year') or '—'))}</td>"
            f"<td>{escape(str(it.get('mileage_km') or '—'))}</td>"
            f"<td>{escape(str(it.get('trim') or '—'))}</td>"
            f"<td>{escape(it.get('reasons') or '')}</td>"
            f"<td><a href='{escape(it.get('url') or '')}' target='_blank' rel='noopener'>лот →</a></td></tr>"
        )
    return ('<table class="rejected-table"><tr><th>Площадка</th><th>Модель</th><th>Год</th><th>Пробег</th>'
            '<th>Комплектация</th><th>Причина</th><th>Ссылка</th></tr>'
            + "".join(rows) + "</table>")


def build_html(data: dict, embed: bool = False) -> Path:
    kept = data.get("kept", [])
    check = data.get("needs_check", [])
    excl = data.get("excluded", [])
    models = [f"{m['brand']} {m['model']}" for m in data.get("models", [])]

    by_model = {}
    for c in kept:
        by_model.setdefault(c.get("_query_model", "?"), []).append(c)

    # статистика
    stats_rows = []
    src = data.get("sources", {})
    for skey, label in (("encar", "Encar"), ("heydealer", "HeyDealer"), ("kcar", "KCar")):
        info = src.get(skey, {})
        if info.get("error"):
            stats_rows.append((label, f"недоступна: {info['error']}"))
        else:
            stats_rows.append((label, f"в основном списке: {sum(1 for c in kept if c.get('source') == skey)}"))
    kb = src.get("kbchachacha") or {}
    if isinstance(kb, dict) and any(isinstance(v, dict) and v.get("error") for v in kb.values()):
        errs = {k: v["error"] for k, v in kb.items() if isinstance(v, dict) and v.get("error")}
        stats_rows.append(("KB ChaChaCha", f"недоступна: {list(errs.values())[0][:120]}"))
    elif isinstance(kb, dict):
        stats_rows.append(("KB ChaChaCha", f"воронка: {sum(v.get('raw_matches', 0) for v in kb.values() if isinstance(v, dict))} (цвет/ДТП не проверялись)"))
    stats_html = "<table>" + "".join(f"<tr><td><b>{escape(k)}</b></td><td>{escape(v)}</td></tr>" for k, v in stats_rows) + "</table>"

    # сводная таблица
    srows = []
    for c in kept:
        d = c.get("_price_details") or {}
        label = SOURCE_LABELS.get(c.get("source"), (c.get("source"), ""))[0]
        srows.append(
            f"<tr><td>{escape(str(c.get('_query_model') or '—'))}</td><td>{escape(label)}</td>"
            f"<td>{escape(str(c.get('mileage_km') or '—'))}</td>"
            f"<td>{escape(str(c.get('trim') or '—'))}</td>"
            f"<td>{escape(display_color(c.get('color')))}</td>"
            f"<td>{format_money(c.get('price')) if c.get('price') else '—'}</td>"
            f"<td>{format_money(c.get('_price_rub')) if c.get('_price_rub') else '—'}</td>"
            f"<td><b>{format_money((d.get('total_with_margin_rub') or d.get('total_rub'))) if d else '—'}</b></td>"
            f"<td><a href='{escape(c.get('url', ''))}' target='_blank' rel='noopener'>лот →</a></td></tr>"
        )
    summary_html = (
        "<table><tr><th>Модель</th><th>Площадка</th><th>Пробег, км</th><th>Комплектация</th><th>Цвет</th>"
        "<th>Цена, ₩</th><th>Цена, ₽ (ЦБ)</th><th>Под ключ, ₽</th><th>Ссылка</th></tr>"
        + ("".join(srows) if srows else "<tr><td colspan='9'>В основные списки не попало ни одной машины — см. блоки ниже.</td></tr>")
        + "</table>"
    )

    notes = [
        "<b>Отбор (по ТЗ)</b>: 2022–2023, пробег ≤ 70 000 км, без ДТП. BMW 3 Series — только xDrive "
        "(полный привод), Audi A4/A5 — только quattro, Maserati — только Q4 (Ghibli) / все полный привод (Levante).",
        "<b>Белый салон BMW 3 Series</b>: цвет салона машинно не отдаётся ни одной площадкой — на карточках "
        "3 Series стоит пометка «проверить по фото»; в лайтбоксе есть фото интерьеров.",
        "<b>Без ДТП</b> (무사고): Encar — 성능점검표 (accdient/окрасы из TABLE-формата); HeyDealer — carhistory "
        "(0 страховых случаев); KCar — флаг площадки. Страховые выплаты (보험처리 이력) машинно — только "
        "HeyDealer; у Encar при TABLE-инспекции страховая = «требует проверки» (car365.go.kr по номеру).",
        "<b>Encar</b>: API в кулдауне на момент сбора (404 после серии запросов за предыдущие дни) — лоты "
        "Encar будут догружены отдельным прогоном (patch), когда API отпустит.",
        "<b>Цены</b>: вон + ₽ по курсу ЦБ; «под ключ» — раскладка по статьям той же логикой, что боевые "
        "посты (customs_calculator.py + config.py). Пошлина — ЕТС: до 3 лет 48% от стоимости, 3–5 лет €/см³.",
    ]
    notes_html = "".join(f"<li>{n}</li>" for n in notes)

    car_idx = 0
    blocks = []
    for model in models:
        cars = by_model.get(model, [])
        blocks.append(f'<h3 class="model">{escape(model)} ({len(cars)})</h3>')
        if cars:
            cards, car_idx = _cards(cars, car_idx, embed)
            blocks.append(f'<div class="grid">{cards}</div>')
        else:
            blocks.append(f'<div class="empty">По модели «{escape(model)}» в основной список ничего не прошло — '
                          f'см. воронку по площадкам, «требует проверки» и «исключённые».</div>')
    model_blocks_html = "".join(blocks)

    if check:
        cards, car_idx = _cards(check, car_idx, embed)
        check_html = f'<div class="grid">{cards}</div>'
    else:
        check_html = '<div class="empty">Не проверенных карточек нет.</div>'

    excl_html = _excluded_table(excl)

    rates_text = (f"₩→₽ {data['rates']['krw_rub']:.6f} · $→₽ {data['rates']['usd_rub']:.2f} · "
                  f"€→₽ {data['rates']['eur_rub']:.2f}"
                  + (" (живой курс ЦБ)" if data.get("rates_source") == "cbr" else " (ЗАПАСНЫЕ — ЦБ недоступен!)"))

    html = PAGE_TEMPLATE.format(
        generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
        rates_date=datetime.now().strftime("%d.%m.%Y"),
        stats_html=stats_html,
        summary_html=summary_html,
        notes_html=notes_html,
        model_blocks_html=model_blocks_html,
        check_count=len(check),
        check_html=check_html,
        excl_count=len(excl),
        excl_html=excl_html,
        rates_text=escape(rates_text),
        lightbox_css=LIGHTBOX_CSS,
        lightbox_js=LIGHTBOX_JS,
    )
    out_path = OUT_DIR / "report_embed.html" if embed else HTML_PATH
    out_path.write_text(html, encoding="utf-8")
    logger.info(f"HTML готов: {out_path}")
    return out_path


CSV_COLUMNS = ["model", "source", "external_id", "year", "month", "mileage_km", "trim",
               "cc", "hp", "fuel_code", "color", "price_krw", "price_rub_cbr",
               "pod_klyuch_sebestoimost_rub", "pod_klyuch_s_komissiey_rub",
               "condition_status", "condition_note", "url"]


def export_json_csv(data: dict) -> None:
    JSON_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    with CSV_PATH.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(CSV_COLUMNS)
        for section in ("kept", "needs_check"):
            for c in data.get(section, []):
                d = c.get("_price_details") or {}
                writer.writerow([
                    c.get("_query_model"), c.get("source"), c.get("external_id"), c.get("year"), c.get("month"),
                    c.get("mileage_km"), c.get("trim"), c.get("cc"), c.get("hp"), c.get("fuel_code"),
                    display_color(c.get("color")), c.get("price"), c.get("_price_rub"),
                    d.get("total_rub"), d.get("total_with_margin_rub"),
                    {"clean": "ok", "unknown": "ТРЕБУЕТ ПРОВЕРКИ"}.get(c.get("_condition_status"), c.get("_condition_status")),
                    c.get("_condition_note"), c.get("url"),
                ])
        for e in data.get("excluded", []):
            writer.writerow([
                e.get("model"), e.get("source"), "", e.get("year"), "", e.get("mileage_km"),
                e.get("trim"), "", "", "", display_color(e.get("color")), "", "", "", "",
                "ИСКЛЮЧЁН", e.get("reasons"), e.get("url"),
            ])
    logger.info(f"JSON/CSV готовы: {JSON_PATH}, {CSV_PATH}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--embed-photos", action="store_true",
                        help="самодостаточный report_embed.html — фото внутри файла (base64)")
    args = parser.parse_args()
    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    PHOTOS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = build_html(data, embed=args.embed_photos)
    export_json_csv(data)
    print(f"Готово: {out_path}")
