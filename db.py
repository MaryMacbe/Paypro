from __future__ import annotations

import os
import sqlite3
from typing import Iterable


DEFAULT_USERS = [
    {"user_id": "u001", "user_name": "ZhangSan", "phone": "13800000001", "is_admin": 1},
    {"user_id": "u002", "user_name": "LiSi", "phone": "13800000002", "is_admin": 0},
    {"user_id": "u003", "user_name": "WangWu", "phone": None, "is_admin": 0},
    {"user_id": "u004", "user_name": None, "phone": "13800000004", "is_admin": 0},
]

DEFAULT_ITEMS = [
    {"item_id": "i001", "item_name": None, "category": "Book", "price": 20, "status": 0, "seller_id": "u001"},
    {"item_id": "i002", "item_name": "DeskLamp", "category": None, "price": 35, "status": 1, "seller_id": "u002"},
    {
        "item_id": "i003",
        "item_name": "Microcontroller",
        "category": None,
        "price": 80,
        "status": 0,
        "seller_id": "u001",
    },
    {"item_id": "i004", "item_name": "Chair", "category": "Furniture", "price": 50, "status": 1, "seller_id": None},
    {
        "item_id": "i005",
        "item_name": "WaterBottle",
        "category": "DailyGoods",
        "price": 15,
        "status": 0,
        "seller_id": "u004",
    },
]

DEFAULT_ORDERS = [
    {"order_id": "0001", "item_id": None, "buyer_id": "u001", "order_date": "2024-05-01"},
    {"order_id": "0002", "item_id": "i004", "buyer_id": None, "order_date": "2024-05-03"},
]

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS "user" (
    user_id TEXT PRIMARY KEY,
    user_name TEXT,
    phone TEXT,
    is_admin INTEGER NOT NULL DEFAULT 0 CHECK (is_admin IN (0, 1))
);

