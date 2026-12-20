"""
EcoTerrace 2.0 - LSTM terrace yield prediction (training script)

Task: given a crop's last 5 seasons of harvest (kg per m2 of terrace space) and the expected
temperature / humidity of the coming season, predict the coming season's harvest.

Everything is normalised per crop so ONE model serves all 30 terrace crops:
    yield_ratio = harvest / crop_baseline
    temp_norm   = (temperature - crop_temp_mid) / 5
    hum_norm    = (humidity    - crop_humidity_mid) / 20

DATA
  Default: synthetic series generated from the crop requirements in data/terrace_crops.json
           (weather response + garden light level + management memory + trend + noise). ILLUSTRATIVE.
  Real:    python scripts/train_yield_lstm.py --csv harvests.csv
           CSV columns: crop_id,year,yield_kg_m2,temp_c,humidity_pct (>= 6 consecutive years per series;
           crop_id as in data/terrace_crops.json). Use harvest logs collected by the app for the final report.

OUTPUT  models/yield_lstm.json - weights as plain JSON (yield_lstm.py runs it without numpy/TensorFlow).

Run locally:  pip install tensorflow numpy pandas
              python scripts/train_yield_lstm.py
"""
import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import terrace_kb as kb  # noqa: E402

SEQ = 5
HIDDEN = 16
SEED = 42


def crop_norms():
    out = {}
    for c in kb.load_crops():
        out[c['id']] = {
            'baseline_kg_m2': c['yield_kg_per_m2'],
            'temp_mid': (c['temp_opt_low'] + c['temp_opt_high']) / 2,
            'hum_mid': (c['humidity_opt_low'] + c['humidity_opt_high']) / 2,
        }
    return out


def _excess(v, lo, hi):
    return lo - v if v < lo else (v - hi if v > hi else 0.0)


def simulate(rng, norms, n_series=200, years=SEQ + 1):
    """Rows: (crop_id, series_id, year, yield_kg_m2, temp_c, humidity_pct)."""
    rows = []
    for c in kb.load_crops():
        n = norms[c['id']]
        for sid in range(n_series):
            sun_eff = min(1.0, rng.uniform(0.35, 1.15))        # this garden's light level (shows in its history)
            mgmt = 1.0 + rng.normal(0, 0.10)                   # how well the grower looks after it
            trend = rng.uniform(0.0, 0.04)                     # growers improve with experience
            for y in range(years):
                temp = n['temp_mid'] + rng.normal(0, 3.5)
                hum = float(np.clip(n['hum_mid'] + rng.normal(0, 12), 15, 98))
                mgmt = 1.0 + 0.7 * (mgmt - 1.0) + rng.normal(0, 0.04)        # AR(1) memory
                t_eff = np.exp(-0.5 * (_excess(temp, c['temp_opt_low'], c['temp_opt_high']) / 4.0) ** 2)
                h_eff = np.exp(-0.5 * (_excess(hum, c['humidity_opt_low'], c['humidity_opt_high']) / 20.0) ** 2)
                weather = 0.45 + 0.55 * t_eff * h_eff
                yld = n['baseline_kg_m2'] * (1 + trend * y) * mgmt * weather * sun_eff * (1 + rng.normal(0, 0.03))
                rows.append((c['id'], sid, y, max(yld, 0.0), temp, hum))
    return rows


def load_csv(path):
    import pandas as pd
    df = pd.read_csv(path).sort_values(['crop_id', 'year'])
    ids = {c['id'] for c in kb.load_crops()}
    df = df[df['crop_id'].isin(ids)]
    return [(r.crop_id, 0, int(r.year), float(r.yield_kg_m2), float(r.temp_c), float(r.humidity_pct))
            for r in df.itertuples()]


