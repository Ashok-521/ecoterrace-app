"""
Pure-Python LSTM forward pass for yield prediction (no numpy / TensorFlow needed).

The model is trained offline with scripts/train_yield_lstm.py, which exports its weights to
models/yield_lstm.json. Render's free tier cannot install numpy/TensorFlow, so inference is
re-implemented here with the standard library; test_parity() checks it against Keras outputs.
"""
import json
import math
import os

_MODEL_PATH = os.path.join(os.path.dirname(__file__), 'models', 'yield_lstm.json')
_model = None


def _load():
    global _model
    if _model is None and os.path.exists(_MODEL_PATH):
        with open(_MODEL_PATH) as f:
            _model = json.load(f)
    return _model


def _sigmoid(x):
    return 1.0 / (1.0 + math.exp(-x)) if x >= 0 else math.exp(x) / (1.0 + math.exp(x))


def _forward(m, seq, nxt):
    """seq: SEQ x 3 normalised rows, nxt: 2 normalised values -> normalised yield ratio."""
    H = m['hidden']
    K, R, B = m['lstm']['kernel'], m['lstm']['recurrent'], m['lstm']['bias']
    h = [0.0] * H
    c = [0.0] * H
    for x in seq:
        z = list(B)
        for i, xi in enumerate(x):
            row = K[i]
            for j in range(4 * H):
                z[j] += xi * row[j]
        for i, hi in enumerate(h):
            row = R[i]
            for j in range(4 * H):
                z[j] += hi * row[j]
        # Keras gate order: input, forget, cell candidate, output
        for j in range(H):
            ig = _sigmoid(z[j])
            fg = _sigmoid(z[H + j])
            gg = math.tanh(z[2 * H + j])
            og = _sigmoid(z[3 * H + j])
            c[j] = fg * c[j] + ig * gg
            h[j] = og * math.tanh(c[j])
    v = h + list(nxt)
    W1, b1 = m['dense1']['w'], m['dense1']['b']
    a = [max(0.0, b1[j] + sum(v[i] * W1[i][j] for i in range(len(v)))) for j in range(len(b1))]
    W2, b2 = m['dense2']['w'], m['dense2']['b']
    return b2[0] + sum(a[i] * W2[i][0] for i in range(len(a)))


def available():
    return _load() is not None


def supported_crops():
    m = _load()
    return sorted(m['crops']) if m else []


def crop_info(crop):
    m = _load()
    return m['crops'].get(crop) if m else None


def model_info():
    m = _load()
    return {'data': m['data'], 'metrics': m['metrics']} if m else None


def predict_yield(crop, past_yields, next_rainfall, next_temp, past_rainfall=None, past_temp=None):
    """
    crop           : one of supported_crops()
    past_yields    : last 5 seasons' yield in t/ha (oldest first)
    next_rainfall  : expected rainfall (mm) for the coming season
    next_temp      : expected mean temperature (C)
    past_rainfall / past_temp : optional 5-season histories; default to the crop's optimum
    Returns dict with predicted yield (t/ha) and the model's inputs.
    """
    m = _load()
    if m is None:
        raise RuntimeError('yield model not available')
    info = m['crops'].get(crop)
    if info is None:
        raise ValueError(f'unsupported crop: {crop}')
    n = m['seq_len']
    if len(past_yields) != n:
        raise ValueError(f'need exactly {n} past yields')
    base, r_opt, t_opt = info['baseline_t_ha'], info['opt_rain_mm'], info['opt_temp_c']
    past_rainfall = past_rainfall or [r_opt] * n
    past_temp = past_temp or [t_opt] * n
    seq = [[past_yields[i] / base, past_rainfall[i] / r_opt, (past_temp[i] - t_opt) / 5.0] for i in range(n)]
    nxt = [next_rainfall / r_opt, (next_temp - t_opt) / 5.0]
    ratio = max(0.0, _forward(m, seq, nxt))
    return {'predicted_t_ha': round(ratio * base, 3), 'baseline_t_ha': base,
            'ratio_to_baseline': round(ratio, 3)}


def test_parity(tol=1e-4):
    """Compare pure-Python output with the Keras predictions saved at training time."""
    m = _load()
    worst = 0.0
    for ex in m['parity_examples']:
        worst = max(worst, abs(_forward(m, ex['seq'], ex['next']) - ex['keras']))
    return worst, worst < tol


if __name__ == '__main__':
    print('max |python - keras| =', *test_parity())
