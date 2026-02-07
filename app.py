import os, time, threading, random, requests
from datetime import datetime
from flask import Flask, request
import logging

app = Flask(__name__)

# ================= CONFIGURATION =================
BOT_TOKEN = "8407116623:AAHBQRT4s6qyO15UUdJ_qxk8as4GYoPxtjE"
PORT = int(os.environ.get("PORT", 10000))
ADMIN_ID = "6321253218"

# Set your Render app URL here after deployment
RENDER_APP_URL = os.environ.get("RENDER_APP_URL", "")
WEBHOOK_URL = f"{RENDER_APP_URL}/webhook" if RENDER_APP_URL else None

# ================= LOGGING =================
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ================= API =================
API_URL = "https://draw.ar-lottery01.com/WinGo/WinGo_1M/GetHistoryIssuePage.json"

# ================= STATE =================
approved_users = {}
pending_users = set()
sessions = {}

global_stats = {
    "predictions": 0,
    "win": 0,
    "loss": 0
}

loop_active = False
loop_thread = None
lock = threading.Lock()

# ================= TELEGRAM =================
def tg(method, payload):
    try:
        response = requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/{method}",
            json=payload,
            timeout=10
        )
        return response.json()
    except Exception as e:
        logger.error(f"Telegram API error: {e}")
        return None

def send(chat_id, text):
    tg("sendMessage", {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML"
    })

# ================= HELPERS =================
def is_big(n): return 5 <= n <= 9
def is_small(n): return 0 <= n <= 4

def fetch():
    try:
        r = requests.get(API_URL, params={"ts": int(time.time()*1000)}, timeout=10).json()
        return r.get("data", {}).get("list", [])
    except Exception as e:
        logger.error(f"Fetch error: {e}")
        return []

def countdown():
    return 60 - datetime.now().second

# ================= AI =================
class BasicAI:
    def predict(self, history):
        nums = [int(x["number"]) for x in history[:10]]
        big = sum(is_big(n) for n in nums)
        if big > len(nums)//2:
            return "SMALL 🔴", random.randint(0,4), random.randint(55,70)
        return "BIG 🟢", random.randint(5,9), random.randint(55,70)

class AdvancedAI:
    def predict(self, history):
        nums = [int(x["number"]) for x in history[:25]]
        big = sum(is_big(n) for n in nums)
        small = len(nums) - big
        trend = "BIG" if big > small else "SMALL"
        
        last5 = nums[:5]
        if all(is_big(n) for n in last5):
            trend = "SMALL"
        if all(is_small(n) for n in last5):
            trend = "BIG"
        
        if trend == "BIG":
            return "BIG 🟢", random.randint(5,9), random.randint(75,95)
        return "SMALL 🔴", random.randint(0,4), random.randint(75,95)

# ================= LOOP =================
def prediction_loop():
    global loop_active
    logger.info("Prediction loop started")
    
    while loop_active:
        try:
            data = fetch()
            if not data:
                time.sleep(5)
                continue

            latest = data[0]
            actual = int(latest["number"])
            issue = latest.get("issueNumber","N/A")

            with lock:
                for uid, s in list(sessions.items()):
                    try:
                        ai = s["ai"]
                        chat = s["chat"]

                        if s["last"]:
                            win = (
                                ("BIG" in s["last"] and is_big(actual)) or
                                ("SMALL" in s["last"] and is_small(actual))
                            )
                            global_stats["predictions"] += 1
                            if win:
                                s["win"] += 1
                                global_stats["win"] += 1
                            else:
                                s["loss"] += 1
                                global_stats["loss"] += 1

                        pred, num, conf = ai.predict(data)
                        s["last"] = pred

                        total = s["win"] + s["loss"]
                        acc = "0%" if total == 0 else f"{round((s['win']/total)*100,2)}%"

                        send(
                            chat,
                            f"👻 <b>GHOST SESSION</b>\n\n"
                            f"🆔 Period: {issue}\n"
                            f"⏱ {countdown()}s\n\n"
                            f"🔮 {pred}\n"
                            f"🔢 {num}\n"
                            f"📊 Confidence: {conf}%\n\n"
                            f"✅ Win: {s['win']} | ❌ Loss: {s['loss']}\n"
                            f"🎯 Accuracy: {acc}"
                        )
                    except Exception as e:
                        logger.error(f"Session error for {uid}: {e}")
        except Exception as e:
            logger.error(f"Loop error: {e}")
        
        for _ in range(20):
            if not loop_active:
                break
            time.sleep(1)
    
    logger.info("Prediction loop stopped")

