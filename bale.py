import os
import time
import sqlite3
import requests
import threading
import shutil
from datetime import datetime, date
from dotenv import load_dotenv

load_dotenv()

# ==================== تنظیمات ====================
BALE_TOKEN = os.getenv("BALE_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", 1369192211))
BACKUP_ID = int(os.getenv("BACKUP_ID", 5801092981))
PUBLIC_MAJID_TOKEN = os.getenv("PUBLIC_MAJID_TOKEN", "")
OPENWEATHER_KEY = os.getenv("OPENWEATHER_KEY", "")

BASE_URL = f"https://tapi.bale.ai/bot{BALE_TOKEN}/"
DB_NAME = "bot_data.db"

user_states = {}

# ==================== دیتابیس ====================
def init_db():
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()

    c.execute('''CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        username TEXT,
        first_name TEXT,
        majid_token TEXT DEFAULT '',
        daily_usage INTEGER DEFAULT 0,
        last_usage_date TEXT,
        joined_at TEXT
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS suggested_apis (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        title TEXT,
        description TEXT,
        needs_token INTEGER,
        url TEXT,
        status TEXT DEFAULT 'pending',
        created_at TEXT
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS jokes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        joke_text TEXT UNIQUE,
        created_at TEXT
    )''')

    conn.commit()
    conn.close()

def get_setting(key, default=""):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("SELECT value FROM settings WHERE key=?", (key,))
    row = c.fetchone()
    conn.close()
    return row[0] if row else default

def set_setting(key, value):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))
    conn.commit()
    conn.close()

def get_user(user_id):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("SELECT * FROM users WHERE user_id=?", (user_id,))
    row = c.fetchone()
    conn.close()
    return row

def ensure_user(user_id, username="", first_name=""):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("SELECT user_id FROM users WHERE user_id=?", (user_id,))
    if not c.fetchone():
        c.execute(
            "INSERT INTO users (user_id, username, first_name, joined_at) VALUES (?, ?, ?, ?)",
            (user_id, username, first_name, datetime.now().isoformat())
        )
        conn.commit()
    conn.close()

def update_user_token(user_id, token):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("UPDATE users SET majid_token=? WHERE user_id=?", (token, user_id))
    conn.commit()
    conn.close()

def check_and_increment_usage(user_id):
    """محدودیت ۳ بار در روز (فقط برای کسانی که توکن شخصی ندارند)"""
    today = str(date.today())
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("SELECT daily_usage, last_usage_date, majid_token FROM users WHERE user_id=?", (user_id,))
    row = c.fetchone()
    if not row:
        conn.close()
        return False

    usage, last_date, token = row
    if last_date != today:
        usage = 0

    # اگر توکن شخصی داشته باشد محدودیت روزانه اعمال نمی‌شود
    if token and token.strip():
        conn.close()
        return True

    if usage >= 3:
        conn.close()
        return False

    c.execute(
        "UPDATE users SET daily_usage=?, last_usage_date=? WHERE user_id=?",
        (usage + 1, today, user_id)
    )
    conn.commit()
    conn.close()
    return True

# ==================== محدودیت ۱ دقیقه‌ای Majid ====================
def can_use_majid(user_id, is_public=True):
    key = "global_last_majid" if is_public else f"user_last_majid_{user_id}"
    last_time = get_setting(key)
    if last_time:
        try:
            last = datetime.fromisoformat(last_time)
            if (datetime.now() - last).total_seconds() < 60:
                return False
        except:
            pass
    return True

def set_majid_used(user_id, is_public=True):
    key = "global_last_majid" if is_public else f"user_last_majid_{user_id}"
    set_setting(key, datetime.now().isoformat())

# ==================== جوک ====================
def save_joke(joke_text):
    if not joke_text or len(str(joke_text).strip()) < 5:
        return
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    try:
        c.execute(
            "INSERT OR IGNORE INTO jokes (joke_text, created_at) VALUES (?, ?)",
            (str(joke_text).strip(), datetime.now().isoformat())
        )
        conn.commit()
    except:
        pass
    conn.close()

def get_random_saved_joke():
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("SELECT joke_text FROM jokes ORDER BY RANDOM() LIMIT 1")
    row = c.fetchone()
    conn.close()
    return row[0] if row else None

