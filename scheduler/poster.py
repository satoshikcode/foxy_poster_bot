import asyncio
import random
from datetime import datetime, timedelta
import logging
from aiogram import Bot
from aiogram.exceptions import TelegramRetryAfter, TelegramForbiddenError, TelegramBadRequest
import database

logger = logging.getLogger(__name__)

async def get_latest_scheduled_date(bot: Bot, channel_id: int) -> datetime:
    # Use database instead of get_scheduled_messages due to Telegram Bot API restrictions
    try:
        latest = await database.get_latest_scheduled_date_from_db(channel_id)
        return latest
    except Exception as e:
        logger.error(f"Failed to get scheduled messages for {channel_id} from DB: {e}")
        return datetime.now()

async def fill_queue_for_channel(bot: Bot, channel: dict):
    channel_id = channel['channel_id']
    time_start_str = channel['time_start']
    time_end_str = channel['time_end']
    
    try:
        # Bots CANNOT use get_scheduled_messages natively on Telegram
        current_count = await database.get_future_scheduled_count(channel_id)
    except Exception as e:
        logger.error(f"Error fetching scheduled messages for {channel_id} from DB: {e}")
        return

    if current_count >= 100:
        logger.info(f"Channel {channel_id} queue is full (>=100). Skip.")
        return
        
    posts_needed = (100 - current_count) // 2  # Each day we post 1 text + 1 media = 2 msgs

    latest_date = await get_latest_scheduled_date(bot, channel_id)
    
    # Start Date N from tomorrow if latest_date is today or in the past
    # Or start from the day after latest_date
    target_date = latest_date.date()
    if target_date <= datetime.now().date():
        target_date = datetime.now().date() + timedelta(days=1)
    else:
        target_date += timedelta(days=1)

    t_start = datetime.strptime(time_start_str, "%H:%M").time()
    t_end = datetime.strptime(time_end_str, "%H:%M").time()
    
    start_minutes = t_start.hour * 60 + t_start.minute
    end_minutes = t_end.hour * 60 + t_end.minute

    if start_minutes >= end_minutes:
        end_minutes = 23 * 60 + 59  # Valid fallback

    for _ in range(posts_needed):
        text_row = await database.get_text()
        media_row = await database.get_media()

        if not text_row or not media_row:
            logger.warning("Ran out of text or media in DB. Stopping filler.")
            import os
            admin_id = os.getenv("ADMIN_ID")
            if admin_id:
                try:
                    await bot.send_message(
                        chat_id=int(admin_id),
                        text=f"⚠️ **Внимание:** Очередь контента пуста!\nБольше нет свободных текстов или фото для публикации в канале {channel_id}. Пожалуйста, добавьте новый контент через меню бота."
                    )
                except Exception as e:
                    logger.error(f"Failed to notify admin: {e}")
            break

        # Generate fully random time (random hour AND random minute)
        random_minutes = random.randint(start_minutes, end_minutes)
        post_time = datetime.combine(target_date, datetime.min.time()) + timedelta(minutes=random_minutes)

        try:
            # Both text and media are scheduled at the same time
            # The sender will post text first, wait 3s, then post media
            await database.log_post(channel_id, 'text', str(post_time))
            await database.log_post(channel_id, 'media', str(post_time))

            logger.info(f"Generated local schedule for {target_date} at {post_time.strftime('%H:%M')} in {channel_id}")

        except Exception as e:
            logger.error(f"Failed to schedule for {channel_id}: {e}")
            break

        target_date += timedelta(days=1)

async def send_due_posts(bot: Bot):
    due_posts = await database.get_due_posts()
    
    # Group posts by (channel_id, scheduled_time) so text+media fire together
    from collections import defaultdict
    grouped = defaultdict(list)
    for post in due_posts:
        key = (post['channel_id'], post['scheduled_time'])
        grouped[key].append(post)
    
    for (channel_id, scheduled_time), posts in grouped.items():
        # Check active status
        channels = await database.get_channels()
        active = False
        for c in channels:
            if c[0] == channel_id and c[2] == 'active':
                active = True
                break
                
        if not active:
            continue
        
        # Send text first, then media with 3s delay
        text_post = None
        media_post = None
        for p in posts:
            if p['post_type'] == 'text':
                text_post = p
            elif p['post_type'] == 'media':
                media_post = p
        
        try:
            if text_post:
                text_row = await database.get_text()
                if text_row:
                    await bot.send_message(chat_id=channel_id, text=text_row['content'])
                    logger.info(f"Sent scheduled text to {channel_id}")
                await database.mark_log_sent(text_post['id'])
            
            if media_post:
                if text_post:
                    await asyncio.sleep(3)  # 3 second cooldown between text and photo
                media_row = await database.get_media()
                if media_row:
                    await bot.send_photo(chat_id=channel_id, photo=media_row['file_id'], caption=media_row['caption'] if media_row['caption'] else "")
                    logger.info(f"Sent scheduled media to {channel_id}")
                await database.mark_log_sent(media_post['id'])
                
        except TelegramRetryAfter as e:
            logger.warning(f"FloodWait handling ({e.retry_after} seconds). Pausing queue...")
            await asyncio.sleep(e.retry_after)
        except TelegramForbiddenError:
            logger.warning(f"ChatWriteForbidden/UserBanned. Disabling channel {channel_id}.")
            await database.update_channel_status(channel_id, 'inactive')
        except Exception as e:
            logger.error(f"Failed to post to {channel_id}: {e}")
            for p in posts:
                await database.mark_log_sent(p['id'])
            
async def check_all_channels(bot: Bot):
    channels = await database.get_channels()
    for row in channels:
        channel = dict(zip(['channel_id', 'name', 'status', 'time_start', 'time_end'], row))
        if channel['status'] == 'active':
            await fill_queue_for_channel(bot, channel)
