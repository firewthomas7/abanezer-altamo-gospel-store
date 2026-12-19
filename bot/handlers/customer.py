
import asyncio

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.ext import (
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

from bot.services import store
from bot.utils.limits import allow_action
from config import ADMIN_ID


_AUDIO_SEMAPHORE = asyncio.Semaphore(2)
TRACKS_PER_PAGE = 10


CUSTOMER_KEYBOARD = ReplyKeyboardMarkup(
    [
        ["🎧 My Music / መዝሙሮቼ", "🧾 My Orders / ትዕዛዞቼ"],
        ["💳 Payment / ክፍያ", "ⓘ Help / እገዛ"],
    ],
    resize_keyboard=True,
    is_persistent=True,
    one_time_keyboard=False,
)


def catalog_keyboard(albums):
    rows = []

    for album in albums:
        rows.append([
            InlineKeyboardButton(
                f"💿 {album['title']} — {album['price']:.2f} ETB",
                callback_data=f"shop:album:{album['id']}",
            )
        ])

    return InlineKeyboardMarkup(rows)


async def update_callback_message(q, text, reply_markup=None):
    message = q.message

    if not message:
        return

    if message.text is not None:
        await message.edit_text(
            text=text,
            reply_markup=reply_markup,
        )

    elif message.photo:
        await message.edit_reply_markup(reply_markup=None)
        await message.reply_text(
            text=text,
            reply_markup=reply_markup,
        )

    else:
        await message.reply_text(
            text=text,
            reply_markup=reply_markup,
        )


def get_customer_tracks(telegram_id):
    """
    Collect all tracks from every album owned by the customer.

    Ordering:
        1. Purchased albums in the order returned by the store.
        2. Volumes in volume_number order.
        3. Tracks in track_number order.

    Album and volume names are deliberately not displayed to customers.
    """

    purchased_albums = store.purchased_albums(telegram_id)
    all_tracks = []

    for album in purchased_albums:
        volumes = store.album_volumes(album["id"])

        for volume in volumes:
            tracks = store.volume_tracks(volume["id"])

            for track in tracks:
                all_tracks.append(track)

    return all_tracks


async def send_my_music_page(message, telegram_id, offset=0):
    """
    Send a page of tracks from all purchased albums.

    Customers do not select albums or volumes here.
    """

    tracks = get_customer_tracks(telegram_id)

    if not tracks:
        await message.reply_text(
            "Your purchased albums do not have any tracks yet.\n"
            "የገዙት አልበሞች ገና መዝሙር የላቸውም።"
        )
        return

    if offset < 0 or offset >= len(tracks):
        await message.reply_text(
            "There are no more tracks on this page."
        )
        return

    page_tracks = tracks[offset:offset + TRACKS_PER_PAGE]

    await message.reply_text(
        "My Music / የእኔ መዝሙሮች\n\n"
        "Your purchased tracks are being sent...\n"
        "የገዙት መዝሙሮች እየተላኩ ነው..."
    )

    for index, track in enumerate(page_tracks, start=offset + 1):
        async with _AUDIO_SEMAPHORE:
            await message.reply_audio(
                audio=track["telegram_file_id"],
                caption=f"{index}. {track['title']}",
                protect_content=True,
            )

    start_number = offset + 1
    end_number = offset + len(page_tracks)

    navigation = []

    if offset > 0:
        navigation.append(
            InlineKeyboardButton(
                "⬅️ Previous / ቀዳሚ",
                callback_data=f"shop:mytracks:{max(0, offset - TRACKS_PER_PAGE)}",
            )
        )

    if offset + TRACKS_PER_PAGE < len(tracks):
        navigation.append(
            InlineKeyboardButton(
                "Next 10 / ቀጣይ",
                callback_data=f"shop:mytracks:{offset + TRACKS_PER_PAGE}",
            )
        )

    markup = (
        InlineKeyboardMarkup([navigation])
        if navigation
        else None
    )

    await message.reply_text(
        f"Sent tracks {start_number}-{end_number} of {len(tracks)}.\n"
        f"የተላኩ መዝሙሮች: {end_number}/{len(tracks)}",
        reply_markup=markup,
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    if not user or not update.message:
        return

    store.register_user(user)

    if user.id == ADMIN_ID:
        from bot.handlers.admin import ADMIN_KEYBOARD

        await update.message.reply_text(
            "Administrator account detected. Use /admin to open your control panel.",
            reply_markup=ADMIN_KEYBOARD,
        )
        return

    welcome = (
        "Welcome to Abanezer Altamo Gospel Store! 🎧\n"
        "እንኳን ወደ የዘማሪ አበንኤዘር አልታሞ "
        "የመዝሙር መደብር በደህና መጡ!"
    )

    await update.message.reply_text(
        welcome,
        reply_markup=CUSTOMER_KEYBOARD,
    )

    albums = store.public_albums()
    displayed = 0

    for item in albums:
        album = store.get_album(item["id"])

        if not album or not album["is_active"]:
            continue

        caption = (
            f"💿 {album['title']}\n"
            f"Artist: {album['artist']}\n"
            f"Price: {album['price']:.2f} ETB"
        )

        if store.owns_album(user.id, album["id"]):
            buttons = [[
                InlineKeyboardButton(
                    "🎧 My Music / መዝሙሮቼ",
                    callback_data="shop:my",
                )
            ]]
        else:
            buttons = [[
                InlineKeyboardButton(
                    "🛒 Buy Now / አሁን ይግዙ",
                    callback_data=f"shop:buy:{album['id']}",
                )
            ]]

        markup = InlineKeyboardMarkup(buttons)

        if album["cover_file_id"]:
            await update.message.reply_photo(
                photo=album["cover_file_id"],
                caption=caption,
                reply_markup=markup,
            )
        else:
            await update.message.reply_text(
                caption,
                reply_markup=markup,
            )

        displayed += 1

    if displayed == 0:
        await update.message.reply_text(
            "No albums are available yet. Please check again later.\n"
            "አሁን ምንም አልበም የለም። ቆይተው ይመለሱ።"
        )

async def shop_callback(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    q = update.callback_query

    if not q or not update.effective_user:
        return

    # Never process customer shopping callbacks from the admin account.
    if update.effective_user.id == ADMIN_ID:
        await q.answer(
            "Please use the admin control panel.",
            show_alert=True,
        )
        return

    if not allow_action(update.effective_user.id, 0.35):
        await q.answer(
            "Please wait a moment before trying again.",
            show_alert=False,
        )
        return

    await q.answer()

    parts = q.data.split(":")

    if len(parts) < 2:
        return

    action = parts[1]
    user_id = update.effective_user.id

    # ALBUM DETAILS
    if action == "album":
        if len(parts) < 3:
            return

        try:
            album_id = int(parts[2])
        except ValueError:
            return

        album = store.get_album(album_id)

        if not album or not album["is_active"]:
            await update_callback_message(
                q,
                "This album is currently unavailable.",
            )
            return

        owned = store.owns_album(user_id, album_id)

        text = (
            f"💿 {album['title']}\n"
            f"Artist: {album['artist']}\n"
            f"Price: {album['price']:.2f} ETB\n\n"
            f"{album['description_en']}\n"
            f"{album['description_am']}"
        )

        if owned:
            buttons = [
                [
                    InlineKeyboardButton(
                        "▶️ Listen / ያዳምጡ",
                        callback_data=f"shop:listen:{album_id}",
                    )
                ],
                [
                    InlineKeyboardButton(
                        "⬅️ Albums / አልበሞች",
                        callback_data="shop:catalog",
                    )
                ],
            ]
        else:
            buttons = [
                [
                    InlineKeyboardButton(
                        "🛒 Buy Now / አሁን ይግዙ",
                        callback_data=f"shop:buy:{album_id}",
                    )
                ],
                [
                    InlineKeyboardButton(
                        "⬅️ Albums / አልበሞች",
                        callback_data="shop:catalog",
                    )
                ],
            ]

        markup = InlineKeyboardMarkup(buttons)

        if album["cover_file_id"]:
            await q.message.reply_photo(
                photo=album["cover_file_id"],
                caption=text,
                reply_markup=markup,
            )
        else:
            await update_callback_message(
                q,
                text,
                reply_markup=markup,
            )

        return

    # ALBUM CATALOG
    if action == "catalog":
        albums = store.public_albums()

        if not albums:
            await update_callback_message(
                q,
                "No albums are available yet. Please check again later.",
            )
            return

        await update_callback_message(
            q,
            "Choose an album / አልበም ይምረጡ።",
            reply_markup=catalog_keyboard(albums),
        )
        return

    # BUY ALBUM
    if action == "buy":
        if len(parts) < 3:
            return

        try:
            album_id = int(parts[2])
        except ValueError:
            return

        if store.owns_album(user_id, album_id):
            await update_callback_message(
                q,
                "You already own this album. / ይህ አልበም ቀድሞውኑ አለዎት።",
            )
            return

        methods = store.active_payment_methods()

        if not methods:
            await update_callback_message(
                q,
                "Payment methods are not available yet. Please try later.",
            )
            return

        order_id = store.create_order(user_id, album_id)

        if not order_id:
            await update_callback_message(
                q,
                "This album is unavailable or you already have a pending order.",
            )
            return

        context.user_data.pop("payment_method_id", None)
        context.user_data.pop("awaiting_payment_screenshot", None)
        context.user_data["payment_order_id"] = order_id

        rows = [
            [
                InlineKeyboardButton(
                    method["name"],
                    callback_data=f"shop:method:{method['id']}",
                )
            ]
            for method in methods
        ]

        rows.append([
            InlineKeyboardButton(
                "⬅️ Back",
                callback_data=f"shop:album:{album_id}",
            )
        ])

        await update_callback_message(
            q,
            (
                f"Order #{order_id} created.\n"
                "Choose your payment method.\n"
                "የክፍያ ዘዴ ይምረጡ።"
            ),
            reply_markup=InlineKeyboardMarkup(rows),
        )
        return

    # PAYMENT METHOD
    if action == "method":
        if len(parts) < 3:
            return

        try:
            method_id = int(parts[2])
        except ValueError:
            return

        order_id = context.user_data.get("payment_order_id")

        methods = {
            method["id"]: method
            for method in store.active_payment_methods()
        }

        method = methods.get(method_id)

        order = (
            store.get_order_for_user(order_id, user_id)
            if order_id
            else None
        )

        if not order or order["status"] != "pending" or not method:
            await update_callback_message(
                q,
                "Please start the purchase again using /start.",
            )
            return

        if not store.select_order_payment_method(
            order_id,
            method_id,
            user_id,
        ):
            await update_callback_message(
                q,
                "The order or payment method is no longer available. Please try again.",
            )
            return

        context.user_data["payment_method_id"] = method_id
        context.user_data["awaiting_payment_screenshot"] = True

        text = (
            f"Payment method: {method['name']}\n"
            f"Account name: {method['account_name']}\n"
            f"Account number: {method['account_number']}\n\n"
            f"{method['instructions_en']}\n"
            f"{method['instructions_am']}\n\n"
            "After paying, send your payment screenshot as a photo here.\n"
            "ከከፈሉ በኋላ የክፍያ ማረጋገጫ ስክሪንሾትዎን እዚህ ይላኩ።"
        )

        await update_callback_message(q, text)
        return

    # MY MUSIC: SEND ALL PURCHASED TRACKS, WITHOUT ALBUM/VOLUME MENUS
    if action == "my":
        await send_my_music_page(q.message, user_id, 0)
        return

    # MY MUSIC PAGINATION
    if action == "mytracks":
        try:
            offset = max(0, int(parts[2])) if len(parts) > 2 else 0
        except ValueError:
            await update_callback_message(q, "Invalid track page.")
            return

        await send_my_music_page(q.message, user_id, offset)
        return

    # LEGACY ALBUM LISTEN BUTTON
    if action == "listen":
        if len(parts) < 3:
            return

        try:
            album_id = int(parts[2])
        except ValueError:
            return

        if not store.owns_album(user_id, album_id):
            await update_callback_message(
                q,
                "This album is locked. Please purchase it first.",
            )
            return

        volumes = store.album_volumes(album_id)

        if not volumes:
            await update_callback_message(
                q,
                "Tracks are being added. Please check again later.",
            )
            return

        # This legacy route remains available from the album catalog.
        # My Music no longer uses it.
        rows = [
            [
                InlineKeyboardButton(
                    volume["title"],
                    callback_data=f"shop:volume:{volume['id']}",
                )
            ]
            for volume in volumes
        ]

        await update_callback_message(
            q,
            "Choose a volume / ቮልዩም ይምረጡ።",
            reply_markup=InlineKeyboardMarkup(rows),
        )
        return

    # LEGACY VOLUME LISTEN BUTTON
    if action == "volume":
        if len(parts) < 3:
            return

        try:
            volume_id = int(parts[2])
            offset = max(0, int(parts[3])) if len(parts) > 3 else 0
        except ValueError:
            await update_callback_message(q, "Invalid track page.")
            return

        album_id = store.volume_album_id(volume_id)

        if (
            not album_id
            or not store.owns_album(user_id, album_id)
        ):
            await update_callback_message(
                q,
                "This content is locked.",
            )
            return

        tracks = store.volume_tracks(volume_id)

        if not tracks:
            await update_callback_message(
                q,
                "No tracks in this volume yet.",
            )
            return

        if offset >= len(tracks):
            await update_callback_message(
                q,
                "There are no more tracks on this page.",
            )
            return

        await update_callback_message(
            q,
            "Sending your tracks... / መዝሙሮቹ እየተላኩ ነው...",
        )

        page_tracks = tracks[offset:offset + TRACKS_PER_PAGE]

        for track in page_tracks:
            async with _AUDIO_SEMAPHORE:
                await q.message.reply_audio(
                    audio=track["telegram_file_id"],
                    caption=(
                        f"{track['track_number']}. "
                        f"{track['title']}"
                    ),
                    protect_content=True,
                )

        nav = []

        if offset + TRACKS_PER_PAGE < len(tracks):
            nav.append([
                InlineKeyboardButton(
                    "▶️ Next 10 tracks / ቀጣይ",
                    callback_data=f"shop:volume:{volume_id}:{offset + TRACKS_PER_PAGE}",
                )
            ])

        nav.append([
            InlineKeyboardButton(
                "⬅️ My Music / መዝሙሮቼ",
                callback_data="shop:my",
            )
        ])

        await q.message.reply_text(
            (
                f"Tracks {offset + 1}-"
                f"{min(offset + TRACKS_PER_PAGE, len(tracks))} "
                f"of {len(tracks)}\n"
                f"ጠቅላላ መዝሙሮች: {len(tracks)}"
            ),
            reply_markup=InlineKeyboardMarkup(nav),
        )
        return


# CUSTOMER BOTTOM KEYBOARD

async def customer_menu(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    user = update.effective_user
    message = update.message

    if not user or not message:
        return

    if not allow_action(user.id, 0.25):
        return

    text = (message.text or "").strip()

    # MY MUSIC
    if text == "🎧 My Music / መዝሙሮቼ":
        await send_my_music_page(message, user.id, 0)

    # MY ORDERS
    elif text == "🧾 My Orders / ትዕዛዞቼ":
        orders = store.user_orders(user.id)

        if not orders:
            await message.reply_text(
                "No orders yet. / እስካሁን ትዕዛዝ የለዎትም።"
            )
            return

        lines = ["Your orders / ትዕዛዞችዎ:"]

        for order in orders:
            status = order["payment_status"] or order["status"]

            lines.append(
                f"#{order['id']} • {order['album_title']} • "
                f"{order['amount']:.2f} ETB • {status}"
            )

        await message.reply_text("\n".join(lines))

        # PAYMENT HELP
    elif text == "💳 Payment / ክፍያ":
        await message.reply_text(
            "Press Buy Now under the album you want to purchase. "
            "Choose a payment method, pay using the displayed account, "
            "and send your payment screenshot. Album access is granted "
            "after admin verification.\n\n"
            "መግዛት የሚፈልጉት አልበም ስር ያለውን "
            "አሁን ይግዙ የሚለውን ይጫኑ። "
            "የክፍያ ዘዴ መርጠው ከከፈሉ በኋላ "
            "የክፍያ ማረጋገጫዎን ይላኩ። "
            "አልበሙን የሚያገኙት አስተዳዳሪው "
            "ክፍያውን ካረጋገጠ በኋላ ነው።"
        )

    # BROWSE ALBUMS
    elif text == "📀 Browse Albums / አልበሞች":
        albums = store.public_albums()

        if not albums:
            await message.reply_text(
                "No albums are available yet. Please check again later."
            )
            return

        await message.reply_text(
            "Browse Albums / አልበሞች",
            reply_markup=catalog_keyboard(albums),
        )

    # HELP
    elif text == "ⓘ Help / እገዛ":
        contact = store.get_setting(
            "admin_contact",
            "Contact the store administrator.",
        )

        help_message = store.get_setting(
            "help_message",
            "Choose an album, pay using the displayed account, "
            "and send a screenshot. Never share your PIN or OTP.",
        )

        await message.reply_text(
            f"{help_message}\n\nAdmin: {contact}"
        )


# PAYMENT SCREENSHOT HANDLER

async def payment_screenshot(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    user = update.effective_user
    message = update.message

    if not user or not message:
        return

    if not allow_action(user.id, 1.0):
        await message.reply_text(
            "Please wait before sending another screenshot."
        )
        return

    if not message.photo:
        await message.reply_text(
            "Please send the screenshot as a photo."
        )
        return

    order_id = context.user_data.get("payment_order_id")
    method_id = context.user_data.get("payment_method_id")
    awaiting = context.user_data.get(
        "awaiting_payment_screenshot",
        False,
    )

    if not awaiting or not order_id or not method_id:
        pending_session = store.pending_screenshot_order(user.id)

        if pending_session:
            order_id = pending_session["order_id"]
            method_id = pending_session["method_id"]
        else:
            await message.reply_text(
                "Your payment session expired. "
                "Please start your purchase again using /start."
            )
            return

    file_id = message.photo[-1].file_id

    saved = store.save_payment(
        order_id,
        method_id,
        file_id,
        user.id,
    )

    if saved:
        context.user_data.pop("awaiting_payment_screenshot", None)
        context.user_data.pop("payment_order_id", None)
        context.user_data.pop("payment_method_id", None)

        await message.reply_text(
            "Payment screenshot received. "
            "Your payment is waiting for admin approval.\n"
            "የክፍያ ማረጋገጫዎ ደርሶናል። "
            "የአስተዳዳሪውን ማረጋገጫ ይጠብቁ።"
        )

    else:
        await message.reply_text(
            "The order is no longer pending or a screenshot "
            "has already been submitted. Please contact the store."
        )


# REGISTER CUSTOMER HANDLERS

def get_customer_handlers():
    return [
        CommandHandler("start", start),

        CallbackQueryHandler(
            shop_callback,
            pattern=r"^shop:",
        ),

        MessageHandler(
            filters.PHOTO & ~filters.User(ADMIN_ID),
            payment_screenshot,
        ),

        MessageHandler(
            filters.TEXT
            & ~filters.COMMAND
            & ~filters.User(ADMIN_ID),
            customer_menu,
        ),
    ]
