"""
Terrace crop knowledge base helpers (standard library only).

data/terrace_crops.json holds the 30 terrace crops of EcoTerrace. This module scores how well a
crop fits a garden (temperature, humidity, sunlight, soil, space). The same scoring is used to
(1) generate training labels for the recommender, (2) filter out impossible crops at run time and
(3) explain every recommendation to the user.
"""
import json
import os

_PATH = os.path.join(os.path.dirname(__file__), 'data', 'terrace_crops.json')
_crops = None

SUN_HOURS = {'full': 8.0, 'partial': 4.5, 'shade': 2.0}   # direct-sun hours per day
SOILS = ['loamy', 'sandy', 'clay']
SQFT_PER_M2 = 10.7639


def load_crops():
    global _crops
    if _crops is None:
        with open(_PATH, encoding='utf-8') as f:
            _crops = json.load(f)['crops']
    return _crops


def get_crop(crop_id):
    for c in load_crops():
        if c['id'] == crop_id:
            return c
    return None


def temp_score(c, t):
    lo, hi, mn, mx = c['temp_opt_low'], c['temp_opt_high'], c['temp_min'], c['temp_max']
    if t < mn or t > mx:
        return 0.0
    if lo <= t <= hi:
        return 1.0
    if t < lo:
        return (t - mn) / max(lo - mn, 1e-6)
    return (mx - t) / max(mx - hi, 1e-6)


def humidity_score(c, h):
    lo, hi = c['humidity_opt_low'], c['humidity_opt_high']
    if lo <= h <= hi:
        return 1.0
    dist = lo - h if h < lo else h - hi
    return max(0.0, 1.0 - dist / 30.0)


def sun_score(c, sun_h):
    need = c['sun_hours_needed']
    if sun_h >= need:
        return 0.85 if (c['sunlight'] == 'partial' and sun_h >= 7) else 1.0
    return (sun_h / need) ** 1.5


def soil_score(c, soil):
    return 1.0 if soil in c['soil'] else 0.6


def space_score(c, area_sqft):
    return 1.0 if area_sqft >= c['min_space_sqft'] else 0.0


def components(c, temp, humidity, sun_h, soil, area_sqft):
    return {
        'temperature': temp_score(c, temp), 'humidity': humidity_score(c, humidity),
        'sunlight': sun_score(c, sun_h), 'soil': soil_score(c, soil), 'space': space_score(c, area_sqft),
    }


def suitability(c, temp, humidity, sun_h, soil, area_sqft):
    s = components(c, temp, humidity, sun_h, soil, area_sqft)
    return s['temperature'] * s['humidity'] ** 0.5 * s['sunlight'] * s['soil'] * s['space']


def feasible(c, temp, area_sqft):
    """Hard limits: the crop survives this temperature and fits in the space."""
    return c['temp_min'] <= temp <= c['temp_max'] and area_sqft >= c['min_space_sqft']
