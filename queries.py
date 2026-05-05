from __future__ import annotations

from db import fetch_all, fetch_one


def _title_payload(title: str, columns: list[tuple[str, str]], rows):
    return {"title": title, "columns": columns, "rows": rows}


def get_dashboard_payload(conn):
    return {
        "total_items": fetch_one(conn, "SELECT COUNT(*) AS value FROM item")["value"],
        "sold_items": fetch_one(conn, "SELECT COUNT(*) AS value FROM item WHERE status = 1")["value"],
        "unsold_items": fetch_one(conn, "SELECT COUNT(*) AS value FROM item WHERE status = 0")["value"],
        "pending_items": fetch_one(conn, "SELECT COUNT(*) AS value FROM item WHERE approval_status = 'pending'")["value"],
        "users": fetch_one(conn, 'SELECT COUNT(*) AS value FROM "user"')["value"],
        "orders": fetch_one(conn, "SELECT COUNT(*) AS value FROM orders")["value"],
    }


def get_item_query_payload(
    conn,
    query_key: str,
    min_price: str | None = None,
    max_price: str | None = None,
    category: str | None = None,
    seller_id: str | None = None,
):
    base_sql = """
        SELECT
            item_id,
            COALESCE(NULLIF(item_name, ''), '未命名商品') AS item_name,
            COALESCE(NULLIF(category, ''), '未分类') AS category,
            price,
            CASE status WHEN 0 THEN '未售出' ELSE '已售出' END AS status_label,
            CASE approval_status
                WHEN 'pending' THEN '待审核'
                WHEN 'approved' THEN '已通过'
                ELSE '已驳回'
            END AS approval_label,
            COALESCE(NULLIF(seller_id, ''), '未录入') AS seller_id
        FROM item
    """
    where_clauses: list[str] = []
    params: list[object] = []
    title = "全部商品"

    if query_key == "unsold":
        title = "未售出商品"
        where_clauses.append("status = 0")
    elif query_key == "sold":
        title = "已售出商品"
        where_clauses.append("status = 1")
    elif query_key == "price_gt_30":
        title = "价格大于 30"
        where_clauses.append("price > 30")
    elif query_key == "pending":
        title = "待审核商品"
        where_clauses.append("approval_status = 'pending'")
    elif query_key == "price_custom":
        title = "按价格区间查询"
        if min_price:
            try:
                min_value = float(min_price)
            except ValueError as exc:
                raise ValueError("最低价格必须是数字") from exc
            where_clauses.append("price >= ?")
            params.append(min_value)
            title += f" (>= {min_value:g})"
        if max_price:
            try:
                max_value = float(max_price)
            except ValueError as exc:
                raise ValueError("最高价格必须是数字") from exc
            where_clauses.append("price <= ?")
            params.append(max_value)
            title += f" (<= {max_value:g})"
        if min_price and max_price and float(min_price) > float(max_price):
            raise ValueError("最低价格不能大于最高价格")
    elif query_key == "category_custom":
        title = "按分类查询"
        if category:
            where_clauses.append("category = ?")
            params.append(category)
            title += f" ({category})"
    elif query_key == "seller_custom":
        title = "按卖家查询"
        if seller_id:
            where_clauses.append("seller_id = ?")
            params.append(seller_id)
            title += f" ({seller_id})"

    sql = base_sql
    if where_clauses:
        sql += " WHERE " + " AND ".join(where_clauses)
    if query_key == "pending":
        sql += " ORDER BY submitted_at DESC, item_id DESC"
    elif query_key in {"price_gt_30", "price_custom"}:
        sql += " ORDER BY price DESC, item_id"
    else:
        sql += " ORDER BY item_id"

    rows = fetch_all(conn, sql, tuple(params))
    columns = [
        ("item_id", "商品ID"),
        ("item_name", "商品名"),
        ("category", "分类"),
        ("price", "价格"),
        ("status_label", "销售状态"),
        ("approval_label", "审核状态"),
        ("seller_id", "卖家ID"),
    ]
    return _title_payload(title, columns, rows)


