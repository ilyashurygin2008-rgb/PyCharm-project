import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton
import sqlite3
import json
import time
from datetime import datetime, timedelta
import threading
import logging
from flask import Flask, request, jsonify

# ============= НАСТРОЙКИ =============
BOT_TOKEN = "YOUR_BOT_TOKEN"
GETCOURSE_SECRET = "your_secret_key"  # для вебхука
CHANNEL_ID = "@your_channel"  # если нужно

bot = telebot.TeleBot(BOT_TOKEN)
app = Flask(__name__)

# Логирование
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


# ============= БАЗА ДАННЫХ =============
def init_db():
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()

    # Таблица пользователей
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            last_name TEXT,
            registered_at TIMESTAMP,
            paid BOOLEAN DEFAULT FALSE,
            current_step TEXT,
            certificate_code TEXT,
            last_message_id INTEGER,
            payment_date TIMESTAMP
        )
    ''')

    # Таблица для отложенных сообщений (цепочки)
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS scheduled_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            message_text TEXT,
            send_at TIMESTAMP,
            sent BOOLEAN DEFAULT FALSE,
            message_type TEXT  -- 'paid' or 'unpaid'
        )
    ''')

    conn.commit()
    conn.close()


init_db()


# ============= РАБОТА С БАЗОЙ =============
def get_user(user_id):
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM users WHERE user_id = ?', (user_id,))
    user = cursor.fetchone()
    conn.close()
    return user


def create_user(user_id, username, first_name, last_name):
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    cursor.execute('''
        INSERT OR IGNORE INTO users (user_id, username, first_name, last_name, registered_at)
        VALUES (?, ?, ?, ?, ?)
    ''', (user_id, username, first_name, last_name, datetime.now()))
    conn.commit()
    conn.close()


def update_user_step(user_id, step):
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    cursor.execute('UPDATE users SET current_step = ? WHERE user_id = ?', (step, user_id))
    conn.commit()
    conn.close()


def update_user_paid(user_id, paid=True):
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    cursor.execute('UPDATE users SET paid = ?, payment_date = ? WHERE user_id = ?',
                   (paid, datetime.now() if paid else None, user_id))
    conn.commit()
    conn.close()

    if paid:
        # Создаем цепочку сообщений для оплативших
        schedule_paid_messages(user_id)
    else:
        # Создаем цепочку для неоплативших
        schedule_unpaid_messages(user_id)


def update_last_message(user_id, message_id):
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    cursor.execute('UPDATE users SET last_message_id = ? WHERE user_id = ?', (message_id, user_id))
    conn.commit()
    conn.close()


def save_certificate(user_id, code):
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    cursor.execute('UPDATE users SET certificate_code = ? WHERE user_id = ?', (code, user_id))
    conn.commit()
    conn.close()


# ============= ЦЕПОЧКИ СООБЩЕНИЙ =============
def schedule_paid_messages(user_id):
    """Цепочка из 6 сообщений для оплативших"""
    messages = [
        "🎉 Поздравляем с покупкой! День 1: Начинаем обучение...",
        "📚 День 2: Материалы для изучения...",
        "💡 День 3: Практическое задание...",
        "🔥 День 4: Разбор ошибок...",
        "⭐ День 5: Бонусный урок...",
        "🏆 День 6: Финальный тест и сертификат!"
    ]

    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()

    for i, msg in enumerate(messages):
        send_time = datetime.now() + timedelta(days=i + 1, hours=10)  # каждый день в 10:00
        cursor.execute('''
            INSERT INTO scheduled_messages (user_id, message_text, send_at, message_type)
            VALUES (?, ?, ?, ?)
        ''', (user_id, msg, send_time, 'paid'))

    conn.commit()
    conn.close()


def schedule_unpaid_messages(user_id):
    """Цепочка из 3 сообщений для неоплативших"""
    messages = [
        "⏳ День 1: Напоминаем, что у вас есть доступ к бесплатным урокам!",
        "🔥 День 3: Специальное предложение только сегодня!",
        "🎁 День 7: Последний шанс! Подарочный сертификат ждет вас!"
    ]

    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()

    for i, msg in enumerate(messages):
        send_time = datetime.now() + timedelta(days=[1, 3, 7][i], hours=10)
        cursor.execute('''
            INSERT INTO scheduled_messages (user_id, message_text, send_at, message_type)
            VALUES (?, ?, ?, ?)
        ''', (user_id, msg, send_time, 'unpaid'))

    conn.commit()
    conn.close()