CREATE TABLE IF NOT EXISTS user_auth (
    user_id TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES "user" (user_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS item (
    item_id TEXT PRIMARY KEY,
    item_name TEXT,
    category TEXT,
    price REAL NOT NULL CHECK (price >= 0),
    status INTEGER NOT NULL DEFAULT 0 CHECK (status IN (0, 1)),
    seller_id TEXT,
    approval_status TEXT NOT NULL DEFAULT 'approved' CHECK (approval_status IN ('pending', 'approved', 'rejected')),
    seller_description TEXT,
    image_path TEXT,
    submitted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    approved_at TEXT,
    audit_comment TEXT,
    FOREIGN KEY (seller_id) REFERENCES "user" (user_id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    item_id TEXT UNIQUE,
    buyer_id TEXT,
    order_date TEXT NOT NULL,
    FOREIGN KEY (item_id) REFERENCES item (item_id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,
    FOREIGN KEY (buyer_id) REFERENCES "user" (user_id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT
);
"""

RUNTIME_SCHEMA_SQL = """
CREATE INDEX IF NOT EXISTS idx_item_status ON item (status);
CREATE INDEX IF NOT EXISTS idx_item_category ON item (category);
CREATE INDEX IF NOT EXISTS idx_item_seller ON item (seller_id);
CREATE INDEX IF NOT EXISTS idx_item_approval ON item (approval_status);
CREATE INDEX IF NOT EXISTS idx_orders_item ON orders (item_id);
CREATE INDEX IF NOT EXISTS idx_orders_buyer ON orders (buyer_id);

DROP VIEW IF EXISTS sold_items_view;
DROP VIEW IF EXISTS unsold_items_view;

CREATE VIEW sold_items_view AS
SELECT
    i.item_id,
    i.item_name,
    o.buyer_id
FROM item i
LEFT JOIN orders o ON o.item_id = i.item_id
WHERE i.status = 1;

CREATE VIEW unsold_items_view AS
SELECT
    item_id,
    item_name,
    category,
    price,
    status,
    seller_id,
    approval_status,
    image_path
FROM item
WHERE status = 0;

DROP TRIGGER IF EXISTS trg_orders_validate_before_insert;
DROP TRIGGER IF EXISTS trg_orders_mark_sold_after_insert;

CREATE TRIGGER trg_orders_validate_before_insert
BEFORE INSERT ON orders
WHEN NEW.item_id IS NOT NULL AND NEW.buyer_id IS NOT NULL
BEGIN
    SELECT CASE
        WHEN NOT EXISTS (SELECT 1 FROM item WHERE item_id = NEW.item_id)
        THEN RAISE(ABORT, 'item not found')
    END;
    SELECT CASE
        WHEN NOT EXISTS (SELECT 1 FROM "user" WHERE user_id = NEW.buyer_id)
        THEN RAISE(ABORT, 'buyer not found')
    END;
    SELECT CASE
        WHEN EXISTS (SELECT 1 FROM orders WHERE item_id = NEW.item_id)
        THEN RAISE(ABORT, 'item already ordered')
    END;
    SELECT CASE
        WHEN EXISTS (SELECT 1 FROM item WHERE item_id = NEW.item_id AND status = 1)
        THEN RAISE(ABORT, 'item already sold')
    END;
    SELECT CASE
        WHEN EXISTS (SELECT 1 FROM item WHERE item_id = NEW.item_id AND approval_status <> 'approved')
        THEN RAISE(ABORT, 'item not approved')
    END;
END;

CREATE TRIGGER trg_orders_mark_sold_after_insert
AFTER INSERT ON orders
WHEN NEW.item_id IS NOT NULL
BEGIN
    UPDATE item SET status = 1 WHERE item_id = NEW.item_id;
END;
"""


def get_connection(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def initialize_database(db_path: str) -> None:
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    with get_connection(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        _ensure_schema_evolution(conn)
        conn.executescript(RUNTIME_SCHEMA_SQL)
        if _is_fresh_database(conn):
            _seed_database(conn)


def _ensure_schema_evolution(conn: sqlite3.Connection) -> None:
    user_cols = _table_columns(conn, "user")
    if "is_admin" not in user_cols:
        conn.execute('ALTER TABLE "user" ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0 CHECK (is_admin IN (0, 1))')
    conn.execute('UPDATE "user" SET is_admin = 0 WHERE is_admin IS NULL')

    item_cols = _table_columns(conn, "item")
    additions = [
        ("approval_status", "TEXT NOT NULL DEFAULT 'approved'"),
        ("seller_description", "TEXT"),
        ("image_path", "TEXT"),
        ("submitted_at", "TEXT"),
        ("approved_at", "TEXT"),
        ("audit_comment", "TEXT"),
    ]
    for col_name, col_def in additions:
        if col_name not in item_cols:
            conn.execute(f"ALTER TABLE item ADD COLUMN {col_name} {col_def}")

    conn.execute("UPDATE item SET approval_status = 'approved' WHERE approval_status IS NULL OR approval_status = ''")
    conn.execute("UPDATE item SET submitted_at = CURRENT_TIMESTAMP WHERE submitted_at IS NULL OR submitted_at = ''")

    user_auth_exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'user_auth'"
    ).fetchone()
    if user_auth_exists is None:
        conn.execute(
            """
            CREATE TABLE user_auth (
                user_id TEXT PRIMARY KEY,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES "user" (user_id)
                    ON UPDATE CASCADE
                    ON DELETE CASCADE
            )
            """
        )
    conn.commit()


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}


def _is_fresh_database(conn: sqlite3.Connection) -> bool:
    return all(_table_count(conn, table) == 0 for table in ('"user"', "item", "orders"))


def _table_count(conn: sqlite3.Connection, table_name: str) -> int:
    return int(conn.execute(f"SELECT COUNT(*) AS count FROM {table_name}").fetchone()["count"])


def _seed_database(conn: sqlite3.Connection) -> None:
    with conn:
        conn.executemany(
            'INSERT INTO "user" (user_id, user_name, phone, is_admin) VALUES (:user_id, :user_name, :phone, :is_admin)',
            DEFAULT_USERS,
        )
        conn.executemany(
            """
            INSERT INTO item (
                item_id, item_name, category, price, status, seller_id,
                approval_status, seller_description, image_path, submitted_at
            )
            VALUES (
                :item_id, :item_name, :category, :price, :status, :seller_id,
                'approved', NULL, NULL, CURRENT_TIMESTAMP
            )
            """,
            DEFAULT_ITEMS,
        )
        conn.executemany(
            "INSERT INTO orders (order_id, item_id, buyer_id, order_date) "
            "VALUES (:order_id, :item_id, :buyer_id, :order_date)",
            DEFAULT_ORDERS,
        )


def fetch_all(conn: sqlite3.Connection, sql: str, params: Iterable[object] = ()) -> list[sqlite3.Row]:
    return list(conn.execute(sql, tuple(params)).fetchall())


def fetch_one(conn: sqlite3.Connection, sql: str, params: Iterable[object] = ()) -> sqlite3.Row | None:
    return conn.execute(sql, tuple(params)).fetchone()
