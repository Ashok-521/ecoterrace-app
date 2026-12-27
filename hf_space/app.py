"""EcoTerrace disease detection service (runs on a Hugging Face Space).

POST /predict   form field "image" (JPG/PNG)  ->  JSON, same shape the website expects
GET  /          health check
"""
import json
import os

from flask import Flask, jsonify, request

import disease_infer

HERE = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 8 * 1024 * 1024   # 8 MB per photo

_model = None
_classes = None


def load():
    global _model, _classes
    if _model is None:
        import tensorflow as tf
        _model = tf.keras.models.load_model(os.path.join(HERE, 'plant_disease_model.h5'))
        with open(os.path.join(HERE, 'disease_classes.json')) as f:
            _classes = json.load(f)
    return _model, _classes


@app.route('/')
def health():
    return jsonify({'service': 'EcoTerrace disease detection', 'status': 'ok', 'classes': 38})


@app.route('/predict', methods=['POST'])
def predict():
    file = request.files.get('image')
    if file is None or file.filename == '':
        return jsonify({'success': False, 'message': 'No image uploaded'}), 400
    try:
        model, classes = load()
        x = disease_infer.prepare_image(file.read())
    except Exception:
        return jsonify({'success': False, 'message': 'Could not read that image. Use a JPG or PNG photo.'}), 400
    preds = model.predict(x, verbose=0)[0]
    return jsonify(disease_infer.build_response(preds, classes))


load()   # load once at start-up so the first request is fast

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 7860)))
