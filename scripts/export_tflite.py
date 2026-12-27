"""Shrink the trained Keras model to TFLite and prepare the disease_service/ folder.
Run from the project folder (needs TensorFlow):  python scripts/export_tflite.py
"""
import os, shutil
import tensorflow as tf

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
out = os.path.join(root, 'disease_service')
os.makedirs(out, exist_ok=True)

model = tf.keras.models.load_model(os.path.join(root, 'models', 'plant_disease_model.h5'))
tflite = tf.lite.TFLiteConverter.from_keras_model(model).convert()
open(os.path.join(out, 'disease_model.tflite'), 'wb').write(tflite)
print('disease_model.tflite  %.1f MB' % (len(tflite) / 1e6))

shutil.copy2(os.path.join(root, 'models', 'disease_classes.json'), os.path.join(out, 'disease_classes.json'))
shutil.copy2(os.path.join(root, 'disease_infer.py'), os.path.join(out, 'disease_infer.py'))
print('copied disease_classes.json and disease_infer.py')
