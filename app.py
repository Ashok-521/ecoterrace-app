from flask import Flask, request, jsonify, render_template, session
from flask_sqlalchemy import SQLAlchemy
from flask_cors import CORS
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
import requests
import os
import time
import json
from werkzeug.utils import secure_filename

try:
    import numpy as np      # only the disease-detection route needs numpy / TensorFlow / Pillow
    ML_AVAILABLE = True
except ImportError:
    ML_AVAILABLE = False

# Crop recommender, knowledge base and yield forecaster are pure Python: they run on Render too
import terrace_kb
import terrace_recommender
import yield_lstm
import reminders

MODEL_DIR = os.path.join(os.path.dirname(__file__), 'models')

# Disease detection model (lazy load to save memory)
_disease_model  = None
_disease_classes = None

def get_disease_model():
    global _disease_model, _disease_classes
    if _disease_model is None:
        try:
            import tensorflow as tf
            model_path = os.path.join(MODEL_DIR, 'plant_disease_model.h5')
            classes_path = os.path.join(MODEL_DIR, 'disease_classes.json')
            if os.path.exists(model_path):
                _disease_model = tf.keras.models.load_model(model_path)
            if os.path.exists(classes_path):
                with open(classes_path) as f:
                    _disease_classes = json.load(f)
        except Exception as e:
            print(f"Disease model load error: {e}")
    return _disease_model, _disease_classes

UPLOAD_FOLDER = os.path.join(os.path.dirname(__file__), 'static', 'uploads')
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'webp'}

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

app = Flask(__name__)
app.secret_key = 'ecoterrace-secret-key-change-in-production'
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get(
    'DATABASE_URL', 'sqlite:///ecoterrace.db'
)
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)
CORS(app)

OPENWEATHER_API_KEY = os.environ.get('OPENWEATHER_API_KEY', 'a2fd88ad38939cb61fa26d46dac19b10')
GEMINI_API_KEY      = os.environ.get('GEMINI_API_KEY', '')

# ─────────────────────────────────────────────
# MODELS
# ─────────────────────────────────────────────

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    terrace_size = db.Column(db.Float, default=50.0)
    soil_type = db.Column(db.String(50), default='loamy')
    sunlight = db.Column(db.String(50), default='full')
    location = db.Column(db.String(100), default='Chennai')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    posts = db.relationship('ForumPost', backref='author', lazy=True)

