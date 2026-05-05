from __future__ import annotations

from datetime import date

from werkzeug.security import check_password_hash, generate_password_hash


def _parse_price(raw_price: str) -> float:
    try:
        price = float(raw_price)
    except ValueError as exc:
        raise ValueError("price must be a number") from exc
    if price < 0:
        raise ValueError("price cannot be negative")
    return price


def _ensure_text(value: str, field_name: str) -> str:
    if not value:
        raise ValueError(f"{field_name} cannot be empty")
    return value


def _generate_item_id(conn) -> str:
    row = conn.execute(
        "SELECT COALESCE(MAX(CAST(SUBSTR(item_id, 2) AS INTEGER)), 0) + 1 AS next_id FROM item WHERE item_id LIKE 'i%'"
    ).fetchone()
    return f"i{int(row['next_id']):03d}"


def _generate_order_id(conn) -> str:
    row = conn.execute(
        "SELECT COALESCE(MAX(CAST(order_id AS INTEGER)), 0) + 1 AS next_id FROM orders WHERE order_id GLOB '[0-9]*'"
    ).fetchone()
    return f"{int(row['next_id']):04d}"


def register_user(conn, user_id: str, user_name: str, phone: str | None, password: str) -> None:
    user_id = _ensure_text(user_id.strip(), "user id")
    user_name = _ensure_text(user_name.strip(), "user name")
    password = _ensure_text(password.strip(), "password")
    if len(password) < 6:
        raise ValueError("password must contain at least 6 characters")

    phone_clean = phone.strip() if phone else None
    password_hash = generate_password_hash(password)

    with conn:
        existing_user = conn.execute('SELECT user_id FROM "user" WHERE user_id = ?', (user_id,)).fetchone()
        if existing_user is None:
            conn.execute(
                'INSERT INTO "user" (user_id, user_name, phone) VALUES (?, ?, ?)',
                (user_id, user_name, phone_clean),
            )
        else:
            conn.execute(
                'UPDATE "user" SET user_name = COALESCE(NULLIF(?, \'\'), user_name), phone = COALESCE(?, phone) WHERE user_id = ?',
                (user_name, phone_clean, user_id),
            )

        existing_auth = conn.execute("SELECT user_id FROM user_auth WHERE user_id = ?", (user_id,)).fetchone()
        if existing_auth is not None:
            raise ValueError("user already registered")

        conn.execute(
            "INSERT INTO user_auth (user_id, password_hash) VALUES (?, ?)",
            (user_id, password_hash),
        )


def authenticate_user(conn, user_id: str, password: str) -> bool:
    user_id = _ensure_text(user_id.strip(), "user id")
    password = _ensure_text(password.strip(), "password")
    row = conn.execute("SELECT password_hash FROM user_auth WHERE user_id = ?", (user_id,)).fetchone()
    if row is None:
        return False
    return check_password_hash(row["password_hash"], password)


def update_user_profile(conn, user_id: str, user_name: str, phone: str | None, is_admin: int | None = None) -> None:
    user_id = _ensure_text(user_id.strip(), "user id")
    user_name = _ensure_text(user_name.strip(), "user name")
    phone_clean = phone.strip() if phone else None
    is_admin_value = None if is_admin is None else (1 if int(is_admin) == 1 else 0)

    with conn:
        if is_admin_value is None:
            cur = conn.execute(
                'UPDATE "user" SET user_name = ?, phone = ? WHERE user_id = ?',
                (user_name, phone_clean, user_id),
            )
        else:
            cur = conn.execute(
                'UPDATE "user" SET user_name = ?, phone = ?, is_admin = ? WHERE user_id = ?',
                (user_name, phone_clean, is_admin_value, user_id),
            )
        if cur.rowcount == 0:
            raise ValueError("user not found")


def create_item(
    conn,
    item_id: str | None,
    item_name: str,
    category: str | None,
    price: str,
    seller_id: str | None,
    seller_description: str | None = None,
    image_path: str | None = None,
    approval_status: str = "approved",
) -> str:
    item_name = _ensure_text(item_name, "item name")
    seller_id = _ensure_text(seller_id or "", "seller id")
    price_value = _parse_price(price)
    item_id = item_id or _generate_item_id(conn)

    if approval_status not in {"pending", "approved", "rejected"}:
        raise ValueError("invalid approval status")

    with conn:
        conn.execute(
            """
            INSERT INTO item (
                item_id, item_name, category, price, status, seller_id, approval_status,
                seller_description, image_path, submitted_at, approved_at
            )
            VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, CURRENT_TIMESTAMP,
                CASE WHEN ? = 'approved' THEN CURRENT_TIMESTAMP ELSE NULL END
            )
            """,
            (
                item_id,
                item_name,
                category,
                price_value,
                seller_id,
                approval_status,
                seller_description,
                image_path,
                approval_status,
            ),
        )
    return item_id