def get_item_filter_options(conn):
    category_rows = fetch_all(
        conn,
        """
        SELECT DISTINCT category
        FROM item
        WHERE category IS NOT NULL AND category <> ''
        ORDER BY category
        """,
    )
    seller_rows = fetch_all(
        conn,
        """
        SELECT user_id, COALESCE(NULLIF(user_name, ''), user_id) AS user_name
        FROM "user"
        ORDER BY user_id
        """,
    )
    return {
        "categories": [row["category"] for row in category_rows],
        "sellers": [{"user_id": row["user_id"], "user_name": row["user_name"]} for row in seller_rows],
    }


def get_order_query_payload(conn, query_key: str):
    query_map = {
        "all": (
            "订单列表",
            """
            SELECT
                o.order_id,
                COALESCE(NULLIF(o.item_id, ''), '未录入') AS item_id,
                COALESCE(NULLIF(i.item_name, ''), '未命名商品') AS item_name,
                COALESCE(NULLIF(o.buyer_id, ''), '未录入') AS buyer_id,
                COALESCE(NULLIF(b.user_name, ''), '未录入') AS buyer_name,
                COALESCE(NULLIF(i.seller_id, ''), '未录入') AS seller_id,
                COALESCE(NULLIF(s.user_name, ''), '未录入') AS seller_name,
                o.order_date
            FROM orders o
            LEFT JOIN item i ON i.item_id = o.item_id
            LEFT JOIN "user" b ON b.user_id = o.buyer_id
            LEFT JOIN "user" s ON s.user_id = i.seller_id
            ORDER BY o.order_id
            """,
            [
                ("order_id", "订单ID"),
                ("item_id", "商品ID"),
                ("item_name", "商品名"),
                ("buyer_id", "买家ID"),
                ("buyer_name", "买家"),
                ("seller_id", "卖家ID"),
                ("seller_name", "卖家"),
                ("order_date", "日期"),
            ],
        ),
        "sold_buyer": (
            "已售商品及买家",
            """
            SELECT
                i.item_id,
                COALESCE(NULLIF(i.item_name, ''), '未命名商品') AS item_name,
                COALESCE(NULLIF(o.buyer_id, ''), '未录入') AS buyer_id,
                COALESCE(NULLIF(u.user_name, ''), '未录入') AS buyer_name
            FROM item i
            LEFT JOIN orders o ON o.item_id = i.item_id
            LEFT JOIN "user" u ON u.user_id = o.buyer_id
            WHERE i.status = 1
            ORDER BY i.item_id
            """,
            [
                ("item_id", "商品ID"),
                ("item_name", "商品名"),
                ("buyer_id", "买家ID"),
                ("buyer_name", "买家姓名"),
            ],
        ),
        "order_detail": (
            "每个订单详情",
            """
            SELECT
                o.order_id,
                COALESCE(NULLIF(i.item_name, ''), '未命名商品') AS item_name,
                COALESCE(NULLIF(u.user_name, ''), '未录入') AS buyer_name,
                o.order_date
            FROM orders o
            LEFT JOIN item i ON i.item_id = o.item_id
            LEFT JOIN "user" u ON u.user_id = o.buyer_id
            ORDER BY o.order_id
            """,
            [
                ("order_id", "订单ID"),
                ("item_name", "商品名"),
                ("buyer_name", "买家姓名"),
                ("order_date", "日期"),
            ],
        ),
        "u001_check": (
            "u001 商品购买情况",
            """
            SELECT
                i.item_id,
                COALESCE(NULLIF(i.item_name, ''), '未命名商品') AS item_name,
                CASE WHEN o.item_id IS NULL THEN '未购买' ELSE '已购买' END AS purchase_status,
                COALESCE(NULLIF(o.buyer_id, ''), '未录入') AS buyer_id,
                COALESCE(NULLIF(u.user_name, ''), '未录入') AS buyer_name
            FROM item i
            LEFT JOIN orders o ON o.item_id = i.item_id
            LEFT JOIN "user" u ON u.user_id = o.buyer_id
            WHERE i.seller_id = 'u001'
            ORDER BY i.item_id
            """,
            [
                ("item_id", "商品ID"),
                ("item_name", "商品名"),
                ("purchase_status", "购买状态"),
                ("buyer_id", "买家ID"),
                ("buyer_name", "买家姓名"),
            ],
        ),
    }

    title, sql, columns = query_map.get(query_key, query_map["all"])
    rows = fetch_all(conn, sql)
    return _title_payload(title, columns, rows)