def process_scheduled_messages():
    """Фоновая задача для отправки запланированных сообщений"""
    while True:
        try:
            conn = sqlite3.connect('bot_database.db')
            cursor = conn.cursor()

            now = datetime.now()
            cursor.execute('''
                SELECT id, user_id, message_text FROM scheduled_messages
                WHERE send_at <= ? AND sent = FALSE
            ''', (now,))

            messages = cursor.fetchall()

            for msg_id, user_id, text in messages:
                try:
                    bot.send_message(user_id, text)
                    cursor.execute('UPDATE scheduled_messages SET sent = TRUE WHERE id = ?', (msg_id,))
                    conn.commit()
                    logger.info(f"Sent scheduled message {msg_id} to user {user_id}")
                except Exception as e:
                    logger.error(f"Error sending message {msg_id}: {e}")

            conn.close()
            time.sleep(60)  # проверка каждую минуту
        except Exception as e:
            logger.error(f"Error in scheduler: {e}")
            time.sleep(60)


# Запускаем фоновый поток
scheduler_thread = threading.Thread(target=process_scheduled_messages, daemon=True)
scheduler_thread.start()


# ============= КЛАВИАТУРЫ =============
def main_menu():
    """Главное меню с 5 кнопками"""
    keyboard = ReplyKeyboardMarkup(row_width=2, resize_keyboard=True)
    btn1 = KeyboardButton("📺 Урок 1")
    btn2 = KeyboardButton("📺 Урок 2")
    btn3 = KeyboardButton("📺 Урок 3")
    btn4 = KeyboardButton("📦 О продукте")
    btn5 = KeyboardButton("⭐ Отзывы и тарифы")
    keyboard.add(btn1, btn2, btn3, btn4, btn5)
    return keyboard


def product_submenu():
    """Подменю О продукте"""
    keyboard = InlineKeyboardMarkup(row_width=1)
    btn1 = InlineKeyboardButton("📋 Что входит в курс", callback_data="product_content")
    btn2 = InlineKeyboardButton("👤 Для кого курс", callback_data="product_audience")
    btn3 = InlineKeyboardButton("🎯 Результаты", callback_data="product_results")
    back = InlineKeyboardButton("🔙 Назад", callback_data="back_main")
    keyboard.add(btn1, btn2, btn3, back)
    return keyboard


def reviews_keyboard():
    """Клавиатура для отзывов с каруселью"""
    keyboard = InlineKeyboardMarkup(row_width=2)
    prev = InlineKeyboardButton("◀️", callback_data="review_prev")
    next_btn = InlineKeyboardButton("▶️", callback_data="review_next")
    tariffs = InlineKeyboardButton("💰 Тарифы", callback_data="tariffs")
    back = InlineKeyboardButton("🔙 Назад", callback_data="back_main")
    keyboard.add(prev, next_btn)
    keyboard.add(tariffs)
    keyboard.add(back)
    return keyboard


def video_keyboard(youtube_link):
    """Клавиатура для видео"""
    keyboard = InlineKeyboardMarkup(row_width=1)
    btn = InlineKeyboardButton("▶️ Смотреть на YouTube", url=youtube_link)
    back = InlineKeyboardButton("🔙 Назад", callback_data="back_main")
    keyboard.add(btn, back)
    return keyboard


def tariffs_keyboard():
    """Клавиатура с тарифами"""
    keyboard = InlineKeyboardMarkup(row_width=1)
    tariff1 = InlineKeyboardButton("💎 Базовый", url="https://your-getcourse-link.com/tariff1")
    tariff2 = InlineKeyboardButton("🔥 PRO", url="https://your-getcourse-link.com/tariff2")
    tariff3 = InlineKeyboardButton("👑 VIP", url="https://your-getcourse-link.com/tariff3")
    certificate = InlineKeyboardButton("🎁 Подарочный сертификат", callback_data="certificate")
    back = InlineKeyboardButton("🔙 Назад", callback_data="back_reviews")
    keyboard.add(tariff1, tariff2, tariff3, certificate, back)
    return keyboard


