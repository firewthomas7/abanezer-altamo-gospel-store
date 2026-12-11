
import logging
import math

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from config import ADMIN_ID
from bot.services import store
from bot.utils.limits import allow_action


logger = logging.getLogger(__name__)

ADMIN_KEYBOARD = ReplyKeyboardMarkup(
    [
        ["📊 Dashboard", "💿 Manage Albums"],
        ["🎵 Manage Tracks", "💳 Payment Methods"],
        ["🧾 Pending Payments", "📈 Sales Reports"],
        ["⚙️ Store Settings", "👥 Customers"],
    ],
    resize_keyboard=True,
    is_persistent=True,
)


def is_admin(update: Update) -> bool:
    return bool(
        update.effective_user
        and update.effective_user.id == ADMIN_ID
    )


def dashboard_markup():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("💿 Albums / አልበሞች", callback_data="adm:albums"),
            InlineKeyboardButton("🎵 Tracks / መዝሙሮች", callback_data="adm:tracks"),
        ],
        [InlineKeyboardButton("💳 Payment Methods", callback_data="adm:methods")],
        [InlineKeyboardButton("🧾 Pending Payments", callback_data="adm:pending")],
        [InlineKeyboardButton("📊 Sales Reports", callback_data="adm:reports")],
        [
            InlineKeyboardButton("⚙️ Store Settings", callback_data="adm:settings"),
            InlineKeyboardButton("👥 Customers", callback_data="adm:customers"),
        ],
    ])


def back_button(callback="adm:home", label="⬅️ Back"):
    return [InlineKeyboardButton(label, callback_data=callback)]