# ==================== توابع بله ====================
def send_message(chat_id, text, reply_markup=None):
    payload = {"chat_id": chat_id, "text": text}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        requests.post(BASE_URL + "sendMessage", json=payload, timeout=15)
    except Exception as e:
        print("send_message error:", e)

def send_document(chat_id, file_path, caption=""):
    try:
        with open(file_path, "rb") as f:
            files = {"document": f}
            data = {"chat_id": chat_id, "caption": caption}
            requests.post(BASE_URL + "sendDocument", data=data, files=files, timeout=30)
    except Exception as e:
        print("send_document error:", e)

def get_updates(offset=None):
    params = {"timeout": 30}
    if offset:
        params["offset"] = offset
    try:
        r = requests.get(BASE_URL + "getUpdates", params=params, timeout=35)
        return r.json()
    except:
        return {"ok": False, "result": []}

# ==================== کیبوردها ====================
def main_keyboard():
    return {
        "keyboard": [
            [{"text": "💰 قیمت"}, {"text": "🌤️ آب و هوا"}],
            [{"text": "📖 آیه"}, {"text": "📜 حدیث"}],
            [{"text": "🔮 فال"}, {"text": "😂 جوک"}],
            [{"text": "🧮 ماشین حساب"}, {"text": "💡 پیشنهاد API"}],
            [{"text": "🔑 تنظیم توکن"}, {"text": "🤖 ربات‌های دیگر"}],
            [{"text": "ℹ️ راهنما"}]
        ],
        "resize_keyboard": True
    }

def admin_keyboard():
    return {
        "keyboard": [
            [{"text": "📢 پیام همگانی"}, {"text": "📦 بکاپ"}],
            [{"text": "📋 راهنمای ادمین"}, {"text": "🔙 بازگشت به منوی اصلی"}]
        ],
        "resize_keyboard": True
    }

def cancel_keyboard():
    return {
        "keyboard": [[{"text": "❌ لغو"}]],
        "resize_keyboard": True
    }

# ==================== قابلیت‌ها ====================
def get_prices():
    try:
        r = requests.get("https://call5.tgju.org/ajax.json", timeout=10)
        data = r.json().get("current", {})

        dollar = data.get("price_dollar_rl", {}).get("p", "نامشخص")
        euro = data.get("price_eur", {}).get("p", "نامشخص")
        gold18 = data.get("geram18", {}).get("p") or data.get("tgju_gold_irg18", {}).get("p", "نامشخص")
        sekee = data.get("sekee", {}).get("p", "نامشخص")

        return f"""*قیمت‌های لحظه‌ای*

💵 دلار: `{dollar}` ریال
💶 یورو: `{euro}` ریال
🥇 طلای ۱۸ عیار: `{gold18}` ریال
🪙 سکه امامی: `{sekee}` ریال

منبع: tgju.org"""
    except:
        return "خطا در دریافت قیمت‌ها. لطفاً دوباره تلاش کنید."

def get_weather(city):
    if not OPENWEATHER_KEY:
        return "کلید OpenWeather تنظیم نشده است."
    try:
        url = f"https://api.openweathermap.org/data/2.5/weather?q={city}&appid={OPENWEATHER_KEY}&units=metric&lang=fa"
        r = requests.get(url, timeout=10)
        data = r.json()
        if data.get("cod") != 200:
            return f"شهر «{city}» پیدا نشد. نام را دقیق‌تر وارد کنید."

        temp = data["main"]["temp"]
        feels = data["main"]["feels_like"]
        desc = data["weather"][0]["description"]
        humidity = data["main"]["humidity"]
        wind = data["wind"]["speed"]

        return f"""*آب و هوای {city}*

🌡️ دما: {temp}°C
🤔 حس واقعی: {feels}°C
☁️ وضعیت: {desc}
💧 رطوبت: {humidity}%
💨 باد: {wind} m/s"""
    except Exception as e:
        return f"خطا در دریافت آب‌وهوا."

def call_majid(endpoint, token=None, method="GET", data=None):
    token = token or PUBLIC_MAJID_TOKEN
    if not token:
        return None, "توکن Majid تنظیم نشده است."

    url = f"https://api.majidapi.ir{endpoint}"
    params = {"token": token}

    try:
        if method == "GET":
            r = requests.get(url, params=params, timeout=15)
        else:
            payload = data or {}
            payload["token"] = token
            r = requests.post(url, json=payload, timeout=15)

        if r.status_code == 200:
            return r.json(), None
        return None, f"خطای API ({r.status_code})"
    except Exception as e:
        return None, str(e)

