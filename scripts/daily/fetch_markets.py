from __future__ import annotations

import json
import urllib.parse

from common import (
    CONFIG_DIR,
    CONTENT_DIR,
    clean_text,
    get_json,
    load_json,
    now_local,
    write_front_matter,
)

WEATHER_CODES = {
    0: ("晴", "☀️"),
    1: ("大部晴朗", "🌤️"),
    2: ("局部多云", "⛅"),
    3: ("阴", "☁️"),
    45: ("雾", "🌫️"),
    48: ("雾凇", "🌫️"),
    51: ("小毛毛雨", "🌦️"),
    53: ("毛毛雨", "🌦️"),
    55: ("强毛毛雨", "🌧️"),
    56: ("冻毛毛雨", "🌧️"),
    57: ("强冻毛毛雨", "🌧️"),
    61: ("小雨", "🌧️"),
    63: ("中雨", "🌧️"),
    65: ("大雨", "🌧️"),
    66: ("冻雨", "🌧️"),
    67: ("强冻雨", "🌧️"),
    71: ("小雪", "❄️"),
    73: ("中雪", "❄️"),
    75: ("大雪", "❄️"),
    77: ("雪粒", "🌨️"),
    80: ("阵雨", "🌦️"),
    81: ("强阵雨", "🌧️"),
    82: ("暴雨", "⛈️"),
    85: ("阵雪", "🌨️"),
    86: ("强阵雪", "🌨️"),
    95: ("雷暴", "⛈️"),
    96: ("雷暴伴冰雹", "⛈️"),
    99: ("强雷暴伴冰雹", "⛈️"),
}

FX_NAMES = {
    "USD": "美元",
    "EUR": "欧元",
    "JPY": "日元",
    "HKD": "港币",
    "GBP": "英镑",
    "AUD": "澳元",
    "CAD": "加元",
    "SGD": "新加坡元",
    "KRW": "韩元",
}


def _weather_desc(code) -> tuple[str, str]:
    try:
        return WEATHER_CODES.get(int(code), ("未知", "🌡️"))
    except (TypeError, ValueError):
        return ("未知", "🌡️")


def _aqi_text(aqi) -> str:
    try:
        value = float(aqi)
    except (TypeError, ValueError):
        return "未知"
    if value <= 50:
        return "优"
    if value <= 100:
        return "良"
    if value <= 150:
        return "轻度污染"
    if value <= 200:
        return "中度污染"
    if value <= 300:
        return "重度污染"
    return "严重污染"


def _weather_from_daily(city: dict, daily: dict, idx: int = 0, historical: bool = False):
    """Build a weather dict from Open-Meteo daily arrays (current forecast or archive)."""
    dates = daily.get("time") or []
    codes = daily.get("weather_code") or daily.get("weathercode") or []
    tmax = daily.get("temperature_2m_max") or []
    tmin = daily.get("temperature_2m_min") or []
    tmean = daily.get("temperature_2m_mean") or []
    precip_prob = daily.get("precipitation_probability_max") or []
    precip_sum = daily.get("precipitation_sum") or []
    wind = daily.get("wind_speed_10m_max") or []
    if not dates or idx >= len(dates):
        return None
    code = codes[idx] if idx < len(codes) else None
    desc, icon = _weather_desc(code)
    day = str(dates[idx])
    weather = {
        "city": city.get("name") or "上海",
        "updated_at": day if historical else day,
        "temperature": (tmean[idx] if idx < len(tmean) else None) if historical else None,
        "apparent_temperature": None,
        "humidity": "—" if historical else None,
        "wind_speed": wind[idx] if idx < len(wind) else None,
        "description": desc,
        "icon": icon,
        "forecast": [],
    }
    if historical:
        weather["historical"] = True
        weather["temperature"] = tmean[idx] if idx < len(tmean) else None
        weather["apparent_temperature"] = weather["temperature"]
        weather["tmin"] = tmin[idx] if idx < len(tmin) else None
        weather["tmax"] = tmax[idx] if idx < len(tmax) else None
        weather["precip"] = precip_sum[idx] if idx < len(precip_sum) else None
    return weather


