import os
import aiofiles
import logging
from aiogram import Router, F, Bot
from aiogram.types import Message, CallbackQuery
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

import database
from scheduler.poster import check_all_channels, send_due_posts

router = Router()

try:
    ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
except ValueError:
    ADMIN_ID = 0

class AdminStates(StatesGroup):
    waiting_add_chan = State()
    waiting_rem_chan = State()
    waiting_settings = State()
    waiting_text = State()
    waiting_media = State()

# Middlewares or simple decorators for admin
def is_admin(user_id: int) -> bool:
    if ADMIN_ID == 0:
        logging.warning("ADMIN_ID is 0! Make sure your .env has a real Telegram User ID.")
    return user_id == ADMIN_ID

# Admin Filter (Aiogram 3 Custom Filter)
from aiogram.filters import BaseFilter

class IsAdminFilter(BaseFilter):
    async def __call__(self, event) -> bool:
        return event.from_user is not None and is_admin(event.from_user.id)

# Apply filter to the whole router
router.message.filter(IsAdminFilter())
router.callback_query.filter(IsAdminFilter())

@router.message(Command("start"))
async def start_command(message: Message, state: FSMContext):
    await state.clear()
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 Статистика", callback_data="status")],
        [InlineKeyboardButton(text="➖ Удалить канал", callback_data="rem_chan")],
        [InlineKeyboardButton(text="📝 Добавить текст", callback_data="up_text"),
         InlineKeyboardButton(text="🖼 Добавить медиа", callback_data="up_media")],
        [InlineKeyboardButton(text="⚙️ Настройки", callback_data="settings"),
         InlineKeyboardButton(text="🛠 Тест", callback_data="test_run")]
    ])
    
    msg = (
        "👋 Добро пожаловать в панельку!\n\n"
        "Кнопочку ниже выбери:"
    )
    await message.reply(msg, reply_markup=keyboard)