def get_joke(user_id):
    user = get_user(user_id)
    user_token = user[3] if user else ""
    is_public = not (user_token and user_token.strip())
    token = user_token if not is_public else PUBLIC_MAJID_TOKEN

    # محدودیت ۱ دقیقه‌ای
    if not can_use_majid(user_id, is_public=is_public):
        saved = get_random_saved_joke()
        if saved:
            return f"⏳ محدودیت ۱ دقیقه‌ای فعال است.\n\n{saved}"
        return "⏳ لطفاً ۱ دقیقه صبر کنید و دوباره امتحان کنید."

    result, error = call_majid("/fun/joke", token=token)

    if error:
        saved = get_random_saved_joke()
        if saved:
            return f"⚠️ API موقتاً در دسترس نیست.\n\n{saved}"
        return f"خطا: {error}"

    joke = ""
    if isinstance(result, dict):
        joke = result.get("result") or result.get("joke") or result.get("data") or str(result)
    else:
        joke = str(result)

    save_joke(joke)
    set_majid_used(user_id, is_public=is_public)
    return joke

def get_fal(user_id):
    user = get_user(user_id)
    user_token = user[3] if user else ""
    is_public = not (user_token and user_token.strip())
    token = user_token if not is_public else PUBLIC_MAJID_TOKEN

    if not can_use_majid(user_id, is_public=is_public):
        return "⏳ محدودیت ۱ دقیقه‌ای فعال است. لطفاً کمی صبر کنید."

    result, error = call_majid("/fun/fal?type=text", token=token)
    if error:
        return f"خطا: {error}"

    set_majid_used(user_id, is_public=is_public)

    if isinstance(result, dict):
        return result.get("result") or result.get("fal") or str(result)
    return str(result)

def get_hadith(user_id):
    user = get_user(user_id)
    user_token = user[3] if user else ""
    is_public = not (user_token and user_token.strip())
    token = user_token if not is_public else PUBLIC_MAJID_TOKEN

    if not can_use_majid(user_id, is_public=is_public):
        return "⏳ محدودیت ۱ دقیقه‌ای فعال است. لطفاً کمی صبر کنید."

    result, error = call_majid("/fun/hadith", token=token)
    if error:
        return f"خطا: {error}"

    set_majid_used(user_id, is_public=is_public)

    if isinstance(result, dict):
        return result.get("result") or result.get("hadith") or str(result)
    return str(result)

def get_ayah():
    return """*آیه تصادفی*

بِسْمِ اللَّهِ الرَّحْمَٰنِ الرَّحِيمِ
«إِنَّ مَعَ الْعُسْرِ يُسْرًا»
(سوره شرح - آیه ۶)

ترجمه: یقیناً با سختی، آسانی است."""

# ==================== بکاپ ====================
def create_backup():
    backup_name = f"backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
    try:
        shutil.copy(DB_NAME, backup_name)
        return backup_name
    except Exception as e:
        print("Backup error:", e)
        return None

def hourly_backup():
    while True:
        time.sleep(3600)
        backup_file = create_backup()
        if backup_file:
            send_document(BACKUP_ID, backup_file, caption=f"بکاپ خودکار - {datetime.now().strftime('%Y-%m-%d %H:%M')}")
            try:
                os.remove(backup_file)
            except:
                pass