# ============= ВИДЕО И ТЕКСТЫ =============
LESSONS = {
    "lesson1": {
        "text": "📚 **Урок 1: Введение в курс**\n\nЗдесь будет текст первого урока...",
        "video_file_id": "YOUR_VIDEO_FILE_ID_1",  # или путь к видео
        "youtube": "https://youtu.be/your_video_id_1"
    },
    "lesson2": {
        "text": "📚 **Урок 2: Продвинутые техники**\n\nТекст второго урока...",
        "video_file_id": "YOUR_VIDEO_FILE_ID_2",
        "youtube": "https://youtu.be/your_video_id_2"
    },
    "lesson3": {
        "text": "📚 **Урок 3: Мастер-класс**\n\nТекст третьего урока...",
        "video_file_id": "YOUR_VIDEO_FILE_ID_3",
        "youtube": "https://youtu.be/your_video_id_3"
    }
}

PRODUCT_INFO = {
    "content": "📋 **Что входит в курс:**\n\n• 15 видео-уроков\n• Рабочая тетрадь\n• Чат с кураторами\n• Бонусные материалы\n• Сертификат",
    "audience": "👤 **Для кого этот курс:**\n\n• Начинающие специалисты\n• Опытные профессионалы\n• Предприниматели\n• Все, кто хочет...",
    "results": "🎯 **Результаты после курса:**\n\n✓ Навык 1\n✓ Навык 2\n✓ Навык 3\n✓ Кейс 1\n✓ Кейс 2"
}

# Отзывы (карусель)
REVIEWS = [
    {"photo": "FILE_ID_1", "text": "Отзыв 1: Спасибо, курс супер!"},
    {"photo": "FILE_ID_2", "text": "Отзыв 2: Лучший курс на рынке!"},
    {"photo": "FILE_ID_3", "text": "Отзыв 3: Результат превзошел ожидания!"},
]


# ============= ОБРАБОТЧИКИ КОМАНД =============
@bot.message_handler(commands=['start'])
def start(message):
    user = message.from_user
    create_user(user.id, user.username, user.first_name, user.last_name)
    update_user_step(user.id, "main")

    welcome_text = f"""
👋 Привет, {user.first_name}!

Добро пожаловать в наш образовательный бот! 🎓

Здесь вы найдете:
• 3 бесплатных видео-урока
• Информацию о продукте
• Отзывы студентов
• Возможность приобрести полный курс

Начинайте с любого урока или изучите информацию о продукте!
"""

    sent = bot.send_message(message.chat.id, welcome_text, reply_markup=main_menu(), parse_mode='Markdown')
    update_last_message(user.id, sent.message_id)


@bot.message_handler(func=lambda message: message.text in ["📺 Урок 1", "📺 Урок 2", "📺 Урок 3"])
def handle_lesson(message):
    user_id = message.from_user.id
    lesson_map = {
        "📺 Урок 1": "lesson1",
        "📺 Урок 2": "lesson2",
        "📺 Урок 3": "lesson3"
    }
    lesson_key = lesson_map.get(message.text)
    lesson = LESSONS.get(lesson_key)

    if lesson:
        # Отправляем видео
        try:
            bot.send_video(
                message.chat.id,
                lesson["video_file_id"],
                caption=lesson["text"],
                reply_markup=video_keyboard(lesson["youtube"]),
                parse_mode='Markdown'
            )
        except:
            # Если видео не загружено, отправляем текст со ссылкой
            bot.send_message(
                message.chat.id,
                f"{lesson['text']}\n\n▶️ Смотреть видео: {lesson['youtube']}",
                reply_markup=video_keyboard(lesson["youtube"]),
                parse_mode='Markdown'
            )


@bot.message_handler(func=lambda message: message.text == "📦 О продукте")
def handle_product(message):
    user_id = message.from_user.id
    update_user_step(user_id, "product")

    text = "📦 **Информация о продукте**\n\nВыберите интересующий раздел:"
    bot.send_message(message.chat.id, text, reply_markup=product_submenu(), parse_mode='Markdown')


@bot.message_handler(func=lambda message: message.text == "⭐ Отзывы и тарифы")
def handle_reviews(message):
    user_id = message.from_user.id
    update_user_step(user_id, "reviews")

    # Отправляем первый отзыв
    review = REVIEWS[0]
    text = f"⭐ **Отзывы наших студентов**\n\n{review['text']}\n\n(1/{len(REVIEWS)})"

    try:
        bot.send_photo(
            message.chat.id,
            review["photo"],
            caption=text,
            reply_markup=reviews_keyboard(),
            parse_mode='Markdown'
        )
    except:
        # Если фото нет, отправляем текст
        bot.send_message(
            message.chat.id,
            text,
            reply_markup=reviews_keyboard(),
            parse_mode='Markdown'
        )