def submit_item_for_review(
    conn,
    item_name: str,
    category: str | None,
    price: str,
    seller_id: str,
    seller_description: str | None,
    image_path: str | None,
) -> str:
    return create_item(
        conn=conn,
        item_id=None,
        item_name=item_name,
        category=category,
        price=price,
        seller_id=seller_id,
        seller_description=seller_description,
        image_path=image_path,
        approval_status="pending",
    )


def review_item_submission(conn, item_id: str, action: str, comment: str | None = None) -> None:
    item_id = _ensure_text(item_id, "item id")
    action = _ensure_text(action, "review action")
    if action not in {"approve", "reject"}:
        raise ValueError("review action must be approve or reject")

    target_status = "approved" if action == "approve" else "rejected"
    with conn:
        row = conn.execute("SELECT item_id FROM item WHERE item_id = ?", (item_id,)).fetchone()
        if row is None:
            raise ValueError("item not found")
        conn.execute(
            """
            UPDATE item
            SET approval_status = ?,
                approved_at = CURRENT_TIMESTAMP,
                audit_comment = ?
            WHERE item_id = ?
            """,
            (target_status, comment.strip() if comment else None, item_id),
        )


def update_item_price(conn, item_id: str, price: str) -> None:
    item_id = _ensure_text(item_id, "item id")
    price_value = _parse_price(price)
    with conn:
        cur = conn.execute("UPDATE item SET price = ? WHERE item_id = ?", (price_value, item_id))
        if cur.rowcount == 0:
            raise ValueError("item not found")


def update_item_details(
    conn,
    item_id: str,
    item_name: str,
    category: str | None,
    price: str,
    seller_id: str,
    seller_description: str | None,
    image_path: str | None,
    approval_status: str,
) -> None:
    item_id = _ensure_text(item_id.strip(), "item id")
    item_name = _ensure_text(item_name.strip(), "item name")
    seller_id = _ensure_text(seller_id.strip(), "seller id")
    price_value = _parse_price(price)
    if approval_status not in {"pending", "approved", "rejected"}:
        raise ValueError("invalid approval status")

    with conn:
        cur = conn.execute(
            """
            UPDATE item
            SET
                item_name = ?,
                category = ?,
                price = ?,
                seller_id = ?,
                seller_description = ?,
                image_path = ?,
                approval_status = ?
            WHERE item_id = ?
            """,
            (
                item_name,
                category,
                price_value,
                seller_id,
                seller_description,
                image_path,
                approval_status,
                item_id,
            ),
        )
        if cur.rowcount == 0:
            raise ValueError("item not found")


