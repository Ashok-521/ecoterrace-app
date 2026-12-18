"""
EcoTerrace 2.0 - Step 4: LSTM yield prediction (training script)

Task: given the last 5 seasons of (yield, rainfall, temperature) for a crop plus the
expected rainfall/temperature of the coming season, predict the coming season's yield.

All series are normalised per crop, so one shared model serves all 22 crops:
    yield_ratio = yield / crop_baseline
    rain_norm   = rainfall / crop_optimal_rainfall
    temp_norm   = (temperature - crop_optimal_temp) / 5

DATA
  Default: synthetic series generated from agronomic response curves (see simulate()).
           This is ILLUSTRATIVE data - crop baselines/optima below are approximate.
  Real:    python scripts/train_yield_lstm.py --csv my_yields.csv
           CSV columns: crop,year,yield_t_ha,rainfall_mm,temp_c  (one row per crop-year,
           all 22 crops need >= 6 consecutive years). Use this for the final report.

OUTPUT
  models/yield_lstm.json   weights (pure-Python inference, no numpy/TF needed on Render),
                           crop table, normalisation constants, test metrics.

Run locally:  pip install tensorflow numpy pandas
              python scripts/train_yield_lstm.py
"""
import argparse
import json
import os

import numpy as np

SEQ = 5          # seasons of history fed to the LSTM
HIDDEN = 16
SEED = 42

# crop: (baseline yield t/ha, optimal rainfall mm, optimal temp C)   -- approximate / illustrative
CROPS = {
    'apple': (15.0, 110, 21), 'banana': (35.0, 105, 27), 'blackgram': (0.6, 70, 30),
    'chickpea': (1.0, 80, 22), 'coconut': (10.0, 150, 27), 'coffee': (0.9, 160, 24),
    'cotton': (2.0, 80, 25), 'grapes': (22.0, 70, 24), 'jute': (2.5, 175, 25),
    'kidneybeans': (1.0, 105, 20), 'lentil': (0.9, 50, 24), 'maize': (3.0, 85, 22),
    'mango': (8.0, 95, 31), 'mothbeans': (0.4, 50, 28), 'mungbean': (0.5, 50, 28),
    'muskmelon': (18.0, 25, 28), 'orange': (12.0, 110, 23), 'papaya': (40.0, 145, 34),
    'pigeonpeas': (0.8, 150, 28), 'pomegranate': (10.0, 110, 22), 'rice': (3.8, 235, 24),
    'watermelon': (22.0, 50, 25),
}
CROP_LIST = sorted(CROPS)


def simulate(rng, n_series_per_crop=250, years=SEQ + 1):
    """Synthetic crop-year series: trend x management memory x weather response + noise.
    Rows: (crop, series_id, year, yield_t_ha, rainfall_mm, temp_c)"""
    rows = []
    for crop in CROP_LIST:
        base, r_opt, t_opt = CROPS[crop]
        for sid in range(n_series_per_crop):
            mgmt = 1.0 + rng.normal(0, 0.10)          # farm-level management quality
            trend = rng.uniform(0.0, 0.03)            # yearly improvement
            for y in range(years):
                rain = max(5.0, r_opt * rng.normal(1.0, 0.30))
                temp = t_opt + rng.normal(0, 3.5)
                mgmt = 1.0 + 0.7 * (mgmt - 1.0) + rng.normal(0, 0.04)   # AR(1) memory
                rain_eff = np.exp(-0.5 * ((rain - r_opt) / (0.5 * r_opt)) ** 2)
                temp_eff = np.exp(-0.5 * ((temp - t_opt) / 5.0) ** 2)
                weather = 0.55 + 0.45 * rain_eff * temp_eff
                yld = base * (1 + trend * y) * mgmt * weather * (1 + rng.normal(0, 0.03))
                rows.append((crop, sid, y, yld, rain, temp))
    return rows


def windows_from_rows(rows):
    """Sliding windows of SEQ+1 consecutive years per (crop, series) -> (X_seq, X_next, y)."""
    series = {}
    for crop, sid, yr, yld, rain, temp in rows:
        series.setdefault((crop, sid), []).append((yr, yld, rain, temp))
    xs, xn, ys = [], [], []
    for (crop, _), vals in series.items():
        base, r_opt, t_opt = CROPS[crop]
        vals.sort(key=lambda v: v[0])
        for i in range(len(vals) - SEQ):
            w = vals[i:i + SEQ + 1]
            if w[-1][0] - w[0][0] != SEQ:        # need consecutive years
                continue
            xs.append([[v[1] / base, v[2] / r_opt, (v[3] - t_opt) / 5.0] for v in w[:SEQ]])
            xn.append([w[SEQ][2] / r_opt, (w[SEQ][3] - t_opt) / 5.0])
            ys.append(w[SEQ][1] / base)
    return np.array(xs, 'float32'), np.array(xn, 'float32'), np.array(ys, 'float32')