# ============= INLINE CALLBACK ОБРАБОТЧИКИ =============
@bot.callback_query_handler(func=lambda call: True)
def callback_handler(call):
    user_id = call.from_user.id
    message_id = call.message.message_id
    chat_id = call.message.chat.id

    # Обрабатываем кнопки продукта
    if call.data == "product_content":
        bot.edit_message_text(
            PRODUCT_INFO["content"],
            chat_id,
            message_id,
            reply_markup=product_submenu(),
            parse_mode='Markdown'
        )
    elif call.data == "product_audience":
        bot.edit_message_text(
            PRODUCT_INFO["audience"],
            chat_id,
            message_id,
            reply_markup=product_submenu(),
            parse_mode='Markdown'
        )
    elif call.data == "product_results":
        bot.edit_message_text(
            PRODUCT_INFO["results"],
            chat_id,
            message_id,
            reply_markup=product_submenu(),
            parse_mode='Markdown'
        )

    # Карусель отзывов
    elif call.data == "review_next" or call.data == "review_prev":
        current_text = call.message.caption or call.message.text
        # Находим текущий индекс
        current_index = 0
        for i, review in enumerate(REVIEWS):
            if review['text'] in current_text:
                current_index = i
                break

        if call.data == "review_next":
            new_index = (current_index + 1) % len(REVIEWS)
        else:
            new_index = (current_index - 1) % len(REVIEWS)

        review = REVIEWS[new_index]
        text = f"⭐ **Отзывы наших студентов**\n\n{review['text']}\n\n({new_index + 1}/{len(REVIEWS)})"

        try:
            bot.edit_message_media(
                telebot.types.InputMediaPhoto(
                    review["photo"],
                    caption=text,
                    parse_mode='Markdown'
                ),
                chat_id,
                message_id,
                reply_markup=reviews_keyboard()
            )
        except:
            bot.edit_message_text(
                text,
                chat_id,
                message_id,
                reply_markup=reviews_keyboard(),
                parse_mode='Markdown'
            )

    # Тарифы
    elif call.data == "tariffs":
        update_user_step(user_id, "tariffs")
        text = "💰 **Выберите тариф:**\n\nНажмите на кнопку, чтобы перейти к оплате"
        bot.edit_message_text(
            text,
            chat_id,
            message_id,
            reply_markup=tariffs_keyboard(),
            parse_mode='Markdown'
        )

    # Подарочный сертификат
    elif call.data == "certificate":
        # Генерируем сертификат
        cert_code = f"GETCERT-{user_id}-{int(time.time())}"
        save_certificate(user_id, cert_code)

        text = f"""
🎁 **Подарочный сертификат**

Ваш код для доступа к курсу:
`{cert_code}`

Для активации перейдите на GetCourse и введите этот код.

Срок действия: 30 дней
"""
        bot.edit_message_text(
            text,
            chat_id,
            message_id,
            reply_markup=tariffs_keyboard(),
            parse_mode='Markdown'
        )

    # Назад
    elif call.data == "back_main":
        update_user_step(user_id, "main")
        bot.edit_message_text(
            "Главное меню:",
            chat_id,
            message_id,
            reply_markup=None
        )
        bot.send_message(chat_id, "Выберите действие:", reply_markup=main_menu())

    elif call.data == "back_reviews":
        update_user_step(user_id, "reviews")
        review = REVIEWS[0]
        text = f"⭐ **Отзывы наших студентов**\n\n{review['text']}\n\n(1/{len(REVIEWS)})"
        bot.edit_message_text(
            text,
            chat_id,
            message_id,
            reply_markup=reviews_keyboard(),
            parse_mode='Markdown'
        )

    bot.answer_callback_query(call.id)