def get_order_management_rows(conn):
    return fetch_all(
        conn,
        """
        SELECT
            o.order_id,
            o.order_date,
            COALESCE(NULLIF(o.item_id, ''), '未录入') AS item_id,
            COALESCE(NULLIF(i.item_name, ''), '未命名商品') AS item_name,
            COALESCE(NULLIF(o.buyer_id, ''), '未录入') AS buyer_id,
            COALESCE(NULLIF(b.user_name, ''), '未录入') AS buyer_name,
            COALESCE(NULLIF(i.seller_id, ''), '未录入') AS seller_id,
            COALESCE(NULLIF(s.user_name, ''), '未录入') AS seller_name
        FROM orders o
        LEFT JOIN item i ON i.item_id = o.item_id
        LEFT JOIN "user" b ON b.user_id = o.buyer_id
        LEFT JOIN "user" s ON s.user_id = i.seller_id
        ORDER BY o.order_date DESC, o.order_id DESC
        """,
    )


def get_user_list_payload(conn):
    rows = fetch_all(
        conn,
        """
        SELECT
            user_id,
            COALESCE(NULLIF(user_name, ''), '未录入') AS user_name,
            COALESCE(NULLIF(phone, ''), '未填写') AS phone,
            CASE WHEN COALESCE(is_admin, 0) = 1 THEN 'admin' ELSE 'user' END AS role_label
        FROM "user"
        ORDER BY user_id
        """,
    )
    return _title_payload(
        "用户列表",
        [("user_id", "用户ID"), ("user_name", "用户名"), ("phone", "电话"), ("role_label", "角色")],
        rows,
    )


def get_top_publisher_payload(conn):
    return fetch_one(
        conn,
        """
        SELECT
            u.user_id,
            COALESCE(NULLIF(u.user_name, ''), '未录入') AS user_name,
            COUNT(i.item_id) AS item_count
        FROM "user" u
        LEFT JOIN item i ON i.seller_id = u.user_id
        GROUP BY u.user_id
        ORDER BY item_count DESC, u.user_id
        LIMIT 1
        """,
    )


def get_analytics_payload(conn):
    total_items = fetch_one(conn, "SELECT COUNT(*) AS value FROM item")["value"]
    avg_price = fetch_one(conn, "SELECT ROUND(AVG(price), 2) AS value FROM item")["value"]
    category_rows = fetch_all(
        conn,
        """
        SELECT
            COALESCE(NULLIF(category, ''), '未分类') AS category,
            COUNT(*) AS item_count
        FROM item
        GROUP BY COALESCE(NULLIF(category, ''), '未分类')
        ORDER BY item_count DESC, category
        """,
    )
    top = get_top_publisher_payload(conn)
    sold_view = fetch_all(
        conn,
        """
        SELECT
            item_id,
            COALESCE(NULLIF(item_name, ''), '未录入') AS item_name,
            COALESCE(NULLIF(buyer_id, ''), '未录入') AS buyer_id
        FROM sold_items_view
        ORDER BY item_id
        """,
    )
    unsold_view = fetch_all(
        conn,
        """
        SELECT
            item_id,
            COALESCE(NULLIF(item_name, ''), '未录入') AS item_name,
            COALESCE(NULLIF(category, ''), '未分类') AS category,
            price,
            COALESCE(NULLIF(seller_id, ''), '未录入') AS seller_id,
            CASE approval_status
                WHEN 'pending' THEN '待审核'
                WHEN 'approved' THEN '已通过'
                ELSE '已驳回'
            END AS approval_label
        FROM unsold_items_view
        ORDER BY item_id
        """,
    )

    return {
        "total_items": total_items,
        "avg_price": avg_price,
        "category_rows": category_rows,
        "top": top,
        "sold_view": _title_payload(
            "已售商品视图",
            [("item_id", "商品ID"), ("item_name", "商品名"), ("buyer_id", "买家ID")],
            sold_view,
        ),
        "unsold_view": _title_payload(
            "未售商品视图",
            [
                ("item_id", "商品ID"),
                ("item_name", "商品名"),
                ("category", "分类"),
                ("price", "价格"),
                ("seller_id", "卖家ID"),
                ("approval_label", "审核状态"),
            ],
            unsold_view,
        ),
    }