def load_csv(path):
    import pandas as pd
    df = pd.read_csv(path)
    df['crop'] = df['crop'].str.strip().str.lower()
    df = df[df['crop'].isin(CROPS)].sort_values(['crop', 'year'])
    return [(r.crop, 0, int(r.year), float(r.yield_t_ha), float(r.rainfall_mm), float(r.temp_c))
            for r in df.itertuples()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--csv', help='real data: crop,year,yield_t_ha,rainfall_mm,temp_c')
    ap.add_argument('--epochs', type=int, default=80)
    ap.add_argument('--out', default=os.path.join(os.path.dirname(__file__), '..', 'models', 'yield_lstm.json'))
    args = ap.parse_args()

    import tensorflow as tf
    tf.keras.utils.set_random_seed(SEED)
    rng = np.random.default_rng(SEED)

    rows = load_csv(args.csv) if args.csv else simulate(rng)
    data_kind = 'real' if args.csv else 'synthetic'
    X, N, y = windows_from_rows(rows)
    idx = rng.permutation(len(y))
    X, N, y = X[idx], N[idx], y[idx]
    n_test = int(0.15 * len(y))
    Xte, Nte, yte = X[:n_test], N[:n_test], y[:n_test]
    Xtr, Ntr, ytr = X[n_test:], N[n_test:], y[n_test:]
    print(f'{data_kind} data: train={len(ytr)} test={len(yte)} windows')

    seq_in = tf.keras.Input((SEQ, 3))
    nxt_in = tf.keras.Input((2,))
    h = tf.keras.layers.LSTM(HIDDEN)(seq_in)
    z = tf.keras.layers.Concatenate()([h, nxt_in])
    z = tf.keras.layers.Dense(8, activation='relu')(z)
    out = tf.keras.layers.Dense(1)(z)
    model = tf.keras.Model([seq_in, nxt_in], out)
    model.compile(optimizer=tf.keras.optimizers.Adam(0.003), loss='mse')
    model.fit([Xtr, Ntr], ytr, validation_split=0.1, epochs=args.epochs, batch_size=128, verbose=2)

    pred = model.predict([Xte, Nte], verbose=0).ravel()
    mape = float(np.mean(np.abs(pred - yte) / np.maximum(yte, 1e-6)) * 100)
    persist = Xte[:, -1, 0]
    mape_persist = float(np.mean(np.abs(persist - yte) / np.maximum(yte, 1e-6)) * 100)
    mean_hist = Xte[:, :, 0].mean(axis=1)
    mape_mean = float(np.mean(np.abs(mean_hist - yte) / np.maximum(yte, 1e-6)) * 100)
    ss_res = float(np.sum((yte - pred) ** 2)); ss_tot = float(np.sum((yte - yte.mean()) ** 2))
    r2 = 1 - ss_res / ss_tot
    print(f'LSTM MAPE {mape:.2f}% | last-season baseline {mape_persist:.2f}% | '
          f'5-season-mean baseline {mape_mean:.2f}% | R2 {r2:.3f}')

    # Keras LSTM weights: kernel (3,4H) recurrent (H,4H) bias (4H); gate order i,f,c,o
    lstm_l = [l for l in model.layers if isinstance(l, tf.keras.layers.LSTM)][0]
    dense_l = [l for l in model.layers if isinstance(l, tf.keras.layers.Dense)]
    k, rk, b = lstm_l.get_weights()
    d1w, d1b = dense_l[0].get_weights()
    d2w, d2b = dense_l[1].get_weights()
    payload = {
        'seq_len': SEQ, 'hidden': HIDDEN, 'data': data_kind,
        'lstm': {'kernel': k.tolist(), 'recurrent': rk.tolist(), 'bias': b.tolist()},
        'dense1': {'w': d1w.tolist(), 'b': d1b.tolist()},
        'dense2': {'w': d2w.tolist(), 'b': d2b.tolist()},
        'crops': {c: {'baseline_t_ha': v[0], 'opt_rain_mm': v[1], 'opt_temp_c': v[2]} for c, v in CROPS.items()},
        'metrics': {'test_windows': int(len(yte)), 'mape_pct': round(mape, 2),
                    'baseline_last_season_mape_pct': round(mape_persist, 2),
                    'baseline_mean_mape_pct': round(mape_mean, 2), 'r2': round(r2, 3)},
        # a few held-out examples so inference code can be checked against Keras
        'parity_examples': [
            {'seq': Xte[i].tolist(), 'next': Nte[i].tolist(), 'keras': float(pred[i])} for i in range(5)
        ],
    }
    out_path = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, 'w') as f:
        json.dump(payload, f)
    print('saved', out_path, f'({os.path.getsize(out_path)/1024:.0f} KB)')


if __name__ == '__main__':
    main()