# ============= ВЕБХУК ДЛЯ GETCOURSE =============
@app.route('/webhook/getcourse', methods=['POST'])
def getcourse_webhook():
    """Обработка вебхука от GetCourse"""
    try:
        data = request.get_json()
        logger.info(f"GetCourse webhook received: {data}")

        # Проверяем секретный ключ (если настроен)
        if data.get('secret') != GETCOURSE_SECRET:
            return jsonify({"status": "error", "message": "Invalid secret"}), 403

        # Получаем данные пользователя
        user_email = data.get('email')
        user_id = data.get('user_id') or data.get('custom_id')  # нужно передавать telegram_id

        if not user_id:
            # Если не пришел user_id, ищем по email
            conn = sqlite3.connect('bot_database.db')
            cursor = conn.cursor()
            cursor.execute('SELECT user_id FROM users WHERE email = ?', (user_email,))
            result = cursor.fetchone()
            conn.close()
            if result:
                user_id = result[0]
            else:
                return jsonify({"status": "error", "message": "User not found"}), 404

        # Проверяем статус оплаты
        payment_status = data.get('status')  # 'paid', 'pending', 'cancelled'

        if payment_status == 'paid':
            # Обновляем статус оплаты
            update_user_paid(int(user_id), True)

            # Отправляем уведомление
            bot.send_message(
                int(user_id),
                "✅ **Оплата подтверждена!**\n\nДоступ к курсу открыт. Успешного обучения! 🚀",
                parse_mode='Markdown'
            )

            # Отправляем первое сообщение из цепочки сразу
            conn = sqlite3.connect('bot_database.db')
            cursor = conn.cursor()
            cursor.execute('''
                SELECT id, message_text FROM scheduled_messages
                WHERE user_id = ? AND message_type = 'paid' AND sent = FALSE
                ORDER BY send_at LIMIT 1
            ''', (int(user_id),))
            msg = cursor.fetchone()
            conn.close()

            if msg:
                bot.send_message(int(user_id), msg[1])
                conn = sqlite3.connect('bot_database.db')
                cursor = conn.cursor()
                cursor.execute('UPDATE scheduled_messages SET sent = TRUE WHERE id = ?', (msg[0],))
                conn.commit()
                conn.close()

        return jsonify({"status": "success"}), 200

    except Exception as e:
        logger.error(f"Error in webhook: {e}")
        return jsonify({"status": "error", "message": str(e)}), 500


# ============= АДМИН-КОМАНДЫ =============
@bot.message_handler(commands=['admin'])
def admin_panel(message):
    """Административная панель"""
    admin_id = 123456789  # ID админа

    if message.from_user.id != admin_id:
        bot.reply_to(message, "❌ Доступ запрещен")
        return

    # Статистика
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()

    cursor.execute('SELECT COUNT(*) FROM users')
    total_users = cursor.fetchone()[0]

    cursor.execute('SELECT COUNT(*) FROM users WHERE paid = TRUE')
    paid_users = cursor.fetchone()[0]

    cursor.execute('SELECT COUNT(*) FROM scheduled_messages WHERE sent = FALSE')
    pending_messages = cursor.fetchone()[0]

    conn.close()

    stats = f"""
📊 **Статистика бота**

👥 Всего пользователей: {total_users}
✅ Оплативших: {paid_users}
⏳ Ожидающих сообщений: {pending_messages}

Команды:
/send_all [текст] - рассылка всем
"""
    bot.send_message(message.chat.id, stats, parse_mode='Markdown')


@bot.message_handler(commands=['send_all'])
def send_all(message):
    """Рассылка всем пользователям"""
    admin_id = 123456789

    if message.from_user.id != admin_id:
        return

    text = message.text.replace('/send_all ', '')
    if not text:
        bot.reply_to(message, "❌ Укажите текст для рассылки")
        return

    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    cursor.execute('SELECT user_id FROM users')
    users = cursor.fetchall()
    conn.close()

    count = 0
    for user in users:
        try:
            bot.send_message(user[0], f"📢 {text}", parse_mode='Markdown')
            count += 1
            time.sleep(0.1)  # чтобы не заблокировали
        except:
            pass

    bot.reply_to(message, f"✅ Сообщение отправлено {count} пользователям")



if __name__ == '__main__':
    bot.remove_webhook()


    # Запускаем бота в отдельном потоке
    def run_bot():
        try:
            bot.polling(non_stop=True, interval=0)
        except Exception as e:
            logger.error(f"Bot polling error: {e}")


    bot_thread = threading.Thread(target=run_bot, daemon=True)
    bot_thread.start()

    # Запускаем Flask для вебхуков
    app.run(host='0.0.0.0', port=5000)



