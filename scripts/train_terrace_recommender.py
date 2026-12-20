"""
EcoTerrace 2.0 - Terrace crop recommender (Random Forest) training script

Inputs  (all simple, no soil-lab values):  temperature, humidity, sunlight hours, soil type, terrace area (sq ft)
Output  : probability for each of the 30 terrace crops in data/terrace_crops.json

TRAINING DATA - read this
  There is no public dataset of terrace-garden outcomes. Labels are therefore generated from the
  crop requirements in data/terrace_crops.json: for random garden conditions, the label is the crop
  with the best fit score (terrace_kb.suitability) plus a little noise. The forest learns a smooth
  ranking of the knowledge base; it does not learn from real grower outcomes. When the app collects
  real harvest logs, replace generate() with those records and retrain.

OUTPUT  models/terrace_rf.json - the forest as plain JSON so Render (no numpy / scikit-learn) can
        run it with terrace_recommender.py.

Run locally:  pip install scikit-learn numpy
              python scripts/train_terrace_recommender.py
"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import terrace_kb as kb  # noqa: E402

SEED = 42
N_SAMPLES = 60000
FEATURES = ['temperature', 'humidity', 'sun_hours', 'area_sqft', 'soil_loamy', 'soil_sandy', 'soil_clay']


def generate(rng, n, noise=0.05):
    crops = kb.load_crops()
    X, y, y_clean = [], [], []
    while len(X) < n:
        temp = rng.uniform(2, 44)
        hum = rng.uniform(20, 95)
        level = rng.choice(['full', 'partial', 'shade'], p=[0.4, 0.4, 0.2])
        sun = float(np.clip(kb.SUN_HOURS[level] + rng.normal(0, 0.7), 0.5, 10))
        soil = rng.choice(kb.SOILS)
        area = rng.uniform(5, 200)
        scores = np.array([kb.suitability(c, temp, hum, sun, soil, area) for c in crops])
        if scores.max() < 0.05:                      # nothing grows here: handled by hard rules at run time
            continue
        X.append([temp, hum, sun, area] + [1.0 if soil == s else 0.0 for s in kb.SOILS])
        y.append(int(np.argmax(scores + rng.normal(0, noise, len(crops)))))
        y_clean.append(int(np.argmax(scores)))
    return np.array(X, 'float32'), np.array(y), np.array(y_clean)


def export_tree(tree):
    t = tree.tree_
    leaves = {}
    for node in range(t.node_count):
        if t.children_left[node] == -1:
            v = t.value[node][0]
            p = v / v.sum()
            leaves[str(node)] = [[int(i), round(float(p[i]), 4)] for i in np.nonzero(p > 5e-5)[0]]
    return {'f': t.feature.tolist(), 't': [round(float(x), 6) for x in t.threshold], 'l': t.children_left.tolist(),
            'r': t.children_right.tolist(), 'leaf': leaves}


def main():
    from sklearn.ensemble import RandomForestClassifier
    rng = np.random.default_rng(SEED)
    crops = kb.load_crops()
    X, y, y_clean = generate(rng, N_SAMPLES)
    n_test = 8000
    Xtr, ytr = X[n_test:], y[n_test:]
    Xte, yte, yte_clean = X[:n_test], y[:n_test], y_clean[:n_test]
    print(f'train={len(ytr)} test={len(yte)} crops={len(crops)}')

    rf = RandomForestClassifier(n_estimators=30, max_depth=10, min_samples_leaf=25,
                                n_jobs=-1, random_state=SEED).fit(Xtr, ytr)
    proba = rf.predict_proba(Xte)
    classes = rf.classes_
    top1 = classes[np.argmax(proba, axis=1)]
    top3 = classes[np.argsort(proba, axis=1)[:, ::-1][:, :3]]
    acc1 = float(np.mean(top1 == yte))
    acc3 = float(np.mean([yte[i] in top3[i] for i in range(len(yte))]))
    agree = float(np.mean(top1 == yte_clean))
    agree3 = float(np.mean([yte_clean[i] in top3[i] for i in range(len(yte))]))
    print(f'top-1 {acc1:.3f} | top-3 {acc3:.3f} | vs noise-free best fit: top-1 {agree:.3f}, top-3 {agree3:.3f}')

    payload = {
        'features': FEATURES, 'crop_ids': [c['id'] for c in crops], 'classes': [int(c) for c in classes],
        'trees': [export_tree(e) for e in rf.estimators_],
        'data': 'knowledge-base generated (no real terrace outcome data)',
        'metrics': {'test_samples': int(len(yte)), 'top1_pct': round(acc1 * 100, 1), 'top3_pct': round(acc3 * 100, 1),
                    'top3_vs_best_fit_pct': round(agree3 * 100, 1)},
        # held-out points for checking the pure-Python forest against scikit-learn
        'parity_examples': [{'x': Xte[i].tolist(), 'proba': {str(j): float(proba[i][j])
                                                              for j in range(len(classes)) if proba[i][j] > 0}}
                            for i in range(25)],
    }
    out = os.path.join(os.path.dirname(__file__), '..', 'models', 'terrace_rf.json')
    with open(out, 'w') as f:
        json.dump(payload, f, separators=(',', ':'))
    print('saved', os.path.abspath(out), f'({os.path.getsize(out) / 1024:.0f} KB)')


if __name__ == '__main__':
    main()
