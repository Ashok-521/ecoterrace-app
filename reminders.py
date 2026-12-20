"""
Care reminders for terrace gardeners (standard library only).

Turns "what I planted and when" into watering, fertilising and harvest tasks, using the crop
data in data/terrace_crops.json, and adds weather alerts for the user's own crops.

Rules (simple and explainable - change the constants to tune them):
  water      every 1 / 2 / 4 days for high / moderate / low water-need crops, counted from the last
             time the user marked it done (or the planting date)
  fertilise  first feed 10 days after planting for quick crops (harvest in 30 days or less),
             otherwise 14 days; then repeat at the same interval (every 30 days for perennials).
             No feeding in the last 7 days before harvest.
  harvest    planting date + the crop's days_to_harvest
"""
from datetime import timedelta

import terrace_kb

WATER_EVERY_DAYS = {'high': 1, 'moderate': 2, 'low': 4}
GENERIC_WATER_DAYS = 2
PERENNIAL_DAYS = 180
SOON_DAYS = 3
UPCOMING_WINDOW_DAYS = 7

TASK_LABEL = {'water': 'Water', 'fertilize': 'Feed', 'harvest': 'Harvest'}
TASK_ICON = {'water': '💧', 'fertilize': '🌱', 'harvest': '🌾'}


def find_crop(name):
    """Match a crop typed by the user ('Tomato', 'tomatoes ') to the knowledge base, else None."""
    n = (name or '').strip().lower()
    if not n:
        return None
    crops = terrace_kb.load_crops()
    for c in crops:
        if n == c['name'].lower() or n == c['id']:
            return c
    for c in crops:                                   # 'tomato' <-> 'tomatoes', 'chilli' <-> 'chilli peppers'
        cn = c['name'].lower()
        if len(n) >= 4 and (cn.startswith(n) or n.startswith(cn.rstrip('s'))):
            return c
    return None


def care_plan(crop):
    """Intervals for one crop (crop may be None for an unknown plant)."""
    if crop is None:
        return {'water_every': GENERIC_WATER_DAYS, 'fert_every': 14, 'harvest_days': None}
    days = crop['days_to_harvest']
    fert = 30 if days >= PERENNIAL_DAYS else (10 if days <= 30 else 14)
    return {'water_every': WATER_EVERY_DAYS.get(crop['water_needs'], GENERIC_WATER_DAYS),
            'fert_every': fert, 'harvest_days': days}


def _status(days_until):
    if days_until < 0:
        return 'overdue'
    if days_until == 0:
        return 'today'
    return 'soon' if days_until <= SOON_DAYS else 'later'


def _message(task, name, days_until):
    verb = {'water': 'Water', 'fertilize': 'Feed', 'harvest': 'Harvest'}[task]
    extra = ' (compost or organic fertiliser)' if task == 'fertilize' else ''
    if task == 'harvest':
        if days_until <= 0:
            return f'{name} is ready to harvest' + (f' ({-days_until} day(s) ago)' if days_until < 0 else ' today')
        return f'{name} will be ready to harvest in {days_until} day(s)'
    if days_until < 0:
        return f'{verb} your {name}{extra}: {-days_until} day(s) overdue'
    if days_until == 0:
        return f'{verb} your {name}{extra} today'
    return f'{verb} your {name}{extra} in {days_until} day(s)'


def plan_tasks(name, planted, last_done, today):
    """
    name      : crop name as the user entered it
    planted   : date planted
    last_done : {'water': date, 'fertilize': date}  (only tasks the user marked done)
    today     : date
    Returns the next water / fertilise / harvest task for this plant.
    """
    crop = find_crop(name)
    plan = care_plan(crop)
    shown = crop['name'] if crop else name
    tasks = []

    def add(task, due):
        d = (due - today).days
        tasks.append({'task': task, 'icon': TASK_ICON[task], 'due_date': due.isoformat(), 'days': d,
                      'status': _status(d), 'message': _message(task, shown, d)})

    harvest_due = planted + timedelta(days=plan['harvest_days']) if plan['harvest_days'] else None
    add('water', (last_done.get('water') or planted) + timedelta(days=plan['water_every']))
    fert_due = (last_done.get('fertilize') or planted) + timedelta(days=plan['fert_every'])
    cutoff = harvest_due - timedelta(days=7) if harvest_due else None
    if cutoff is None or (fert_due <= cutoff and today < cutoff):
        add('fertilize', fert_due)
    if harvest_due is not None:
        add('harvest', harvest_due)
    return tasks, bool(crop)


def weather_alerts(weather, plant_names):
    """Short alerts based on today's weather and the crops the user actually grows."""
    if not weather or not plant_names:
        return []
    temp, hum = float(weather['temperature']), float(weather['humidity'])
    desc = str(weather.get('description', '')).lower()
    crops = [(n, find_crop(n)) for n in plant_names]
    alerts = []

    hot = sorted({(c['name'] if c else n) for n, c in crops if c and temp > c['temp_max'] - 2})
    if temp >= 36 or hot:
        who = f" Most at risk: {', '.join(hot)}." if hot else ''
        alerts.append({'level': 'warning', 'icon': '🔥',
                       'message': f'Hot day ({temp:.0f}°C): water early morning and evening and give shade at noon.{who}'})
    cold = sorted({c['name'] for n, c in crops if c and temp < c['temp_min'] + 3})
    if cold:
        alerts.append({'level': 'warning', 'icon': '🥶',
                       'message': f"Cold ({temp:.0f}°C): protect {', '.join(cold)} (cover at night, move away from wind)."})
    if any(w in desc for w in ('rain', 'drizzle', 'thunderstorm')):
        alerts.append({'level': 'info', 'icon': '🌧️',
                       'message': 'Rain today: you can skip watering and check that pots drain well.'})
    if hum >= 90:
        alerts.append({'level': 'info', 'icon': '🍄',
                       'message': f'Very humid ({hum:.0f}%): water at the soil, not the leaves, and watch for fungal spots.'})
    return alerts