# ==================== هندلر اصلی ====================
def handle_message(message):
    chat_id = message["chat"]["id"]
    user_id = message["from"]["id"]
    text = message.get("text", "").strip()
    username = message["from"].get("username", "")
    first_name = message["from"].get("first_name", "")

    ensure_user(user_id, username, first_name)
    is_admin = user_id == ADMIN_ID
    state = user_states.get(user_id)

    # ---------- حالت‌های مکالمه ----------
    if state:
        if text == "❌ لغو":
            user_states.pop(user_id, None)
            send_message(chat_id, "لغو شد.", reply_markup=main_keyboard())
            return

        if state == "suggest_title":
            user_states[user_id] = {"step": "suggest_desc", "title": text}
            send_message(chat_id, "حالا کاربرد این API رو بنویس:", reply_markup=cancel_keyboard())
            return

        if isinstance(state, dict) and state.get("step") == "suggest_desc":
            user_states[user_id] = {"step": "suggest_token", "title": state["title"], "desc": text}
            send_message(chat_id, "آیا این API نیاز به توکن داره؟\nبله یا خیر بنویس:", reply_markup=cancel_keyboard())
            return

        if isinstance(state, dict) and state.get("step") == "suggest_token":
            needs = 1 if text.strip() in ["بله", "آره", "yes", "1"] else 0
            user_states[user_id] = {
                "step": "suggest_url",
                "title": state["title"],
                "desc": state["desc"],
                "needs": needs
            }
            if needs:
                send_message(
                    chat_id,
                    "لینک API رو بفرست و جای توکن رو با `{TOKEN}` مشخص کن.\nمثال:\nhttps://api.example.com/data?token={TOKEN}",
                    reply_markup=cancel_keyboard()
                )
            else:
                send_message(chat_id, "لینک API رو بفرست:", reply_markup=cancel_keyboard())
            return

        if isinstance(state, dict) and state.get("step") == "suggest_url":
            conn = sqlite3.connect(DB_NAME)
            c = conn.cursor()
            c.execute(
                "INSERT INTO suggested_apis (user_id, title, description, needs_token, url, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (user_id, state["title"], state["desc"], state["needs"], text, datetime.now().isoformat())
            )
            conn.commit()
            conn.close()
            user_states.pop(user_id, None)
            send_message(chat_id, "✅ پیشنهادت ثبت شد. ممنون!", reply_markup=main_keyboard())
            return

        if state == "set_token":
            update_user_token(user_id, text)
            user_states.pop(user_id, None)
            send_message(chat_id, "✅ توکن Majid شما ذخیره شد.", reply_markup=main_keyboard())
            return

        if state == "weather_city":
            user_states.pop(user_id, None)
            result = get_weather(text)
            send_message(chat_id, result, reply_markup=main_keyboard())
            return

        if state == "calculator":
            user_states.pop(user_id, None)
            send_message(chat_id, f"عبارت دریافت شد: `{text}`\n(قابلیت ماشین حساب به زودی کامل می‌شود)", reply_markup=main_keyboard())
            return

        if state == "broadcast" and is_admin:
            conn = sqlite3.connect(DB_NAME)
            c = conn.cursor()
            c.execute("SELECT user_id FROM users")
            users = c.fetchall()
            conn.close()
            count = 0
            for u in users:
                try:
                    send_message(u[0], text)
                    count += 1
                    time.sleep(0.05)
                except:
                    pass
            user_states.pop(user_id, None)
            send_message(chat_id, f"✅ پیام همگانی به {count} کاربر ارسال شد.", reply_markup=admin_keyboard())
            return

    # ---------- دستورات عادی ----------
    if text in ["/start", "شروع"]:
        send_message(chat_id, f"سلام {first_name}!\nبه ربات خوش اومدی.", reply_markup=main_keyboard())
        return

    if text == "ℹ️ راهنما":
        help_text = """*راهنمای ربات*

💰 قیمت → قیمت دلار، طلا، سکه
🌤️ آب و هوا → وضعیت آب‌وهوای شهر
📖 آیه → آیه تصادفی قرآن
📜 حدیث → حدیث تصادفی
🔮 فال → فال حافظ
😂 جوک → جوک
🧮 ماشین حساب → محاسبات
💡 پیشنهاد API → پیشنهاد وب‌سرویس جدید
🔑 تنظیم توکن → وارد کردن توکن شخصی Majid

هر کاربر بدون توکن فقط ۳ بار در روز می‌تونه از قابلیت‌ها استفاده کنه.
برای جوک، فال و حدیث محدودیت ۱ دقیقه‌ای هم وجود دارد."""
        send_message(chat_id, help_text, reply_markup=main_keyboard())
        return

    if text == "🤖 ربات‌های دیگر":
        bots = """*ربات‌های دیگر ما*

🛠 *ربات‌ساز باتینو*
@Botino_roBot

⭐ *دکمه شیشه‌ای ساز استار*
@Glass_star_bot

🧮 *ماشین حساب مهندسی*
@Calculator5bot

✊ *سنگ کاغذ قیچی*
@MyGameTest_bot

🧬 *شبیه‌ساز زندگی*
@Shabihsaz_zendegi_bot"""
        send_message(chat_id, bots, reply_markup=main_keyboard())
        return

    if text == "🔑 تنظیم توکن":
        user_states[user_id] = "set_token"
        send_message(chat_id, "توکن Majid خودت رو بفرست:\n(از @MajidAPITokenRoBot بگیر)", reply_markup=cancel_keyboard())
        return

    if text == "💡 پیشنهاد API":
        user_states[user_id] = "suggest_title"
        send_message(chat_id, "عنوان API پیشنهادی رو بنویس:", reply_markup=cancel_keyboard())
        return

    if text == "🌤️ آب و هوا":
        user_states[user_id] = "weather_city"
        send_message(chat_id, "نام شهر رو بنویس (مثال: بیرجند):", reply_markup=cancel_keyboard())
        return

    if text == "🧮 ماشین حساب":
        user_states[user_id] = "calculator"
        send_message(chat_id, "عبارت ریاضی رو بنویس:", reply_markup=cancel_keyboard())
        return

    # قابلیت‌های محدود
    limited = {
        "💰 قیمت": get_prices,
        "😂 جوک": lambda: get_joke(user_id),
        "🔮 فال": lambda: get_fal(user_id),
        "📜 حدیث": lambda: get_hadith(user_id),
        "📖 آیه": get_ayah
    }

    if text in limited:
        if not check_and_increment_usage(user_id):
            send_message(
                chat_id,
                "شما امروز ۳ بار از قابلیت‌ها استفاده کردید.\nبرای استفاده بیشتر توکن Majid خود را از @MajidAPITokenRoBot بگیرید و از دکمه «🔑 تنظیم توکن» وارد کنید.",
                reply_markup=main_keyboard()
            )
            return
        result = limited[text]()
        send_message(chat_id, result, reply_markup=main_keyboard())
        return

    # ---------- بخش ادمین ----------
    if is_admin:
        if text in ["/admin", "ادمین"]:
            send_message(chat_id, "پنل ادمین:", reply_markup=admin_keyboard())
            return

        if text == "📋 راهنمای ادمین":
            admin_help = """*راهنمای ادمین*

📢 پیام همگانی → ارسال پیام به همه کاربران
📦 بکاپ → دریافت فایل دیتابیس
🔙 بازگشت به منوی اصلی

دستورات:
/admin → ورود به پنل ادمین
/backup → بکاپ فوری

بکاپ خودکار هر ۱ ساعت به آیدی بکاپ ارسال می‌شود."""
            send_message(chat_id, admin_help, reply_markup=admin_keyboard())
            return

        if text in ["📦 بکاپ", "/backup"]:
            backup_file = create_backup()
            if backup_file:
                send_document(chat_id, backup_file, caption="بکاپ کامل دیتابیس")
                send_document(BACKUP_ID, backup_file, caption=f"بکاپ دستی توسط ادمین - {datetime.now()}")
                try:
                    os.remove(backup_file)
                except:
                    pass
            else:
                send_message(chat_id, "خطا در ایجاد بکاپ")
            return

        if text == "📢 پیام همگانی":
            user_states[user_id] = "broadcast"
            send_message(chat_id, "متن پیام همگانی رو بفرست:", reply_markup=cancel_keyboard())
            return

        if text == "🔙 بازگشت به منوی اصلی":
            send_message(chat_id, "بازگشت به منوی اصلی", reply_markup=main_keyboard())
            return

    send_message(chat_id, "دستور نامعتبر است. از دکمه‌ها استفاده کنید.", reply_markup=main_keyboard())

# ==================== اجرای ربات ====================
def main():
    if not BALE_TOKEN:
        print("❌ BALE_TOKEN در فایل .env تنظیم نشده!")
        return

    init_db()
    print("✅ ربات شروع به کار کرد...")

    t = threading.Thread(target=hourly_backup, daemon=True)
    t.start()

    offset = None
    while True:
        try:
            updates = get_updates(offset)
            if updates.get("ok"):
                for update in updates.get("result", []):
                    offset = update["update_id"] + 1
                    if "message" in update:
                        handle_message(update["message"])
        except Exception as e:
            print("Error in main loop:", e)
            time.sleep(3)

if __name__ == "__main__":
    main()
