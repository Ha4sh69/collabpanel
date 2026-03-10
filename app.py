from flask import Flask, request, jsonify, session, send_from_directory
from flask_cors import CORS
from instagrapi import Client
from groq import Groq
import sqlite3, hashlib, os, secrets, threading, time

app = Flask(__name__, static_folder='static')
app.secret_key = os.environ.get('SECRET_KEY', secrets.token_hex(32))
CORS(app, supports_credentials=True)
DB = 'users.db'
GROQ_API_KEY = os.environ.get('GROQ_API_KEY', 'os.environ.get('GROQ_API_KEY','')')

bot_states = {}
stop_flags = {}

def init_db():
    con = sqlite3.connect(DB); cur = con.cursor()
    cur.execute('''CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        ig_user TEXT DEFAULT '',
        ig_pass TEXT DEFAULT ''
    )''')
    con.commit(); con.close()

init_db()

def hash_pw(pw): return hashlib.sha256(pw.encode()).hexdigest()
def get_user(u):
    con=sqlite3.connect(DB); cur=con.cursor()
    cur.execute('SELECT * FROM users WHERE username=?',(u,))
    row=cur.fetchone(); con.close(); return row

@app.route('/')
def index(): return send_from_directory('static','index.html')

@app.route('/api/signup',methods=['POST'])
def signup():
    d=request.json; u=d.get('username','').strip().lower(); p=d.get('password','').strip()
    if not u or not p: return jsonify({'success':False,'error':'Fields missing'})
    if len(p)<6: return jsonify({'success':False,'error':'Password 6+ chars'})
    try:
        con=sqlite3.connect(DB); cur=con.cursor()
        cur.execute('INSERT INTO users (username,password) VALUES (?,?)',(u,hash_pw(p)))
        con.commit(); con.close(); session['user']=u
        return jsonify({'success':True,'username':u})
    except: return jsonify({'success':False,'error':'Username exists'})

@app.route('/api/login',methods=['POST'])
def login():
    d=request.json; u=d.get('username','').strip().lower(); p=d.get('password','').strip()
    user=get_user(u)
    if not user or user[2]!=hash_pw(p): return jsonify({'success':False,'error':'Wrong credentials'})
    session['user']=u
    return jsonify({'success':True,'username':u,'ig_user':user[3]})

@app.route('/api/logout',methods=['POST'])
def logout():
    session.clear(); return jsonify({'success':True})

@app.route('/api/me',methods=['GET'])
def me():
    if 'user' not in session: return jsonify({'success':False})
    user=get_user(session['user'])
    if not user: return jsonify({'success':False})
    return jsonify({'success':True,'username':user[1],'ig_user':user[3]})

@app.route('/api/save',methods=['POST'])
def save():
    if 'user' not in session: return jsonify({'success':False,'error':'Login karo'})
    d=request.json; con=sqlite3.connect(DB); cur=con.cursor()
    cur.execute('UPDATE users SET ig_user=?,ig_pass=? WHERE username=?',
        (d.get('ig_user',''),d.get('ig_pass',''),session['user']))
    con.commit(); con.close(); return jsonify({'success':True})

def get_vibe_reply(chat_history, user_text, my_id, mode="normal"):
    if mode=="pro":
        sys_msg="Give a professional, accurate, and concise answer."
    else:
        sys_msg=("Analyze the vibe of the last 20 messages. Match user energy - aggressive=aggressive, chill=chill. "
                "1-2 lines max. Match language (Hinglish/Punjabi/English). Be human, not bot. No formal talk.")
    try:
        client_ai=Groq(api_key=GROQ_API_KEY)
        msgs=[{"role":"system","content":sys_msg}]
        for m in chat_history:
            if hasattr(m,'text') and m.text:
                role="assistant" if str(m.user_id)==str(my_id) else "user"
                msgs.append({"role":role,"content":m.text})
        msgs.append({"role":"user","content":user_text})
        res=client_ai.chat.completions.create(model="llama-3.3-70b-versatile",messages=msgs,temperature=0.8)
        return res.choices[0].message.content
    except: return "Server hang hai, thoda ruk ja!"

