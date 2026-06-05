from flask import Flask, render_template, jsonify, request, session
import mysql.connector
import bcrypt

app = Flask(__name__)
app.secret_key = "montana-secret-key"


# Connect to the database
def get_db():
    return mysql.connector.connect(
        host="10.2.3.157",
        port=3306,
        user="senad",
        password="12345",
        database="MONTANA"
    )


# Home page
@app.route("/")
def home():
    con = get_db()
    cur = con.cursor(dictionary=True)

    cur.execute("SELECT * FROM products")
    products = cur.fetchall()

    user = None
    if "user_id" in session:
        cur.execute("SELECT name FROM users WHERE id = %s", (session["user_id"],))
        user = cur.fetchone()

    con.close()
    return render_template("index.html", products=products, user=user)


# Register a new user
@app.route("/api/register", methods=["POST"])
def register():
    data = request.get_json()
    name = data["name"]
    email = data["email"]
    password = data["password"]

    if not name or not email or not password:
        return jsonify({"ok": False, "error": "Fill in all fields."})

    hashed_password = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
    ip = request.remote_addr

    try:
        con = get_db()
        cur = con.cursor()
        cur.execute("INSERT INTO users (name, email, password, active, ip_address) VALUES (%s, %s, %s, 'enabled', %s)", (name, email, hashed_password, ip))
        con.commit()
        session["user_id"] = cur.lastrowid
        con.close()
        print("Registered user:", name, email)
    except Exception as e:
        print("Register error:", e)
        return jsonify({"ok": False, "error": str(e)})

    return jsonify({"ok": True})


# Log in
# HELP FROM AI
@app.route("/api/login", methods=["POST"])
def login():
    data = request.get_json()
    email = data["email"]
    password = data["password"]

    try:
        con = get_db()
        cur = con.cursor(dictionary=True)
        cur.execute("SELECT * FROM users WHERE email = %s", (email,))
        user = cur.fetchone()
        con.close()

        print("User found:", user)

        if not user:
            return jsonify({"ok": False, "error": "No account with that email."})

        if not bcrypt.checkpw(password.encode(), user["password"].encode()):
            return jsonify({"ok": False, "error": "Wrong password."})

        if user.get("active") == "disabled":
            return jsonify({"ok": False, "error": "This account has been disabled."})

        # Check if this IP is banned
        ip = request.remote_addr
        cur2 = con.cursor(dictionary=True)
        cur2.execute("SELECT id FROM users WHERE ip_address = %s AND active = 'disabled' LIMIT 1", (ip,))
        banned = cur2.fetchone()
        if banned:
            return jsonify({"ok": False, "error": "This IP has been banned."})

        session["user_id"] = user["id"]
        return jsonify({"ok": True})

    except Exception as e:
        print("Login error:", e)
        return jsonify({"ok": False, "error": str(e)})


