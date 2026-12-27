"""EcoTerrace disease detection service (small, runs on Render's free tier).

POST /predict   form field "image" (JPG/PNG)  ->  JSON, same shape the website expects
GET  /          health check
Uses the TFLite model, so it needs no TensorFlow.
"""
import json
import os
import threading

import numpy as np
from ai_edge_litert.interpreter import Interpreter
from flask import Flask, jsonify, request

import disease_infer

HERE = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 8 * 1024 * 1024   # 8 MB per photo

with open(os.path.join(HERE, 'disease_classes.json')) as f:
    CLASSES = json.load(f)

_interp = Interpreter(model_path=os.path.join(HERE, 'disease_model.tflite'))
_interp.allocate_tensors()
_in = _interp.get_input_details()[0]['index']
_out = _interp.get_output_details()[0]['index']
_lock = threading.Lock()          # the interpreter handles one photo at a time


def predict_probs(x):
    with _lock:
        _interp.set_tensor(_in, x.astype(np.float32))
        _interp.invoke()
        return _interp.get_tensor(_out)[0].copy()


@app.route('/')
def health():
    return jsonify({'service': 'EcoTerrace disease detection', 'status': 'ok', 'classes': len(CLASSES)})


@app.route('/predict', methods=['POST'])
def predict():
    file = request.files.get('image')
    if file is None or file.filename == '':
        return jsonify({'success': False, 'message': 'No image uploaded'}), 400
    try:
        x = disease_infer.prepare_image(file.read())
    except Exception:
        return jsonify({'success': False, 'message': 'Could not read that image. Use a JPG or PNG photo.'}), 400
    return jsonify(disease_infer.build_response(predict_probs(x), CLASSES))


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 10000)))
