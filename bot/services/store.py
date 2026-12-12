"""Business/data access layer. SQL is parameterized; writes are serialized."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from config import ADMIN_ID
from bot.database.db import connection, DATABASE_BACKEND

def _database_price(value):
    """Validate and normalize a price for the active database."""
    try:
        price = Decimal(str(value))
        if not price.is_finite() or price < 0:
            return None

        price = price.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        )

        if price > Decimal("9999999999.99"):
            return None

        if DATABASE_BACKEND == "postgresql":
            return price

        return float(price)

    except (InvalidOperation, TypeError, ValueError):
        return None


def _one(sql, args=()):
    with connection() as con:
        return con.execute(sql, args).fetchone()


def _positive_id(value):
    try:
        value = int(value)
        return value if value > 0 else None
    except (TypeError, ValueError):
        return None


def register_user(tg_user):
    with connection(write=True) as con:
        con.execute(
            """INSERT INTO users(telegram_id,username,first_name) VALUES(?,?,?)
            ON CONFLICT(telegram_id) DO UPDATE SET username=excluded.username,
            first_name=excluded.first_name""",
            (tg_user.id, tg_user.username, tg_user.first_name or ""),
        )
        return con.execute(
            "SELECT id FROM users WHERE telegram_id=?", (tg_user.id,)
        ).fetchone()["id"]


def user_id(telegram_id):
    r = _one("SELECT id FROM users WHERE telegram_id=?", (telegram_id,))
    return r["id"] if r else None


def public_albums():
    with connection() as con:
        return con.execute(
            """SELECT * FROM albums WHERE is_active=1 AND is_deleted=0
            ORDER BY id DESC"""
        ).fetchall()


def get_album(album_id):
    album_id = _positive_id(album_id)
    if not album_id:
        return None
    return _one(
        "SELECT * FROM albums WHERE id=? AND is_deleted=0", (album_id,)
    )


def owns_album(tg_id, album_id):
    try:
        tg_id, album_id = int(tg_id), int(album_id)
    except (TypeError, ValueError):
        return False
    return bool(_one(
        """SELECT 1 FROM purchases p JOIN users u ON u.id=p.user_id
        WHERE u.telegram_id=? AND p.album_id=?""",
        (tg_id, album_id),
    ))


def create_order(tg_id, album_id):
    with connection(write=True) as con:
        user_sql = "SELECT id FROM users WHERE telegram_id=?"
        if DATABASE_BACKEND == "postgresql":
            user_sql += " FOR UPDATE"

        user = con.execute(
            user_sql, (int(tg_id),)
        ).fetchone()

        album = con.execute(
            """SELECT price FROM albums
            WHERE id=? AND is_active=1 AND is_deleted=0""",
            (int(album_id),),
        ).fetchone()

        if not user or not album:
            return None

        if con.execute(
            "SELECT 1 FROM purchases WHERE user_id=? AND album_id=?",
            (user["id"], int(album_id)),
        ).fetchone():
            return None

        existing = con.execute(
            """SELECT id FROM orders
            WHERE user_id=? AND album_id=? AND status='pending'
            ORDER BY id DESC LIMIT 1""",
            (user["id"], int(album_id)),
        ).fetchone()

        if existing:
            return existing["id"]

        cur = con.execute(
            """INSERT INTO orders(user_id,album_id,amount)
            VALUES(?,?,?) RETURNING id""",
            (user["id"], int(album_id), album["price"]),
        )

        return cur.fetchone()["id"]


def get_order_for_user(order_id, tg_id):
    return _one(
        """SELECT o.*,a.title album_title FROM orders o
        JOIN users u ON u.id=o.user_id
        JOIN albums a ON a.id=o.album_id
        WHERE o.id=? AND u.telegram_id=?""",
        (int(order_id), int(tg_id)),
    )


def select_order_payment_method(order_id, method_id, tg_id):
    with connection(write=True) as con:
        # Lock the order so payment submission and method selection
        # cannot modify the same order concurrently.
        order_sql = """
            SELECT id FROM orders
            WHERE id=? AND status='pending'
            AND user_id=(SELECT id FROM users WHERE telegram_id=?)
        """

        if DATABASE_BACKEND == "postgresql":
            order_sql += " FOR UPDATE"

        order = con.execute(
            order_sql,
            (int(order_id), int(tg_id)),
        ).fetchone()

        if not order:
            return False

        # A payment screenshot already submitted means the method
        # must no longer be changed.
        pending_payment = con.execute(
            """SELECT 1 FROM payments
            WHERE order_id=? AND status='pending'""",
            (int(order_id),),
        ).fetchone()

        if pending_payment:
            return False

        method = con.execute(
            "SELECT 1 FROM payment_methods WHERE id=? AND is_active=1",
            (int(method_id),),
        ).fetchone()

        if not method:
            return False

        return con.execute(
            """UPDATE orders SET selected_payment_method_id=?
            WHERE id=? AND status='pending'""",
            (int(method_id), int(order_id)),
        ).rowcount == 1


def pending_screenshot_order(tg_id):
    return _one(
        """SELECT o.id order_id,o.selected_payment_method_id method_id
        FROM orders o JOIN users u ON u.id=o.user_id
        WHERE u.telegram_id=? AND o.status='pending'
        AND o.selected_payment_method_id IS NOT NULL
        AND NOT EXISTS(
            SELECT 1 FROM payments p
            WHERE p.order_id=o.id AND p.status='pending'
        )
        ORDER BY o.id DESC LIMIT 1""",
        (int(tg_id),),
    )


def active_payment_methods():
    with connection() as con:
        return con.execute(
            """SELECT * FROM payment_methods
            WHERE is_active=1 ORDER BY id"""
        ).fetchall()


def save_payment(order_id, method_id, file_id, tg_id=None):
    with connection(write=True) as con:
        sql = "SELECT * FROM orders WHERE id=? AND status='pending'"
        args = (int(order_id),)

        if tg_id is not None:
            sql += " AND user_id=(SELECT id FROM users WHERE telegram_id=?)"
            args += (int(tg_id),)

        if DATABASE_BACKEND == "postgresql":
            sql += " FOR UPDATE"

        order = con.execute(sql, args).fetchone()

        method = con.execute(
            "SELECT id FROM payment_methods WHERE id=? AND is_active=1",
            (int(method_id),),
        ).fetchone()

        if not order or not method or not file_id:
            return False

        if (
            order["selected_payment_method_id"] is not None
            and int(order["selected_payment_method_id"]) != int(method_id)
        ):
            return False

        if con.execute(
            "SELECT 1 FROM payments WHERE order_id=? AND status='pending'",
            (int(order_id),),
        ).fetchone():
            return False

        con.execute(
            """INSERT INTO payments
            (order_id,payment_method_id,screenshot_file_id)
            VALUES(?,?,?)""",
            (int(order_id), int(method_id), str(file_id)),
        )

        return True


def pending_payments(limit=20, offset=0):
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    with connection() as con:
        return con.execute(
            """SELECT p.id payment_id,p.screenshot_file_id,p.created_at,
            o.id order_id,o.amount,o.album_id,u.telegram_id,u.first_name,u.username,
            a.title album_title,pm.name method_name
            FROM payments p
            JOIN orders o ON o.id=p.order_id
            JOIN users u ON u.id=o.user_id
            JOIN albums a ON a.id=o.album_id
            JOIN payment_methods pm ON pm.id=p.payment_method_id
            WHERE p.status='pending'
            ORDER BY p.id LIMIT ? OFFSET ?""",
            (limit, offset),
        ).fetchall()


def review_payment(payment_id, admin_tg_id, approve):
    """Atomically review a pending payment and grant access only once."""
    payment_id = _positive_id(payment_id)
    if not payment_id:
        return None

    with connection(write=True) as con:
        admin = con.execute(
            "SELECT id FROM users WHERE telegram_id=?",
            (int(admin_tg_id),),
        ).fetchone()

        if not admin:
            return None

        sql = """
            SELECT p.id,p.status,o.user_id,o.album_id,
            o.id order_id,o.status order_status
            FROM payments p
            JOIN orders o ON o.id=p.order_id
            WHERE p.id=?
        """

        if DATABASE_BACKEND == "postgresql":
            sql += " FOR UPDATE OF p, o"

        p = con.execute(sql, (payment_id,)).fetchone()

        if (
            not p
            or p["status"] != "pending"
            or p["order_status"] != "pending"
        ):
            return None

        status = "approved" if approve else "rejected"

        changed = con.execute(
            """UPDATE payments
            SET status=?,reviewed_by=?,reviewed_at=CURRENT_TIMESTAMP
            WHERE id=? AND status='pending'""",
            (status, admin["id"], payment_id),
        ).rowcount

        if changed != 1:
            return None

        order_changed = con.execute(
            """UPDATE orders SET status=?
            WHERE id=? AND status='pending'""",
            (status, p["order_id"]),
        ).rowcount

        if order_changed != 1:
            raise RuntimeError("Order status changed during payment review")

        if approve:
            con.execute(
                """INSERT INTO purchases
                (user_id,album_id,order_id) VALUES(?,?,?)
                ON CONFLICT DO NOTHING""",
                (p["user_id"], p["album_id"], p["order_id"]),
            )

        user = con.execute(
            "SELECT telegram_id FROM users WHERE id=?",
            (p["user_id"],),
        ).fetchone()

        return {
            "user_id": p["user_id"],
            "album_id": p["album_id"],
            "order_id": p["order_id"],
            "telegram_id": user["telegram_id"],
            "status": status,
        }


def purchased_albums(tg_id):
    with connection() as con:
        return con.execute(
            """SELECT a.* FROM purchases p
            JOIN users u ON u.id=p.user_id
            JOIN albums a ON a.id=p.album_id
            WHERE u.telegram_id=? ORDER BY p.purchased_at DESC""",
            (int(tg_id),),
        ).fetchall()


def album_volumes(album_id):
    with connection() as con:
        return con.execute(
            """SELECT * FROM volumes
            WHERE album_id=? ORDER BY volume_number""",
            (int(album_id),),
        ).fetchall()


def volume_album_id(volume_id):
    r = _one(
        "SELECT album_id FROM volumes WHERE id=?",
        (int(volume_id),),
    )
    return r["album_id"] if r else None


def volume_tracks(volume_id):
    with connection() as con:
        return con.execute(
            """SELECT * FROM tracks
            WHERE volume_id=? ORDER BY track_number""",
            (int(volume_id),),
        ).fetchall()


def get_track(track_id):
    track_id = _positive_id(track_id)
    if not track_id:
        return None
    return _one("SELECT * FROM tracks WHERE id=?", (track_id,))


def add_album(title, artist, price, desc_en="", desc_am=""):
    price = _database_price(price)

    if price is None:
        raise ValueError("Album price must be a valid non-negative number")

    if not title.strip() or not artist.strip():
        raise ValueError("Album title and artist are required")

    with connection(write=True) as con:
        cur = con.execute(
            """INSERT INTO albums
            (title,artist,price,description_en,description_am)
            VALUES(?,?,?,?,?) RETURNING id""",
            (title.strip(), artist.strip(), price, desc_en, desc_am),
        )
        return cur.fetchone()["id"]


def update_album(album_id, **fields):
    allowed = {
        "title", "artist", "price", "description_en",
        "description_am", "cover_file_id",
    }

    fields = {k: v for k, v in fields.items() if k in allowed}

    if not fields:
        return False

    if "price" in fields:
        price = _database_price(fields["price"])

        if price is None:
            return False

        fields["price"] = price

    for key in ("title", "artist"):
        if key in fields:
            fields[key] = str(fields[key]).strip()

            if not fields[key]:
                return False

    sql = ", ".join(f"{k}=?" for k in fields)

    with connection(write=True) as con:
        return con.execute(
            f"""UPDATE albums SET {sql}
            WHERE id=? AND is_deleted=0""",
            (*fields.values(), int(album_id)),
        ).rowcount == 1


def album_list_admin():
    with connection() as con:
        return con.execute(
            """SELECT * FROM albums
            WHERE is_deleted=0 ORDER BY id DESC"""
        ).fetchall()


def set_album_active(album_id, active):
    with connection(write=True) as con:
        return con.execute(
            """UPDATE albums SET is_active=?
            WHERE id=? AND is_deleted=0""",
            (int(bool(active)), int(album_id)),
        ).rowcount == 1


def archive_album(album_id):
    with connection(write=True) as con:
        return con.execute(
            """UPDATE albums SET is_active=0,is_deleted=1
            WHERE id=?""",
            (int(album_id),),
        ).rowcount == 1


def add_volume(album_id, title):
    title = str(title).strip()
    if not title:
        return None
    with connection(write=True) as con:
        if not con.execute(
            "SELECT 1 FROM albums WHERE id=? AND is_deleted=0",
            (int(album_id),),
        ).fetchone():
            return None
        n = con.execute(
            """SELECT COALESCE(MAX(volume_number),0)+1 n
            FROM volumes WHERE album_id=?""",
            (int(album_id),),
        ).fetchone()["n"]
        return con.execute(
            """INSERT INTO volumes(album_id,volume_number,title)
            VALUES(?,?,?) RETURNING id""",
            (int(album_id), n, title),
        ).fetchone()["id"]


def rename_volume(volume_id, new_title):
    new_title = str(new_title).strip()
    if not new_title:
        return False
    with connection(write=True) as con:
        return con.execute(
            "UPDATE volumes SET title=? WHERE id=?",
            (new_title, int(volume_id)),
        ).rowcount == 1


def delete_volume(volume_id):
    """Delete only an empty volume; preserve all tracks."""
    with connection(write=True) as con:
        volume = con.execute(
            "SELECT album_id,volume_number FROM volumes WHERE id=?",
            (int(volume_id),),
        ).fetchone()
        if not volume:
            return False
        if con.execute(
            "SELECT 1 FROM tracks WHERE volume_id=? LIMIT 1",
            (int(volume_id),),
        ).fetchone():
            return False

        album_id = volume["album_id"]
        old_number = volume["volume_number"]
        con.execute("DELETE FROM volumes WHERE id=?", (int(volume_id),))

        later = con.execute(
            """SELECT id,volume_number FROM volumes
            WHERE album_id=? AND volume_number>?
            ORDER BY volume_number ASC""",
            (album_id, old_number),
        ).fetchall()
        for row in later:
            con.execute(
                "UPDATE volumes SET volume_number=? WHERE id=?",
                (row["volume_number"] - 1, row["id"]),
            )
        return True


def add_track(volume_id, title, file_id):
    title = str(title).strip()
    if not title or not file_id:
        return None
    with connection(write=True) as con:
        if not con.execute(
            "SELECT 1 FROM volumes WHERE id=?",
            (int(volume_id),),
        ).fetchone():
            return None
        n = con.execute(
            """SELECT COALESCE(MAX(track_number),0)+1 n
            FROM tracks WHERE volume_id=?""",
            (int(volume_id),),
        ).fetchone()["n"]
        return con.execute(
            """INSERT INTO tracks
            (volume_id,track_number,title,telegram_file_id)
            VALUES(?,?,?,?) RETURNING id""",
            (int(volume_id), n, title, str(file_id)),
        ).fetchone()["id"]


def rename_track(track_id, new_title):
    new_title = str(new_title).strip()
    if not new_title:
        return False
    with connection(write=True) as con:
        return con.execute(
            "UPDATE tracks SET title=? WHERE id=?",
            (new_title, int(track_id)),
        ).rowcount == 1


def delete_track(track_id):
    """Delete a track and close the numbering gap safely."""
    with connection(write=True) as con:
        track = con.execute(
            """SELECT volume_id,track_number
            FROM tracks WHERE id=?""",
            (int(track_id),),
        ).fetchone()
        if not track:
            return False

        volume_id = track["volume_id"]
        old_number = track["track_number"]
        con.execute("DELETE FROM tracks WHERE id=?", (int(track_id),))

        later = con.execute(
            """SELECT id,track_number FROM tracks
            WHERE volume_id=? AND track_number>?
            ORDER BY track_number ASC""",
            (volume_id, old_number),
        ).fetchall()
        for row in later:
            con.execute(
                "UPDATE tracks SET track_number=? WHERE id=?",
                (row["track_number"] - 1, row["id"]),
            )
        return True


def move_track(track_id, new_position):
    """Move a track to a 1-based position and safely renumber its volume."""
    try:
        track_id = int(track_id)
        new_position = int(new_position)
    except (TypeError, ValueError):
        return False
    if track_id <= 0 or new_position <= 0:
        return False

    with connection(write=True) as con:
        track = con.execute(
            """SELECT id,volume_id,track_number
            FROM tracks WHERE id=?""",
            (track_id,),
        ).fetchone()
        if not track:
            return False

        volume_id = track["volume_id"]
        old_position = track["track_number"]
        count = con.execute(
            "SELECT COUNT(*) n FROM tracks WHERE volume_id=?",
            (volume_id,),
        ).fetchone()["n"]
        if new_position > count:
            return False
        if new_position == old_position:
            return True

        temporary_position = count + 1
        con.execute(
            "UPDATE tracks SET track_number=? WHERE id=?",
            (temporary_position, track_id),
        )

        if new_position < old_position:
            rows = con.execute(
                """SELECT id,track_number FROM tracks
                WHERE volume_id=? AND track_number>=? AND track_number<?
                ORDER BY track_number DESC""",
                (volume_id, new_position, old_position),
            ).fetchall()
            for row in rows:
                con.execute(
                    "UPDATE tracks SET track_number=? WHERE id=?",
                    (row["track_number"] + 1, row["id"]),
                )
        else:
            rows = con.execute(
                """SELECT id,track_number FROM tracks
                WHERE volume_id=? AND track_number>? AND track_number<=?
                ORDER BY track_number ASC""",
                (volume_id, old_position, new_position),
            ).fetchall()
            for row in rows:
                con.execute(
                    "UPDATE tracks SET track_number=? WHERE id=?",
                    (row["track_number"] - 1, row["id"]),
                )

        con.execute(
            "UPDATE tracks SET track_number=? WHERE id=?",
            (new_position, track_id),
        )
        return True


def add_payment_method(
    name, account_name, account_number,
    instructions_en="", instructions_am="",
):
    values = [str(name).strip(), str(account_name).strip(),
              str(account_number).strip()]
    if not all(values):
        raise ValueError("Payment method name and account details are required")
    with connection(write=True) as con:
        return con.execute(
            """INSERT INTO payment_methods
            (name,account_name,account_number,instructions_en,instructions_am)
            VALUES(?,?,?,?,?) RETURNING id""",
            (*values, instructions_en, instructions_am),
        ).fetchone()["id"]


def update_payment_method(method_id, **fields):
    allowed = {
        "name", "account_name", "account_number",
        "instructions_en", "instructions_am",
    }
    fields = {k: v for k, v in fields.items() if k in allowed}
    if not fields:
        return False
    for key in ("name", "account_name", "account_number"):
        if key in fields:
            fields[key] = str(fields[key]).strip()
            if not fields[key]:
                return False
    sql = ", ".join(f"{key}=?" for key in fields)
    with connection(write=True) as con:
        return con.execute(
            f"UPDATE payment_methods SET {sql} WHERE id=?",
            (*fields.values(), int(method_id)),
        ).rowcount == 1


def delete_payment_method(method_id):
    """Delete only if no order or payment history refers to this method."""
    with connection(write=True) as con:
        method = con.execute(
            "SELECT id FROM payment_methods WHERE id=?",
            (int(method_id),),
        ).fetchone()
        if not method:
            return False

        referenced = con.execute(
            """SELECT 1 FROM orders
            WHERE selected_payment_method_id=? LIMIT 1""",
            (int(method_id),),
        ).fetchone()
        if not referenced:
            referenced = con.execute(
                """SELECT 1 FROM payments
                WHERE payment_method_id=? LIMIT 1""",
                (int(method_id),),
            ).fetchone()
        if referenced:
            return False

        return con.execute(
            "DELETE FROM payment_methods WHERE id=?",
            (int(method_id),),
        ).rowcount == 1


def set_payment_method_active(method_id, active):
    with connection(write=True) as con:
        return con.execute(
            "UPDATE payment_methods SET is_active=? WHERE id=?",
            (int(bool(active)), int(method_id)),
        ).rowcount == 1


def payment_methods_admin():
    with connection() as con:
        return con.execute(
            "SELECT * FROM payment_methods ORDER BY id DESC"
        ).fetchall()


def user_orders(tg_id, limit=20, offset=0):
    with connection() as con:
        return con.execute(
            """SELECT o.*,a.title album_title,
            (SELECT p.status FROM payments p
             WHERE p.order_id=o.id ORDER BY p.id DESC LIMIT 1) payment_status
            FROM orders o
            JOIN users u ON u.id=o.user_id
            JOIN albums a ON a.id=o.album_id
            WHERE u.telegram_id=?
            ORDER BY o.id DESC LIMIT ? OFFSET ?""",
            (int(tg_id), int(limit), int(offset)),
        ).fetchall()


def reports():
    with connection() as con:
        orders = con.execute(
            """SELECT COUNT(*) n,COALESCE(SUM(amount),0) total
            FROM orders WHERE status='approved'"""
        ).fetchone()
        return {
            "orders": orders["n"],
            "revenue": orders["total"],
            "customers": con.execute(
                "SELECT COUNT(*) n FROM users WHERE telegram_id != ?",
                (ADMIN_ID,),
            ).fetchone()["n"],
            "albums": con.execute(
                "SELECT COUNT(*) n FROM albums WHERE is_deleted=0"
            ).fetchone()["n"],
            "pending": con.execute(
                "SELECT COUNT(*) n FROM payments WHERE status='pending'"
            ).fetchone()["n"],
            "rejected": con.execute(
                "SELECT COUNT(*) n FROM payments WHERE status='rejected'"
            ).fetchone()["n"],
        }


def set_album_cover(album_id, file_id):
    return update_album(album_id, cover_file_id=file_id)


def get_setting(key, default=""):
    r = _one(
        "SELECT setting_value FROM store_settings WHERE setting_key=?",
        (key,),
    )
    return r["setting_value"] if r else default


def set_setting(key, value):
    with connection(write=True) as con:
        con.execute(
            """INSERT INTO store_settings(setting_key,setting_value)
            VALUES(?,?)
            ON CONFLICT(setting_key) DO UPDATE
            SET setting_value=excluded.setting_value""",
            (key, str(value)),
        )


def customer_count():
    return reports()["customers"]
