from __future__ import annotations

from datetime import date

from werkzeug.security import check_password_hash, generate_password_hash


def _parse_price(raw_price: str) -> float:
    try:
        price = float(raw_price)
    except ValueError as exc:
        raise ValueError("价格必须是数字") from exc
    if price < 0:
        raise ValueError("价格不能为负数")
    return price


def _ensure_text(value: str, field_name: str) -> str:
    if not value:
        raise ValueError(f"{field_name}不能为空")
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
    user_id = _ensure_text(user_id.strip(), "用户ID")
    user_name = _ensure_text(user_name.strip(), "用户名")
    password = _ensure_text(password.strip(), "密码")
    if len(password) < 6:
        raise ValueError("密码至少 6 位")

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
            raise ValueError("该用户已注册，请直接登录")

        conn.execute(
            "INSERT INTO user_auth (user_id, password_hash) VALUES (?, ?)",
            (user_id, password_hash),
        )


def authenticate_user(conn, user_id: str, password: str) -> bool:
    user_id = _ensure_text(user_id.strip(), "用户ID")
    password = _ensure_text(password.strip(), "密码")
    row = conn.execute("SELECT password_hash FROM user_auth WHERE user_id = ?", (user_id,)).fetchone()
    if row is None:
        return False
    return check_password_hash(row["password_hash"], password)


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
    item_name = _ensure_text(item_name, "商品名")
    seller_id = _ensure_text(seller_id or "", "卖家ID")
    price_value = _parse_price(price)
    item_id = item_id or _generate_item_id(conn)

    if approval_status not in {"pending", "approved", "rejected"}:
        raise ValueError("非法审核状态")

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
    item_id = _ensure_text(item_id, "商品ID")
    action = _ensure_text(action, "审核动作")
    if action not in {"approve", "reject"}:
        raise ValueError("审核动作必须是 approve 或 reject")

    target_status = "approved" if action == "approve" else "rejected"
    with conn:
        row = conn.execute("SELECT item_id FROM item WHERE item_id = ?", (item_id,)).fetchone()
        if row is None:
            raise ValueError("未找到该商品")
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
    item_id = _ensure_text(item_id, "商品ID")
    price_value = _parse_price(price)
    with conn:
        cur = conn.execute("UPDATE item SET price = ? WHERE item_id = ?", (price_value, item_id))
        if cur.rowcount == 0:
            raise ValueError("未找到该商品")


def delete_unsold_item(conn, item_id: str) -> None:
    item_id = _ensure_text(item_id, "商品ID")
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT status FROM item WHERE item_id = ?", (item_id,)).fetchone()
        if row is None:
            raise ValueError("未找到该商品")
        if int(row["status"]) == 1:
            raise ValueError("已售出商品不能删除")
        conn.execute("DELETE FROM item WHERE item_id = ?", (item_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def purchase_item(conn, item_id: str, buyer_id: str, order_date: str | None = None) -> str:
    item_id = _ensure_text(item_id, "商品ID")
    buyer_id = _ensure_text(buyer_id, "买家ID")
    order_date = order_date or date.today().isoformat()

    conn.execute("BEGIN IMMEDIATE")
    try:
        item = conn.execute(
            "SELECT status, approval_status FROM item WHERE item_id = ?",
            (item_id,),
        ).fetchone()
        if item is None:
            raise ValueError("未找到该商品")
        if int(item["status"]) == 1:
            raise ValueError("该商品已售出，不能再次购买")
        if item["approval_status"] != "approved":
            raise ValueError("该商品尚未审核通过，不能购买")

        buyer = conn.execute('SELECT user_id FROM "user" WHERE user_id = ?', (buyer_id,)).fetchone()
        if buyer is None:
            raise ValueError("未找到该买家")

        if conn.execute("SELECT 1 FROM orders WHERE item_id = ?", (item_id,)).fetchone() is not None:
            raise ValueError("该商品已经存在订单")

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
    order_id = _ensure_text(order_id, "订单ID")
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT item_id FROM orders WHERE order_id = ?", (order_id,)).fetchone()
        if row is None:
            raise ValueError("未找到该订单")
        item_id = row["item_id"]
        conn.execute("DELETE FROM orders WHERE order_id = ?", (order_id,))
        if item_id:
            conn.execute("UPDATE item SET status = 0 WHERE item_id = ?", (item_id,))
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
    item_id = _ensure_text(item_id, "商品ID")
    seller_id = _ensure_text(seller_id, "卖家ID")
    price_value = _parse_price(price)

    with conn:
        row = conn.execute("SELECT seller_id FROM item WHERE item_id = ?", (item_id,)).fetchone()
        if row is None:
            raise ValueError("未找到该商品")
        if row["seller_id"] != seller_id:
            raise ValueError("只能修改自己发布的商品")
        cur = conn.execute("UPDATE item SET price = ? WHERE item_id = ?", (price_value, item_id))
        if cur.rowcount == 0:
            raise ValueError("未找到该商品")


def delete_unsold_item_by_seller(conn, item_id: str, seller_id: str) -> None:
    item_id = _ensure_text(item_id, "商品ID")
    seller_id = _ensure_text(seller_id, "卖家ID")
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT status, seller_id FROM item WHERE item_id = ?", (item_id,)).fetchone()
        if row is None:
            raise ValueError("未找到该商品")
        if row["seller_id"] != seller_id:
            raise ValueError("只能删除自己发布的商品")
        if int(row["status"]) == 1:
            raise ValueError("已售出商品不能删除")
        conn.execute("DELETE FROM item WHERE item_id = ?", (item_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
