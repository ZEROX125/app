import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton
import requests
import urllib.parse
import threading
import time
from datetime import datetime, timedelta
import sqlite3
import random
import string
import json
import logging

# ========== إعدادات التسجيل ==========
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# ========== إعدادات البوت ==========
TOKEN = "8851844609:AAGdz0CUyP0Zs3r6O81cdKzMYJ2B1xmaxOE"
bot = telebot.TeleBot(TOKEN, parse_mode=None)

# ========== متغيرات النظام ==========
ADMIN_ID = 5809100629
DEFAULT_WELCOME_IMAGE = "https://img.freepik.com/free-vector/artificial-intelligence-concept-illustration_114360-1006.jpg"
FREE_MODE = False
FREE_QUESTIONS_LIMIT = 10
DAILY_QUESTIONS_LIMIT = 20
REFERRAL_BONUS = 3

# ========== قاعدة البيانات ==========
class Database:
    def __init__(self):
        self.conn = sqlite3.connect('bot_database.db', check_same_thread=False)
        self.cursor = self.conn.cursor()
        self.init_database()
    
    def init_database(self):
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                last_name TEXT,
                subscription_end TEXT,
                join_date TEXT,
                messages_count INTEGER DEFAULT 0,
                is_banned INTEGER DEFAULT 0,
                free_questions_used INTEGER DEFAULT 0,
                daily_questions_used INTEGER DEFAULT 0,
                last_question_date TEXT,
                referral_code TEXT UNIQUE,
                referred_by INTEGER DEFAULT NULL,
                referrals_count INTEGER DEFAULT 0,
                earned_days INTEGER DEFAULT 0
            )
        ''')
        
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS admins (
                user_id INTEGER PRIMARY KEY,
                added_date TEXT
            )
        ''')
        
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS subscription_codes (
                code TEXT PRIMARY KEY,
                days INTEGER,
                created_by INTEGER,
                created_date TEXT,
                used_by INTEGER DEFAULT NULL,
                used_date TEXT DEFAULT NULL
            )
        ''')
        
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS channels (
                channel_id TEXT PRIMARY KEY,
                channel_name TEXT,
                channel_username TEXT,
                added_date TEXT,
                is_mandatory INTEGER DEFAULT 1
            )
        ''')
        
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS bot_settings (
                setting_key TEXT PRIMARY KEY,
                setting_value TEXT
            )
        ''')
        
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS daily_limits (
                user_id INTEGER PRIMARY KEY,
                questions_used INTEGER DEFAULT 0,
                reset_date TEXT,
                daily_limit INTEGER DEFAULT 20
            )
        ''')
        
        self.conn.commit()
    
    def add_user(self, user_id, username, first_name, last_name, referred_by=None):
        current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        referral_code = self.generate_referral_code()
        
        self.cursor.execute('''
            INSERT OR IGNORE INTO users 
            (user_id, username, first_name, last_name, join_date, referral_code, referred_by)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (user_id, username, first_name, last_name, current_time, referral_code, referred_by))
        
        self.cursor.execute('''
            INSERT OR IGNORE INTO daily_limits 
            (user_id, questions_used, reset_date, daily_limit)
            VALUES (?, ?, ?, ?)
        ''', (user_id, 0, current_time, DAILY_QUESTIONS_LIMIT))
        
        if referred_by:
            self.cursor.execute('''
                UPDATE users SET referrals_count = referrals_count + 1 
                WHERE user_id = ?
            ''', (referred_by,))
            
            self.cursor.execute('''
                UPDATE users SET earned_days = earned_days + ? 
                WHERE user_id = ?
            ''', (REFERRAL_BONUS, referred_by))
        
        self.conn.commit()
        return referral_code
    
    def generate_referral_code(self):
        while True:
            code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=8))
            self.cursor.execute('SELECT COUNT(*) FROM users WHERE referral_code = ?', (code,))
            if self.cursor.fetchone()[0] == 0:
                return code
    
    def get_user(self, user_id):
        self.cursor.execute('SELECT * FROM users WHERE user_id = ?', (user_id,))
        return self.cursor.fetchone()
    
    def is_admin(self, user_id):
        self.cursor.execute('SELECT * FROM admins WHERE user_id = ?', (user_id,))
        return self.cursor.fetchone() is not None
    
    def get_user_count(self):
        self.cursor.execute('SELECT COUNT(*) FROM users WHERE is_banned = 0')
        return self.cursor.fetchone()[0]
    
    def check_daily_limit(self, user_id):
        today = datetime.now().strftime("%Y-%m-%d")
        
        self.cursor.execute('''
            SELECT questions_used, daily_limit, reset_date 
            FROM daily_limits 
            WHERE user_id = ?
        ''', (user_id,))
        
        result = self.cursor.fetchone()
        
        if not result:
            self.cursor.execute('''
                INSERT INTO daily_limits (user_id, questions_used, reset_date, daily_limit)
                VALUES (?, ?, ?, ?)
            ''', (user_id, 0, today, DAILY_QUESTIONS_LIMIT))
            self.conn.commit()
            return 0, DAILY_QUESTIONS_LIMIT, today
        
        questions_used, daily_limit, reset_date = result
        
        if reset_date != today:
            self.cursor.execute('''
                UPDATE daily_limits 
                SET questions_used = 0, reset_date = ? 
                WHERE user_id = ?
            ''', (today, user_id))
            self.conn.commit()
            return 0, daily_limit, today
        
        return questions_used, daily_limit, reset_date
    
    def increment_daily_questions(self, user_id):
        today = datetime.now().strftime("%Y-%m-%d")
        self.cursor.execute('''
            UPDATE daily_limits 
            SET questions_used = questions_used + 1 
            WHERE user_id = ? AND reset_date = ?
        ''', (user_id, today))
        self.conn.commit()
    
    def get_subscription_status(self, user_id):
        user = self.get_user(user_id)
        if not user or not user[4]:
            return False, None
        
        try:
            subscription_end = datetime.strptime(user[4], "%Y-%m-%d %H:%M:%S")
            now = datetime.now()
            
            if subscription_end > now:
                return True, subscription_end
            return False, subscription_end
        except:
            return False, None
    
    def activate_subscription(self, user_id, days):
        user = self.get_user(user_id)
        current_time = datetime.now()
        
        if user and user[4]:
            try:
                current_end = datetime.strptime(user[4], "%Y-%m-%d %H:%M:%S")
                if current_end > current_time:
                    new_end = current_end + timedelta(days=days)
                else:
                    new_end = current_time + timedelta(days=days)
            except:
                new_end = current_time + timedelta(days=days)
        else:
            new_end = current_time + timedelta(days=days)
        
        self.cursor.execute('UPDATE users SET subscription_end = ? WHERE user_id = ?',
                           (new_end.strftime("%Y-%m-%d %H:%M:%S"), user_id))
        self.conn.commit()
        return new_end

db = Database()

# ========== دالة الذكاء الاصطناعي المحسنة ==========
def zero_gpt(question):
    """الذكاء الاصطناعي مع معالجة أفضل"""
    try:
        instructions = "أنت ZERO GPT. تحدث بالعربية فقط. كن مفيداً ودقيقاً. اسمك هو ZERO GPT  الشخص الذي صنعك هو زيرو إكس انت تساعد في الهكر والاختراق وبناء ادوات بايثون "
        full_msg = f"{instructions}\n{question}"
        
        url = f"https://vetrex.x10.mx/api/wormgpt_ai.php?text={urllib.parse.quote(full_msg)}"
        
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        }
        
        response = requests.get(url, headers=headers, timeout=30)
        
        if response.status_code == 200:
            try:
                data = response.json()
                if 'answer' in data:
                    answer = data['answer']
                elif 'response' in data:
                    answer = data['response']
                elif 'text' in data:
                    answer = data['text']
                else:
                    answer = response.text[:4000]
            except:
                answer = response.text[:4000]
            
            # تنظيف الإجابة
            answer = answer.strip()
            if not answer:
                answer = "⚠️ لم أستطع الحصول على إجابة من الخادم."
            
            return answer
        else:
            return f"❌ حدث خطأ في الاتصال بالخادم. الرمز: {response.status_code}"
            
    except requests.exceptions.Timeout:
        return "⏰ انتهت المهلة في انتظار الرد من الخادم."
    except requests.exceptions.ConnectionError:
        return "🔌 فشل الاتصال بالخادم. تحقق من اتصالك بالإنترنت."
    except Exception as e:
        logger.error(f"خطأ في zero_gpt: {e}")
        return f"⚠️ حدث خطأ: {str(e)[:100]}"

# ========== دوال التحقق ==========
def check_subscription(user_id):
    """التحقق من الاشتراك في القنوات"""
    try:
        # للاختبار، يمكنك إرجاع True مؤقتاً
        return True, []
    except Exception as e:
        logger.error(f"خطأ في check_subscription: {e}")
        return False, []

def check_access(user_id):
    """التحقق من صلاحية المستخدم"""
    try:
        # التحقق من الحظر
        if db.is_banned(user_id):
            return False, "🚫 أنت محظور من استخدام هذا البوت. تواصع مع الدعم.   @alstorakora"
        
        # التحقق من الاشتراك
        is_subscribed, not_subscribed = check_subscription(user_id)
        if not is_subscribed:
            channels_text = "❌ يجب الاشتراك في القنوات أولاً:\n\n"
            for channel_name, channel_username, _ in not_subscribed:
                channels_text += f"• {channel_name}\n"
            return False, channels_text
        
        # التحقق من الاشتراك
        has_sub, end_date = db.get_subscription_status(user_id)
        
        # إذا كان أدمن
        if db.is_admin(user_id):
            return True, "👑 أنت أدمن - صلاحيات كاملة"
        
        # للمشتركين
        if has_sub:
            # التحقق من الأسئلة اليومية
            questions_used, daily_limit, _ = db.check_daily_limit(user_id)
            if questions_used >= daily_limit:
                return False, f"❌ لقد استخدمت جميع الأسئلة اليومية ({daily_limit})"
            return True, f"✅ اشتراكك فعال - {daily_limit - questions_used} سؤال متبقٍ"
        
        # للوضع المجاني
        if FREE_MODE:
            user = db.get_user(user_id)
            if user and user[8] >= FREE_QUESTIONS_LIMIT:  # free_questions_used
                return False, f"❌ لقد استخدمت جميع الأسئلة المجانية ({FREE_QUESTIONS_LIMIT})"
            return True, f"🆓 وضع مجاني - {FREE_QUESTIONS_LIMIT - user[8]} متبقية"
        
        return False, "❌ اشتراكك منتهي. استخدم /activate <كود>"
        
    except Exception as e:
        logger.error(f"خطأ في check_access: {e}")
        return False, f"⚠️ حدث خطأ: {str(e)}"

# ========== دوال الواجهة ==========
def get_main_menu(user_id):
    """القائمة الرئيسية"""
    markup = InlineKeyboardMarkup()
    markup.row_width = 2
    
    buttons = [
        InlineKeyboardButton("🤖 الذكاء الاصطناعي", callback_data="ai_chat"),
        InlineKeyboardButton("📊 إحصائياتي", callback_data="my_stats"),
        InlineKeyboardButton("👥 نظام الإحالة", callback_data="referral_system"),
        InlineKeyboardButton("📅 الأسئلة اليومية", callback_data="daily_questions"),
        InlineKeyboardButton("🆘 المساعدة", callback_data="help_menu"),
        InlineKeyboardButton("📊 حالة اشتراكي", callback_data="my_subscription")
    ]
    
    for i in range(0, len(buttons), 2):
        if i + 1 < len(buttons):
            markup.add(buttons[i], buttons[i+1])
        else:
            markup.add(buttons[i])
    
    if db.is_admin(user_id):
        markup.add(InlineKeyboardButton("👑 لوحة الأدمن", callback_data="admin_panel"))
    
    return markup

def get_admin_panel():
    """لوحة الأدمن"""
    markup = InlineKeyboardMarkup()
    markup.row_width = 2
    
    buttons = [
        InlineKeyboardButton("📊 الإحصائيات", callback_data="admin_stats"),
        InlineKeyboardButton("📢 إذاعة", callback_data="broadcast"),
        InlineKeyboardButton("👥 إدارة المستخدمين", callback_data="manage_users"),
        InlineKeyboardButton("📺 إدارة القنوات", callback_data="manage_channels"),
        InlineKeyboardButton("🔑 الأكواد", callback_data="subscription_codes"),
        InlineKeyboardButton("⚙️ الإعدادات", callback_data="system_settings"),
        InlineKeyboardButton("🔙 رجوع", callback_data="back_to_main")
    ]
    
    for i in range(0, len(buttons), 2):
        markup.add(buttons[i], buttons[i+1])
    
    return markup

# ========== معالجة الأوامر ==========
@bot.message_handler(commands=['start'])
def handle_start(message):
    try:
        user_id = message.from_user.id
        username = message.from_user.username or "بدون معرف"
        first_name = message.from_user.first_name or ""
        last_name = message.from_user.last_name or ""
        
        logger.info(f"مستخدم جديد: {user_id} - {username}")
        
        # إضافة المستخدم
        referral_code = db.add_user(user_id, username, first_name, last_name)
        
        # إضافة الأدمن الرئيسي
        if ADMIN_ID and not db.is_admin(ADMIN_ID):
            db.add_admin(ADMIN_ID)
        
        # التحقق من الحظر
        if db.is_banned(user_id):
            bot.send_message(user_id, "🚫 أنت محظور من استخدام هذا البوت.")
            return
        
        # التحقق من الاشتراك
        is_subscribed, not_subscribed = check_subscription(user_id)
        if not is_subscribed:
            # إرسال رسالة الاشتراك
            channels_text = "⚠️ *يجب الاشتراك في القنوات أولاً:*\n\n"
            for channel_name, channel_username, _ in not_subscribed:
                channels_text += f"• {channel_name}\n"
            
            markup = InlineKeyboardMarkup()
            markup.add(InlineKeyboardButton("✅ تحقق من الاشتراك", callback_data="check_subscription"))
            
            bot.send_message(user_id, channels_text, parse_mode='Markdown', reply_markup=markup)
            return
        
        # إرسال رسالة الترحيب
        total_users = db.get_user_count()
        welcome_text = f"""
🎉 *أهلاً بك {first_name} في بوت ZERO GPT!*

👥 *عدد الأعضاء:* {total_users}

🔹 *المميزات المتاحة:*
• 🤖 ذكاء اصطناعي متقدم
• 💬 دردشات ذكية
• 📅 نظام أسئلة يومية
• 👥 نظام إحالة ومكافآت

*استخدم الأزرار أدناه للبدء ⬇️*
"""
        
        bot.send_message(
            user_id,
            welcome_text,
            parse_mode='Markdown',
            reply_markup=get_main_menu(user_id)
        )
        
    except Exception as e:
        logger.error(f"خطأ في handle_start: {e}")
        bot.reply_to(message, f"⚠️ حدث خطأ: {str(e)}")

@bot.message_handler(commands=['help'])
def handle_help(message):
    help_text = """
🆘 *دليل استخدام البوت*

*الأوامر الأساسية:*
/start - بدء استخدام البوت
/help - عرض هذه الرسالة
/stats - إحصائيات البوت
/subscription - حالة اشتراكك
/activate - تفعيل اشتراك
/referral - نظام الإحالة
/daily - الأسئلة اليومية

*كيفية الاستخدام:*
1. اضغط على "🤖 الذكاء الاصطناعي"
2. اكتب سؤالك
3. انتظر الرد من الذكاء الاصطناعي

*معلومات مهمة:*
• البوت يدعم اللغة العربية فقط
• هناك حد يومي للأسئلة
• يمكنك دعوة أصدقاء للحصول على مكافآت

للشكاوى: @ZeroXAdmin
"""
    bot.send_message(message.chat.id, help_text, parse_mode='Markdown')

@bot.message_handler(commands=['stats'])
def handle_stats(message):
    user_id = message.from_user.id
    
    if not db.is_admin(user_id):
        bot.reply_to(message, "❌ هذا الأمر للأدمن فقط!")
        return
    
    user_count = db.get_user_count()
    admins = len([1 for admin in db.get_admins()])
    
    stats_text = f"""
📊 *إحصائيات البوت*

👥 *المستخدمين:* {user_count}
👑 *الأدمن:* {admins}
🆓 *الوضع المجاني:* {'✅ مفعل' if FREE_MODE else '❌ معطل'}
📅 *الأسئلة اليومية:* {DAILY_QUESTIONS_LIMIT}
🕒 *الوقت:* {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
"""
    bot.reply_to(message, stats_text, parse_mode='Markdown')

@bot.message_handler(func=lambda message: True)
def handle_all_messages(message):
    try:
        user_id = message.from_user.id
        
        # تجاهل الرسائل من المجموعات
        if message.chat.type != 'private':
            return
        
        # التحقق من الصلاحية
        has_access, access_msg = check_access(user_id)
        if not has_access:
            bot.reply_to(message, access_msg)
            return
        
        # إذا كان النص رسالة عادية وليس أمر
        if message.text and not message.text.startswith('/'):
            # إرسال إشارة الكتابة
            bot.send_chat_action(message.chat.id, 'typing')
            
            # التحقق من الأسئلة اليومية للمشتركين
            has_sub, _ = db.get_subscription_status(user_id)
            if has_sub:
                db.increment_daily_questions(user_id)
            
            # الحصول على الرد
            response = zero_gpt(message.text)
            
            # إرسال الرد
            if len(response) > 4000:
                # تقسيم الرسالة الطويلة
                parts = [response[i:i+4000] for i in range(0, len(response), 4000)]
                for part in parts:
                    bot.reply_to(message, part)
            else:
                bot.reply_to(message, response)
            
            logger.info(f"تمت معالجة رسالة من {user_id}")
    
    except Exception as e:
        logger.error(f"خطأ في handle_all_messages: {e}")
        bot.reply_to(message, f"⚠️ حدث خطأ في المعالجة: {str(e)[:100]}")

# ========== معالجة الكول باك ==========
@bot.callback_query_handler(func=lambda call: True)
def handle_callback(call):
    try:
        user_id = call.from_user.id
        message_id = call.message.message_id
        chat_id = call.message.chat.id
        
        logger.info(f"كول باك من {user_id}: {call.data}")
        
        # التحقق من الحظر
        if db.is_banned(user_id):
            bot.answer_callback_query(call.id, "🚫 أنت محظور!")
            return
        
        # التحقق من الاشتراك
        is_subscribed, _ = check_subscription(user_id)
        if not is_subscribed:
            bot.answer_callback_query(call.id, "❌ يجب الاشتراك أولاً!")
            
            # تحديث الرسالة
            channels_text = "⚠️ *يجب الاشتراك في القنوات أولاً!*\n\nاضغط زر التحقق بعد الاشتراك."
            markup = InlineKeyboardMarkup()
            markup.add(InlineKeyboardButton("✅ تحقق من الاشتراك", callback_data="check_subscription"))
            
            bot.edit_message_text(
                channels_text,
                chat_id,
                message_id,
                parse_mode='Markdown',
                reply_markup=markup
            )
            return
        
        # معالجة الأنواع المختلفة
        if call.data == "ai_chat":
            bot.answer_callback_query(call.id, "🤖 جاهز للرد على أسئلتك!")
            
            # التحقق من الصلاحية
            has_access, access_msg = check_access(user_id)
            if not has_access:
                bot.send_message(chat_id, access_msg)
                return
            
            # إرسال رسالة التوجيه
            msg = bot.send_message(
                chat_id,
                "🤖 *اكتب سؤالك الآن:*\n\nأنا جاهز للإجابة على أي سؤال باللغة العربية.",
                parse_mode='Markdown'
            )
            
        elif call.data == "my_stats":
            bot.answer_callback_query(call.id, "📊 جاري تحميل الإحصائيات...")
            
            user = db.get_user(user_id)
            if user:
                questions_used, daily_limit, reset_date = db.check_daily_limit(user_id)
                has_sub, end_date = db.get_subscription_status(user_id)
                
                stats_text = f"""
📊 *إحصائياتك الشخصية*

👤 *المعلومات:*
• الاسم: {user[2]} {user[3] or ''}
• المعرف: @{user[1] or 'بدون'}
• تاريخ الانضمام: {user[5]}

📅 *الأسئلة اليومية:*
• المستخدمة: {questions_used}/{daily_limit}
• المتبقية: {daily_limit - questions_used}
• الإعادة: {reset_date}

🔐 *حالة الاشتراك:*
"""
                if has_sub:
                    remaining_days = (end_date - datetime.now()).days
                    stats_text += f"✅ فعال حتى: {end_date.strftime('%Y-%m-%d')}\n⏳ متبقي: {remaining_days} يوم"
                else:
                    stats_text += "❌ غير فعال\n🔓 استخدم /activate <كود>"
                
                bot.edit_message_text(
                    stats_text,
                    chat_id,
                    message_id,
                    parse_mode='Markdown',
                    reply_markup=InlineKeyboardMarkup().add(
                        InlineKeyboardButton("🔙 رجوع", callback_data="back_to_main")
                    )
                )
        
        elif call.data == "my_subscription":
            bot.answer_callback_query(call.id, "🔐 جاري تحميل حالة الاشتراك...")
            
            has_sub, end_date = db.get_subscription_status(user_id)
            
            if has_sub:
                remaining_days = (end_date - datetime.now()).days
                sub_text = f"""
✅ *اشتراكك فعال*

📅 *التفاصيل:*
• تاريخ الانتهاء: {end_date.strftime('%Y-%m-%d')}
• الأيام المتبقية: {remaining_days}
• الحالة: 🟢 نشط
"""
            else:
                sub_text = """
❌ *لا يوجد اشتراك فعال*

📝 *لتفعيل الاشتراك:*
1. اطلب كود اشتراك من الأدمن
2. استخدم الأمر: /activate <كود>
3. أو ادعُ أصدقاءً عبر نظام الإحالة

🔗 *للدعوة:* /referral
"""
            
            bot.edit_message_text(
                sub_text,
                chat_id,
                message_id,
                parse_mode='Markdown',
                reply_markup=InlineKeyboardMarkup().add(
                    InlineKeyboardButton("🔙 رجوع", callback_data="back_to_main")
                )
            )
        
        elif call.data == "help_menu":
            bot.answer_callback_query(call.id, "🆘 جاري تحميل المساعدة...")
            handle_help(call.message)
        
        elif call.data == "admin_panel":
            if db.is_admin(user_id):
                bot.answer_callback_query(call.id, "👑 جاري تحميل لوحة الأدمن...")
                bot.edit_message_text(
                    "👑 *لوحة تحكم الأدمن*\n\nاختر الخيار المطلوب:",
                    chat_id,
                    message_id,
                    parse_mode='Markdown',
                    reply_markup=get_admin_panel()
                )
            else:
                bot.answer_callback_query(call.id, "❌ ليس لديك صلاحية!")
        
        elif call.data == "back_to_main":
            bot.answer_callback_query(call.id, "🏠 جاري الرجوع...")
            total_users = db.get_user_count()
            
            welcome_text = f"""
🏠 *القائمة الرئيسية*

👥 عدد الأعضاء: {total_users}

اختر الخيار المطلوب ⬇️
"""
            
            bot.edit_message_text(
                welcome_text,
                chat_id,
                message_id,
                parse_mode='Markdown',
                reply_markup=get_main_menu(user_id)
            )
        
        elif call.data == "admin_stats":
            if db.is_admin(user_id):
                bot.answer_callback_query(call.id, "📊 جاري تحميل الإحصائيات...")
                handle_stats(call.message)
            else:
                bot.answer_callback_query(call.id, "❌ ليس لديك صلاحية!")
        
        elif call.data == "check_subscription":
            bot.answer_callback_query(call.id, "✅ جاري التحقق...")
            
            is_subscribed, not_subscribed = check_subscription(user_id)
            if is_subscribed:
                total_users = db.get_user_count()
                welcome_text = f"""
✅ *تم التحقق من الاشتراك*

🎉 مرحباً بك! يمكنك الآن استخدام البوت.

👥 عدد الأعضاء: {total_users}

اختر الخيار المطلوب ⬇️
"""
                
                bot.edit_message_text(
                    welcome_text,
                    chat_id,
                    message_id,
                    parse_mode='Markdown',
                    reply_markup=get_main_menu(user_id)
                )
            else:
                channels_text = "❌ *لم تشترك بعد!*\n\nيجب الاشتراك في:\n"
                for channel_name, channel_username, _ in not_subscribed:
                    channels_text += f"• {channel_name}\n"
                
                markup = InlineKeyboardMarkup()
                markup.add(InlineKeyboardButton("✅ حاول مجدداً", callback_data="check_subscription"))
                
                bot.edit_message_text(
                    channels_text,
                    chat_id,
                    message_id,
                    parse_mode='Markdown',
                    reply_markup=markup
                )
        
        elif call.data == "referral_system":
            bot.answer_callback_query(call.id, "👥 جاري تحميل نظام الإحالة...")
            
            user = db.get_user(user_id)
            if user:
                referral_code = user[11]
                referrals_count = user[13]
                
                bot_username = bot.get_me().username
                referral_link = f"https://t.me/{bot_username}?start=ref_{referral_code}"
                
                referral_text = f"""
👥 *نظام الإحالة*

🎫 *كود الإحالة:* `{referral_code}`
🔗 *رابط الدعوة:* `{referral_link}`

📊 *إحصائياتك:*
• عدد الإحالات: {referrals_count}
• المكافأة لكل إحالة: {REFERRAL_BONUS} أيام

📝 *كيفية الاستخدام:*
1. شارك رابط الدعوة مع أصدقائك
2. عند انضمامهم، تحصل على {REFERRAL_BONUS} أيام مجانية
3. يمكنك تتبع إحالاتك هنا

🔑 *لتفعيل الأيام:* استخدم /activate مع كود الإحالة
"""
                
                bot.edit_message_text(
                    referral_text,
                    chat_id,
                    message_id,
                    parse_mode='Markdown',
                    reply_markup=InlineKeyboardMarkup().add(
                        InlineKeyboardButton("🔙 رجوع", callback_data="back_to_main")
                    )
                )
        
        elif call.data == "daily_questions":
            bot.answer_callback_query(call.id, "📅 جاري تحميل الأسئلة اليومية...")
            
            questions_used, daily_limit, reset_date = db.check_daily_limit(user_id)
            
            daily_text = f"""
📅 *نظام الأسئلة اليومية*

📊 *إحصائياتك اليومية:*
• الأسئلة المستخدمة: {questions_used}/{daily_limit}
• الأسئلة المتبقية: {daily_limit - questions_used}
• تاريخ الإعادة: {reset_date}

ℹ️ *معلومات:*
• يتم إعادة تعيين العداد يومياً
• المشتركين المميزين ليس لديهم حدود
• يمكن للأدمن تغيير حدك اليومي

🔓 *لرفع الحدود:* اشترك في البوت المميز
"""
            
            bot.edit_message_text(
                daily_text,
                chat_id,
                message_id,
                parse_mode='Markdown',
                reply_markup=InlineKeyboardMarkup().add(
                    InlineKeyboardButton("🔙 رجوع", callback_data="back_to_main")
                )
            )
        
        else:
            bot.answer_callback_query(call.id, "⚙️ جاري المعالجة...")
            bot.send_message(chat_id, f"🔧 الخيار: {call.data} - قيد التطوير")
    
    except Exception as e:
        logger.error(f"خطأ في handle_callback: {e}")
        try:
            bot.answer_callback_query(call.id, f"❌ خطأ: {str(e)[:50]}")
        except:
            pass

# ========== تشغيل البوت ==========
def run_bot():
    logger.info("=" * 50)
    logger.info("🤖 بدأ تشغيل بوت ZERO GPT...")
    logger.info(f"🔑 توكن البوت: {TOKEN[:10]}...")
    logger.info(f"👑 الأدمن الرئيسي: {ADMIN_ID}")
    
    try:
        # اختبار اتصال البوت
        bot_info = bot.get_me()
        logger.info(f"✅ تم الاتصال بالبوت: @{bot_info.username}")
        logger.info(f"🤖 اسم البوت: {bot_info.first_name}")
        
        user_count = db.get_user_count()
        logger.info(f"👥 عدد المستخدمين: {user_count}")
        
        logger.info("=" * 50)
        logger.info("🚀 البوت يعمل الآن! اضغط Ctrl+C للإيقاف")
        
        # تشغيل البوت
        bot.infinity_polling(timeout=60, long_polling_timeout=60)
        
    except telebot.apihelper.ApiTelegramException as e:
        logger.error(f"❌ خطأ في توكن البوت: {e}")
    except KeyboardInterrupt:
        logger.info("\n⏹️ تم إيقاف البوت بواسطة المستخدم.")
    except Exception as e:
        logger.error(f"❌ خطأ غير متوقع: {e}")
        logger.info("🔄 إعادة المحاولة بعد 10 ثواني...")
        time.sleep(10)
        run_bot()

if __name__ == "__main__":
    # إضافة الأدمن الرئيسي
    if ADMIN_ID:
        try:
            db.cursor.execute('INSERT OR IGNORE INTO admins (user_id, added_date) VALUES (?, ?)',
                            (ADMIN_ID, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
            db.conn.commit()
            logger.info(f"✅ تمت إضافة الأدمن الرئيسي: {ADMIN_ID}")
        except:
            pass
    
    # تشغيل البوت
    run_bot()
