import os
import logging
import asyncio
from aiogram import Bot, Dispatcher
from dotenv import load_dotenv
import database

# Load environment variables
load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = os.getenv("ADMIN_ID")

if not all([BOT_TOKEN, ADMIN_ID]):
    raise ValueError("Missing required environment variables in .env file.")

ADMIN_ID = int(ADMIN_ID)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from scheduler.poster import check_all_channels, send_due_posts
from handlers.admin import router

# Initialize Aiogram Bot and Dispatcher
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

# Register routes
dp.include_router(router)

async def check_posts_job():
    logger.info("Running periodic schedule generator...")
    await check_all_channels(bot)
    
async def send_due_job():
    logger.info("Checking for due posts...")
    await send_due_posts(bot)

async def on_startup():
    logger.info("Initializing database...")
    await database.init_db()

    logger.info("Starting scheduler...")
    scheduler = AsyncIOScheduler()
    scheduler.add_job(check_posts_job, "interval", hours=12)
    scheduler.add_job(send_due_job, "interval", minutes=1)
    scheduler.start()

async def main():
    from aiogram.types import BotCommand
    await on_startup()
    logger.info("Starting bot...")
    await bot.delete_webhook(drop_pending_updates=True)
    await bot.set_my_commands([BotCommand(command="start", description="Главное меню")])
    await dp.start_polling(bot, allowed_updates=["message", "callback_query", "my_chat_member", "chat_member"])

if __name__ == "__main__":
    asyncio.run(main())