def get_portal_user(conn, user_id: str):
    return fetch_one(
        conn,
        """
        SELECT
            user_id,
            COALESCE(NULLIF(user_name, ''), user_id) AS user_name,
            COALESCE(NULLIF(phone, ''), '未填写') AS phone,
            COALESCE(is_admin, 0) AS is_admin
        FROM "user"
        WHERE user_id = ?
        """,
        (user_id,),
    )


def get_portal_recommend_payload(conn):
    latest = fetch_all(
        conn,
        """
        SELECT
            i.item_id,
            COALESCE(NULLIF(i.item_name, ''), '未命名商品') AS item_name,
            COALESCE(NULLIF(i.category, ''), '未分类') AS category,
            i.price,
            COALESCE(NULLIF(u.user_name, ''), i.seller_id, '匿名卖家') AS seller_name,
            i.image_path
        FROM item i
        LEFT JOIN "user" u ON u.user_id = i.seller_id
        WHERE i.status = 0 AND i.approval_status = 'approved'
        ORDER BY i.item_id DESC
        LIMIT 12
        """,
    )
    tags = fetch_all(
        conn,
        """
        SELECT
            COALESCE(NULLIF(category, ''), '未分类') AS category,
            COUNT(*) AS count
        FROM item
        WHERE status = 0 AND approval_status = 'approved'
        GROUP BY COALESCE(NULLIF(category, ''), '未分类')
        ORDER BY count DESC, category
        LIMIT 8
        """,
    )
    return {"latest_items": latest, "hot_tags": tags}


def get_portal_buyer_feed_payload(conn):
    return fetch_all(
        conn,
        """
        SELECT
            i.item_id,
            COALESCE(NULLIF(i.item_name, ''), '未命名商品') AS item_name,
            COALESCE(NULLIF(i.category, ''), '未分类') AS category,
            i.price,
            COALESCE(NULLIF(u.user_name, ''), i.seller_id, '匿名卖家') AS seller_name,
            COALESCE(NULLIF(i.seller_id, ''), '未知') AS seller_id,
            COALESCE(NULLIF(i.seller_description, ''), '卖家暂无描述') AS seller_description,
            i.image_path
        FROM item i
        LEFT JOIN "user" u ON u.user_id = i.seller_id
        WHERE i.status = 0 AND i.approval_status = 'approved'
        ORDER BY i.price DESC, i.item_id DESC
        """,
    )


def get_portal_buyer_orders_payload(conn, buyer_id: str):
    return fetch_all(
        conn,
        """
        SELECT
            o.order_id,
            o.order_date,
            COALESCE(NULLIF(i.item_name, ''), '未命名商品') AS item_name,
            COALESCE(NULLIF(i.category, ''), '未分类') AS category,
            i.price,
            COALESCE(NULLIF(s.user_name, ''), i.seller_id, '匿名卖家') AS seller_name
        FROM orders o
        LEFT JOIN item i ON i.item_id = o.item_id
        LEFT JOIN "user" s ON s.user_id = i.seller_id
        WHERE o.buyer_id = ?
        ORDER BY o.order_date DESC, o.order_id DESC
        """,
        (buyer_id,),
    )