class Crop(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    soil_requirements = db.Column(db.String(200))
    sunlight_needs = db.Column(db.String(100))
    growing_season = db.Column(db.String(50))
    difficulty_level = db.Column(db.String(20))
    min_temp = db.Column(db.Float, default=10.0)
    max_temp = db.Column(db.Float, default=40.0)
    min_space = db.Column(db.Float, default=10.0)
    water_needs = db.Column(db.String(50), default='moderate')
    emoji = db.Column(db.String(10), default='🌱')
    description = db.Column(db.Text)
    days_to_harvest = db.Column(db.Integer, default=60)

class GardenSchedule(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    crop_name = db.Column(db.String(100), nullable=False)
    planted_date = db.Column(db.DateTime, default=datetime.utcnow)
    next_water = db.Column(db.DateTime)
    next_fertilize = db.Column(db.DateTime)
    notes = db.Column(db.Text)
    status = db.Column(db.String(20), default='growing')

class CareLog(db.Model):
    """One completed care task (watering / feeding / harvest) for a garden item.
    Harvest rows can carry the weight in kg - the real data we need to retrain the yield model."""
    id = db.Column(db.Integer, primary_key=True)
    schedule_id = db.Column(db.Integer, db.ForeignKey('garden_schedule.id'), nullable=False)
    task = db.Column(db.String(20), nullable=False)          # water | fertilize | harvest
    done_on = db.Column(db.Date, nullable=False)
    amount_kg = db.Column(db.Float)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class ForumPost(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    content = db.Column(db.Text, nullable=False)
    author_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    category = db.Column(db.String(50))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    comments = db.relationship('Comment', backref='post', lazy=True)

class Comment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    content = db.Column(db.Text, nullable=False)
    post_id = db.Column(db.Integer, db.ForeignKey('forum_post.id'))
    author_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

# ─────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────

def get_weather_data(location):
    try:
        url = f"http://api.openweathermap.org/data/2.5/weather?q={location}&appid={OPENWEATHER_API_KEY}&units=metric"
        response = requests.get(url, timeout=5)
        if response.status_code == 200:
            data = response.json()
            return {
                'temperature': data['main']['temp'],
                'humidity': data['main']['humidity'],
                'description': data['weather'][0]['description'],
                'city': data['name']
            }
    except Exception:
        pass
    # Fallback mock weather for demo
    return {'temperature': 28, 'humidity': 65, 'description': 'partly cloudy', 'city': location}

def is_temperature_suitable(crop, temp):
    return crop.min_temp <= temp <= crop.max_temp

def ai_recommendation_engine(soil, sunlight, location, size):
    weather = get_weather_data(location)
    temp = weather['temperature']
    humidity = weather['humidity']
    size = float(size) if size else 50

    suitable_crops = []
    for crop in Crop.query.all():
        if crop.min_space > size:
            continue
        soil_ok = (crop.soil_requirements == soil or crop.soil_requirements == 'any')
        sun_ok = (crop.sunlight_needs == sunlight or crop.sunlight_needs == 'any')
        temp_ok = is_temperature_suitable(crop, temp)
        if soil_ok and sun_ok and temp_ok:
            score = 70
            # Boost score based on how well temp fits (closer to middle = better)
            temp_mid = (crop.min_temp + crop.max_temp) / 2
            temp_fit = max(0, 10 - abs(temp - temp_mid))
            score += temp_fit
            if humidity > 60:
                score += 8
            if crop.difficulty_level == 'easy':
                score += 12
            # Bonus for crops that thrive in all seasons
            if crop.growing_season == 'all':
                score += 5
            suitable_crops.append({'crop': crop, 'score': score})

    suitable_crops.sort(key=lambda x: x['score'], reverse=True)
    result = []
    for item in suitable_crops[:5]:
        c = item['crop']
        result.append({
            'name': c.name,
            'emoji': c.emoji,
            'difficulty': c.difficulty_level,
            'days_to_harvest': c.days_to_harvest,
            'water_needs': c.water_needs,
            'description': c.description,
            'success_probability': min(item['score'], 98)
        })
    return result, weather

def seed_crops():
    if Crop.query.count() == 0:
        crops = [
            # ── INDIA / TROPICAL (20-42°C) ──
            Crop(name='Tomatoes', soil_requirements='loamy', sunlight_needs='full',
                 growing_season='summer', difficulty_level='easy', min_temp=18, max_temp=35,
                 min_space=20, water_needs='moderate', emoji='🍅',
                 description='Perfect for terraces worldwide. Compact varieties thrive in containers.', days_to_harvest=75),
            Crop(name='Chilli Peppers', soil_requirements='sandy', sunlight_needs='full',
                 growing_season='summer', difficulty_level='medium', min_temp=20, max_temp=40,
                 min_space=15, water_needs='low', emoji='🌶️',
                 description='Ideal for hot climates. Very productive in small spaces.', days_to_harvest=90),
            Crop(name='Okra', soil_requirements='clay', sunlight_needs='full',
                 growing_season='summer', difficulty_level='easy', min_temp=22, max_temp=42,
                 min_space=25, water_needs='moderate', emoji='🫛',
                 description='Thrives in tropical heat. High yield in terrace gardens.', days_to_harvest=60),
            Crop(name='Brinjal', soil_requirements='loamy', sunlight_needs='full',
                 growing_season='summer', difficulty_level='medium', min_temp=20, max_temp=40,
                 min_space=30, water_needs='moderate', emoji='🍆',
                 description='Long fruiting season. Great for Indian & Middle Eastern climates.', days_to_harvest=80),
            Crop(name='Coriander', soil_requirements='any', sunlight_needs='partial',
                 growing_season='all', difficulty_level='easy', min_temp=10, max_temp=32,
                 min_space=5, water_needs='moderate', emoji='🌿',
                 description='Essential kitchen herb globally. Grows quickly, harvest repeatedly.', days_to_harvest=21),
            Crop(name='Bitter Gourd', soil_requirements='loamy', sunlight_needs='full',
                 growing_season='summer', difficulty_level='medium', min_temp=24, max_temp=42,
                 min_space=30, water_needs='moderate', emoji='🥒',
                 description='Popular in South & Southeast Asia. Thrives in high heat.', days_to_harvest=70),
            Crop(name='Curry Leaf', soil_requirements='sandy', sunlight_needs='full',
                 growing_season='all', difficulty_level='easy', min_temp=18, max_temp=40,
                 min_space=10, water_needs='low', emoji='🍃',
                 description='Staple herb in Indian cooking. Hardy and low maintenance.', days_to_harvest=365),

            # ── UNIVERSAL / ALL CLIMATES (10-38°C) ──
            Crop(name='Mint', soil_requirements='any', sunlight_needs='partial',
                 growing_season='all', difficulty_level='easy', min_temp=10, max_temp=38,
                 min_space=5, water_needs='high', emoji='🌿',
                 description='Grows worldwide. Keep in pots to control spreading.', days_to_harvest=30),
            Crop(name='Basil', soil_requirements='loamy', sunlight_needs='full',
                 growing_season='summer', difficulty_level='easy', min_temp=18, max_temp=35,
                 min_space=8, water_needs='moderate', emoji='🌱',
                 description='Used in Italian, Thai and Indian cooking. Fast growing.', days_to_harvest=30),
            Crop(name='Spring Onions', soil_requirements='any', sunlight_needs='partial',
                 growing_season='all', difficulty_level='easy', min_temp=8, max_temp=35,
                 min_space=5, water_needs='moderate', emoji='🧅',
                 description='Grow anywhere in the world. Harvest in just 3 weeks.', days_to_harvest=21),
            Crop(name='Radish', soil_requirements='sandy', sunlight_needs='partial',
                 growing_season='all', difficulty_level='easy', min_temp=5, max_temp=30,
                 min_space=5, water_needs='moderate', emoji='🌱',
                 description='One of the fastest crops globally. Ready in 3-4 weeks.', days_to_harvest=25),
            Crop(name='Cherry Tomatoes', soil_requirements='loamy', sunlight_needs='full',
                 growing_season='summer', difficulty_level='easy', min_temp=16, max_temp=35,
                 min_space=15, water_needs='moderate', emoji='🍒',
                 description='Perfect container crop worldwide. Sweeter than regular tomatoes.', days_to_harvest=65),

            # ── EUROPE / USA / COOL CLIMATES (5-25°C) ──
            Crop(name='Lettuce', soil_requirements='loamy', sunlight_needs='partial',
                 growing_season='spring', difficulty_level='easy', min_temp=5, max_temp=22,
                 min_space=10, water_needs='high', emoji='🥬',
                 description='Perfect for European & US terraces. Harvest outer leaves continuously.', days_to_harvest=45),
            Crop(name='Spinach', soil_requirements='loamy', sunlight_needs='partial',
                 growing_season='spring', difficulty_level='easy', min_temp=3, max_temp=22,
                 min_space=10, water_needs='moderate', emoji='🥗',
                 description='Cool-climate superfood. Great for UK, Europe and northern USA.', days_to_harvest=40),
            Crop(name='Kale', soil_requirements='loamy', sunlight_needs='partial',
                 growing_season='all', difficulty_level='easy', min_temp=2, max_temp=22,
                 min_space=15, water_needs='moderate', emoji='🥬',
                 description='Superfood that survives frost. Ideal for cold climates like UK & Canada.', days_to_harvest=55),
            Crop(name='Strawberries', soil_requirements='sandy', sunlight_needs='full',
                 growing_season='spring', difficulty_level='medium', min_temp=5, max_temp=26,
                 min_space=15, water_needs='moderate', emoji='🍓',
                 description='Perfect for balconies in Europe & USA. Sweet and rewarding.', days_to_harvest=90),
            Crop(name='Peas', soil_requirements='loamy', sunlight_needs='full',
                 growing_season='spring', difficulty_level='easy', min_temp=5, max_temp=22,
                 min_space=20, water_needs='moderate', emoji='🫛',
                 description='Classic cool-season crop for Europe, UK and northern USA.', days_to_harvest=60),
            Crop(name='Parsley', soil_requirements='loamy', sunlight_needs='partial',
                 growing_season='all', difficulty_level='easy', min_temp=5, max_temp=25,
                 min_space=8, water_needs='moderate', emoji='🌿',
                 description='Essential European herb. Grows well in cool climates.', days_to_harvest=70),
            Crop(name='Chives', soil_requirements='any', sunlight_needs='partial',
                 growing_season='all', difficulty_level='easy', min_temp=3, max_temp=25,
                 min_space=5, water_needs='moderate', emoji='🌱',
                 description='Hardy herb for cool climates. Popular in Europe and North America.', days_to_harvest=30),
            Crop(name='Zucchini', soil_requirements='loamy', sunlight_needs='full',
                 growing_season='summer', difficulty_level='easy', min_temp=15, max_temp=30,
                 min_space=40, water_needs='moderate', emoji='🥒',
                 description='Very productive in European and American summers.', days_to_harvest=55),
            Crop(name='Bell Peppers', soil_requirements='loamy', sunlight_needs='full',
                 growing_season='summer', difficulty_level='medium', min_temp=16, max_temp=32,
                 min_space=20, water_needs='moderate', emoji='🫑',
                 description='Versatile crop for USA, Europe and Mediterranean climates.', days_to_harvest=80),
            Crop(name='Thyme', soil_requirements='sandy', sunlight_needs='full',
                 growing_season='all', difficulty_level='easy', min_temp=5, max_temp=30,
                 min_space=8, water_needs='low', emoji='🌿',
                 description='Drought-tolerant herb. Popular in Mediterranean and European cooking.', days_to_harvest=60),
            Crop(name='Rosemary', soil_requirements='sandy', sunlight_needs='full',
                 growing_season='all', difficulty_level='easy', min_temp=5, max_temp=35,
                 min_space=10, water_needs='low', emoji='🌿',
                 description='Mediterranean herb. Thrives in warm sunny spots. Very hardy.', days_to_harvest=90),

            # ── MIDDLE EAST / AFRICA (25-45°C) ──
            Crop(name='Fenugreek', soil_requirements='sandy', sunlight_needs='full',
                 growing_season='summer', difficulty_level='easy', min_temp=22, max_temp=42,
                 min_space=10, water_needs='low', emoji='🌱',
                 description='Drought resistant. Popular in Middle East, India and Africa.', days_to_harvest=30),
            Crop(name='Sweet Potato', soil_requirements='sandy', sunlight_needs='full',
                 growing_season='summer', difficulty_level='medium', min_temp=22, max_temp=40,
                 min_space=30, water_needs='low', emoji='🍠',
                 description='Heat-loving crop. Great for Africa, Middle East and tropical Asia.', days_to_harvest=120),
            Crop(name='Moringa', soil_requirements='sandy', sunlight_needs='full',
                 growing_season='all', difficulty_level='easy', min_temp=25, max_temp=45,
                 min_space=20, water_needs='low', emoji='🌳',
                 description='Superfood tree for hot dry climates. Africa, India, Middle East.', days_to_harvest=180),

            # ── SOUTHEAST ASIA (22-38°C) ──
            Crop(name='Lemongrass', soil_requirements='any', sunlight_needs='full',
                 growing_season='all', difficulty_level='easy', min_temp=22, max_temp=38,
                 min_space=15, water_needs='moderate', emoji='🌾',
                 description='Essential in Thai & Vietnamese cooking. Grows in clumps.', days_to_harvest=90),
            Crop(name='Pandan', soil_requirements='loamy', sunlight_needs='partial',
                 growing_season='all', difficulty_level='easy', min_temp=22, max_temp=38,
                 min_space=20, water_needs='high', emoji='🌿',
                 description='Popular aromatic herb in Southeast Asian cooking.', days_to_harvest=90),
            Crop(name='Kangkong', soil_requirements='any', sunlight_needs='full',
                 growing_season='all', difficulty_level='easy', min_temp=20, max_temp=38,
                 min_space=10, water_needs='high', emoji='🥬',
                 description='Water spinach. Fast growing leafy green in SE Asia.', days_to_harvest=21),

            # ── BEANS / UNIVERSAL ──
            Crop(name='Bush Beans', soil_requirements='sandy', sunlight_needs='full',
                 growing_season='summer', difficulty_level='easy', min_temp=16, max_temp=35,
                 min_space=20, water_needs='moderate', emoji='🫘',
                 description='Compact and productive. Grows in most climates worldwide.', days_to_harvest=55),
        ]
        for c in crops:
            db.session.add(c)
        db.session.commit()

# ─────────────────────────────────────────────
# ROUTES - PAGES
# ─────────────────────────────────────────────

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/dashboard')
def dashboard():
    return render_template('dashboard.html')

@app.route('/community')
def community():
    return render_template('community.html')

@app.route('/demo')
def demo():
    return render_template('demo.html')

# ─────────────────────────────────────────────
# ROUTES - AUTH API
# ─────────────────────────────────────────────

@app.route('/api/auth/register', methods=['POST'])
def register():
    data = request.get_json()
    if User.query.filter_by(email=data['email']).first():
        return jsonify({'success': False, 'message': 'Email already registered'}), 400
    user = User(
        name=data['name'],
        email=data['email'],
        password_hash=generate_password_hash(data['password']),
        location=data.get('location', 'Chennai')
    )
    db.session.add(user)
    db.session.commit()
    session['user_id'] = user.id
    return jsonify({'success': True, 'user': {'id': user.id, 'name': user.name, 'email': user.email}})

@app.route('/api/auth/login', methods=['POST'])
def login():
    data = request.get_json()
    user = User.query.filter_by(email=data['email']).first()
    if user and check_password_hash(user.password_hash, data['password']):
        session['user_id'] = user.id
        return jsonify({'success': True, 'user': {'id': user.id, 'name': user.name, 'email': user.email}})
    return jsonify({'success': False, 'message': 'Invalid credentials'}), 401

@app.route('/api/auth/logout', methods=['POST'])
def logout():
    session.pop('user_id', None)
    return jsonify({'success': True})

@app.route('/api/auth/me', methods=['GET'])
def me():
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({'success': False}), 401
    user = User.query.get(user_id)
    return jsonify({'success': True, 'user': {
        'id': user.id, 'name': user.name, 'email': user.email,
        'location': user.location, 'terrace_size': user.terrace_size,
        'soil_type': user.soil_type, 'sunlight': user.sunlight
    }})

# ─────────────────────────────────────────────
# ROUTES - RECOMMENDATIONS API
# ─────────────────────────────────────────────

@app.route('/api/recommendations', methods=['POST'])
def get_recommendations():
    data = request.get_json()
    soil = data.get('soil', 'loamy')
    sunlight = data.get('sunlight', 'full')
    location = data.get('location', 'Chennai')
    size = data.get('size', 50)

    # v2: the home page and dashboard use the Random Forest terrace recommender.
    # Same response shape as v1 so the existing front end keeps working.
    if terrace_recommender.available():
        try:
            area = float(size)
            if area <= 0:
                raise ValueError('Terrace area must be above 0 sq ft')
            soil_ml = str(soil).lower()
            if soil_ml not in terrace_kb.SOILS:          # "Not sure" -> loamy
                soil_ml = 'loamy'
            weather = get_weather_data(str(location).strip() or 'Chennai')
            result = terrace_recommender.recommend(
                weather['temperature'], weather['humidity'], str(sunlight).lower(), soil_ml, area)
            crops = [{
                'name': r['name'], 'emoji': r['emoji'],
                'success_probability': round(r['conditions_fit_pct']),
                'description': '; '.join(r['why']) or 'Suits your terrace conditions',
                'days_to_harvest': r['days_to_harvest'],
                'water_needs': r['water_needs'], 'difficulty': r['difficulty'],
            } for r in result['recommendations']]
            return jsonify({'success': True, 'recommended_crops': crops, 'weather': weather,
                            'note': result['note'], 'engine': 'random-forest'})
        except (ValueError, TypeError) as e:
            return jsonify({'success': False, 'message': str(e)}), 400

    recommended_crops, weather = ai_recommendation_engine(soil, sunlight, location, size)
    return jsonify({
        'success': True,
        'recommended_crops': recommended_crops,
        'weather': weather,
        'engine': 'rules'
    })

@app.route('/api/crops', methods=['GET'])
def get_all_crops():
    crops = Crop.query.all()
    return jsonify({'success': True, 'crops': [{
        'id': c.id, 'name': c.name, 'emoji': c.emoji,
        'difficulty': c.difficulty_level, 'days_to_harvest': c.days_to_harvest,
        'description': c.description
    } for c in crops]})

# ─────────────────────────────────────────────
# ROUTES - GARDEN MANAGEMENT API
# ─────────────────────────────────────────────

@app.route('/api/garden', methods=['GET'])
def get_garden():
    user_id = session.get('user_id', 1)
    schedules = GardenSchedule.query.filter_by(user_id=user_id).all()
    return jsonify({'success': True, 'schedules': [{
        'id': s.id, 'crop_name': s.crop_name,
        'planted_date': s.planted_date.isoformat(),
        'status': s.status, 'notes': s.notes
    } for s in schedules]})

@app.route('/api/garden', methods=['POST'])
def add_garden_item():
    user_id = session.get('user_id', 1)
    data = request.get_json()
    schedule = GardenSchedule(
        user_id=user_id,
        crop_name=data['crop_name'],
        notes=data.get('notes', '')
    )
    if data.get('planted_date'):                       # optional: plants that are already growing
        planted = _parse_day(data['planted_date'])
        if planted is None:
            return jsonify({'success': False, 'message': 'planted_date must look like 2026-12-20'}), 400
        schedule.planted_date = datetime.combine(planted, datetime.min.time())
    db.session.add(schedule)
    db.session.commit()
    return jsonify({'success': True, 'id': schedule.id})

# ─────────────────────────────────────────────
# ROUTES - CARE REMINDERS API
# ─────────────────────────────────────────────

def _parse_day(text):
    """'2026-12-20' -> date, or None if it is not a valid date."""
    try:
        return datetime.strptime(str(text), '%Y-%m-%d').date()
    except ValueError:
        return None

@app.route('/api/reminders', methods=['GET'])
def get_reminders():
    """What needs doing today / soon for the user's garden, plus weather alerts for their crops.
    Query: location (city, for weather alerts), today (YYYY-MM-DD in the user's own timezone)."""
    user_id = session.get('user_id', 1)
    today = _parse_day(request.args['today']) if request.args.get('today') else datetime.utcnow().date()
    if today is None:
        return jsonify({'success': False, 'message': 'today must look like 2026-12-20'}), 400

    plants = GardenSchedule.query.filter_by(user_id=user_id, status='growing').all()
    last = {}
    if plants:
        for log in CareLog.query.filter(CareLog.schedule_id.in_([p.id for p in plants])).all():
            key = (log.schedule_id, log.task)
            if key not in last or log.done_on > last[key]:
                last[key] = log.done_on

    plant_rows, flat = [], []
    for p in plants:
        done = {t: last[(p.id, t)] for t in ('water', 'fertilize') if (p.id, t) in last}
        tasks, known = reminders.plan_tasks(p.crop_name, p.planted_date.date(), done, today)
        crop = reminders.find_crop(p.crop_name)
        emoji = crop['emoji'] if crop else '🌱'
        for t in tasks:
            t.update({'schedule_id': p.id, 'crop_name': p.crop_name, 'emoji': emoji})
        plant_rows.append({'id': p.id, 'crop_name': p.crop_name, 'emoji': emoji, 'known_crop': known,
                           'planted_date': p.planted_date.date().isoformat(), 'tasks': tasks})
        flat.extend(tasks)

    due = sorted([t for t in flat if t['status'] in ('overdue', 'today')], key=lambda t: (t['days'], t['crop_name']))
    upcoming = sorted([t for t in flat if t['status'] in ('soon', 'later') and t['days'] <= reminders.UPCOMING_WINDOW_DAYS],
                      key=lambda t: (t['days'], t['crop_name']))
    weather, alerts = None, []
    if plants:
        weather = get_weather_data(request.args.get('location', 'Chennai'))
        alerts = reminders.weather_alerts(weather, [p.crop_name for p in plants])
    return jsonify({'success': True, 'today': today.isoformat(), 'due': due, 'upcoming': upcoming,
                    'plants': plant_rows, 'alerts': alerts, 'weather': weather})

@app.route('/api/garden/<int:schedule_id>/done', methods=['POST'])
def mark_care_done(schedule_id):
    """Mark water / fertilize / harvest as done. Harvest can include the weight: {"kg": 1.8}."""
    user_id = session.get('user_id', 1)
    plant = GardenSchedule.query.filter_by(id=schedule_id, user_id=user_id).first()
    if plant is None:
        return jsonify({'success': False, 'message': 'Plant not found'}), 404
    data = request.get_json() or {}
    task = data.get('task')
    if task not in ('water', 'fertilize', 'harvest'):
        return jsonify({'success': False, 'message': "task must be 'water', 'fertilize' or 'harvest'"}), 400
    done_on = _parse_day(data['done_date']) if data.get('done_date') else datetime.utcnow().date()
    if done_on is None:
        return jsonify({'success': False, 'message': 'done_date must look like 2026-12-20'}), 400
    kg = None
    if task == 'harvest' and data.get('kg') not in (None, ''):
        try:
            kg = float(data['kg'])
        except (TypeError, ValueError):
            return jsonify({'success': False, 'message': 'kg must be a number'}), 400
        if kg < 0:
            return jsonify({'success': False, 'message': 'kg cannot be negative'}), 400
    db.session.add(CareLog(schedule_id=plant.id, task=task, done_on=done_on, amount_kg=kg))
    if task == 'harvest':
        plant.status = 'harvested'
    db.session.commit()
    return jsonify({'success': True, 'task': task, 'status': plant.status})

# ─────────────────────────────────────────────
# ROUTES - COMMUNITY API
# ─────────────────────────────────────────────

@app.route('/api/forum', methods=['GET'])
def get_posts():
    posts = ForumPost.query.order_by(ForumPost.created_at.desc()).all()
    return jsonify({'success': True, 'posts': [{
        'id': p.id, 'title': p.title, 'content': p.content,
        'category': p.category,
        'author': User.query.get(p.author_id).name if p.author_id else 'Anonymous',
        'created_at': p.created_at.isoformat(),
        'comment_count': len(p.comments)
    } for p in posts]})

@app.route('/api/forum', methods=['POST'])
def create_post():
    user_id = session.get('user_id', 1)
    data = request.get_json()
    post = ForumPost(
        title=data['title'],
        content=data['content'],
        author_id=user_id,
        category=data.get('category', 'General')
    )
    db.session.add(post)
    db.session.commit()
    return jsonify({'success': True, 'id': post.id})

@app.route('/api/forum/<int:post_id>/comments', methods=['GET'])
def get_comments(post_id):
    comments = Comment.query.filter_by(post_id=post_id).all()
    return jsonify({'success': True, 'comments': [{
        'id': c.id, 'content': c.content,
        'author': User.query.get(c.author_id).name if c.author_id else 'Anonymous',
        'created_at': c.created_at.isoformat()
    } for c in comments]})

@app.route('/api/forum/<int:post_id>/comments', methods=['POST'])
def add_comment(post_id):
    user_id = session.get('user_id', 1)
    data = request.get_json()
    comment = Comment(content=data['content'], post_id=post_id, author_id=user_id)
    db.session.add(comment)
    db.session.commit()
    return jsonify({'success': True})

# ─────────────────────────────────────────────
# ROUTES - ML CROP RECOMMENDATION (v2)
# ─────────────────────────────────────────────

@app.route('/api/ml-recommend', methods=['POST'])
def ml_recommend():
    """Terrace crop recommendation (Random Forest) from simple inputs:
    location (live weather), terrace area in sq ft, sunlight and soil type."""
    if not terrace_recommender.available():
        return jsonify({'success': False, 'message': 'Recommender model file missing'}), 503
    data = request.get_json() or {}
    try:
        location = str(data.get('location', 'Chennai')).strip() or 'Chennai'
        area = float(data.get('area_sqft', 50))
        sunlight = str(data.get('sunlight', 'full')).lower()
        soil = str(data.get('soil', 'loamy')).lower()
        if area <= 0:
            return jsonify({'success': False, 'message': 'Terrace area must be above 0 sq ft'}), 400

        weather = get_weather_data(location)
        result = terrace_recommender.recommend(weather['temperature'], weather['humidity'], sunlight, soil, area)
        return jsonify({
            'success': True,
            'recommendations': result['recommendations'],
            'note': result['note'],
            'weather': weather,
            'inputs': {'location': location, 'area_sqft': area, 'sunlight': sunlight, 'soil': soil},
            'model': terrace_recommender.model_info(),
        })
    except (ValueError, TypeError) as e:
        return jsonify({'success': False, 'message': str(e)}), 400

# ─────────────────────────────────────────────
# ROUTES - DISEASE DETECTION API (v2)
# ─────────────────────────────────────────────

@app.route('/api/disease-detect', methods=['POST'])
def disease_detect():
    """MobileNetV2 CNN plant disease detection from uploaded image."""
    if 'image' not in request.files:
        return jsonify({'success': False, 'message': 'No image uploaded'}), 400

    file = request.files['image']
    if file.filename == '' or not allowed_file(file.filename):
        return jsonify({'success': False, 'message': 'Invalid file type'}), 400

    img_bytes = file.read()

    model, classes = get_disease_model()
    if model is None:
        # Render cannot run TensorFlow, so use the separate model service if one is set up.
        api_url = os.environ.get('DISEASE_API_URL', '').strip()
        if api_url:
            try:
                r = requests.post(api_url.rstrip('/') + '/predict',
                                  files={'image': (secure_filename(file.filename) or 'leaf.jpg', img_bytes)},
                                  timeout=60)
                return jsonify(r.json()), r.status_code
            except Exception as e:
                return jsonify({'success': False,
                                'message': 'The disease detection service is not reachable right now. Please try again in a minute.'}), 503
        return jsonify({'success': False,
                        'message': 'Disease detection is not available on this server yet. It runs in the local version of the app.'}), 503

    try:
        import disease_infer
        predictions = model.predict(disease_infer.prepare_image(img_bytes), verbose=0)[0]
        return jsonify(disease_infer.build_response(predictions, classes))
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

# ─────────────────────────────────────────────
# ROUTES - GEMINI LLM ADVISORY CHATBOT (Step 3)
# ─────────────────────────────────────────────

ECOBOT_SYSTEM = """You are EcoBot 🌿, an expert AI farming assistant for EcoTerrace — a smart urban farming platform.
Help users with:
- Crop selection for terraces and balconies
- Soil health, NPK fertilizer, composting
- Plant disease identification and organic treatment
- Watering schedules and drip irrigation
- Seasonal planting calendars for different climates
- Pest control using natural methods
- Yield improvement for small spaces
Rules: Keep responses concise (2-4 sentences per point). Use emojis. Focus only on farming topics."""

@app.route('/api/chat', methods=['POST'])
def chat():
    if not GEMINI_API_KEY:
        return jsonify({'success': False,
            'message': '🔑 Gemini API key not set. Add GEMINI_API_KEY in Render Environment Variables.'}), 503
    try:
        data = request.get_json()
        user_msg = data.get('message', '').strip()
        history  = data.get('history', [])
        if not user_msg:
            return jsonify({'success': False, 'message': 'Empty message'}), 400

        # Build conversation — inject system prompt as first user/model pair
        # (gemini-pro doesn't use system_instruction field, works via context)
        contents = [
            {'role': 'user',  'parts': [{'text': ECOBOT_SYSTEM + '\n\nUnderstood? Reply with just "Ready!"'}]},
            {'role': 'model', 'parts': [{'text': 'Ready! 🌿'}]},
        ]
        # Add prior history
        for m in history:
            if m.get('role') in ('user', 'model') and m.get('content'):
                contents.append({'role': m['role'], 'parts': [{'text': m['content']}]})
        # Add current message
        contents.append({'role': 'user', 'parts': [{'text': user_msg}]})

        payload = {
            'contents': contents,
            'generationConfig': {'temperature': 0.7, 'maxOutputTokens': 512}
        }

        # Gemini is sometimes "busy" (503/429). Retry once, then try a backup model.
        primary  = os.environ.get('GEMINI_MODEL', 'gemini-3.8-flash')
        backup   = os.environ.get('GEMINI_FALLBACK_MODEL', 'gemini-3.5-flash-lite')
        attempts = [primary, primary, backup]
        last_err = 'API error'
        primary_err = None
        for i, model_name in enumerate(attempts):
            url = f'https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={GEMINI_API_KEY}'
            try:
                resp = requests.post(url, json=payload, timeout=10)
                resp_json = resp.json()
            except Exception as e:
                last_err = 'network problem'
                time.sleep(1)
                continue
            if resp.status_code == 200:
                try:
                    reply = resp_json['candidates'][0]['content']['parts'][0]['text']
                    return jsonify({'success': True, 'response': reply})
                except (KeyError, IndexError):
                    last_err = 'empty answer'
                    continue
            last_err = resp_json.get('error', {}).get('message', 'API error')
            if model_name == primary:
                primary_err = last_err
            if resp.status_code in (429, 500, 503) and i < len(attempts) - 1:
                time.sleep(1)
                continue
            if resp.status_code in (404, 400) and i < len(attempts) - 1:
                continue   # bad model name: go on to the backup
            break

        last_err = primary_err or last_err   # report the main model's problem, not the backup's
        busy = any(w in last_err.lower() for w in ('demand', 'overload', 'quota', 'unavailable', 'try again'))
        msg = ('EcoBot is very busy right now (Google\'s AI service is overloaded). Please send your question again in a few seconds.'
               if busy else f'Gemini error: {last_err}')
        return jsonify({'success': False, 'message': msg}), 503

    except Exception as e:
        return jsonify({'success': False, 'message': f'Chat error: {str(e)}'}), 500

# ─────────────────────────────────────────────
# ROUTES - LSTM YIELD PREDICTION (Step 4)
# ─────────────────────────────────────────────

@app.route('/api/yield-crops', methods=['GET'])
def yield_crops():
    """Terrace crops the yield model supports, with typical harvest per m2."""
    if not yield_lstm.available():
        return jsonify({'success': False, 'message': 'Yield model file missing'}), 503
    crops = [{'id': c['id'], 'name': c['name'], 'emoji': c['emoji'], 'typical_kg_m2': c['yield_kg_per_m2']}
             for c in terrace_kb.load_crops() if yield_lstm.crop_info(c['id'])]
    return jsonify({'success': True, 'crops': crops, 'model': yield_lstm.model_info()})

@app.route('/api/yield-predict', methods=['POST'])
def yield_predict():
    """LSTM harvest forecast for a terrace crop.
    Needs: crop, area_sqft, sunlight, location (live temperature + humidity).
    Optional: past_yields = last 5 seasons' harvest in kg/m2; if omitted, a typical history for the
    garden's sunlight level is used."""
    if not yield_lstm.available():
        return jsonify({'success': False, 'message': 'Yield model file missing'}), 503
    data = request.get_json() or {}
    try:
        crop_id = str(data.get('crop', '')).strip().lower()
        crop = terrace_kb.get_crop(crop_id)
        if crop is None or yield_lstm.crop_info(crop_id) is None:
            return jsonify({'success': False, 'message': f'Unsupported crop: {crop_id}'}), 400
        area = float(data.get('area_sqft', 50))
        if area <= 0:
            return jsonify({'success': False, 'message': 'Terrace area must be above 0 sq ft'}), 400
        sunlight = str(data.get('sunlight', 'full')).lower()
        if sunlight not in terrace_kb.SUN_HOURS:
            return jsonify({'success': False, 'message': "sunlight must be 'full', 'partial' or 'shade'"}), 400
        sun_h = terrace_kb.SUN_HOURS[sunlight]
        base = crop['yield_kg_per_m2']

        raw_past = data.get('past_yields')
        if raw_past:
            past = [float(v) for v in raw_past]
            if len(past) != 5 or any(v < 0 for v in past):
                return jsonify({'success': False, 'message': 'Provide 5 non-negative past harvests (kg/m²)'}), 400
            history_source = 'your own harvest records'
        else:
            sun = terrace_kb.sun_score(crop, sun_h)
            past = [round(base * sun * f, 3) for f in (0.97, 0.99, 1.0, 0.98, 1.0)]
            history_source = 'typical harvest for ' + {'full': 'full sun', 'partial': 'partial sun', 'shade': 'a shaded garden'}[sunlight]

        location = str(data.get('location', 'Chennai')).strip() or 'Chennai'
        weather = get_weather_data(location)
        temp, hum = float(weather['temperature']), float(weather['humidity'])

        result = yield_lstm.predict_yield(crop_id, past, temp, hum)
        kg_m2 = result['predicted_kg_m2']
        warning = None
        if not (crop['temp_min'] <= temp <= crop['temp_max']):
            warning = (f"{temp:.0f}°C is outside what {crop['name']} can tolerate "
                       f"({crop['temp_min']}–{crop['temp_max']}°C), so this forecast is unreliable.")
        return jsonify({
            'success': True, 'crop': crop_id, 'name': crop['name'], 'emoji': crop['emoji'],
            'predicted_kg_m2': kg_m2,
            'typical_kg_m2': base,
            'vs_typical_pct': round((result['ratio_to_baseline'] - 1) * 100, 1),
            'estimated_total_kg': round(kg_m2 * area / terrace_kb.SQFT_PER_M2, 1),
            'area_sqft': area,
            'days_to_harvest': crop['days_to_harvest'],
            'history_source': history_source,
            'inputs': {'past_yields': past, 'temperature': temp, 'humidity': hum, 'sunlight': sunlight},
            'weather': weather, 'warning': warning,
            'model': yield_lstm.model_info(),
        })
    except (ValueError, TypeError) as e:
        return jsonify({'success': False, 'message': str(e)}), 400

@app.route('/api/gemini-models', methods=['GET'])
def gemini_models():
    """List available Gemini models for this API key."""
    if not GEMINI_API_KEY:
        return jsonify({'error': 'No API key set'}), 503
    url = f'https://generativelanguage.googleapis.com/v1beta/models?key={GEMINI_API_KEY}'
    resp = requests.get(url, timeout=10)
    data = resp.json()
    models = [m['name'] for m in data.get('models', []) if 'generateContent' in m.get('supportedGenerationMethods', [])]
    return jsonify({'available_models': models, 'raw': data})

# ─────────────────────────────────────────────
# ROUTES - WEATHER API
# ─────────────────────────────────────────────

@app.route('/api/reset-crops', methods=['POST'])
def reset_crops():
    Crop.query.delete()
    db.session.commit()
    seed_crops()
    return jsonify({'success': True, 'count': Crop.query.count()})

@app.route('/api/weather', methods=['GET'])
def weather():
    location = request.args.get('location', 'Chennai')
    data = get_weather_data(location)
    return jsonify({'success': True, 'weather': data})

# ─────────────────────────────────────────────
# INIT
# ─────────────────────────────────────────────

with app.app_context():
    db.create_all()
    seed_crops()

if __name__ == '__main__':
    port = int(os.environ.get("PORT", 5000))
    app.run(debug=False, host="0.0.0.0", port=port)