def delete_unsold_item(conn, item_id: str) -> None:
    item_id = _ensure_text(item_id, "item id")
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT status FROM item WHERE item_id = ?", (item_id,)).fetchone()
        if row is None:
            raise ValueError("item not found")
        if int(row["status"]) == 1:
            raise ValueError("sold item cannot be deleted")
        conn.execute("DELETE FROM item WHERE item_id = ?", (item_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def purchase_item(conn, item_id: str, buyer_id: str, order_date: str | None = None) -> str:
    item_id = _ensure_text(item_id, "item id")
    buyer_id = _ensure_text(buyer_id, "buyer id")
    order_date = order_date or date.today().isoformat()

    conn.execute("BEGIN IMMEDIATE")
    try:
        item = conn.execute(
            "SELECT status, approval_status FROM item WHERE item_id = ?",
            (item_id,),
        ).fetchone()
        if item is None:
            raise ValueError("item not found")
        if int(item["status"]) == 1:
            raise ValueError("item already sold")
        if item["approval_status"] != "approved":
            raise ValueError("item is not approved")

        buyer = conn.execute('SELECT user_id FROM "user" WHERE user_id = ?', (buyer_id,)).fetchone()
        if buyer is None:
            raise ValueError("buyer not found")

        if conn.execute("SELECT 1 FROM orders WHERE item_id = ?", (item_id,)).fetchone() is not None:
            raise ValueError("order for this item already exists")

        order_id = _generate_order_id(conn)
        conn.execute(
            "INSERT INTO orders (order_id, item_id, buyer_id, order_date) VALUES (?, ?, ?, ?)",
            (order_id, item_id, buyer_id, order_date),
        )
        conn.execute("UPDATE item SET status = 1 WHERE item_id = ?", (item_id,))
        conn.commit()
        return order_id
    except Exception:
        conn.rollback()
        raise


def restore_order(conn, order_id: str) -> None:
    order_id = _ensure_text(order_id, "order id")
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT item_id FROM orders WHERE order_id = ?", (order_id,)).fetchone()
        if row is None:
            raise ValueError("order not found")
        item_id = row["item_id"]
        conn.execute("DELETE FROM orders WHERE order_id = ?", (order_id,))
        if item_id:
            conn.execute("UPDATE item SET status = 0 WHERE item_id = ?", (item_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def update_order(
    conn,
    order_id: str,
    buyer_id: str,
    order_date: str | None = None,
    item_id: str | None = None,
) -> None:
    order_id = _ensure_text(order_id.strip(), "order id")
    buyer_id = _ensure_text(buyer_id.strip(), "buyer id")
    final_item_id_input = item_id.strip() if item_id and item_id.strip() else None

    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(
            "SELECT order_id, item_id, order_date FROM orders WHERE order_id = ?",
            (order_id,),
        ).fetchone()
        if row is None:
            raise ValueError("order not found")

        buyer = conn.execute('SELECT user_id FROM "user" WHERE user_id = ?', (buyer_id,)).fetchone()
        if buyer is None:
            raise ValueError("buyer not found")

        final_order_date = order_date.strip() if order_date and order_date.strip() else row["order_date"]
        current_item_id = row["item_id"]
        final_item_id = final_item_id_input if final_item_id_input is not None else current_item_id

        if final_item_id is not None:
            item_row = conn.execute(
                "SELECT status, approval_status FROM item WHERE item_id = ?",
                (final_item_id,),
            ).fetchone()
            if item_row is None:
                raise ValueError("item not found")
            if final_item_id != current_item_id:
                if conn.execute(
                    "SELECT 1 FROM orders WHERE item_id = ? AND order_id <> ?",
                    (final_item_id, order_id),
                ).fetchone():
                    raise ValueError("order for this item already exists")
                if item_row["approval_status"] != "approved":
                    raise ValueError("new item is not approved")

        cur = conn.execute(
            "UPDATE orders SET item_id = ?, buyer_id = ?, order_date = ? WHERE order_id = ?",
            (final_item_id, buyer_id, final_order_date, order_id),
        )
        if cur.rowcount == 0:
            raise ValueError("order not found")

        if final_item_id != current_item_id:
            if current_item_id:
                conn.execute("UPDATE item SET status = 0 WHERE item_id = ?", (current_item_id,))
            if final_item_id:
                conn.execute("UPDATE item SET status = 1 WHERE item_id = ?", (final_item_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def create_item_by_seller(
    conn,
    item_name: str,
    category: str | None,
    price: str,
    seller_id: str,
    seller_description: str | None,
    image_path: str | None,
) -> str:
    return submit_item_for_review(
        conn=conn,
        item_name=item_name,
        category=category,
        price=price,
        seller_id=seller_id,
        seller_description=seller_description,
        image_path=image_path,
    )


def update_item_price_by_seller(conn, item_id: str, price: str, seller_id: str) -> None:
    item_id = _ensure_text(item_id, "item id")
    seller_id = _ensure_text(seller_id, "seller id")
    price_value = _parse_price(price)

    with conn:
        row = conn.execute("SELECT seller_id FROM item WHERE item_id = ?", (item_id,)).fetchone()
        if row is None:
            raise ValueError("item not found")
        if row["seller_id"] != seller_id:
            raise ValueError("you can only edit your own items")
        cur = conn.execute("UPDATE item SET price = ? WHERE item_id = ?", (price_value, item_id))
        if cur.rowcount == 0:
            raise ValueError("item not found")


def update_item_details_by_seller(
    conn,
    item_id: str,
    seller_id: str,
    item_name: str,
    category: str | None,
    price: str,
    seller_description: str | None,
    image_path: str | None,
) -> None:
    item_id = _ensure_text(item_id.strip(), "item id")
    seller_id = _ensure_text(seller_id.strip(), "seller id")
    item_name = _ensure_text(item_name.strip(), "item name")
    price_value = _parse_price(price)

    with conn:
        row = conn.execute(
            "SELECT seller_id, status, image_path FROM item WHERE item_id = ?",
            (item_id,),
        ).fetchone()
        if row is None:
            raise ValueError("item not found")
        if row["seller_id"] != seller_id:
            raise ValueError("you can only edit your own items")
        if int(row["status"]) == 1:
            raise ValueError("sold item cannot be edited")

        final_image_path = image_path if image_path is not None else row["image_path"]
        cur = conn.execute(
            """
            UPDATE item
            SET
                item_name = ?,
                category = ?,
                price = ?,
                seller_description = ?,
                image_path = ?
            WHERE item_id = ?
            """,
            (
                item_name,
                category,
                price_value,
                seller_description,
                final_image_path,
                item_id,
            ),
        )
        if cur.rowcount == 0:
            raise ValueError("item not found")


def delete_unsold_item_by_seller(conn, item_id: str, seller_id: str) -> None:
    item_id = _ensure_text(item_id, "item id")
    seller_id = _ensure_text(seller_id, "seller id")
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT status, seller_id FROM item WHERE item_id = ?", (item_id,)).fetchone()
        if row is None:
            raise ValueError("item not found")
        if row["seller_id"] != seller_id:
            raise ValueError("you can only delete your own items")
        if int(row["status"]) == 1:
            raise ValueError("sold item cannot be deleted")
        conn.execute("DELETE FROM item WHERE item_id = ?", (item_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
