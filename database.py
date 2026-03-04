import aiosqlite
import logging

logger = logging.getLogger(__name__)

DB_PATH = "bot_data.db"

async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        # Channels table
        await db.execute('''
            CREATE TABLE IF NOT EXISTS channels (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                channel_id INTEGER UNIQUE,
                name TEXT,
                status TEXT DEFAULT 'active',
                time_start TEXT,
                time_end TEXT
            )
        ''')
        # Global Settings table
        await db.execute('''
            CREATE TABLE IF NOT EXISTS global_settings (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        ''')
        # Force default settings if not exists
        await db.execute("INSERT OR IGNORE INTO global_settings (key, value) VALUES ('time_start', '10:00')")
        await db.execute("INSERT OR IGNORE INTO global_settings (key, value) VALUES ('time_end', '20:00')")
        # Texts table
        await db.execute('''
            CREATE TABLE IF NOT EXISTS texts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                content TEXT,
                is_used BOOLEAN DEFAULT 0
            )
        ''')
        # Media table
        await db.execute('''
            CREATE TABLE IF NOT EXISTS media (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_id TEXT,
                caption TEXT,
                is_used BOOLEAN DEFAULT 0
            )
        ''')
        # Logs table
        await db.execute('''
            CREATE TABLE IF NOT EXISTS logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                channel_id INTEGER,
                post_type TEXT,
                scheduled_time TEXT,
                is_sent BOOLEAN DEFAULT 0
            )
        ''')
        try:
            await db.execute("ALTER TABLE logs ADD COLUMN is_sent BOOLEAN DEFAULT 0")
        except aiosqlite.OperationalError:
            pass
        await db.commit()
        logger.info("Database initialized.")

async def add_channel(channel_id: int, name: str):
    async with aiosqlite.connect(DB_PATH) as db:
        try:
            async with db.execute("SELECT value FROM global_settings WHERE key='time_start'") as cursor:
                t_start = (await cursor.fetchone())[0]
            async with db.execute("SELECT value FROM global_settings WHERE key='time_end'") as cursor:
                t_end = (await cursor.fetchone())[0]
                
            await db.execute("INSERT INTO channels (channel_id, name, time_start, time_end) VALUES (?, ?, ?, ?)", (channel_id, name, t_start, t_end))
            await db.commit()
            return True
        except aiosqlite.IntegrityError:
            return False

async def remove_channel(channel_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM channels WHERE channel_id = ?", (channel_id,))
        await db.commit()

async def get_channels():
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT channel_id, name, status, time_start, time_end FROM channels") as cursor:
            return await cursor.fetchall()

async def update_channel_status(channel_id: int, status: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE channels SET status = ? WHERE channel_id = ?", (status, channel_id))
        await db.commit()

async def update_all_channel_times(time_start: str, time_end: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE global_settings SET value = ? WHERE key = 'time_start'", (time_start,))
        await db.execute("UPDATE global_settings SET value = ? WHERE key = 'time_end'", (time_end,))
        await db.execute("UPDATE channels SET time_start = ?, time_end = ?", (time_start, time_end))
        await db.commit()

async def add_text(content: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM texts")  # Only one active text at a time
        await db.execute("INSERT INTO texts (content) VALUES (?)", (content,))
        await db.commit()

async def add_media(file_id: str, caption: str = ""):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM media")  # Only one active media at a time
        await db.execute("INSERT INTO media (file_id, caption) VALUES (?, ?)", (file_id, caption))
        await db.commit()

async def get_text():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT id, content FROM texts LIMIT 1") as cursor:
            return await cursor.fetchone()

async def get_media():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT id, file_id, caption FROM media LIMIT 1") as cursor:
            return await cursor.fetchone()

async def log_post(channel_id: int, post_type: str, scheduled_time: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT INTO logs (channel_id, post_type, scheduled_time, is_sent) VALUES (?, ?, ?, 0)", 
                         (channel_id, post_type, scheduled_time))
        await db.commit()

async def get_stats():
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT COUNT(*) FROM texts WHERE is_used = 0") as cursor:
            texts_count = (await cursor.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM media WHERE is_used = 0") as cursor:
            media_count = (await cursor.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM channels") as cursor:
            channels_count = (await cursor.fetchone())[0]
        return texts_count, media_count, channels_count

async def get_future_scheduled_count(channel_id: int) -> int:
    from datetime import datetime
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT scheduled_time FROM logs WHERE channel_id = ?", (channel_id,)) as cursor:
            rows = await cursor.fetchall()
            count = 0
            now = datetime.now()
            for r in rows:
                try:
                    dt = datetime.fromisoformat(r[0])
                    if dt > now:
                        count += 1
                except ValueError:
                    continue
            return count

async def get_latest_scheduled_date_from_db(channel_id: int):
    from datetime import datetime
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT scheduled_time FROM logs WHERE channel_id = ?", (channel_id,)) as cursor:
            rows = await cursor.fetchall()
            if not rows:
                return datetime.now()
            
            latest = datetime.now()
            for r in rows:
                try:
                    dt = datetime.fromisoformat(r[0])
                    if dt > latest:
                        latest = dt
                except ValueError:
                    continue
            return latest

async def get_due_posts():
    from datetime import datetime
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT id, channel_id, post_type, scheduled_time FROM logs WHERE is_sent = 0") as cursor:
            rows = await cursor.fetchall()
            due = []
            now = datetime.now()
            for r in rows:
                try:
                    dt = datetime.fromisoformat(r[3])
                    if dt <= now:
                        due.append({'id': r[0], 'channel_id': r[1], 'post_type': r[2], 'scheduled_time': r[3]})
                except ValueError:
                    continue
            return due

async def get_channel_stats():
    # Returns a list of dicts with channel_name, next_text_time, next_media_time
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute('''
            SELECT c.name,
                   (SELECT MIN(l.scheduled_time) FROM logs l WHERE l.channel_id = c.channel_id AND l.post_type = 'text' AND l.is_sent = 0),
                   (SELECT MIN(l.scheduled_time) FROM logs l WHERE l.channel_id = c.channel_id AND l.post_type = 'media' AND l.is_sent = 0),
                   c.channel_id
            FROM channels c
            WHERE c.status = 'active'
        ''') as cursor:
            rows = await cursor.fetchall()
            stats = []
            for r in rows:
                stats.append({
                    'name': r[0],
                    'next_text': r[1] if r[1] else "Нет отложки",
                    'next_media': r[2] if r[2] else "Нет отложки",
                    'id': r[3]
                })
            return stats

async def mark_log_sent(log_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE logs SET is_sent = 1 WHERE id = ?", (log_id,))
        await db.commit()
