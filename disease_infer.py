"""Shared disease-detection logic.

Used by the main Flask app (when TensorFlow is installed) and by the Hugging Face
Space in hf_space/ (a copy of this file lives there; run scripts/sync_space.py after editing).
Needs numpy and Pillow, but not TensorFlow itself.
"""
import io

import numpy as np
from PIL import Image

IMG_SIZE = 224
NOTE = ('The model knows 14 crops from the PlantVillage dataset (for example tomato, bell pepper, '
        'potato). It has not been trained on chilli, spinach, lettuce or coriander.')


def pretty_class(label):
    """'Pepper,_bell___Bacterial_spot' -> ('Pepper, bell', 'Bacterial spot')."""
    plant, _, condition = label.partition('___')
    clean = lambda s: ' '.join(s.replace('_', ' ').split())
    return clean(plant), clean(condition)


def prepare_image(img_bytes):
    """Bytes of a JPG/PNG -> array of shape (1, 224, 224, 3), values 0..1 (as in training)."""
    img = Image.open(io.BytesIO(img_bytes)).convert('RGB').resize((IMG_SIZE, IMG_SIZE))
    return np.expand_dims(np.asarray(img, dtype=np.float32) / 255.0, axis=0)


def build_response(predictions, classes):
    """Turn the model's 38 probabilities into the JSON the website shows."""
    top3_idx = np.argsort(predictions)[::-1][:3]
    top3 = []
    for i in top3_idx:
        plant, condition = pretty_class(classes[i])
        top3.append({
            'disease': f'{plant} - {condition}',
            'confidence': round(float(predictions[i]) * 100, 1),
            'plant': plant,
            'condition': condition,
        })

    result = top3[0]
    is_healthy = 'healthy' in result['condition'].lower()
    low_confidence = result['confidence'] < 60

    if low_confidence:
        advice = ("I can't say what this is. It may not be one of the crops I know "
                  "(tomato, potato, bell pepper, corn, grape, apple and a few more), or the photo may be unclear. "
                  "Try one leaf, close up, in good light. I can't detect pests, holes or nutrient problems.")
    elif is_healthy:
        advice = 'No treatment needed.'
    else:
        advice = f"Detected {result['condition']} in {result['plant']}. Consult an agricultural expert."

    return {
        'success': True,
        'disease': result['disease'],
        'plant': result['plant'],
        'condition': result['condition'],
        'confidence': result['confidence'],
        'is_healthy': is_healthy,
        'low_confidence': low_confidence,
        'top3': top3,
        'recommendation': advice,
        'note': NOTE,
    }
