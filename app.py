import os
import hashlib
import requests
import cloudinary
import cloudinary.uploader
from flask import (Flask, render_template, request, redirect,
                   url_for, session, flash)
from functools import wraps
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv('SECRET_KEY', 'baseball-coaching-secret-2024')

cloudinary.config(
    cloud_name=os.getenv('CLOUDINARY_CLOUD_NAME'),
    api_key=os.getenv('CLOUDINARY_API_KEY'),
    api_secret=os.getenv('CLOUDINARY_API_SECRET')
)

SUPABASE_URL = os.getenv('SUPABASE_URL')
SUPABASE_KEY = os.getenv('SUPABASE_SERVICE_KEY')


def sb_headers():
    return {
        'apikey': SUPABASE_KEY,
        'Authorization': f'Bearer {SUPABASE_KEY}',
        'Content-Type': 'application/json',
        'Prefer': 'return=representation'
    }


def hash_pw(password):
    return hashlib.sha256(password.encode()).hexdigest()


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated


def coach_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if session.get('role') != 'coach':
            return redirect(url_for('athlete_dashboard'))
        return f(*args, **kwargs)
    return decorated


@app.route('/')
def index():
    if 'user_id' in session:
        return redirect(url_for('coach_dashboard') if session.get('role') == 'coach'
                        else url_for('athlete_dashboard'))
    return redirect(url_for('login'))


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password']
        pw_hash = hash_pw(password)

        res = requests.get(
            f'{SUPABASE_URL}/rest/v1/users',
            headers=sb_headers(),
            params={'username': f'eq.{username}', 'password_hash': f'eq.{pw_hash}'}
        )
        users = res.json()

        if users:
            u = users[0]
            session['user_id'] = u['id']
            session['username'] = u['username']
            session['name'] = u['name']
            session['role'] = u['role']
            return redirect(url_for('coach_dashboard') if u['role'] == 'coach'
                            else url_for('athlete_dashboard'))
        flash('ユーザー名またはパスワードが間違っています')

    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))


# ────────── ATHLETE ──────────

@app.route('/athlete')
@login_required
def athlete_dashboard():
    res = requests.get(
        f'{SUPABASE_URL}/rest/v1/submissions',
        headers=sb_headers(),
        params={
            'athlete_id': f'eq.{session["user_id"]}',
            'order': 'created_at.desc',
            'select': '*,feedback(id)'
        }
    )
    submissions = res.json() if res.ok else []
    return render_template('athlete.html', submissions=submissions)


@app.route('/athlete/upload', methods=['POST'])
@login_required
def upload_video():
    if 'video' not in request.files or request.files['video'].filename == '':
        flash('動画を選択してください')
        return redirect(url_for('athlete_dashboard'))

    video = request.files['video']
    notes = request.form.get('notes', '').strip()

    try:
        result = cloudinary.uploader.upload(
            video,
            resource_type='video',
            folder='baseball-coaching'
        )
    except Exception as e:
        flash(f'アップロードに失敗しました: {e}')
        return redirect(url_for('athlete_dashboard'))

    requests.post(
        f'{SUPABASE_URL}/rest/v1/submissions',
        headers=sb_headers(),
        json={
            'athlete_id': session['user_id'],
            'video_url': result['secure_url'],
            'video_public_id': result['public_id'],
            'notes': notes
        }
    )
    flash('動画をアップロードしました！')
    return redirect(url_for('athlete_dashboard'))


# ────────── COACH ──────────

@app.route('/coach')
@login_required
@coach_required
def coach_dashboard():
    res = requests.get(
        f'{SUPABASE_URL}/rest/v1/submissions',
        headers=sb_headers(),
        params={
            'order': 'created_at.desc',
            'select': '*,users(name,username),feedback(id)'
        }
    )
    submissions = res.json() if res.ok else []
    return render_template('coach.html', submissions=submissions)


@app.route('/coach/athletes')
@login_required
@coach_required
def manage_athletes():
    res = requests.get(
        f'{SUPABASE_URL}/rest/v1/users',
        headers=sb_headers(),
        params={'role': 'eq.athlete', 'order': 'name.asc'}
    )
    athletes = res.json() if res.ok else []
    return render_template('athletes.html', athletes=athletes)


@app.route('/coach/athletes/add', methods=['POST'])
@login_required
@coach_required
def add_athlete():
    name = request.form['name'].strip()
    username = request.form['username'].strip()
    password = request.form['password'].strip()

    if not all([name, username, password]):
        flash('全項目を入力してください')
        return redirect(url_for('manage_athletes'))

    requests.post(
        f'{SUPABASE_URL}/rest/v1/users',
        headers=sb_headers(),
        json={
            'name': name,
            'username': username,
            'password_hash': hash_pw(password),
            'role': 'athlete'
        }
    )
    flash(f'{name} を追加しました')
    return redirect(url_for('manage_athletes'))


# ────────── SHARED ──────────

@app.route('/submission/<submission_id>')
@login_required
def submission_detail(submission_id):
    res = requests.get(
        f'{SUPABASE_URL}/rest/v1/submissions',
        headers=sb_headers(),
        params={
            'id': f'eq.{submission_id}',
            'select': '*,users(name,username),feedback(*)'
        }
    )
    data = res.json()
    if not data:
        return redirect(url_for('index'))

    sub = data[0]
    if session.get('role') == 'athlete' and sub['athlete_id'] != session['user_id']:
        return redirect(url_for('athlete_dashboard'))

    return render_template('detail.html', sub=sub)


@app.route('/feedback/<submission_id>', methods=['POST'])
@login_required
@coach_required
def add_feedback(submission_id):
    content = request.form.get('content', '').strip()
    if content:
        requests.post(
            f'{SUPABASE_URL}/rest/v1/feedback',
            headers=sb_headers(),
            json={
                'submission_id': submission_id,
                'coach_id': session['user_id'],
                'content': content
            }
        )
    return redirect(url_for('submission_detail', submission_id=submission_id))


if __name__ == '__main__':
    port = int(os.getenv('PORT', 5000))
    app.run(host='0.0.0.0', port=port)
