# -*- coding: utf-8 -*-
"""
build_multi_report.py — мульти-модельный отчёт (НЕ публикация) по корейским
площадкам (Encar / HeyDealer / K Car / KB ChaChaCha), 2022-2023 г.в.,
пробег ≤ 70 000 км, без ДТП.

МОДЕЛИ:
- BMW 3 Series (xDrive, белый салон — отмечается пометкой, машинно не проверяется)
- Audi A4 quattro / Audi A5 quattro (только quattro-тримы)
- Maserati Ghibli Q4 / Levante (только полный привод)

Отбор (по ТЗ): без ДТП; Encar/HeyDealer/KCar дают данные машинно,
страховые выплаты (보험처리 이력) машинно — только HeyDealer; у Encar при
TABLE-инспекции проверяются ДТП/окрасы, страховая — «требует проверки».
AWD-фильтры по тексту трима (quattro/Q4/xDrive — у Audi/Maserati без AWD-трима
исключение).

Цена: вон + ₽ по курсу ЦБ + «под ключ» (calc_price из build_bmw_x4_report.py).

Запуск:
    python build_multi_report.py
"""

import json
import logging
import time
from pathlib import Path

import requests

import encar_scraper
import heydealer_scraper
import kbchachacha_target_adapter
import kcar_scraper
import config
from encar_test_scraper import DETAIL_URL as ENCAR_DETAIL_URL
from encar_test_scraper import HEADERS as ENCAR_HEADERS
from encar_test_scraper import fetch_diagnosis_and_inspection
from login_gate import LoginRequiredError
from rates import fetch_cbr_rates

