"""
Terrace crop recommender - run-time (standard library only; works on Render without numpy/scikit-learn).

A Random Forest (trained offline by scripts/train_terrace_recommender.py, exported to
models/terrace_rf.json) ranks the 30 terrace crops. Crops that cannot survive the temperature or do
not fit the space are then removed, and each recommendation is explained with the knowledge base.
"""
import json
import os
import struct

import terrace_kb as kb

_MODEL_PATH = os.path.join(os.path.dirname(__file__), 'models', 'terrace_rf.json')
_model = None


def _load():
    global _model
    if _model is None and os.path.exists(_MODEL_PATH):
        with open(_MODEL_PATH) as f:
            _model = json.load(f)
    return _model


def available():
    return _load() is not None


def model_info():
    m = _load()
    return {'data': m['data'], 'metrics': m['metrics'], 'trees': len(m['trees'])} if m else None


def _f32(x):
    return struct.unpack('f', struct.pack('f', x))[0]   # scikit-learn compares in float32


def _predict_proba(m, x):
    x = [_f32(v) for v in x]
    probs = {}
    for tree in m['trees']:
        node = 0
        while tree['l'][node] != -1:
            node = tree['l'][node] if x[tree['f'][node]] <= tree['t'][node] else tree['r'][node]
        for cls, p in tree['leaf'][str(node)]:
            probs[cls] = probs.get(cls, 0.0) + p
    n = len(m['trees'])
    return {cls: p / n for cls, p in probs.items()}


def _label(score):
    return 'ideal' if score >= 0.99 else 'good' if score >= 0.7 else 'marginal' if score > 0 else 'unsuitable'


def _reasons(c, comp, temp, humidity, sun_h, soil):
    out = []
    t = comp['temperature']
    out.append(f"{temp:.0f}°C is {'ideal' if t >= 0.99 else 'workable' if t >= 0.5 else 'at the edge of its range'} "
               f"(best {c['temp_opt_low']}–{c['temp_opt_high']}°C)")
    if comp['humidity'] < 0.7:
        out.append(f"humidity {humidity:.0f}% is outside its preferred {c['humidity_opt_low']}–{c['humidity_opt_high']}%")
    if comp['sunlight'] >= 0.99:
        out.append('your sunlight is enough')
    elif comp['sunlight'] >= 0.85:
        out.append('very strong sun, give it some midday shade')
    else:
        out.append(f"needs about {c['sun_hours_needed']} h of sun, you have about {sun_h:.0f} h")
    if comp['soil'] < 1:
        out.append(f"prefers {'/'.join(c['soil'])} soil; add compost or sand to improve your {soil} soil")
    return out


def recommend(temperature, humidity, sunlight, soil, area_sqft, top_n=5):
    """
    sunlight : 'full' | 'partial' | 'shade'      soil : 'loamy' | 'sandy' | 'clay'
    Returns {'recommendations': [...], 'excluded': n_crops_removed_by_hard_limits}
    """
    m = _load()
    if m is None:
        raise RuntimeError('recommender model not available')
    if sunlight not in kb.SUN_HOURS:
        raise ValueError("sunlight must be 'full', 'partial' or 'shade'")
    if soil not in kb.SOILS:
        raise ValueError("soil must be 'loamy', 'sandy' or 'clay'")
    sun_h = kb.SUN_HOURS[sunlight]
    x = [temperature, humidity, sun_h, area_sqft] + [1.0 if soil == s else 0.0 for s in kb.SOILS]
    proba = _predict_proba(m, x)

    crops = kb.load_crops()
    rows = []
    for cls_idx, p in proba.items():
        c = crops[m['classes'][cls_idx]]
        if not kb.feasible(c, temperature, area_sqft):
            continue
        rows.append((c, p))
    # crops the forest gave ~0 probability can still be feasible; they simply rank last
    excluded = len(crops) - len([1 for c in crops if kb.feasible(c, temperature, area_sqft)])
    total = sum(p for _, p in rows)
    rows.sort(key=lambda r: r[1], reverse=True)
    out = []
    for c, p in rows[:top_n]:
        comp = kb.components(c, temperature, humidity, sun_h, soil, area_sqft)
        fit = kb.suitability(c, temperature, humidity, sun_h, soil, area_sqft)
        out.append({
            'id': c['id'], 'name': c['name'], 'emoji': c['emoji'],
            'ml_score_pct': round(100 * p / total, 1) if total else 0.0,
            'conditions_fit_pct': round(100 * fit),
            'difficulty': c['difficulty'], 'days_to_harvest': c['days_to_harvest'], 'water_needs': c['water_needs'],
            'why': _reasons(c, comp, temperature, humidity, sun_h, soil),
            'factors': {k: _label(v) for k, v in comp.items()},
        })
    note = None
    if not out:
        note = ('None of the terrace crops can grow in these conditions '
                f'(temperature {temperature:.0f}°C, {area_sqft:.0f} sq ft). Try again in a warmer season '
                'or with more space.')
    elif max(r['conditions_fit_pct'] for r in out) < 50:
        note = ('Conditions are difficult for every crop here. The ranking shows the best of a weak '
                'set; more sunlight or a better season would help most.')
    return {'recommendations': out, 'excluded': excluded, 'note': note}


def test_parity(tol=1e-3):
    """Compare the pure-Python forest with scikit-learn probabilities saved at training time."""
    m = _load()
    worst = 0.0
    for ex in m['parity_examples']:
        got = _predict_proba(m, ex['x'])
        ref = {int(k): v for k, v in ex['proba'].items()}
        for k in set(got) | set(ref):
            worst = max(worst, abs(got.get(k, 0.0) - ref.get(k, 0.0)))
    return worst, worst < tol


if __name__ == '__main__':
    print('max |python - sklearn| =', *test_parity())