def _fetch_weather_archive(cfg: dict, date_str: str):
    city = cfg.get("city") or {}
    lat = city.get("latitude", 31.2304)
    lon = city.get("longitude", 121.4737)
    tz = city.get("timezone") or "Asia/Shanghai"
    params = urllib.parse.urlencode(
        {
            "latitude": lat,
            "longitude": lon,
            "start_date": date_str,
            "end_date": date_str,
            "daily": "weather_code,temperature_2m_mean,temperature_2m_max,temperature_2m_min,precipitation_sum,wind_speed_10m_max",
            "timezone": tz,
        }
    )
    data = get_json("https://archive-api.open-meteo.com/v1/archive?" + params, timeout=25, retries=2)
    daily = data.get("daily") or {}
    weather = _weather_from_daily(city, daily, 0, historical=True)
    if not weather:
        return None

    # Historical air quality is optional.
    try:
        aq_params = urllib.parse.urlencode(
            {
                "latitude": lat,
                "longitude": lon,
                "start_date": date_str,
                "end_date": date_str,
                "hourly": "pm2_5,pm10,us_aqi",
                "timezone": tz,
            }
        )
        aq = get_json("https://air-quality-api.open-meteo.com/v1/air-quality?" + aq_params, timeout=25, retries=1)
        hourly = aq.get("hourly") or {}
        aqi_values = [v for v in (hourly.get("us_aqi") or []) if isinstance(v, (int, float))]
        if aqi_values:
            aqi = max(aqi_values)
            pm25 = [v for v in (hourly.get("pm2_5") or []) if isinstance(v, (int, float))]
            pm10 = [v for v in (hourly.get("pm10") or []) if isinstance(v, (int, float))]
            weather["aqi"] = {
                "us_aqi": round(aqi),
                "pm2_5": round(max(pm25), 1) if pm25 else "—",
                "pm10": round(max(pm10), 1) if pm10 else "—",
                "text": _aqi_text(aqi),
            }
    except Exception:
        pass
    return weather


def _fetch_weather(cfg: dict):
    city = cfg.get("city") or {}
    lat = city.get("latitude", 31.2304)
    lon = city.get("longitude", 121.4737)
    tz = city.get("timezone") or "Asia/Shanghai"
    params = urllib.parse.urlencode(
        {
            "latitude": lat,
            "longitude": lon,
            "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "timezone": tz,
            "forecast_days": 7,
        }
    )
    data = get_json("https://api.open-meteo.com/v1/forecast?" + params, timeout=20, retries=2)
    current = data.get("current") or {}
    daily = data.get("daily") or {}

    code = current.get("weather_code", current.get("weathercode"))
    desc, icon = _weather_desc(code)
    weather = {
        "city": city.get("name") or "上海",
        "updated_at": str(current.get("time") or "").replace("T", " "),
        "temperature": current.get("temperature_2m"),
        "apparent_temperature": current.get("apparent_temperature"),
        "humidity": current.get("relative_humidity_2m"),
        "wind_speed": current.get("wind_speed_10m"),
        "description": desc,
        "icon": icon,
        "forecast": [],
    }

    dates = daily.get("time") or []
    codes = daily.get("weather_code") or daily.get("weathercode") or []
    tmax = daily.get("temperature_2m_max") or []
    tmin = daily.get("temperature_2m_min") or []
    precip = daily.get("precipitation_probability_max") or []
    for idx, day in enumerate(dates[:7]):
        try:
            d_code = codes[idx] if idx < len(codes) else None
            d_desc, d_icon = _weather_desc(d_code)
            weather["forecast"].append(
                {
                    "date": str(day)[5:],
                    "description": d_desc,
                    "icon": d_icon,
                    "tmax": tmax[idx] if idx < len(tmax) else None,
                    "tmin": tmin[idx] if idx < len(tmin) else None,
                    "precip": precip[idx] if idx < len(precip) else None,
                }
            )
        except Exception:
            continue

    # Air quality is optional.
    try:
        aq_params = urllib.parse.urlencode(
            {
                "latitude": lat,
                "longitude": lon,
                "current": "pm2_5,pm10,us_aqi",
                "timezone": tz,
            }
        )
        aq = get_json("https://air-quality-api.open-meteo.com/v1/air-quality?" + aq_params, timeout=20, retries=1)
        aq_current = aq.get("current") or {}
        if aq_current.get("us_aqi") is not None:
            aqi = aq_current.get("us_aqi")
            weather["aqi"] = {
                "us_aqi": aqi,
                "pm2_5": aq_current.get("pm2_5"),
                "pm10": aq_current.get("pm10"),
                "text": _aqi_text(aqi),
            }
    except Exception:
        pass
    return weather