def windows(rows, norms):
    series = {}
    for crop, sid, yr, yld, temp, hum in rows:
        series.setdefault((crop, sid), []).append((yr, yld, temp, hum))
    xs, xn, ys = [], [], []
    for (crop, _), vals in series.items():
        n = norms[crop]
        vals.sort(key=lambda v: v[0])
        for i in range(len(vals) - SEQ):
            w = vals[i:i + SEQ + 1]
            if w[-1][0] - w[0][0] != SEQ:
                continue
            xs.append([[v[1] / n['baseline_kg_m2'], (v[3] - n['hum_mid']) / 20.0, (v[2] - n['temp_mid']) / 5.0]
                       for v in w[:SEQ]])
            xn.append([(w[SEQ][3] - n['hum_mid']) / 20.0, (w[SEQ][2] - n['temp_mid']) / 5.0])
            ys.append(w[SEQ][1] / n['baseline_kg_m2'])
    return np.array(xs, 'float32'), np.array(xn, 'float32'), np.array(ys, 'float32')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--csv')
    ap.add_argument('--epochs', type=int, default=80)
    ap.add_argument('--out', default=os.path.join(os.path.dirname(__file__), '..', 'models', 'yield_lstm.json'))
    args = ap.parse_args()

    import tensorflow as tf
    tf.keras.utils.set_random_seed(SEED)
    rng = np.random.default_rng(SEED)
    norms = crop_norms()

    rows = load_csv(args.csv) if args.csv else simulate(rng, norms)
    data_kind = 'real' if args.csv else 'synthetic'
    X, N, y = windows(rows, norms)
    idx = rng.permutation(len(y))
    X, N, y = X[idx], N[idx], y[idx]
    n_test = int(0.15 * len(y))
    Xte, Nte, yte = X[:n_test], N[:n_test], y[:n_test]
    Xtr, Ntr, ytr = X[n_test:], N[n_test:], y[n_test:]
    print(f'{data_kind} data: train={len(ytr)} test={len(yte)} windows, crops={len(norms)}')

    seq_in = tf.keras.Input((SEQ, 3))
    nxt_in = tf.keras.Input((2,))
    h = tf.keras.layers.LSTM(HIDDEN)(seq_in)
    z = tf.keras.layers.Concatenate()([h, nxt_in])
    z = tf.keras.layers.Dense(8, activation='relu')(z)
    out = tf.keras.layers.Dense(1)(z)
    model = tf.keras.Model([seq_in, nxt_in], out)
    model.compile(optimizer=tf.keras.optimizers.Adam(0.003), loss='mse')
    model.fit([Xtr, Ntr], ytr, validation_split=0.1, epochs=args.epochs, batch_size=128, verbose=0)

    pred = model.predict([Xte, Nte], verbose=0).ravel()

    def mape(p):
        return float(np.mean(np.abs(p - yte) / np.maximum(yte, 1e-6)) * 100)

    m_lstm, m_last, m_mean = mape(pred), mape(Xte[:, -1, 0]), mape(Xte[:, :, 0].mean(axis=1))
    r2 = 1 - float(np.sum((yte - pred) ** 2)) / float(np.sum((yte - yte.mean()) ** 2))
    print(f'LSTM MAPE {m_lstm:.2f}% | last-season baseline {m_last:.2f}% | '
          f'5-season-mean baseline {m_mean:.2f}% | R2 {r2:.3f}')

    lstm_l = [l for l in model.layers if isinstance(l, tf.keras.layers.LSTM)][0]
    dense_l = [l for l in model.layers if isinstance(l, tf.keras.layers.Dense)]
    k, rk, b = lstm_l.get_weights()
    d1w, d1b = dense_l[0].get_weights()
    d2w, d2b = dense_l[1].get_weights()
    payload = {
        'seq_len': SEQ, 'hidden': HIDDEN, 'data': data_kind, 'unit': 'kg per m2 of terrace space per season',
        'lstm': {'kernel': k.tolist(), 'recurrent': rk.tolist(), 'bias': b.tolist()},
        'dense1': {'w': d1w.tolist(), 'b': d1b.tolist()}, 'dense2': {'w': d2w.tolist(), 'b': d2b.tolist()},
        'crops': norms,
        'metrics': {'test_windows': int(len(yte)), 'mape_pct': round(m_lstm, 2),
                    'baseline_last_season_mape_pct': round(m_last, 2),
                    'baseline_mean_mape_pct': round(m_mean, 2), 'r2': round(r2, 3)},
        'parity_examples': [{'seq': Xte[i].tolist(), 'next': Nte[i].tolist(), 'keras': float(pred[i])}
                            for i in range(5)],
    }
    out_path = os.path.abspath(args.out)
    with open(out_path, 'w') as f:
        json.dump(payload, f)
    print('saved', out_path, f'({os.path.getsize(out_path) / 1024:.0f} KB)')


if __name__ == '__main__':
    main()
