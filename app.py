from flask import Flask, request, jsonify, session, send_from_directory
from flask_cors import CORS
import sqlite3, hashlib, os, secrets

app = Flask(__name__, static_folder='static')
app.secret_key = os.environ.get('SECRET_KEY', secrets.token_hex(32))
CORS(app, supports_credentials=True)

DB = 'users.db'

def init_db():
    con = sqlite3.connect(DB)
    cur = con.cursor()
    cur.execute('''CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        colab_url TEXT DEFAULT '',
        ngrok_url TEXT DEFAULT ''
    )''')
    con.commit()
    con.close()

init_db()

def hash_pw(pw):
    return hashlib.sha256(pw.encode()).hexdigest()

def get_user(username):
    con = sqlite3.connect(DB)
    cur = con.cursor()
    cur.execute('SELECT * FROM users WHERE username=?', (username,))
    row = cur.fetchone()
    con.close()
    return row

@app.route('/')
def index():
    return send_from_directory('static', 'index.html')

@app.route('/api/signup', methods=['POST'])
def signup():
    data = request.json
    username = data.get('username', '').strip().lower()
    password = data.get('password', '').strip()
    if not username or not password:
        return jsonify({'success': False, 'error': 'Username aur password zaroori hai'})
    if len(password) < 6:
        return jsonify({'success': False, 'error': 'Password kam se kam 6 characters ka ho'})
    try:
        con = sqlite3.connect(DB)
        cur = con.cursor()
        cur.execute('INSERT INTO users (username, password) VALUES (?,?)', (username, hash_pw(password)))
        con.commit()
        con.close()
        session['user'] = username
        return jsonify({'success': True, 'username': username})
    except sqlite3.IntegrityError:
        return jsonify({'success': False, 'error': 'Username pehle se exist karta hai'})

@app.route('/api/login', methods=['POST'])
def login():
    data = request.json
    username = data.get('username', '').strip().lower()
    password = data.get('password', '').strip()
    user = get_user(username)
    if not user or user[2] != hash_pw(password):
        return jsonify({'success': False, 'error': 'Username ya password galat hai'})
    session['user'] = username
    return jsonify({'success': True, 'username': username, 'colab_url': user[3], 'ngrok_url': user[4]})

@app.route('/api/logout', methods=['POST'])
def logout():
    session.clear()
    return jsonify({'success': True})

@app.route('/api/me', methods=['GET'])
def me():
    if 'user' not in session:
        return jsonify({'success': False, 'error': 'Not logged in'})
    user = get_user(session['user'])
    if not user:
        return jsonify({'success': False, 'error': 'User not found'})
    return jsonify({'success': True, 'username': user[1], 'colab_url': user[3], 'ngrok_url': user[4]})

@app.route('/api/save', methods=['POST'])
def save():
    if 'user' not in session:
        return jsonify({'success': False, 'error': 'Login karo pehle'})
    data = request.json
    con = sqlite3.connect(DB)
    cur = con.cursor()
    cur.execute('UPDATE users SET colab_url=?, ngrok_url=? WHERE username=?',
                (data.get('colab_url', ''), data.get('ngrok_url', ''), session['user']))
    con.commit()
    con.close()
    return jsonify({'success': True})

import requests as req

@app.route('/api/colab/<path:endpoint>', methods=['GET', 'POST'])
def colab_proxy(endpoint):
    if 'user' not in session:
        return jsonify({'success': False, 'error': 'Login karo'})
    user = get_user(session['user'])
    ngrok_url = user[4] if user else ''
    if not ngrok_url:
        return jsonify({'success': False, 'error': 'Pehle ngrok URL save karo'})
    try:
        url = f"{ngrok_url.rstrip('/')}/{endpoint}"
        if request.method == 'POST':
            r = req.post(url, json=request.json, timeout=10)
        else:
            r = req.get(url, timeout=10)
        return jsonify(r.json())
    except Exception as e:
        return jsonify({'success': False, 'error': f'Colab se connect nahi hua: {str(e)}'})

if __name__ == '__main__':
    app.run(debug=False, host='0.0.0.0', port=int(os.environ.get('PORT', 5000)))