async def show_album_list(message):
    albums = store.album_list_admin()
    rows = [
        [InlineKeyboardButton(
            f"{a['title']} ({'Published' if a['is_active'] else 'Hidden'})",
            callback_data=f"adm:album:{a['id']}",
        )]
        for a in albums
    ]
    rows.append([InlineKeyboardButton("➕ Add album", callback_data="adm:addalbum")])
    rows.append(back_button())
    await message.reply_text(
        "Manage Albums / አልበሞች",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def show_method_list(message):
    methods = store.payment_methods_admin()
    rows = [
        [InlineKeyboardButton(
            f"{m['name']} ({'Active' if m['is_active'] else 'Inactive'})",
            callback_data=f"adm:method:{m['id']}",
        )]
        for m in methods
    ]
    rows.append([InlineKeyboardButton("➕ Add payment method", callback_data="adm:addmethod")])
    rows.append(back_button())
    await message.reply_text(
        "Payment Methods / የክፍያ ዘዴዎች\n\nSelect a method to manage it.",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def show_pending_payment(message, context, offset=0):
    pending = store.pending_payments(limit=1, offset=max(0, offset))
    if not pending:
        await message.reply_text(
            "No pending payments at this position.",
            reply_markup=InlineKeyboardMarkup([back_button()]),
        )
        return

    p = pending[0]
    rows = [[
        InlineKeyboardButton(
            "✅ Approve",
            callback_data=f"adm:approve:{p['payment_id']}:{offset}",
        ),
        InlineKeyboardButton(
            "❌ Reject",
            callback_data=f"adm:reject:{p['payment_id']}:{offset}",
        ),
    ]]

    navigation = []
    if offset > 0:
        navigation.append(InlineKeyboardButton(
            "⬅️ Previous", callback_data=f"adm:pending:{offset - 1}"
        ))
    navigation.append(InlineKeyboardButton(
        "Next ➡️", callback_data=f"adm:pending:{offset + 1}"
    ))
    rows.append(navigation)
    rows.append(back_button())

    caption = (
        f"Pending Payment\n\n"
        f"Payment: #{p['payment_id']}\n"
        f"Order: #{p['order_id']}\n"
        f"Customer: {p['first_name'] or 'Unknown'}\n"
        f"Username: @{p['username'] or 'no username'}\n"
        f"Telegram ID: {p['telegram_id']}\n"
        f"Album: {p['album_title']}\n"
        f"Amount: {p['amount']} ETB\n"
        f"Method: {p['method_name']}\n\n"
        f"Position: {offset + 1}\n"
        "Review the screenshot before deciding."
    )

    await message.reply_photo(
        photo=p["screenshot_file_id"],
        caption=caption,
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def show_track_albums(message):
    albums = store.album_list_admin()
    rows = [
        [InlineKeyboardButton(
            a["title"],
            callback_data=f"adm:trackalbum:{a['id']}",
        )]
        for a in albums
    ]
    rows.append(back_button())
    await message.reply_text(
        "Choose an album for track and volume management:",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def show_album_volumes(query, album_id):
    album = store.get_album(album_id)
    if not album:
        await query.edit_message_text("Album not found.")
        return

    volumes = store.album_volumes(album_id)
    rows = [
        [InlineKeyboardButton(
            f"{v['title']} (Volume {v['volume_number']})",
            callback_data=f"adm:trackvolume:{v['id']}",
        )]
        for v in volumes
    ]
    rows.append([InlineKeyboardButton(
        "➕ Add volume",
        callback_data=f"adm:addvolume:{album_id}",
    )])
    rows.append(back_button("adm:tracks", "⬅️ Albums"))

    await query.edit_message_text(
        f"Album: {album['title']}\n\nChoose a volume:",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def show_volume_tracks(query, volume_id):
    album_id = store.volume_album_id(volume_id)
    if album_id is None:
        await query.edit_message_text("Volume not found.")
        return

    volumes = store.album_volumes(album_id)
    volume = next((v for v in volumes if v["id"] == volume_id), None)
    if not volume:
        await query.edit_message_text("Volume not found.")
        return

    tracks = store.volume_tracks(volume_id)
    rows = [
        [InlineKeyboardButton(
            f"{t['track_number']}. {t['title']}",
            callback_data=f"adm:track:{t['id']}",
        )]
        for t in tracks
    ]
    rows.append([InlineKeyboardButton(
        "➕ Upload track",
        callback_data=f"adm:trackupload:{volume_id}",
    )])
    rows.append([InlineKeyboardButton(
        "✏️ Rename volume",
        callback_data=f"adm:volumerename:{volume_id}",
    )])
    rows.append([InlineKeyboardButton(
        "🗑 Delete empty volume",
        callback_data=f"adm:volumedelete:{volume_id}",
    )])
    rows.append(back_button(f"adm:trackalbum:{album_id}", "⬅️ Volumes"))

    await query.edit_message_text(
        f"Volume: {volume['title']}\n"
        f"Tracks: {len(tracks)}\n\n"
        "Select a track to edit it, or choose an action:",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def show_track_details(query, track_id):
    track = store.get_track(track_id)
    if not track:
        await query.edit_message_text("Track not found.")
        return

    volume_id = track["volume_id"]
    tracks = store.volume_tracks(volume_id)
    number = track["track_number"]
    count = len(tracks)

    rows = [[InlineKeyboardButton(
        "✏️ Rename track",
        callback_data=f"adm:trackrename:{track_id}",
    )]]

    movement = []
    if number > 1:
        movement.append(InlineKeyboardButton(
            "⬆️ Move up",
            callback_data=f"adm:trackmove:{track_id}:up",
        ))
    if number < count:
        movement.append(InlineKeyboardButton(
            "⬇️ Move down",
            callback_data=f"adm:trackmove:{track_id}:down",
        ))
    if movement:
        rows.append(movement)

    rows.append([InlineKeyboardButton(
        "🗑 Delete track",
        callback_data=f"adm:trackdelete:{track_id}",
    )])
    rows.append(back_button(f"adm:trackvolume:{volume_id}", "⬅️ Tracks"))

    await query.edit_message_text(
        f"Track #{number}\n"
        f"Title: {track['title']}\n"
        f"Volume ID: {volume_id}\n\n"
        "Choose an action:",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def show_method_details(query, method_id):
    methods = store.payment_methods_admin()
    method = next((m for m in methods if m["id"] == method_id), None)
    if not method:
        await query.edit_message_text("Payment method not found.")
        return

    status = "Active" if method["is_active"] else "Inactive"
    rows = [
        [InlineKeyboardButton("✏️ Edit details", callback_data=f"adm:methodedit:{method_id}")],
        [InlineKeyboardButton(
            "Deactivate" if method["is_active"] else "Activate",
            callback_data=f"adm:methodtoggle:{method_id}",
        )],
        [InlineKeyboardButton("🗑 Delete method", callback_data=f"adm:methoddelete:{method_id}")],
        back_button("adm:methods", "⬅️ Payment Methods"),
    ]

    await query.edit_message_text(
        f"Payment Method: {method['name']}\n"
        f"Account holder: {method['account_name']}\n"
        f"Account number: {method['account_number']}\n"
        f"Status: {status}\n\n"
        f"English instructions: {method['instructions_en'] or '-'}\n"
        f"Amharic instructions: {method['instructions_am'] or '-'}",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.message.reply_text("Access denied. / ፈቃድ የለዎትም።")
        return

    store.register_user(update.effective_user)
    context.user_data.pop("admin_action", None)
    await update.message.reply_text(
        "ADMIN DASHBOARD / የአስተዳደር ማዕከል",
        reply_markup=ADMIN_KEYBOARD,
    )
    await update.message.reply_text(
        "Choose an admin function:",
        reply_markup=dashboard_markup(),
    )


async def admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query

    if not is_admin(update):
        await query.answer("Access denied.", show_alert=True)
        return
    if not allow_action(update.effective_user.id, 0.25):
        await query.answer("Please wait a moment.")
        return

        await query.answer()

    if not query.data or not query.data.startswith("adm:"):
        return

    parts = query.data.split(":")
    if len(parts) < 2 or not parts[1]:
        return

    key = parts[1]

    # Clear unfinished text/photo workflows when navigating away.
    navigation_actions = {
        "home",
        "albums",
        "tracks",
        "methods",
        "pending",
        "reports",
        "settings",
        "customers",
    }

    if key in navigation_actions:
        context.user_data.pop("admin_action", None)

    try:
        if key == "home":
            context.user_data.pop("admin_action", None)
            await query.edit_message_text(
                "ADMIN DASHBOARD / የአስተዳደር ማዕከል",
                reply_markup=dashboard_markup(),
            )

        elif key == "albums":
            albums = store.album_list_admin()
            rows = [
                [InlineKeyboardButton(
                    f"{a['title']} ({'Published' if a['is_active'] else 'Hidden'})",
                    callback_data=f"adm:album:{a['id']}",
                )]
                for a in albums
            ]
            rows.append([InlineKeyboardButton("➕ Add album", callback_data="adm:addalbum")])
            rows.append(back_button())
            await query.edit_message_text(
                "Albums / አልበሞች",
                reply_markup=InlineKeyboardMarkup(rows),
            )

        elif key == "addalbum":
            context.user_data["admin_action"] = {
                "type": "album", "step": "title", "data": {},
            }
            await query.message.reply_text("Send the album title. Use /cancel to stop.")

        elif key == "album":
            album_id = int(parts[2])
            album = store.get_album(album_id)
            if not album:
                await query.edit_message_text("Album not found.")
                return

            rows = [
                [InlineKeyboardButton("✏️ Edit album details", callback_data=f"adm:editalbum:{album_id}")],
                [InlineKeyboardButton("➕ Add volume", callback_data=f"adm:addvolume:{album_id}")],
                [InlineKeyboardButton("🖼 Set cover photo", callback_data=f"adm:setcover:{album_id}")],
                [InlineKeyboardButton("Publish / Hide", callback_data=f"adm:toggle:{album_id}")],
                [InlineKeyboardButton("🗄 Archive album", callback_data=f"adm:archiveconfirm:{album_id}")],
                back_button("adm:albums", "⬅️ Albums"),
            ]
            await query.edit_message_text(
                f"Album: {album['title']}\n"
                f"Artist: {album['artist']}\n"
                f"Price: {album['price']} ETB\n"
                f"Status: {'Published' if album['is_active'] else 'Hidden'}",
                reply_markup=InlineKeyboardMarkup(rows),
            )

        elif key == "editalbum":
            album_id = int(parts[2])
            fields = [
                ("title", "Title"),
                ("artist", "Artist"),
                ("price", "Price"),
                ("description_en", "English description"),
                ("description_am", "Amharic description"),
            ]
            rows = [
                [InlineKeyboardButton(label, callback_data=f"adm:editfield:{album_id}:{field}")]
                for field, label in fields
            ]
            rows.append(back_button(f"adm:album:{album_id}"))
            await query.edit_message_text(
                "Choose the album field to edit:",
                reply_markup=InlineKeyboardMarkup(rows),
            )

        elif key == "editfield":
            album_id, field = int(parts[2]), parts[3]
            if field not in {"title", "artist", "price", "description_en", "description_am"}:
                await query.edit_message_text("Invalid field.")
                return
            context.user_data["admin_action"] = {
                "type": "edit_album", "album_id": album_id, "field": field,
            }
            await query.message.reply_text(f"Send the new value for {field}. Use /cancel to stop.")

        elif key == "toggle":
            album_id = int(parts[2])
            album = store.get_album(album_id)
            if not album:
                await query.edit_message_text("Album not found.")
                return
            success = store.set_album_active(album_id, not album["is_active"])
            await query.edit_message_text(
                "Album status updated." if success else "Could not update album.",
                reply_markup=InlineKeyboardMarkup([back_button(f"adm:album:{album_id}")]),
            )

        elif key == "archiveconfirm":
            album_id = int(parts[2])
            album = store.get_album(album_id)

            if not album:
                await query.edit_message_text("Album not found.")
                return

            rows = [
                [
                    InlineKeyboardButton(
                        "⚠️ Yes, archive album",
                        callback_data=f"adm:archive:{album_id}",
                    )
                ],
                [
                    InlineKeyboardButton(
                        "❌ Cancel",
                        callback_data=f"adm:album:{album_id}",
                    )
                ],
            ]

            await query.edit_message_text(
                f"Are you sure you want to archive '{album['title']}'?\n\n"
                "Customers will no longer be able to purchase this album.\n"
                "Existing purchases and order history will be retained.",
                reply_markup=InlineKeyboardMarkup(rows),
            )

        elif key == "archive":
            album_id = int(parts[2])
            success = store.archive_album(album_id)

            await query.edit_message_text(
                "Album archived. Existing purchase and order history is retained."
                if success else "Could not archive album.",
                reply_markup=InlineKeyboardMarkup([
                    back_button("adm:albums", "⬅️ Albums")
                ]),
            )

        elif key == "addvolume":
            album_id = int(parts[2])
            if not store.get_album(album_id):
                await query.message.reply_text("Album not found.")
                return
            context.user_data["admin_action"] = {"type": "volume", "album_id": album_id}
            await query.message.reply_text("Send the volume title, for example Volume 1.")

        elif key == "setcover":
            album_id = int(parts[2])
            if not store.get_album(album_id):
                await query.message.reply_text("Album not found.")
                return
            context.user_data["admin_action"] = {"type": "cover", "album_id": album_id}
            await query.message.reply_text("Send the album cover as a photo.")

        elif key == "tracks":
            await show_track_albums(query.message)

        elif key == "trackalbum":
            await show_album_volumes(query, int(parts[2]))

        elif key == "trackvolume":
            await show_volume_tracks(query, int(parts[2]))

        elif key == "trackupload":
            volume_id = int(parts[2])
            if store.volume_album_id(volume_id) is None:
                await query.edit_message_text("Volume not found.")
                return
            context.user_data["admin_action"] = {"type": "track", "volume_id": volume_id}
            await query.message.reply_text(
                "Send one audio file. Use its audio title or add a caption for the track name."
            )

        elif key == "track":
            await show_track_details(query, int(parts[2]))

        elif key == "trackrename":
            track_id = int(parts[2])
            if not store.get_track(track_id):
                await query.edit_message_text("Track not found.")
                return
            context.user_data["admin_action"] = {"type": "track_rename", "track_id": track_id}
            await query.message.reply_text("Send the new track title. Use /cancel to stop.")

        elif key == "trackdelete":
            track_id = int(parts[2])
            track = store.get_track(track_id)
            if not track:
                await query.edit_message_text("Track not found.")
                return
            rows = [
                [InlineKeyboardButton("⚠️ Yes, delete track", callback_data=f"adm:trackdeleteconfirm:{track_id}")],
                back_button(f"adm:track:{track_id}", "Cancel"),
            ]
            await query.edit_message_text(
                f"Delete track '{track['title']}'?\n"
                "This cannot be undone.",
                reply_markup=InlineKeyboardMarkup(rows),
            )

        elif key == "trackdeleteconfirm":
            track_id = int(parts[2])
            track = store.get_track(track_id)
            volume_id = track["volume_id"] if track else None
            success = store.delete_track(track_id)
            if volume_id is None:
                await query.edit_message_text("Track not found.")
            elif success:
                await query.edit_message_text(
                    "Track deleted and the remaining track numbers were updated.",
                    reply_markup=InlineKeyboardMarkup([back_button(f"adm:trackvolume:{volume_id}", "⬅️ Tracks")]),
                )
            else:
                await query.edit_message_text("Could not delete the track.")

        elif key == "trackmove":
            if len(parts) < 4:
                await query.answer(
                    "Invalid track movement request.",
                    show_alert=True,
                )
                return

            try:
                track_id = int(parts[2])
            except ValueError:
                await query.answer(
                    "Invalid track ID.",
                    show_alert=True,
                )
                return

            direction = parts[3]

            if direction not in {"up", "down"}:
                await query.answer(
                    "Direction must be up or down.",
                    show_alert=True,
                )
                return

            track = store.get_track(track_id)
            if not track:
                await query.edit_message_text("Track not found.")
                return
            new_position = track["track_number"] + (-1 if direction == "up" else 1)
            success = store.move_track(track_id, new_position)
            if success:
                await show_track_details(query, track_id)
            else:
                await query.edit_message_text("Could not move this track.")

        elif key == "volumerename":
            volume_id = int(parts[2])
            if store.volume_album_id(volume_id) is None:
                await query.edit_message_text("Volume not found.")
                return
            context.user_data["admin_action"] = {"type": "volume_rename", "volume_id": volume_id}
            await query.message.reply_text("Send the new volume title. Use /cancel to stop.")

        elif key == "volumedelete":
            volume_id = int(parts[2])
            if store.volume_album_id(volume_id) is None:
                await query.edit_message_text("Volume not found.")
                return
            rows = [
                [InlineKeyboardButton("⚠️ Yes, delete empty volume", callback_data=f"adm:volumedeleteconfirm:{volume_id}")],
                back_button(f"adm:trackvolume:{volume_id}", "Cancel"),
            ]
            await query.edit_message_text(
                "Delete this volume?\n"
                "Only empty volumes can be deleted. Remove its tracks first.",
                reply_markup=InlineKeyboardMarkup(rows),
            )

        elif key == "volumedeleteconfirm":
            volume_id = int(parts[2])
            album_id = store.volume_album_id(volume_id)
            success = store.delete_volume(volume_id)
            if success:
                await query.edit_message_text(
                    "Empty volume deleted.",
                    reply_markup=InlineKeyboardMarkup([back_button(f"adm:trackalbum:{album_id}", "⬅️ Volumes")]),
                )
            else:
                await query.edit_message_text(
                    "Could not delete this volume. It may contain tracks."
                )

        elif key == "methods":
            methods = store.payment_methods_admin()
            rows = [
                [InlineKeyboardButton(
                    f"{m['name']} ({'Active' if m['is_active'] else 'Inactive'})",
                    callback_data=f"adm:method:{m['id']}",
                )]
                for m in methods
            ]
            rows.append([InlineKeyboardButton("➕ Add payment method", callback_data="adm:addmethod")])
            rows.append(back_button())
            await query.edit_message_text(
                "Payment Methods / የክፍያ ዘዴዎች",
                reply_markup=InlineKeyboardMarkup(rows),
            )

        elif key == "method":
            await show_method_details(query, int(parts[2]))

        elif key == "addmethod":
            context.user_data["admin_action"] = {"type": "method"}
            await query.message.reply_text(
                "Send payment method details in ONE message:\n\n"
                "Name | Account holder | Account number | English instructions | Amharic instructions\n\n"
                "Use - for an instruction you do not need."
            )

        elif key == "methodtoggle":
            method_id = int(parts[2])
            method = next(
                (m for m in store.payment_methods_admin() if m["id"] == method_id),
                None,
            )
            if not method:
                await query.edit_message_text("Payment method not found.")
                return
            success = store.set_payment_method_active(method_id, not method["is_active"])
            await query.edit_message_text(
                "Payment method status updated." if success else "Could not update method.",
                reply_markup=InlineKeyboardMarkup([back_button(f"adm:method:{method_id}")]),
            )

        elif key == "methodedit":
            method_id = int(parts[2])
            fields = [
                ("name", "Method name"),
                ("account_name", "Account holder"),
                ("account_number", "Account number"),
                ("instructions_en", "English instructions"),
                ("instructions_am", "Amharic instructions"),
            ]
            rows = [
                [InlineKeyboardButton(label, callback_data=f"adm:methodfield:{method_id}:{field}")]
                for field, label in fields
            ]
            rows.append(back_button(f"adm:method:{method_id}"))
            await query.edit_message_text(
                "Choose the payment method field to edit:",
                reply_markup=InlineKeyboardMarkup(rows),
            )

        elif key == "methodfield":
            method_id, field = int(parts[2]), parts[3]
            if field not in {
                "name", "account_name", "account_number",
                "instructions_en", "instructions_am",
            }:
                await query.edit_message_text("Invalid field.")
                return
            context.user_data["admin_action"] = {
                "type": "method_edit", "method_id": method_id, "field": field,
            }
            await query.message.reply_text(
                f"Send the new value for {field}.\n"
                "For optional instructions, send - to clear them."
            )

        elif key == "methoddelete":
            method_id = int(parts[2])
            method = next(
                (m for m in store.payment_methods_admin() if m["id"] == method_id),
                None,
            )
            if not method:
                await query.edit_message_text("Payment method not found.")
                return
            rows = [
                [InlineKeyboardButton("⚠️ Yes, delete method", callback_data=f"adm:methoddeleteconfirm:{method_id}")],
                back_button(f"adm:method:{method_id}", "Cancel"),
            ]
            await query.edit_message_text(
                f"Delete payment method '{method['name']}'?\n"
                "Methods used in orders or payments cannot be deleted.",
                reply_markup=InlineKeyboardMarkup(rows),
            )

        elif key == "methoddeleteconfirm":
            method_id = int(parts[2])
            success = store.delete_payment_method(method_id)
            await query.edit_message_text(
                "Payment method deleted."
                if success
                else "This method cannot be deleted because it is missing or has order/payment history. Deactivate it instead.",
                reply_markup=InlineKeyboardMarkup([back_button("adm:methods", "⬅️ Payment Methods")]),
            )

        elif key == "pending":
            offset = max(0, int(parts[2])) if len(parts) > 2 else 0
            await show_pending_payment(query.message, context, offset)

        elif key in ("approve", "reject"):
            payment_id = int(parts[2])
            offset = max(0, int(parts[3])) if len(parts) > 3 else 0
            result = store.review_payment(payment_id, ADMIN_ID, key == "approve")

            if not result:
                await query.edit_message_caption(
                    caption=(
                        f"Payment #{payment_id} could not be reviewed. "
                        "It may already have been reviewed."
                    ),
                    reply_markup=None,
                )
                return

            approved = key == "approve"
            try:
                await context.bot.send_message(
                    chat_id=result["telegram_id"],
                    text=(
                        "Payment approved! Your album is now unlocked. / ክፍያዎ ተረጋግጧል።"
                        if approved
                        else "Payment rejected. Please contact the store administrator. / ክፍያዎ አልተቀበለም።"
                    ),
                )
            except Exception:
                logger.exception("Could not notify customer after payment review %s", payment_id)

            await query.edit_message_caption(
                caption=f"Payment #{payment_id}: {'APPROVED' if approved else 'REJECTED'}.\n\nReview saved.",
                reply_markup=None,
            )
            await show_pending_payment(query.message, context, offset)

        elif key == "settings":
            context.user_data["admin_action"] = {
                "type": "setting", "step": "admin_contact",
            }
            await query.message.reply_text("Send administrator contact, or /cancel.")

        elif key == "customers":
            from bot.database.db import connection
            with connection() as con:
                customers = con.execute(
                    """SELECT telegram_id,first_name,username
                    FROM users ORDER BY id DESC LIMIT 20"""
                ).fetchall()
            body = "\n".join(
                f"{c['first_name']} (@{c['username'] or '-'}) — ID: {c['telegram_id']}"
                for c in customers
            ) or "No customers yet."
            await query.edit_message_text(
                "Customers / ደንበኞች\n\nLatest 20 customers:\n\n" + body,
                reply_markup=InlineKeyboardMarkup([back_button()]),
            )

        elif key == "reports":
            report = store.reports()
            await query.edit_message_text(
                "SALES REPORT / የሽያጭ ሪፖርት\n\n"
                f"Approved orders: {report['orders']}\n"
                f"Approved revenue: {report['revenue']:.2f} ETB\n"
                f"Registered customers: {report['customers']}\n"
                f"Albums: {report['albums']}\n"
                f"Pending payments: {report['pending']}\n"
                f"Rejected payments: {report['rejected']}",
                reply_markup=InlineKeyboardMarkup([back_button()]),
            )

    except (ValueError, IndexError, TypeError):
        logger.exception("Invalid admin callback: %s", query.data)
        await query.message.reply_text("Invalid admin action. Please reopen the menu.")
    except Exception:
        logger.exception("Admin callback failed: %s", query.data)
        await query.message.reply_text("Something went wrong. Please try again.")


async def admin_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update) or not update.message:
        return

    text_value = (update.message.text or "").strip()

    menu = {
        "📊 Dashboard": "home",
        "💿 Manage Albums": "albums",
        "🎵 Manage Tracks": "tracks",
        "💳 Payment Methods": "methods",
        "🧾 Pending Payments": "pending",
        "📈 Sales Reports": "reports",
        "⚙️ Store Settings": "settings",
        "👥 Customers": "customers",
    }

    if text_value in menu:
        context.user_data.pop("admin_action", None)
        selected = menu[text_value]

        if selected == "home":
            await update.message.reply_text("ADMIN DASHBOARD", reply_markup=ADMIN_KEYBOARD)
            await update.message.reply_text("Choose a function:", reply_markup=dashboard_markup())
        elif selected == "albums":
            await show_album_list(update.message)
        elif selected == "tracks":
            await show_track_albums(update.message)
        elif selected == "methods":
            await show_method_list(update.message)
        elif selected == "pending":
            await show_pending_payment(update.message, context, 0)
        elif selected == "reports":
            report = store.reports()
            await update.message.reply_text(
                "SALES REPORT\n\n"
                f"Approved orders: {report['orders']}\n"
                f"Revenue: {report['revenue']:.2f} ETB\n"
                f"Customers: {report['customers']}\n"
                f"Albums: {report['albums']}\n"
                f"Pending: {report['pending']}\n"
                f"Rejected: {report['rejected']}"
            )
        elif selected == "settings":
            context.user_data["admin_action"] = {
                "type": "setting", "step": "admin_contact",
            }
            await update.message.reply_text("Send administrator contact, or /cancel.")
        elif selected == "customers":
            from bot.database.db import connection
            with connection() as con:
                customers = con.execute(
                    """SELECT telegram_id,first_name,username
                    FROM users ORDER BY id DESC LIMIT 20"""
                ).fetchall()
            body = "\n".join(
                f"{c['first_name']} (@{c['username'] or '-'}) — ID: {c['telegram_id']}"
                for c in customers
            ) or "No customers yet."
            await update.message.reply_text("Latest customers:\n\n" + body)
        return

    action = context.user_data.get("admin_action")
    if not action:
        return

    kind = action["type"]

    if kind == "setting":
        if not text_value:
            await update.message.reply_text("Please send text.")
            return
        if action["step"] == "admin_contact":
            store.set_setting("admin_contact", text_value)
            action["step"] = "help_message"
            await update.message.reply_text(
                "Now send the bilingual help message. Send - to keep the current message."
            )
        else:
            if text_value != "-":
                store.set_setting("help_message", text_value)
            context.user_data.pop("admin_action", None)
            await update.message.reply_text("Store settings saved successfully.")

    elif kind == "album":
        if not text_value:
            await update.message.reply_text("Please send a valid text value.")
            return

        step = action["step"]
        action["data"][step] = text_value
        sequence = ["title", "artist", "price", "description_en", "description_am"]
        labels = {
            "artist": "Send the artist/singer name.",
            "price": "Send the album price in ETB, for example 100 or 125.50.",
            "description_en": "Send the English description, or - for none.",
            "description_am": "Send the Amharic description, or - for none.",
        }

        if step in ("description_en", "description_am") and text_value == "-":
            action["data"][step] = ""

        index = sequence.index(step)
        if index < len(sequence) - 1:
            next_step = sequence[index + 1]
            action["step"] = next_step
            await update.message.reply_text(labels[next_step])
            return

        try:
            price = float(action["data"]["price"])
            if not math.isfinite(price) or price < 0:
                raise ValueError
        except (TypeError, ValueError):
            action["step"] = "price"
            await update.message.reply_text("Invalid price. Send a number such as 100 or 125.50.")
            return

        album_id = store.add_album(
            action["data"]["title"],
            action["data"]["artist"],
            price,
            action["data"].get("description_en", ""),
            action["data"].get("description_am", ""),
        )
        context.user_data.pop("admin_action", None)
        await update.message.reply_text(
            f"Album created successfully: #{album_id}\n\n"
            "Next: add a volume, upload tracks, set a cover, and publish the album."
        )

    elif kind == "edit_album":
        field = action["field"]
        value = text_value
        if not value:
            await update.message.reply_text("Please send a value.")
            return
        if field == "price":
            try:
                value = float(value)
                if not math.isfinite(value) or value < 0:
                    raise ValueError
            except ValueError:
                await update.message.reply_text("Invalid price. Send a valid non-negative number.")
                return
        elif field in ("description_en", "description_am") and value == "-":
            value = ""

        success = store.update_album(action["album_id"], **{field: value})
        context.user_data.pop("admin_action", None)
        await update.message.reply_text(
            "Album updated successfully." if success else "Could not update album."
        )

    elif kind == "volume":
        if not text_value:
            await update.message.reply_text("Please send a volume title.")
            return
        volume_id = store.add_volume(action["album_id"], text_value)
        if not volume_id:
            await update.message.reply_text("Could not create volume. Check the album.")
            return
        context.user_data.pop("admin_action", None)
        await update.message.reply_text(f"Volume created successfully: #{volume_id}")

    elif kind == "volume_rename":
        if not text_value:
            await update.message.reply_text("Please send a volume title.")
            return
        success = store.rename_volume(action["volume_id"], text_value)
        context.user_data.pop("admin_action", None)
        await update.message.reply_text(
            "Volume renamed successfully." if success else "Could not rename volume."
        )

    elif kind == "track_rename":
        if not text_value:
            await update.message.reply_text("Please send a track title.")
            return
        success = store.rename_track(action["track_id"], text_value)
        context.user_data.pop("admin_action", None)
        await update.message.reply_text(
            "Track renamed successfully." if success else "Could not rename track."
        )

    elif kind == "method":
        parts = [part.strip() for part in text_value.split("|", 4)]
        if len(parts) != 5 or not all(parts):
            await update.message.reply_text(
                "Use this format:\n"
                "Name | Account holder | Account number | English instructions | Amharic instructions\n"
                "Use - for optional instructions."
            )
            return
        if parts[3] == "-":
            parts[3] = ""
        if parts[4] == "-":
            parts[4] = ""
        try:
            method_id = store.add_payment_method(*parts)
        except ValueError as exc:
            await update.message.reply_text(str(exc))
            return
        context.user_data.pop("admin_action", None)
        await update.message.reply_text(f"Payment method saved and activated: #{method_id}")

    elif kind == "method_edit":
        field = action["field"]
        value = text_value
        if not value:
            await update.message.reply_text("Please send a value.")
            return
        if field in ("instructions_en", "instructions_am") and value == "-":
            value = ""
        success = store.update_payment_method(
            action["method_id"],
            **{field: value},
        )
        context.user_data.pop("admin_action", None)
        await update.message.reply_text(
            "Payment method updated." if success else "Could not update payment method."
        )

    elif kind == "track":
        audio = update.message.audio
        if not audio:
            await update.message.reply_text("Please send an audio file to upload a track.")
            return
        title = (
            (update.message.caption or "").strip()
            or (audio.title or "").strip()
            or f"Track {audio.file_unique_id[:6]}"
        )
        track_id = store.add_track(action["volume_id"], title, audio.file_id)
        if not track_id:
            await update.message.reply_text("Could not save this track.")
            return
        context.user_data.pop("admin_action", None)
        await update.message.reply_text(
            f"Track saved successfully: #{track_id}\n"
            "Open Manage Tracks and select the volume again to upload another track."
        )


async def admin_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update) or not update.message:
        return
    action = context.user_data.get("admin_action")
    if not action or action.get("type") != "cover":
        return
    if not update.message.photo:
        await update.message.reply_text("Please send a valid photo.")
        return

    success = store.set_album_cover(
        action["album_id"],
        update.message.photo[-1].file_id,
    )
    context.user_data.pop("admin_action", None)
    await update.message.reply_text(
        "Album cover saved successfully." if success else "Could not save the cover photo."
    )


async def cancel_admin_action(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return
    context.user_data.pop("admin_action", None)
    await update.message.reply_text(
        "Current admin operation cancelled.",
        reply_markup=ADMIN_KEYBOARD,
    )


def get_admin_handlers():
    return [
        CommandHandler("admin", admin_command),
        CommandHandler("cancel", cancel_admin_action),
        CallbackQueryHandler(admin_callback, pattern=r"^adm:"),
        MessageHandler(
            filters.TEXT & ~filters.COMMAND & filters.User(ADMIN_ID),
            admin_message,
        ),
        MessageHandler(
            filters.AUDIO & filters.User(ADMIN_ID),
            admin_message,
        ),
        MessageHandler(
            filters.PHOTO & filters.User(ADMIN_ID),
            admin_photo,
        ),
    ]