def run_bot(username, ig_user, ig_pass):
    stop_flags[username]=threading.Event()
    bot_states[username]={"running":True,"dms_sent":0,"last_action":"Logging in...","log":None}
    bot_active=True
    try:
        cl=Client()
        cl.login(ig_user, ig_pass)
        time.sleep(3)
        my_id=cl.user_id
        bot_states[username]["last_action"]=f"✅ Logged in as {ig_user}"
        last_msg_id=None
        while not stop_flags[username].is_set():
            try:
                threads=cl.direct_threads(5)
                for thread in threads:
                    if stop_flags[username].is_set(): break
                    messages=cl.direct_messages(thread.id,amount=20)
                    if not messages: continue
                    latest=messages[0]
                    if not latest.text: continue
                    text=latest.text.strip().lower()
                    if text=="!commands":
                        cl.direct_answer(thread.id,"🤖 Commands:\n!stop - Bot off\n!on - Bot on\n!ai [ques] - Pro Answer")
                        continue
                    if text=="!stop":
                        bot_active=False
                        cl.direct_answer(thread.id,"🔴 Bot off. Chup hoon ab.")
                        continue
                    if text=="!on":
                        bot_active=True
                        cl.direct_answer(thread.id,"🟢 On hoon. Bol kya scene hai?")
                        continue
                    if str(latest.user_id)!=str(my_id) and latest.id!=last_msg_id:
                        if text.startswith("!ai "):
                            reply=get_vibe_reply([],text.replace("!ai ",""),my_id,mode="pro")
                            cl.direct_answer(thread.id,f"🧠 {reply}")
                        elif bot_active:
                            reply=get_vibe_reply(list(reversed(messages)),latest.text,my_id)
                            cl.direct_answer(thread.id,reply)
                        bot_states[username]["dms_sent"]+=1
                        bot_states[username]["last_action"]=f"Reply bheja ✅"
                        bot_states[username]["log"]=f"✅ {latest.text[:30]}"
                        last_msg_id=latest.id
                        break
                time.sleep(8)
            except Exception as e:
                bot_states[username]["last_action"]=f"Error: {str(e)[:50]}"
                time.sleep(20)
    except Exception as e:
        bot_states[username]["last_action"]=f"❌ Login failed: {str(e)[:50]}"
    finally:
        bot_states[username]["running"]=False

@app.route('/api/status',methods=['GET'])
def status():
    if 'user' not in session: return jsonify({'success':False})
    u=session['user']
    state=bot_states.get(u,{"running":False,"dms_sent":0,"last_action":"Ready","log":None})
    return jsonify({**state,'success':True})

@app.route('/api/start',methods=['POST'])
def start():
    if 'user' not in session: return jsonify({'success':False,'error':'Login karo'})
    u=session['user']
    if bot_states.get(u,{}).get('running'): return jsonify({'success':False,'error':'Already running'})
    d=request.json; user=get_user(u)
    ig_user=d.get('ig_user') or (user[3] if user else '')
    ig_pass=d.get('ig_pass') or (user[4] if user else '')
    if not ig_user or not ig_pass: return jsonify({'success':False,'error':'ID/Pass missing'})
    threading.Thread(target=run_bot,args=(u,ig_user,ig_pass),daemon=True).start()
    return jsonify({'status':'started','success':True})

@app.route('/api/stop',methods=['POST'])
def stop():
    if 'user' not in session: return jsonify({'success':False})
    u=session['user']
    if u in stop_flags: stop_flags[u].set()
    if u in bot_states: bot_states[u]['running']=False
    return jsonify({'status':'stopped','success':True})

if __name__=='__main__':
    app.run(debug=False,host='0.0.0.0',port=int(os.environ.get('PORT',5000)))
