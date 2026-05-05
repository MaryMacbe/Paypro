from __future__ import annotations

import os
import uuid
from pathlib import Path

from flask import Flask, flash, g, redirect, render_template, request, session, url_for
from werkzeug.utils import secure_filename

from db import get_connection, initialize_database
from queries import (
    get_analytics_payload,
    get_dashboard_payload,
    get_item_detail_payload,
    get_item_filter_options,
    get_item_query_payload,
    get_order_management_rows,
    get_order_query_payload,
    get_pending_audit_rows,
    get_portal_buyer_feed_payload,
    get_portal_buyer_orders_payload,
    get_portal_profile_payload,
    get_portal_recommend_payload,
    get_portal_seller_payload,
    get_portal_user,
    get_top_publisher_payload,
    get_user_buyer_orders_payload,
    get_user_detail_payload,
    get_user_list_payload,
    get_user_seller_orders_payload,
)
from services import (
    authenticate_user,
    create_item,
    create_item_by_seller,
    delete_unsold_item,
    delete_unsold_item_by_seller,
    purchase_item,
    register_user,
    restore_order,
    review_item_submission,
    update_order,
    update_item_details,
    update_item_details_by_seller,
    update_item_price,
    update_item_price_by_seller,
    update_user_profile,
)

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}


def create_app() -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "paypro-dev-key")
    app.config["DATABASE"] = os.path.join(app.instance_path, "trade.db")
    app.config["UPLOAD_FOLDER"] = os.path.join(app.static_folder or "static", "uploads")

    os.makedirs(app.instance_path, exist_ok=True)
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    initialize_database(app.config["DATABASE"])

    @app.teardown_appcontext
    def close_db(_exc: Exception | None) -> None:
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()

    def db():
        if "db" not in g:
            g.db = get_connection(app.config["DATABASE"])
        return g.db

    def current_filter(name: str, default: str = "all") -> str:
        value = request.values.get(name, default).strip()
        return value or default

    def get_actor():
        user_id = session.get("portal_user_id")
        if not user_id:
            return None
        row = get_portal_user(db(), user_id)
        if row is None:
            session.pop("portal_user_id", None)
            return None
        role = session.get("portal_role", "buyer")
        if role not in {"buyer", "seller"}:
            role = "buyer"
            session["portal_role"] = role
        is_admin = bool(row["is_admin"])
        return {
            "user_id": row["user_id"],
            "user_name": row["user_name"],
            "phone": row["phone"],
            "role": role,
            "is_admin": is_admin,
        }

    def require_actor():
        actor = get_actor()
        if actor is None:
            flash("请先登录前台账号。", "error")
            return None, redirect(url_for("portal_login"))
        return actor, None

    def allowed_file(filename: str) -> bool:
        return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS

    def save_upload(file_storage) -> str | None:
        if file_storage is None or file_storage.filename == "":
            return None
        filename = secure_filename(file_storage.filename)
        if not filename or not allowed_file(filename):
            raise ValueError("图片格式不支持，仅支持 png/jpg/jpeg/gif/webp")
        suffix = Path(filename).suffix.lower()
        final_name = f"{uuid.uuid4().hex}{suffix}"
        target_path = os.path.join(app.config["UPLOAD_FOLDER"], final_name)
        file_storage.save(target_path)
        return f"/static/uploads/{final_name}"

    @app.get("/")
    def home():
        payload = get_dashboard_payload(db())
        return render_template("gateway.html", payload=payload)

    # Admin routes
    @app.get("/admin")
    def admin_home():
        payload = get_dashboard_payload(db())
        return render_template("index.html", payload=payload)

    @app.get("/admin/items")
    def admin_items():
        query_key = current_filter("filter")
        filters = {
            "min_price": request.args.get("min_price", "").strip(),
            "max_price": request.args.get("max_price", "").strip(),
            "category": request.args.get("category", "").strip(),
            "seller_id": request.args.get("seller_id", "").strip(),
        }
        try:
            payload = get_item_query_payload(
                db(),
                query_key,
                min_price=filters["min_price"] or None,
                max_price=filters["max_price"] or None,
                category=filters["category"] or None,
                seller_id=filters["seller_id"] or None,
            )
        except Exception as exc:  # noqa: BLE001
            flash(f"查询失败：{exc}", "error")
            payload = get_item_query_payload(db(), "all")
        options = get_item_filter_options(db())
        return render_template("items.html", payload=payload, query_key=query_key, filters=filters, options=options)

    @app.post("/admin/items/create")
    def admin_items_create():
        try:
            create_item(
                db(),
                item_id=request.form.get("item_id", "").strip() or None,
                item_name=request.form.get("item_name", "").strip(),
                category=request.form.get("category", "").strip() or None,
                price=request.form.get("price", "").strip(),
                seller_id=request.form.get("seller_id", "").strip() or None,
                seller_description=request.form.get("seller_description", "").strip() or None,
                image_path=request.form.get("image_path", "").strip() or None,
                approval_status="approved",
            )
            flash("商品已新增。", "success")
        except Exception as exc:  # noqa: BLE001
            flash(f"新增失败：{exc}", "error")
        return redirect(url_for("admin_items", filter=request.form.get("return_filter", "all")))

    @app.post("/admin/items/update-price")
    def admin_items_update_price():
        try:
            update_item_price(
                db(),
                item_id=request.form.get("item_id", "").strip(),
                price=request.form.get("price", "").strip(),
            )
            flash("价格已更新。", "success")
        except Exception as exc:  # noqa: BLE001
            flash(f"更新失败：{exc}", "error")
        return redirect(url_for("admin_items", filter=request.form.get("return_filter", "all")))

    @app.post("/admin/items/update-detail")
    def admin_items_update_detail():
        try:
            update_item_details(
                db(),
                item_id=request.form.get("item_id", "").strip(),
                item_name=request.form.get("item_name", "").strip(),
                category=request.form.get("category", "").strip() or None,
                price=request.form.get("price", "").strip(),
                seller_id=request.form.get("seller_id", "").strip(),
                seller_description=request.form.get("seller_description", "").strip() or None,
                image_path=request.form.get("image_path", "").strip() or None,
                approval_status=request.form.get("approval_status", "").strip() or "approved",
            )
            flash("商品详情已更新。", "success")
        except Exception as exc:  # noqa: BLE001
            flash(f"更新失败：{exc}", "error")
        return redirect(url_for("admin_items", filter=request.form.get("return_filter", "all")))

    @app.post("/admin/items/delete")
    def admin_items_delete():
        try:
            delete_unsold_item(db(), request.form.get("item_id", "").strip())
            flash("商品已删除。", "success")
        except Exception as exc:  # noqa: BLE001
            flash(f"删除失败：{exc}", "error")
        return redirect(url_for("admin_items", filter=request.form.get("return_filter", "all")))

    @app.get("/admin/audit")
    def admin_audit():
        rows = get_pending_audit_rows(db())
        return render_template("audit.html", rows=rows)

    @app.post("/admin/audit/review")
    def admin_audit_review():
        try:
            review_item_submission(
                db(),
                item_id=request.form.get("item_id", "").strip(),
                action=request.form.get("action", "").strip(),
                comment=request.form.get("comment", "").strip() or None,
            )
            flash("审核处理成功。", "success")
        except Exception as exc:  # noqa: BLE001
            flash(f"审核失败：{exc}", "error")
        return redirect(url_for("admin_audit"))

    @app.get("/admin/users")
    def admin_users():
        payload = get_user_list_payload(db())
        top = get_top_publisher_payload(db())
        return render_template("users.html", payload=payload, top=top)

    @app.post("/admin/users/update")
    def admin_users_update():
        try:
            update_user_profile(
                db(),
                user_id=request.form.get("user_id", "").strip(),
                user_name=request.form.get("user_name", "").strip(),
                phone=request.form.get("phone", "").strip() or None,
                is_admin=1 if request.form.get("is_admin", "0").strip() == "1" else 0,
            )
            flash("用户信息已更新。", "success")
        except Exception as exc:  # noqa: BLE001
            flash(f"更新失败：{exc}", "error")
        return redirect(url_for("admin_users"))

    @app.get("/admin/users/<user_id>")
    def admin_user_detail(user_id: str):
        detail = get_user_detail_payload(db(), user_id)
        if detail is None:
            flash("未找到该用户。", "error")
            return redirect(url_for("admin_users"))
        buyer_orders = get_user_buyer_orders_payload(db(), user_id)
        seller_orders = get_user_seller_orders_payload(db(), user_id)
        return render_template(
            "user_detail.html",
            detail=detail,
            buyer_orders=buyer_orders,
            seller_orders=seller_orders,
        )

    @app.get("/admin/orders")
    def admin_orders():
        query_key = current_filter("filter")
        payload = get_order_query_payload(db(), query_key)
        management_rows = get_order_management_rows(db())
        return render_template("orders.html", payload=payload, query_key=query_key, management_rows=management_rows)

    @app.post("/admin/orders/purchase")
    def admin_orders_purchase():
        try:
            purchase_item(
                db(),
                item_id=request.form.get("item_id", "").strip(),
                buyer_id=request.form.get("buyer_id", "").strip(),
                order_date=request.form.get("order_date", "").strip() or None,
            )
            flash("购买成功，订单已写入数据库。", "success")
        except Exception as exc:  # noqa: BLE001
            flash(f"购买失败：{exc}", "error")
        return redirect(url_for("admin_orders", filter=request.form.get("return_filter", "all")))

    @app.post("/admin/orders/restore")
    def admin_orders_restore():
        try:
            restore_order(db(), request.form.get("order_id", "").strip())
            flash("订单已还原，商品恢复为未购买状态。", "success")
        except Exception as exc:  # noqa: BLE001
            flash(f"订单还原失败：{exc}", "error")
        return redirect(url_for("admin_orders", filter=request.form.get("return_filter", "all")))

    @app.post("/admin/orders/update")
    def admin_orders_update():
        try:
            update_order(
                db(),
                order_id=request.form.get("order_id", "").strip(),
                buyer_id=request.form.get("buyer_id", "").strip(),
                order_date=request.form.get("order_date", "").strip() or None,
                item_id=request.form.get("item_id", "").strip() or None,
            )
            flash("订单已更新。", "success")
        except Exception as exc:  # noqa: BLE001
            flash(f"订单更新失败：{exc}", "error")
        return redirect(url_for("admin_orders", filter=request.form.get("return_filter", "all")))

    @app.get("/admin/analytics")
    def admin_analytics():
        payload = get_analytics_payload(db())
        return render_template("analytics.html", payload=payload)

    @app.get("/admin/security")
    def admin_security():
        return render_template("security.html")

    # Portal auth
    @app.get("/app/login")
    def portal_login():
        actor = get_actor()
        if actor:
            return redirect(url_for("portal_home"))
        return render_template("market/login.html")

    @app.post("/app/login")
    def portal_login_post():
        user_id = request.form.get("user_id", "").strip()
        password = request.form.get("password", "").strip()
        try:
            if not authenticate_user(db(), user_id, password):
                raise ValueError("账号或密码错误")
            session["portal_user_id"] = user_id
            session["portal_role"] = "buyer"
            flash("登录成功。", "success")
            return redirect(url_for("portal_home"))
        except Exception as exc:  # noqa: BLE001
            flash(f"登录失败：{exc}", "error")
            return redirect(url_for("portal_login"))

    @app.get("/app/register")
    def portal_register():
        return render_template("market/register.html")

    @app.post("/app/register")
    def portal_register_post():
        try:
            register_user(
                db(),
                user_id=request.form.get("user_id", "").strip(),
                user_name=request.form.get("user_name", "").strip(),
                phone=request.form.get("phone", "").strip() or None,
                password=request.form.get("password", "").strip(),
            )
            flash("注册成功，请登录。", "success")
            return redirect(url_for("portal_login"))
        except Exception as exc:  # noqa: BLE001
            flash(f"注册失败：{exc}", "error")
            return redirect(url_for("portal_register"))

    @app.post("/app/logout")
    def portal_logout():
        session.pop("portal_user_id", None)
        session.pop("portal_role", None)
        flash("已退出登录。", "success")
        return redirect(url_for("portal_login"))

    # Portal main
    @app.get("/app")
    def portal_home():
        actor, redirect_resp = require_actor()
        if redirect_resp:
            return redirect_resp
        if actor["role"] == "seller":
            return redirect(url_for("portal_seller"))
        return redirect(url_for("portal_buyer"))

    @app.post("/app/switch-role")
    def portal_switch_role():
        actor, redirect_resp = require_actor()
        if redirect_resp:
            return redirect_resp
        role = request.form.get("role", "").strip()
        if role in {"buyer", "seller"}:
            session["portal_role"] = role
        return_to = request.form.get("return_to", "").strip() or "portal_home"
        if return_to not in {"portal_home", "portal_buyer", "portal_seller", "portal_profile"}:
            return_to = "portal_home"
        _ = actor
        return redirect(url_for(return_to))

    @app.get("/app/buyer")
    def portal_buyer():
        actor, redirect_resp = require_actor()
        if redirect_resp:
            return redirect_resp
        session["portal_role"] = "buyer"
        actor["role"] = "buyer"

        feed = get_portal_buyer_feed_payload(db())
        my_orders = get_portal_buyer_orders_payload(db(), actor["user_id"])
        recommend = get_portal_recommend_payload(db())
        return render_template(
            "market/buyer.html",
            actor=actor,
            feed=feed,
            my_orders=my_orders,
            recommend=recommend,
            current_view="portal_buyer",
        )

    @app.post("/app/buyer/purchase")
    def portal_buyer_purchase():
        actor, redirect_resp = require_actor()
        if redirect_resp:
            return redirect_resp
        try:
            order_id = purchase_item(
                db(),
                item_id=request.form.get("item_id", "").strip(),
                buyer_id=actor["user_id"],
                order_date=request.form.get("order_date", "").strip() or None,
            )
            flash(f"购买成功，订单号：{order_id}", "success")
        except Exception as exc:  # noqa: BLE001
            flash(f"购买失败：{exc}", "error")
        return redirect(url_for("portal_buyer"))

    @app.get("/app/seller")
    def portal_seller():
        actor, redirect_resp = require_actor()
        if redirect_resp:
            return redirect_resp
        session["portal_role"] = "seller"
        actor["role"] = "seller"

        payload = get_portal_seller_payload(db(), actor["user_id"])
        recommend = get_portal_recommend_payload(db())
        return render_template(
            "market/seller.html",
            actor=actor,
            payload=payload,
            recommend=recommend,
            current_view="portal_seller",
        )

    @app.post("/app/seller/create")
    def portal_seller_create():
        actor, redirect_resp = require_actor()
        if redirect_resp:
            return redirect_resp
        try:
            image_path = save_upload(request.files.get("item_image"))
            item_id = create_item_by_seller(
                db(),
                item_name=request.form.get("item_name", "").strip(),
                category=request.form.get("category", "").strip() or None,
                price=request.form.get("price", "").strip(),
                seller_id=actor["user_id"],
                seller_description=request.form.get("seller_description", "").strip() or None,
                image_path=image_path,
            )
            flash(f"商品已提交审核：{item_id}", "success")
        except Exception as exc:  # noqa: BLE001
            flash(f"提交失败：{exc}", "error")
        return redirect(url_for("portal_seller"))

    @app.post("/app/seller/update-price")
    def portal_seller_update_price():
        actor, redirect_resp = require_actor()
        if redirect_resp:
            return redirect_resp
        try:
            update_item_price_by_seller(
                db(),
                item_id=request.form.get("item_id", "").strip(),
                price=request.form.get("price", "").strip(),
                seller_id=actor["user_id"],
            )
            flash("改价成功。", "success")
        except Exception as exc:  # noqa: BLE001
            flash(f"改价失败：{exc}", "error")
        return redirect(url_for("portal_seller"))

    @app.post("/app/seller/update-item")
    def portal_seller_update_item():
        actor, redirect_resp = require_actor()
        if redirect_resp:
            return redirect_resp
        try:
            uploaded = request.files.get("item_image")
            image_path = save_upload(uploaded) if uploaded and uploaded.filename else None
            update_item_details_by_seller(
                db(),
                item_id=request.form.get("item_id", "").strip(),
                seller_id=actor["user_id"],
                item_name=request.form.get("item_name", "").strip(),
                category=request.form.get("category", "").strip() or None,
                price=request.form.get("price", "").strip(),
                seller_description=request.form.get("seller_description", "").strip() or None,
                image_path=image_path,
            )
            flash("商品信息已更新。", "success")
        except Exception as exc:  # noqa: BLE001
            flash(f"更新失败：{exc}", "error")
        return redirect(url_for("portal_seller"))

    @app.post("/app/seller/delete")
    def portal_seller_delete():
        actor, redirect_resp = require_actor()
        if redirect_resp:
            return redirect_resp
        try:
            delete_unsold_item_by_seller(
                db(),
                item_id=request.form.get("item_id", "").strip(),
                seller_id=actor["user_id"],
            )
            flash("删除成功。", "success")
        except Exception as exc:  # noqa: BLE001
            flash(f"删除失败：{exc}", "error")
        return redirect(url_for("portal_seller"))

    @app.get("/app/item/<item_id>")
    def portal_item_detail(item_id: str):
        actor, redirect_resp = require_actor()
        if redirect_resp:
            return redirect_resp
        item = get_item_detail_payload(db(), item_id)
        if item is None:
            flash("未找到该商品。", "error")
            return redirect(url_for("portal_home"))
        return render_template(
            "market/item_detail.html",
            actor=actor,
            item=item,
            current_view="portal_buyer" if actor["role"] == "buyer" else "portal_seller",
        )

    @app.get("/app/profile")
    def portal_profile():
        actor, redirect_resp = require_actor()
        if redirect_resp:
            return redirect_resp
        profile = get_portal_profile_payload(db(), actor["user_id"])
        if profile is None:
            flash("用户不存在。", "error")
            return redirect(url_for("portal_login"))
        return render_template("market/profile.html", actor=actor, profile=profile, current_view="portal_profile")

    @app.post("/app/profile/update")
    def portal_profile_update():
        actor, redirect_resp = require_actor()
        if redirect_resp:
            return redirect_resp
        try:
            update_user_profile(
                db(),
                user_id=actor["user_id"],
                user_name=request.form.get("user_name", "").strip(),
                phone=request.form.get("phone", "").strip() or None,
            )
            flash("个人信息已更新。", "success")
        except Exception as exc:  # noqa: BLE001
            flash(f"更新失败：{exc}", "error")
        return redirect(url_for("portal_profile"))

    # Legacy routes
    @app.get("/items")
    def legacy_items():
        return redirect(url_for("admin_items"))

    @app.get("/users")
    def legacy_users():
        return redirect(url_for("admin_users"))

    @app.get("/orders")
    def legacy_orders():
        return redirect(url_for("admin_orders"))

    @app.get("/analytics")
    def legacy_analytics():
        return redirect(url_for("admin_analytics"))

    @app.get("/security")
    def legacy_security():
        return redirect(url_for("admin_security"))

    return app


app = create_app()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