def _fetch_fx(cfg: dict, date_str: str | None = None):
    base = cfg.get("base") or "CNY"
    targets = cfg.get("targets") or ["USD", "EUR", "JPY", "HKD", "GBP"]
    params = urllib.parse.urlencode({"from": base, "to": ",".join(targets)})
    if date_str:
        # Frankfurter can return 404 on weekends/holidays; walk back to the latest business day.
        from datetime import datetime, timedelta

        day = datetime.strptime(date_str, "%Y-%m-%d")
        data = None
        for offset in range(0, 6):
            probe = (day - timedelta(days=offset)).strftime("%Y-%m-%d")
            try:
                data = get_json(f"https://api.frankfurter.app/{probe}?" + params, timeout=20, retries=1)
                break
            except Exception:
                continue
        if not data:
            raise RuntimeError(f"no fx data for {date_str}")
    else:
        data = get_json("https://api.frankfurter.app/latest?" + params, timeout=20, retries=2)
    rates_raw = data.get("rates") or {}
    rows = []
    for target in targets:
        if target not in rates_raw:
            continue
        try:
            rate = float(rates_raw[target])
            if rate <= 0:
                continue
            rows.append(
                {
                    "target": target,
                    "name": FX_NAMES.get(target, target),
                    "pair": f"{base} → {target}",
                    "rate": f"{rate:.4f}",
                    "inverse": f"1 {target} = {1 / rate:.4f} {base}",
                }
            )
        except (TypeError, ValueError):
            continue
    if not rows:
        return None
    return {
        "base": base,
        "base_name": "人民币" if base == "CNY" else base,
        "date": data.get("date") or "",
        "rates": rows,
    }


def _fetch_crypto(cfg: list, date_str: str | None = None, usd_cny: float | None = None):
    if not cfg:
        return []
    if date_str:
        from datetime import datetime

        day = datetime.strptime(date_str, "%Y-%m-%d").strftime("%d-%m-%Y")
        rows = []
        for idx, item in enumerate(cfg):
            coin_id = item.get("id")
            if not coin_id:
                continue
            if idx:
                import time

                time.sleep(1.2)
            url = (
                f"https://api.coingecko.com/api/v3/coins/{urllib.parse.quote(str(coin_id))}/history?"
                + urllib.parse.urlencode({"date": day, "localization": "false"})
            )
            try:
                data = get_json(url, timeout=25, retries=2)
            except Exception as exc:  # noqa: BLE001
                raise RuntimeError(f"{coin_id}: {exc}") from exc
            market = data.get("market_data") if isinstance(data, dict) else None
            if not isinstance(market, dict):
                continue
            prices = market.get("current_price") or {}
            price_usd = prices.get("usd")
            price_cny = prices.get("cny")
            if price_cny is None and isinstance(price_usd, (int, float)) and usd_cny:
                price_cny = price_usd * usd_cny
            change = market.get("price_change_percentage_24h")
            rows.append(
                {
                    "id": coin_id,
                    "symbol": item.get("symbol") or str(coin_id).upper(),
                    "name": item.get("name") or str(coin_id).title(),
                    "price_cny": f"{price_cny:,.0f}" if isinstance(price_cny, (int, float)) else "—",
                    "price_usd": f"{price_usd:,.0f}" if isinstance(price_usd, (int, float)) else "—",
                    "change_24h": f"{change:+.2f}%" if isinstance(change, (int, float)) else "—",
                    "up": bool(isinstance(change, (int, float)) and change >= 0),
                }
            )
        return rows
    ids = [str(item.get("id")) for item in cfg if item.get("id")]
    if not ids:
        return []
    params = urllib.parse.urlencode(
        {
            "ids": ",".join(ids),
            "vs_currencies": "cny,usd",
            "include_24hr_change": "true",
            "include_last_updated_at": "true",
        }
    )
    data = get_json("https://api.coingecko.com/api/v3/simple/price?" + params, timeout=20, retries=2)
    rows = []
    for item in cfg:
        coin_id = item.get("id")
        values = data.get(coin_id) if isinstance(data, dict) else None
        if not isinstance(values, dict):
            continue
        price_cny = values.get("cny")
        price_usd = values.get("usd")
        change = values.get("cny_24h_change", values.get("usd_24h_change"))
        rows.append(
            {
                "id": coin_id,
                "symbol": item.get("symbol") or str(coin_id).upper(),
                "name": item.get("name") or str(coin_id).title(),
                "price_cny": f"{price_cny:,.0f}" if isinstance(price_cny, (int, float)) else "—",
                "price_usd": f"{price_usd:,.0f}" if isinstance(price_usd, (int, float)) else "—",
                "change_24h": f"{change:+.2f}%" if isinstance(change, (int, float)) else "—",
                "up": bool(isinstance(change, (int, float)) and change >= 0),
            }
        )
    return rows


