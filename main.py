import logging
from telegram import Update
from telegram.ext import Application

from config import BOT_TOKEN, MAX_CONCURRENT_UPDATES, LOG_LEVEL
from bot.database.db import initialize_database, DATABASE_BACKEND
from bot.handlers.customer import get_customer_handlers
from bot.handlers.admin import get_admin_handlers

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("music_store")


async def post_init(application: Application):
    initialize_database()
    logger.info(
        "%s database initialized; starting one polling instance.",
        DATABASE_BACKEND.upper(),
    )


async def on_error(update, context):
    logger.error("Unhandled update error", exc_info=context.error)


def main():
    application = (
        Application.builder()
        .token(BOT_TOKEN)
        .concurrent_updates(MAX_CONCURRENT_UPDATES)
        .connection_pool_size(4)
        .pool_timeout(10)
        .post_init(post_init)
        .build()
    )
    # Admin group first: admin media/workflows must not fall through to customer handlers.
    application.add_handlers(get_admin_handlers(), group=-1)
    application.add_handlers(get_customer_handlers(), group=0)
    application.add_error_handler(on_error)
    logger.info("Starting Abanezer Altamo Gospel Music Store.")
    application.run_polling(
        allowed_updates=Update.ALL_TYPES,
        drop_pending_updates=False,
        close_loop=True,
    )


if __name__ == "__main__":
    main()