def get_portal_seller_payload(conn, seller_id: str):
    listed_items = fetch_all(
        conn,
        """
        SELECT
            i.item_id,
            COALESCE(NULLIF(i.item_name, ''), '未命名商品') AS item_name,
            COALESCE(NULLIF(i.category, ''), '未分类') AS category,
            i.price,
            i.status,
            i.image_path,
            CASE WHEN i.status = 0 THEN '在售' ELSE '已售' END AS status_label,
            CASE i.approval_status
                WHEN 'pending' THEN '待审核'
                WHEN 'approved' THEN '已通过'
                ELSE '已驳回'
            END AS approval_label,
            COALESCE(NULLIF(i.audit_comment, ''), '-') AS audit_comment,
            COALESCE(NULLIF(b.user_name, ''), o.buyer_id, '-') AS buyer_name,
            COALESCE(NULLIF(o.order_date, ''), '-') AS order_date
        FROM item i
        LEFT JOIN orders o ON o.item_id = i.item_id
        LEFT JOIN "user" b ON b.user_id = o.buyer_id
        WHERE i.seller_id = ?
        ORDER BY i.item_id DESC
        """,
        (seller_id,),
    )
    summary = fetch_one(
        conn,
        """
        SELECT
            COUNT(*) AS total_items,
            SUM(CASE WHEN status = 0 AND approval_status = 'approved' THEN 1 ELSE 0 END) AS on_sale_items,
            SUM(CASE WHEN status = 1 THEN 1 ELSE 0 END) AS sold_items,
            SUM(CASE WHEN approval_status = 'pending' THEN 1 ELSE 0 END) AS pending_items,
            ROUND(COALESCE(SUM(CASE WHEN status = 1 THEN price ELSE 0 END), 0), 2) AS sold_amount
        FROM item
        WHERE seller_id = ?
        """,
        (seller_id,),
    )
    return {"listed_items": listed_items, "summary": summary}


def get_item_detail_payload(conn, item_id: str):
    return fetch_one(
        conn,
        """
        SELECT
            i.item_id,
            COALESCE(NULLIF(i.item_name, ''), '未命名商品') AS item_name,
            COALESCE(NULLIF(i.category, ''), '未分类') AS category,
            i.price,
            i.status,
            i.approval_status,
            COALESCE(NULLIF(i.seller_description, ''), '卖家暂无描述') AS seller_description,
            i.image_path,
            COALESCE(NULLIF(s.user_name, ''), i.seller_id, '匿名卖家') AS seller_name,
            COALESCE(NULLIF(i.seller_id, ''), '未知') AS seller_id,
            COALESCE(NULLIF(o.order_date, ''), '-') AS order_date,
            COALESCE(NULLIF(b.user_name, ''), o.buyer_id, '-') AS buyer_name
        FROM item i
        LEFT JOIN "user" s ON s.user_id = i.seller_id
        LEFT JOIN orders o ON o.item_id = i.item_id
        LEFT JOIN "user" b ON b.user_id = o.buyer_id
        WHERE i.item_id = ?
        """,
        (item_id,),
    )


def get_pending_audit_rows(conn):
    return fetch_all(
        conn,
        """
        SELECT
            i.item_id,
            COALESCE(NULLIF(i.item_name, ''), '未命名商品') AS item_name,
            COALESCE(NULLIF(i.category, ''), '未分类') AS category,
            i.price,
            COALESCE(NULLIF(i.seller_description, ''), '无描述') AS seller_description,
            COALESCE(NULLIF(u.user_name, ''), i.seller_id, '匿名卖家') AS seller_name,
            i.seller_id,
            i.image_path,
            i.submitted_at
        FROM item i
        LEFT JOIN "user" u ON u.user_id = i.seller_id
        WHERE i.approval_status = 'pending'
        ORDER BY i.submitted_at ASC, i.item_id ASC
        """,
    )