def fetch(date_str: str, force: bool = False, historical: bool = False) -> tuple[str, str]:
    post_path = CONTENT_DIR / "daily" / "markets" / f"{date_str}.md"
    if post_path.exists() and not force:
        return "skipped", f"already exists: {post_path.name}"

    config = load_json(CONFIG_DIR / "daily" / "markets.json", {}) or {}
    notes = []
    weather = None
    fx = None
    crypto = []

    try:
        weather = _fetch_weather_archive(config, date_str) if historical else _fetch_weather(config)
    except Exception as exc:  # noqa: BLE001
        notes.append(f"weather failed: {exc}")
    try:
        fx = _fetch_fx(config.get("fx") or {}, date_str=date_str if historical else None)
    except Exception as exc:  # noqa: BLE001
        notes.append(f"fx failed: {exc}")
    usd_cny = None
    if isinstance(fx, dict):
        for row in fx.get("rates") or []:
            if row.get("target") == "USD":
                try:
                    rate = float(row.get("rate"))
                    if rate > 0:
                        usd_cny = 1 / rate
                except (TypeError, ValueError):
                    pass
                break
    try:
        crypto = _fetch_crypto(config.get("crypto") or [], date_str if historical else None, usd_cny=usd_cny)
    except Exception as exc:  # noqa: BLE001
        notes.append(f"crypto failed: {exc}")

    if not weather and not fx and not crypto:
        return "warning", "; ".join(notes) or "all market sources unavailable"

    generated_at = now_local().strftime("%Y-%m-%d %H:%M")
    front_matter = {
        "title": f"天气·汇率·行情 · {date_str}",
        "date": f"{date_str}T08:05:00+08:00",
        "type": "markets",
        "categories": ["天气汇率行情"],
        "tags": ["天气", "汇率", "行情"],
        "description": "每日天气、空气质量、人民币参考汇率与加密货币行情快照。",
        "searchHidden": True,
        "historical": bool(historical),
        "generated_at": generated_at,
        "weather": weather,
        "fx": fx,
        "crypto": crypto,
        "disclaimer": "天气与空气质量来自 Open-Meteo，汇率为欧洲央行参考汇率（Frankfurter），加密货币行情来自 CoinGecko；数据仅供参考，不构成投资建议。",
    }
    write_front_matter(post_path, front_matter)
    parts = []
    if weather:
        parts.append("weather")
    if fx:
        parts.append("fx")
    if crypto:
        parts.append(f"{len(crypto)} crypto")
    msg = ", ".join(parts)
    if notes:
        msg += "; " + "; ".join(notes)
    return "ok", msg