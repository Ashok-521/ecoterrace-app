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


FUNGAL = ["Remove and bin affected leaves (do not compost them).",
          "Water at the soil level in the morning; keep leaves dry.",
          "Give plants space and airflow; stake or prune crowded growth."]

CARE_TIPS = {
    'Early blight': ["Remove the lower spotted leaves first and bin them.",
                     "Spray a copper-based or neem oil fungicide every 7-10 days, as the label says.",
                     "Mulch the soil so rain does not splash spores onto leaves.",
                     "Water at the base in the morning; rotate crops next season."],
    'Late blight': ["Act fast: this spreads in cool, wet weather. Remove badly infected plants and bin them.",
                    "Spray a copper-based fungicide on the healthy plants nearby.",
                    "Never water overhead; keep leaves dry and the area airy.",
                    "Do not compost infected plants."],
    'Septoria leaf spot': FUNGAL + ["Spray copper or neem oil fungicide every 7-10 days."],
    'Target Spot': FUNGAL + ["Spray copper or neem oil fungicide if it keeps spreading."],
    'Leaf Mold': ["Reduce humidity: open the area up and avoid crowding.",
                  "Remove affected leaves and water only at the soil level.",
                  "Spray neem oil or a copper fungicide if it spreads."],
    'Bacterial spot': ["Remove spotted leaves and avoid touching wet plants (it spreads on hands and tools).",
                       "Spray a copper-based bactericide as the label says.",
                       "Water at the base only; never overhead.",
                       "Use clean seed and rotate crops next season."],
    'Spider mites Two-spotted spider mite': ["Spray the undersides of leaves with a strong jet of water.",
                                             "Spray neem oil or insecticidal soap every 3-4 days for 2 weeks.",
                                             "Keep plants well watered; mites love hot, dry conditions."],
    'Tomato Yellow Leaf Curl Virus': ["There is no cure. Remove and bin the infected plant so it does not spread.",
                                      "The virus is spread by whiteflies: use yellow sticky traps and neem oil spray.",
                                      "Cover young plants with insect net; plant resistant varieties next time."],
    'Tomato mosaic virus': ["There is no cure. Remove and bin the infected plant.",
                            "Wash hands and tools with soap before touching other plants.",
                            "Do not smoke or handle tobacco near plants; use resistant varieties next time."],
    'Powdery mildew': ["Remove badly affected leaves.",
                       "Spray neem oil or a milk-water mix (1 part milk to 9 parts water) weekly.",
                       "Improve airflow and give the plant more sunlight; avoid overhead watering."],
    'Apple scab': FUNGAL + ["Clean up fallen leaves in autumn; spray copper or sulphur if needed."],
    'Black rot': FUNGAL + ["Remove mummified fruit and infected shoots; spray copper if it spreads."],
    'Cedar apple rust': FUNGAL + ["Remove nearby juniper or cedar if you can; spray sulphur or copper early in the season."],
    'Cercospora leaf spot Gray leaf spot': FUNGAL + ["Rotate crops and clear old plant debris after harvest."],
    'Common rust': FUNGAL + ["Plant resistant varieties next time; spray sulphur if it spreads."],
    'Northern Leaf Blight': FUNGAL + ["Rotate crops and clear old plant debris after harvest."],
    'Esca (Black Measles)': ["Prune out infected wood in dry weather and burn or bin it.",
                             "Disinfect pruning tools between cuts.",
                             "There is no cure; talk to a local agriculture officer for older vines."],
    'Leaf blight (Isariopsis Leaf Spot)': FUNGAL + ["Spray copper-based fungicide if it spreads."],
    'Haunglongbing (Citrus greening)': ["There is no cure. It is spread by psyllid insects.",
                                        "Contact your local agriculture or horticulture office; infected trees are usually removed.",
                                        "Control psyllids with neem oil and buy only certified healthy saplings."],
    'Leaf scorch': FUNGAL + ["Remove old and infected leaves after harvest; do not over-fertilise with nitrogen."],
}

HEALTHY_TIPS = ["Keep a regular watering routine; water at the base, not on leaves.",
                "Check leaf undersides weekly for pests or early spots.",
                "Feed with compost or organic fertiliser every 2-3 weeks."]

TIPS_NOTE = 'General organic advice. For a severe or fast-spreading problem, ask your local agriculture office.'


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
    low_confidence = result['confidence'] < 75

    if low_confidence:
        advice = ("I can't say what this is. It may not be one of the crops I know "
                  "(tomato, potato, bell pepper, corn, grape, apple and a few more), or the photo may be unclear. "
                  "Try one leaf, close up, in good light. I can't detect pests, holes or nutrient problems.")
    elif is_healthy:
        advice = 'No treatment needed.'
    else:
        advice = f"Detected {result['condition']} in {result['plant']}."

    care_tips = [] if low_confidence else (HEALTHY_TIPS if is_healthy else CARE_TIPS.get(result['condition'], []))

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
        'care_tips': care_tips,
        'check_plant': f"Check first: is this a {result['plant']} leaf? If it is not, ignore this result. The model only knows 14 crops and always picks the closest one." if not low_confidence else '',
        'tips_note': TIPS_NOTE if care_tips and not is_healthy else '',
        'note': NOTE,
    }