# переиспользуем проверенные функции из build_renault_qm6_report.py
from build_renault_qm6_report import (  # noqa: E402
    _hp_ok, _sort, calc_price, classify_encar, classify_heydealer,
    classify_kcar, enrich_encar_full, fill_missing_spec_by_cc, simple_price_rub,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("build_multi_report")

OUT_DIR = Path(__file__).resolve().parent / "multi_report"
DATA_PATH = OUT_DIR / "collected.json"

MODELS = [
    {"brand": "BMW", "model": "3 Series"},
    {"brand": "Audi", "model": "A4"},
    {"brand": "Audi", "model": "A5"},
    {"brand": "Maserati", "model": "Ghibli"},
    {"brand": "Maserati", "model": "Levante"},
]
TARGET = {"year_from": 2022, "year_to": 2023, "mileage_max": 70000}


def awd_ok(car: dict) -> tuple:
    """(прошёл ли AWD-фильтр, причина если нет). BMW 3 Series — только xDrive;
    Audi — только quattro; Ghibli — только Q4; Levante — все полный привод."""
    trim = (car.get("trim") or "").lower()
    model = (car.get("model") or "").lower()
    if model == "3 series":
        if "xdrive" in trim or "엑스드라이브" in trim:
            return True, None
        return False, "не xDrive (по ТЗ только полный привод)"
    if model == "a4" or model == "a5":
        if "quattro" in trim or "콰트로" in trim or "s4" in trim or "rs4" in trim:
            return True, None
        return False, "не quattro (по ТЗ только полный привод)"
    if model == "ghibli":
        if "q4" in trim or "큐4" in trim:
            return True, None
        return False, "не Q4 (по ТЗ только полный привод)"
    return True, None


def collect_source(source_name: str, search_fn, classify_fn, rates: dict, confirm_login: bool = False) -> tuple:
    """Прогон всех моделей по одному источнику. Возвращает
    (kept, needs_check, excluded, error)."""
    kept, needs_check, excluded = [], [], []
    for m in MODELS:
        target = {**m, **TARGET}
        if confirm_login:
            target["allow_fresh_login"] = True
        try:
            cars = search_fn(target, logger)
        except LoginRequiredError as error:
            logger.error(f"{source_name}: {error}")
            return kept, needs_check, excluded, str(error)
        except Exception as error:
            logger.error(f"{source_name} ({m['brand']} {m['model']}): {error}")
            continue

        for c in cars:
            c["model"] = m["model"]
            c["_query_model"] = f"{m['brand']} {m['model']}"
        cars = [fill_missing_spec_by_cc(c) for c in cars]
        cars = [c for c in cars if _hp_ok(c)]

        for car in cars:
            ok, reason = awd_ok(car)
            if not ok:
                excluded.append({"source": source_name, "model": car["_query_model"],
                                 "trim": car.get("trim"), "year": car.get("year"),
                                 "mileage_km": car.get("mileage_km"), "reasons": reason,
                                 "url": car.get("url")})
                continue
            status, note = classify_fn(car)
            car["_condition_status"] = status
            car["_condition_note"] = note
            if car["_query_model"] == "BMW 3 Series":
                car["_interior_note"] = "белый салон — проверить по фото (машинно не отдаётся)"
            car["_price_rub"] = simple_price_rub(car.get("price"), rates["krw_rub"])
            car["_price_details"] = calc_price(car, rates)
            if status == "clean":
                kept.append(car)
            elif status == "unknown":
                needs_check.append(car)
            else:
                excluded.append({"source": source_name, "model": car["_query_model"],
                                 "trim": car.get("trim"), "year": car.get("year"),
                                 "mileage_km": car.get("mileage_km"), "color": car.get("color"),
                                 "reasons": note, "url": car.get("url")})
        logger.info(f"{source_name} {m['brand']} {m['model']}: {len(cars)} после спек/AWD")
    return kept, needs_check, excluded, None


def collect_encar_full(rates: dict) -> tuple:
    """Encar с полным обогащением (фото, цвет, VIN, инспекция)."""
    kept, needs_check, excluded = [], [], []
    for m in MODELS:
        target = {**m, **TARGET}
        try:
            cars = encar_scraper.search_target_model(target, logger)
        except Exception as error:
            logger.error(f"encar ({m['brand']} {m['model']}): {error}")
            continue
        for c in cars:
            c["model"] = m["model"]
            c["_query_model"] = f"{m['brand']} {m['model']}"
        cars = [fill_missing_spec_by_cc(c) for c in cars]
        cars = [c for c in cars if _hp_ok(c)]
        logger.info(f"encar {m['brand']} {m['model']}: {len(cars)} кандидатов после спек")

        for car in cars:
            ok, reason = awd_ok(car)
            if not ok:
                excluded.append({"source": "encar", "model": car["_query_model"],
                                 "trim": car.get("trim"), "year": car.get("year"),
                                 "mileage_km": car.get("mileage_km"), "reasons": reason,
                                 "url": car.get("url")})
                continue
            car = enrich_encar_full(car)
            status, note = classify_encar(car)
            car["_condition_status"] = status
            car["_condition_note"] = note
            if car["_query_model"] == "BMW 3 Series":
                car["_interior_note"] = "белый салон — проверить по фото (машинно не отдаётся)"
            car["_price_rub"] = simple_price_rub(car.get("price"), rates["krw_rub"])
            car["_price_details"] = calc_price(car, rates)
            if status == "clean":
                kept.append(car)
            elif status == "unknown":
                needs_check.append(car)
            else:
                excluded.append({"source": "encar", "model": car["_query_model"],
                                 "trim": car.get("trim"), "year": car.get("year"),
                                 "mileage_km": car.get("mileage_km"), "color": car.get("color"),
                                 "reasons": note, "url": car.get("url")})
        time.sleep(1)
    return kept, needs_check, excluded, None


if __name__ == "__main__":
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    rates = fetch_cbr_rates()
    logger.info(f"Курс ЦБ: krw_rub={rates['krw_rub']:.6f} (источник: {rates.get('_source')})")

    e_kept, e_check, e_exc, e_err = collect_encar_full(rates)
    h_kept, h_check, h_exc, h_err = collect_source("heydealer", heydealer_scraper.search_target_model,
                                                   classify_heydealer, rates, confirm_login=True)
    k_kept, k_check, k_exc, k_err = collect_source("kcar", kcar_scraper.search_target_model,
                                                   classify_kcar, rates, confirm_login=True)
    kb_funnel = {}
    for m in MODELS:
        target = {**m, **TARGET}
        try:
            cars = kbchachacha_target_adapter.search_target_model(target, logger)
            kb_funnel[f"{m['brand']} {m['model']}"] = {"raw_matches": len([c for c in cars if _hp_ok(c)]), "error": None}
        except Exception as error:
            kb_funnel[f"{m['brand']} {m['model']}"] = {"raw_matches": 0, "error": str(error)}

    kept = _sort(e_kept + h_kept + k_kept)
    needs_check = _sort(e_check + h_check + k_check)
    excluded = e_exc + h_exc + k_exc

    result = {
        "rates": {k: rates[k] for k in ("krw_rub", "usd_rub", "eur_rub", "cny_rub")},
        "rates_source": rates.get("_source"),
        "target": TARGET, "models": MODELS,
        "sources": {"encar": {"error": e_err}, "heydealer": {"error": h_err},
                    "kcar": {"error": k_err}, "kbchachacha": kb_funnel},
        "kept": kept, "needs_check": needs_check, "excluded": excluded,
    }
    DATA_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    logger.info(f"=== Итог: основной {len(kept)}, проверка {len(needs_check)}, исключены {len(excluded)} ===")
    logger.info(f"Данные сохранены: {DATA_PATH}")