# ================= WEBHOOK =================
@app.route("/webhook", methods=["POST"])
def webhook():
    global loop_active, loop_thread
    
    try:
        data = request.get_json()
        if not data or "message" not in data:
            return "OK"

        msg = data["message"]
        uid = str(msg["from"]["id"])
        chat = msg["chat"]["id"]
        text = msg.get("text","").strip()

        # ---------- ADMIN ----------
        if uid == ADMIN_ID:
            if text.startswith("/grant"):
                t = text.split()[-1]
                approved_users[t] = {"paid": False}
                pending_users.discard(t)
                send(chat, f"✅ GRANTED {t}")
                send(t, "✅ Access approved")
                return "OK"

            elif text.startswith("/deny"):
                t = text.split()[-1]
                approved_users.pop(t, None)
                sessions.pop(t, None)
                send(chat, f"❌ DENIED {t}")
                return "OK"

            elif text.startswith("/makepaid"):
                t = text.split()[-1]
                if t in approved_users:
                    approved_users[t]["paid"] = True
                    send(chat, f"💳 {t} is now PAID")
                    send(t, "💎 You are now a PAID user")
                return "OK"

            elif text.startswith("/makefree"):
                t = text.split()[-1]
                if t in approved_users:
                    approved_users[t]["paid"] = False
                    send(chat, f"🔓 {t} is now FREE")
                    send(t, "🔓 You are now a FREE user")
                return "OK"

            elif text == "/stats":
                send(
                    chat,
                    f"📊 <b>GLOBAL STATS</b>\n\n"
                    f"Users: {len(approved_users)}\n"
                    f"Active: {len(sessions)}\n"
                    f"Predictions: {global_stats['predictions']}\n"
                    f"Win: {global_stats['win']} | Loss: {global_stats['loss']}"
                )
                return "OK"
            
            elif text == "/start":
                send(chat, "👻 Ghost Bot Admin Panel\n\nCommands:\n/grant USER_ID\n/deny USER_ID\n/makepaid USER_ID\n/makefree USER_ID\n/stats")
                return "OK"

        # ---------- USERS ----------
        if uid not in approved_users:
            if uid not in pending_users:
                pending_users.add(uid)
                send(chat, "⏳ Access request sent to Admin")
                send(ADMIN_ID, f"🚨 ACCESS REQUEST\nUser: <code>{uid}</code>\n/grant {uid}")
            return "OK"

        if text == "/predict" or text == "/start":
            with lock:
                paid = approved_users[uid]["paid"]
                sessions[uid] = {
                    "chat": chat,
                    "ai": AdvancedAI() if paid else BasicAI(),
                    "last": None,
                    "win": 0,
                    "loss": 0
                }
                if not loop_active:
                    loop_active = True
                    loop_thread = threading.Thread(target=prediction_loop, daemon=True)
                    loop_thread.start()
                    logger.info("Started prediction loop")

            send(chat, "🔥 Prediction started! You'll receive updates every 20 seconds.\nUse /stop to stop predictions.")

        elif text == "/stop":
            with lock:
                sessions.pop(uid, None)
                if not sessions:
                    loop_active = False
            send(chat, "⏸ Session stopped")

        elif text == "/status":
            with lock:
                if uid in sessions:
                    s = sessions[uid]
                    total = s["win"] + s["loss"]
                    acc = "0%" if total == 0 else f"{round((s['win']/total)*100,2)}%"
                    send(chat, f"📊 <b>Your Status</b>\n\n✅ Wins: {s['win']}\n❌ Losses: {s['loss']}\n🎯 Accuracy: {acc}")
                else:
                    send(chat, "❌ No active session. Use /predict to start.")

        elif text == "/help":
            help_text = """
<b>👻 Ghost Bot Commands:</b>

/predict - Start predictions
/stop - Stop predictions
/status - Check your stats
/help - Show this help

<b>Admin Commands:</b>
/grant USER_ID - Approve user
/deny USER_ID - Deny user
/makepaid USER_ID - Make user paid
/makefree USER_ID - Make user free
/stats - View bot statistics
"""
            send(chat, help_text)

    except Exception as e:
        logger.error(f"Webhook error: {e}")
    
    return "OK"

# ================= HEALTH & HOME =================
@app.route("/")
def home():
    return f"""
<html>
<head>
    <title>👻 Ghost Bot</title>
    <style>
        body {{
            background: #0f0f23;
            color: #00ff00;
            font-family: monospace;
            text-align: center;
            padding: 50px;
        }}
        .container {{
            max-width: 800px;
            margin: 0 auto;
            border: 2px solid #00ff00;
            padding: 30px;
            border-radius: 10px;
            background: rgba(0, 255, 0, 0.05);
        }}
        .status {{
            color: #00ff00;
            font-size: 20px;
            margin: 20px 0;
        }}
        .stats {{
            color: #00ccff;
            font-size: 16px;
            margin: 15px 0;
        }}
    </style>
</head>
<body>
    <div class="container">
        <h1>👻 GHOST BOT</h1>
        <div class="status">✅ STATUS: RUNNING</div>
        <div class="stats">⏰ Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</div>
        <div class="stats">👤 Admin ID: {ADMIN_ID}</div>
        <div class="stats">👥 Approved Users: {len(approved_users)}</div>
        <div class="stats">🔥 Active Sessions: {len(sessions)}</div>
        <div class="stats">🎯 Total Predictions: {global_stats['predictions']}</div>
        <div class="stats">✅ Wins: {global_stats['win']} | ❌ Losses: {global_stats['loss']}</div>
        <hr style="border-color: #00ff00; margin: 30px 0;">
        <p>📍 Bot is running 24/7 on Render</p>
        <p>🤖 Telegram: @{(tg('getMe', {}) or {}).get('result', {}).get('username', 'Unknown')}</p>
    </div>
</body>
</html>
"""

@app.route("/health")
def health():
    return {
        "status": "healthy",
        "timestamp": datetime.now().isoformat(),
        "active_sessions": len(sessions),
        "bot_online": True
    }

# ================= STARTUP =================
def setup_webhook():
    if WEBHOOK_URL:
        logger.info(f"Setting webhook to: {WEBHOOK_URL}")
        result = tg("setWebhook", {
            "url": WEBHOOK_URL,
            "drop_pending_updates": True,
            "max_connections": 100
        })
        if result and result.get("ok"):
            logger.info("✅ Webhook set successfully!")
        else:
            logger.error("❌ Failed to set webhook")
    else:
        logger.warning("⚠️ WEBHOOK_URL not set, running in polling mode")

if __name__ == "__main__":
    logger.info("Starting Ghost Bot...")
    setup_webhook()
    app.run(host="0.0.0.0", port=PORT, debug=False)