# Log out
@app.route("/api/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"ok": True})


# Place an order
@app.route("/api/checkout", methods=["POST"])
def checkout():
    if "user_id" not in session:
        return jsonify({"ok": False, "error": "You must be logged in."})

    items = request.get_json()["items"]
    total = sum(item["price"] * item["qty"] for item in items)

    con = get_db()
    cur = con.cursor()

    cur.execute("INSERT INTO orders (user_id, total) VALUES (%s, %s)", (session["user_id"], total))
    order_id = cur.lastrowid

    for item in items:
        cur.execute(
            "INSERT INTO order_items (order_id, product_id, product_name, price, qty) VALUES (%s, %s, %s, %s, %s)",
            (order_id, item["id"], item["name"], item["price"], item["qty"])
        )

    con.commit()
    con.close()
    return jsonify({"ok": True, "order_id": order_id})




@app.route("/api/favorite", methods=["POST"])
def favorite():
    if "user_id" not in session:
        return jsonify({"ok": False, "error": "You must be logged in."})

    product_id = request.get_json()["product_id"]
    con = get_db()
    cur = con.cursor(dictionary=True)

    cur.execute(
        "SELECT id FROM favorites WHERE user_id = %s AND product_id = %s",
        (session["user_id"], product_id)
    )
    existing = cur.fetchone()

    if existing:
        cur.execute(
            "DELETE FROM favorites WHERE user_id = %s AND product_id = %s",
            (session["user_id"], product_id)
        )
        con.commit()
        con.close()
        return jsonify({"ok": True, "action": "removed"})
    else:
        cur.execute(
            "INSERT INTO favorites (user_id, product_id) VALUES (%s, %s)",
            (session["user_id"], product_id)
        )
        con.commit()
        con.close()
        return jsonify({"ok": True, "action": "added"})

# ────────────────────────────────────────
# ADMIN — HJELPEFUNKSJON
# ────────────────────────────────────────

def is_admin():
    if "user_id" not in session:
        return False
    con = get_db()
    cur = con.cursor(dictionary=True)
    cur.execute("SELECT role FROM users WHERE id = %s", (session["user_id"],))
    user = cur.fetchone()
    con.close()
    return user and user["role"] == "admin"


# ────────────────────────────────────────
# ADMIN — HOVEDSIDE
# ────────────────────────────────────────

@app.route("/admin")
def admin():
    if not is_admin():
        return "Ingen tilgang", 403

    con = get_db()
    cur = con.cursor(dictionary=True)

    cur.execute("SELECT COUNT(*) AS total FROM users")
    user_count = cur.fetchone()["total"]

    cur.execute("SELECT COUNT(*) AS total FROM orders")
    order_count = cur.fetchone()["total"]

    cur.execute("SELECT SUM(total) AS revenue FROM orders")
    revenue = cur.fetchone()["revenue"] or 0

    cur.execute("""
        SELECT p.name, SUM(oi.qty) AS total_sold
        FROM order_items oi
        JOIN products p ON oi.product_id = p.id
        GROUP BY p.id
        ORDER BY total_sold DESC
        LIMIT 5
    """)
    top_products = cur.fetchall()

    cur.execute("SELECT * FROM users ORDER BY created_at DESC")
    users = cur.fetchall()

    cur.execute("SELECT * FROM products ORDER BY id")
    products = cur.fetchall()

    con.close()
    return render_template("admin.html",
        user_count=user_count,
        order_count=order_count,
        revenue=revenue,
        top_products=top_products,
        users=users,
        products=products
    )


# ────────────────────────────────────────
# ADMIN — TOGGLE BRUKER
# ────────────────────────────────────────

@app.route("/api/admin/toggle_user", methods=["POST"])
def admin_toggle_user():
    if not is_admin():
        return jsonify({"ok": False, "error": "Ingen tilgang"})

    user_id = request.get_json()["user_id"]

    con = get_db()
    cur = con.cursor(dictionary=True)
    cur.execute("SELECT active FROM users WHERE id = %s", (user_id,))
    user = cur.fetchone()

    new_status = "disabled" if user["active"] == "enabled" else "enabled"
    cur.execute("UPDATE users SET active = %s WHERE id = %s", (new_status, user_id))
    con.commit()
    con.close()

    return jsonify({"ok": True, "new_status": new_status})


# ────────────────────────────────────────
# ADMIN — LEGG TIL PRODUKT
# ────────────────────────────────────────

@app.route("/api/admin/add_product", methods=["POST"])
def admin_add_product():
    if not is_admin():
        return jsonify({"ok": False, "error": "Ingen tilgang"})

    data = request.get_json()
    con = get_db()
    cur = con.cursor()
    cur.execute(
        "INSERT INTO products (name, price, image, stock, description) VALUES (%s, %s, %s, %s, %s)",
        (data["name"], data["price"], data["image"], data["stock"], data["description"])
    )
    con.commit()
    con.close()
    return jsonify({"ok": True})


# ────────────────────────────────────────
# ADMIN — SLETT PRODUKT
# ────────────────────────────────────────

@app.route("/api/admin/delete_product", methods=["POST"])
def admin_delete_product():
    if not is_admin():
        return jsonify({"ok": False, "error": "Ingen tilgang"})

    product_id = request.get_json()["product_id"]
    con = get_db()
    cur = con.cursor()
    cur.execute("DELETE FROM products WHERE id = %s", (product_id,))
    con.commit()
    con.close()
    return jsonify({"ok": True})



if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)