def get_user_detail_payload(conn, user_id: str):
    user = fetch_one(
        conn,
        """
        SELECT
            user_id,
            COALESCE(NULLIF(user_name, ''), '未命名用户') AS user_name,
            COALESCE(NULLIF(phone, ''), '未填写') AS phone,
            COALESCE(is_admin, 0) AS is_admin
        FROM "user"
        WHERE user_id = ?
        """,
        (user_id,),
    )
    if user is None:
        return None

    summary = fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM orders WHERE buyer_id = ?) AS buy_count,
            (
                SELECT COUNT(*)
                FROM orders o
                JOIN item i ON i.item_id = o.item_id
                WHERE i.seller_id = ?
            ) AS sell_count
        """,
        (user_id, user_id),
    )
    return {"user": user, "summary": summary}


def get_user_buyer_orders_payload(conn, user_id: str):
    return fetch_all(
        conn,
        """
        SELECT
            o.order_id,
            o.order_date,
            COALESCE(NULLIF(i.item_id, ''), '未知商品') AS item_id,
            COALESCE(NULLIF(i.item_name, ''), '未命名商品') AS item_name,
            COALESCE(NULLIF(i.seller_id, ''), '未知卖家') AS seller_id,
            COALESCE(NULLIF(s.user_name, ''), i.seller_id, '匿名卖家') AS seller_name,
            COALESCE(i.price, 0) AS price
        FROM orders o
        LEFT JOIN item i ON i.item_id = o.item_id
        LEFT JOIN "user" s ON s.user_id = i.seller_id
        WHERE o.buyer_id = ?
        ORDER BY o.order_date DESC, o.order_id DESC
        """,
        (user_id,),
    )


def get_user_seller_orders_payload(conn, user_id: str):
    return fetch_all(
        conn,
        """
        SELECT
            o.order_id,
            o.order_date,
            COALESCE(NULLIF(i.item_id, ''), '未知商品') AS item_id,
            COALESCE(NULLIF(i.item_name, ''), '未命名商品') AS item_name,
            COALESCE(NULLIF(o.buyer_id, ''), '未知买家') AS buyer_id,
            COALESCE(NULLIF(b.user_name, ''), o.buyer_id, '匿名买家') AS buyer_name,
            COALESCE(i.price, 0) AS price
        FROM item i
        JOIN orders o ON o.item_id = i.item_id
        LEFT JOIN "user" b ON b.user_id = o.buyer_id
        WHERE i.seller_id = ?
        ORDER BY o.order_date DESC, o.order_id DESC
        """,
        (user_id,),
    )


def get_portal_profile_payload(conn, user_id: str):
    user = fetch_one(
        conn,
        """
        SELECT
            user_id,
            COALESCE(NULLIF(user_name, ''), user_id) AS user_name,
            phone,
            COALESCE(is_admin, 0) AS is_admin
        FROM "user"
        WHERE user_id = ?
        """,
        (user_id,),
    )
    if user is None:
        return None

    summary = fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM orders WHERE buyer_id = ?) AS buyer_order_count,
            (
                SELECT COUNT(*)
                FROM orders o
                JOIN item i ON i.item_id = o.item_id
                WHERE i.seller_id = ?
            ) AS seller_order_count
        """,
        (user_id, user_id),
    )

    buyer_orders = fetch_all(
        conn,
        """
        SELECT
            o.order_id,
            o.order_date,
            COALESCE(NULLIF(i.item_id, ''), '-') AS item_id,
            COALESCE(NULLIF(i.item_name, ''), '未命名商品') AS item_name,
            COALESCE(NULLIF(s.user_name, ''), i.seller_id, '匿名卖家') AS seller_name,
            COALESCE(i.price, 0) AS price
        FROM orders o
        LEFT JOIN item i ON i.item_id = o.item_id
        LEFT JOIN "user" s ON s.user_id = i.seller_id
        WHERE o.buyer_id = ?
        ORDER BY o.order_date DESC, o.order_id DESC
        """,
        (user_id,),
    )

    seller_orders = fetch_all(
        conn,
        """
        SELECT
            o.order_id,
            o.order_date,
            COALESCE(NULLIF(i.item_id, ''), '-') AS item_id,
            COALESCE(NULLIF(i.item_name, ''), '未命名商品') AS item_name,
            COALESCE(NULLIF(b.user_name, ''), o.buyer_id, '匿名买家') AS buyer_name,
            COALESCE(i.price, 0) AS price
        FROM item i
        JOIN orders o ON o.item_id = i.item_id
        LEFT JOIN "user" b ON b.user_id = o.buyer_id
        WHERE i.seller_id = ?
        ORDER BY o.order_date DESC, o.order_id DESC
        """,
        (user_id,),
    )

    return {
        "user": user,
        "summary": summary,
        "buyer_orders": buyer_orders,
        "seller_orders": seller_orders,
    }