@router.callback_query()
async def callbacks(query: CallbackQuery, state: FSMContext, bot: Bot):
    user_id = query.from_user.id
    data = query.data
    
    if data == "status" or data.startswith("page_stats_"):
        page = 0
        if data.startswith("page_stats_"):
            page = int(data.split("_")[2])
            
        texts, media, channels = await database.get_stats()
        channel_stats = await database.get_channel_stats()
        
        ITEMS_PER_PAGE = 5
        total_pages = (len(channel_stats) + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE
        
        stat_text = ""
        start_idx = page * ITEMS_PER_PAGE
        end_idx = start_idx + ITEMS_PER_PAGE
        
        for i, s in enumerate(channel_stats[start_idx:end_idx], start=start_idx + 1):
            stat_text += f"\n📢 <b>{i}. {s['name']}</b> <code>{s['id']}</code>\n"
            stat_text += f"<blockquote>📝 Ближайший текст: {s['next_text']}\n"
            stat_text += f"🖼 Ближайшее фото: {s['next_media']}</blockquote>\n"

        if not stat_text:
            stat_text = "\nНет активных каналов с отложкой."

        msg = (
            "📊 <b>Общая Статистика базы данных</b>\n\n"
            f"📢 Всего добавленных каналов: {channels}\n\n"
            "🗓 <b>Расписание активных каналов:</b>"
            f"{stat_text}"
        )
        
        keyboard_buttons = []
        if page > 0:
            keyboard_buttons.append(InlineKeyboardButton(text="⬅️ Назад", callback_data=f"page_stats_{page-1}"))
        if page < total_pages - 1:
            keyboard_buttons.append(InlineKeyboardButton(text="Вперед ➡️", callback_data=f"page_stats_{page+1}"))
            
        markup = None
        if keyboard_buttons:
            markup = InlineKeyboardMarkup(inline_keyboard=[keyboard_buttons])

        if data == "status":
            await query.message.answer(msg, reply_markup=markup, parse_mode="HTML")
        else:
            await query.message.edit_text(msg, reply_markup=markup, parse_mode="HTML")
            
    elif data == "rem_chan":
        await state.set_state(AdminStates.waiting_rem_chan)
        await query.message.answer("Отправьте мне ID канала, который вы хотите удалить.")
        
    elif data == "settings":
        await state.set_state(AdminStates.waiting_settings)
        await query.message.answer("настройка промежутков рассылок\nПример: `10-20` (промежуток с 10:00 по 20:00 будет). Ко всем каналам будет применено")
        
    elif data == "up_text":
        await state.set_state(AdminStates.waiting_text)
        await query.message.answer("Отправьте файл `.txt` или просто отправьте текстовое сообщение для загрузки.")
        
    elif data == "up_media":
        await state.set_state(AdminStates.waiting_media)
        await query.message.answer("Отправьте изображение. Подпись будет сохранена как текст под изображением.")
        
    elif data == "test_run":
        await query.message.answer("⏳ Выполняю тестовую рассылку сообщений во все активные каналы...")
        text_row = await database.get_text()
        media_row = await database.get_media()
        
        if not text_row or not media_row:
            await query.message.answer("❌ В базе данных не хватает текста или фото для тестовой рассылки! Добавьте их сначала.")
        else:
            channels = await database.get_channels()
            success_count = 0
            for row in channels:
                channel = dict(zip(['channel_id', 'name', 'status', 'time_start', 'time_end'], row))
                if channel['status'] == 'active':
                    try:
                        await bot.send_message(chat_id=channel['channel_id'], text=text_row['content'])
                        await bot.send_photo(chat_id=channel['channel_id'], photo=media_row['file_id'], caption=media_row['caption'] if media_row['caption'] else "")
                        success_count += 1
                    except Exception as e:
                        logging.error(f"Test broadcast failed for {channel['channel_id']}: {e}")
            
            await query.message.answer(f"✅ Тестовая рассылка успешно отправлена в {success_count} активных каналов!")
        
    await query.answer()

@router.message(AdminStates.waiting_rem_chan)
async def state_rem_chan(message: Message, state: FSMContext):
    try:
        channel_id = int(message.text.strip())
        await database.remove_channel(channel_id)
        await message.reply(f"✅ Канал {channel_id} удален.")
        await state.clear()
    except ValueError:
        await message.reply("❌ Неверный ID канала. Пожалуйста, попробуйте снова.")

@router.message(AdminStates.waiting_settings)
async def state_settings(message: Message, state: FSMContext, bot: Bot):
    time_range = message.text.strip().split("-")
    
    if len(time_range) == 2 and time_range[0].isdigit() and time_range[1].isdigit():
        start_hour = int(time_range[0])
        end_hour = int(time_range[1])
        
        if 0 <= start_hour <= 23 and 0 <= end_hour <= 23:
            time_start = f"{start_hour:02d}:00"
            time_end = f"{end_hour:02d}:00"
            
            await database.update_all_channel_times(time_start, time_end)
            await message.reply(f"✅ Промежуток обновлен для **ВСЕХ** каналов: с {time_start} до {time_end}")
            
            # Regenerate schedule logic could go here if needed, but for now we just let cron run
            await check_all_channels(bot)
            
            await state.clear()
        else:
            await message.reply("❌ Часы должны быть в пределах от 0 до 23.")
    else:
        await message.reply("❌ Неверный формат времени. Используйте ЧЧ-ЧЧ (например: 10-20).")

@router.message(AdminStates.waiting_text)
async def state_up_text(message: Message, state: FSMContext, bot: Bot):
    text = message.text or message.caption
    if message.document and message.document.file_name.endswith('.txt'):
        file_id = message.document.file_id
        file = await bot.get_file(file_id)
        file_path = file.file_path
        destination = "temp_upload.txt"
        await bot.download_file(file_path, destination)
        async with aiofiles.open(destination, mode='r', encoding='utf-8') as f:
            content = await f.read()
        os.remove(destination)
        content = content.strip()
        if content:
            await database.add_text(content)
            await message.reply("✅ Текст из файла загружен и заменил предыдущий.")
        else:
            await message.reply("❌ Файл пустой.")
        await state.clear()
    elif text:
        await database.add_text(text)
        await message.reply("✅ Текст сохранён и заменил предыдущий.")
        await state.clear()
    else:
        await message.reply("❌ Пожалуйста, отправьте текст или файл .txt.")

@router.message(AdminStates.waiting_media)
async def state_up_media(message: Message, state: FSMContext):
    if message.photo:
        file_id = message.photo[-1].file_id # Aiogram returns an array of photo sizes
        caption = message.caption if message.caption else ""
        await database.add_media(file_id, caption)
        await message.reply("✅ Фото сохранено и заменило предыдущее.")
        await state.clear()
    else:
        await message.reply("❌ Вы должны прикрепить фото.")

# --- Auto-Add Channels via Forward or my_chat_member ---

@router.my_chat_member()
async def auto_add_on_admin(event):
    from aiogram.types import ChatMemberUpdated
    
    # We only care if the bot's status changed
    if event.chat.type == "channel":
        new_status = event.new_chat_member.status
        
        # If bot was promoted to admin
        if new_status in ["administrator", "creator"]:
            chat = event.chat
            try:
                import asyncio
                await asyncio.sleep(3) # Wait for Telegram to propagate admin rights
                # Access Verification
                test_msg = await event.bot.send_message(chat_id=chat.id, text="1")
                await test_msg.delete()
            except Exception as e:
                if is_admin(event.from_user.id) or ADMIN_ID != 0:
                    try:
                        await event.bot.send_message(
                            chat_id=ADMIN_ID, 
                            text=f"❌ Ошибка: меня добавили в канал <b>{chat.title}</b>, но у меня нет прав писать сообщения! Дайте мне права публикации.",
                            parse_mode="HTML"
                        )
                    except Exception:
                        pass
                return
                
            success = await database.add_channel(chat.id, chat.title or str(chat.id))
            if success:
                try:
                    await check_all_channels(event.bot)
                    if ADMIN_ID != 0:
                        await event.bot.send_message(
                            chat_id=ADMIN_ID,
                            text=f"✅ Канал <b>{chat.title}</b> успешно добавлен",
                            parse_mode="HTML"
                        )
                except Exception:
                    pass

@router.message(F.forward_origin)
async def handle_forwarded_post(message: Message):
    from aiogram.types import MessageOriginChannel
    
    chat = None
    if isinstance(message.forward_origin, MessageOriginChannel):
        chat = message.forward_origin.chat
        
    if chat and chat.type == "channel":
        try:
            member = await message.bot.get_chat_member(chat.id, message.bot.id)
            if member.status not in ["administrator", "creator"]:
                return await message.reply(f"❌ Я не являюсь администратором в **{chat.title}**. Пожалуйста, сначала сделайте меня админом!")
                
            # Access Verification
            test_msg = await message.bot.send_message(chat_id=chat.id, text="1")
            await test_msg.delete()
        except Exception as e:
            return await message.reply(f"❌ Ошибка проверки прав в **{chat.title}**! Убедитесь, что я добавлен в канал и могу писать сообщения.\nОшибка: {e}")
            
        success = await database.add_channel(chat.id, chat.title or str(chat.id))
        if success:
            await message.reply(f"✅ Канал успешно добавлен и проверен автоматически: **{chat.title}** (`{chat.id}`)")
            await check_all_channels(message.bot)
        else:
            await message.reply(f"ℹ️ Канал **{chat.title}** уже есть в базе данных.")
