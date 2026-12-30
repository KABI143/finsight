import os, sqlite3, secrets, csv, io, time
from agents import budget_agent, tax_agent
from datetime import date
from flask import Flask, render_template, request, redirect, session, flash, abort
from sklearn.ensemble import IsolationForest
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
CATEGORIES = ["Food", "Groceries", "Rent", "Travel", "Shopping", "Bills", "Recharge", "Health", "Education", "Entertainment", "EMI", "Other"]
MODES = ["UPI", "Cash", "Card"]

def db(sql, args=()):
    con = sqlite3.connect("finance.db")
    con.row_factory = sqlite3.Row
    with con:
        rows = con.execute(sql, args).fetchall()
    con.close()
    return rows

db("CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT, email TEXT UNIQUE, password TEXT)")
db("""CREATE TABLE IF NOT EXISTS expenses(id INTEGER PRIMARY KEY, user_id INTEGER,
      amount REAL, category TEXT, spent_on TEXT, mode TEXT)""")
try:
    db("ALTER TABLE expenses ADD COLUMN note TEXT")
except sqlite3.OperationalError:
    pass  # column already exists
db("CREATE TABLE IF NOT EXISTS income(user_id INTEGER, amount REAL, source TEXT, got_on TEXT)")
db("CREATE TABLE IF NOT EXISTS budget(user_id INTEGER PRIMARY KEY, lim REAL, goal REAL)")
db("CREATE TABLE IF NOT EXISTS fails(email TEXT, at REAL)")

@app.before_request
def csrf():
    session.setdefault("token", secrets.token_hex(16))
    if request.method == "POST" and request.form.get("token") != session["token"]:
        abort(400)

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        f = request.form
        if f["password"] != f.get("confirm"):
            flash("Passwords do not match.")
            return redirect("/register")
        try:
            db("INSERT INTO users(name,email,password) VALUES(?,?,?)",
               (f["name"], f["email"].lower(), generate_password_hash(f["password"])))
            u = db("SELECT id, name FROM users WHERE email=?", (f["email"].lower(),))[0]
            session.clear()
            session.update(uid=u["id"], name=u["name"])
            flash("Welcome! Add your first expense to get started.")
            return redirect("/")
        except sqlite3.IntegrityError:
            flash("This email is already registered.")
    return render_template("auth.html", register=True)

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = db("SELECT * FROM users WHERE email=?", (request.form["email"].lower(),))
        email = request.form["email"].lower()
        if len(db("SELECT 1 FROM fails WHERE email=? AND at>?", (email, time.time() - 900))) >= 5:
            flash("Too many failed attempts. Try again in 15 minutes.")
        elif u and check_password_hash(u[0]["password"], request.form["password"]):
            session.clear()
            session.update(uid=u[0]["id"], name=u[0]["name"])
            n = len(db("SELECT 1 FROM fails WHERE email=?", (email,)))
            db("DELETE FROM fails WHERE email=?", (email,))
            if n:
                flash(f"Security alert: {n} failed login attempt(s) before this login.")
            return redirect("/")
        else:
            db("INSERT INTO fails VALUES(?,?)", (email, time.time()))
            flash("Incorrect email or password.")
    return render_template("auth.html", register=False)

@app.route("/", methods=["GET", "POST"])
def dashboard():
    uid = session.get("uid")
    if not uid:
        return redirect("/login")
    if request.method == "POST":
        f = request.form
        amount = f.get("amount", type=float)
        if amount and 0 < amount < 1e9 and f["category"] in CATEGORIES and f["mode"] in MODES:
            db("INSERT INTO expenses(user_id,amount,category,spent_on,mode,note) VALUES(?,?,?,?,?,?)",
               (uid, amount, (f["category"] == "Other" and f.get("custom", "").strip()[:30]) or f["category"], f["spent_on"], f["mode"], f.get("note", "").strip()[:60]))
            flash("Expense saved.")
        else:
            flash("Enter a valid amount.")
        return redirect("/")
    items = db("SELECT * FROM expenses WHERE user_id=? ORDER BY spent_on DESC, id DESC", (uid,))
    totals = db("SELECT category, SUM(amount) t FROM expenses WHERE user_id=? GROUP BY category ORDER BY t DESC", (uid,))
    month = date.today().strftime("%Y-%m") + "%"
    earned = db("SELECT COALESCE(SUM(amount),0) t FROM income WHERE user_id=? AND got_on LIKE ?", (uid, month))[0]["t"]
    spent = db("SELECT COALESCE(SUM(amount),0) t FROM expenses WHERE user_id=? AND spent_on LIKE ?", (uid, month))[0]["t"]
    b = db("SELECT * FROM budget WHERE user_id=?", (uid,))
    tips = budget_agent(earned, spent, b[0]["lim"] if b else 0, b[0]["goal"] if b else 0)
    incomes = db("SELECT rowid AS id, * FROM income WHERE user_id=? ORDER BY got_on DESC", (uid,))
    return render_template("dashboard.html", incomes=incomes, earned=earned, spent=spent, tips=tips, saved_budget=b[0] if b else None, items=items, totals=totals, ai=fraud_check(items),
                           total=sum(r["t"] for r in totals), today=date.today().isoformat(),
                           categories=CATEGORIES, modes=MODES)

def fraud_check(items):
    if len(items) < 10:
        return "Add at least 10 expenses to start the analysis."
    X = [[e["amount"]] for e in items]
    flags = IsolationForest(contamination=0.1, random_state=1).fit_predict(X)
    avg = sum(x[0] for x in X) / len(X)
    odd = [f"₹{e['amount']:,.0f} ({e['category']})" for e, f in zip(items, flags) if f == -1 and e["amount"] > avg]
    return "Unusual expenses: " + ", ".join(odd) if odd else "No unusual expenses found."

def num(name):
    v = request.form.get(name, type=float)
    return v if v and 0 < v < 1e10 else 0

@app.route("/income", methods=["POST"])
def income():
    if session.get("uid") and num("amount"):
        db("INSERT INTO income VALUES(?,?,?,?)", (session["uid"], num("amount"), request.form["source"][:30], request.form["got_on"]))
        flash("Income saved.")
    return redirect("/")

@app.route("/budget", methods=["POST"])
def budget():
    if session.get("uid"):
        db("INSERT OR REPLACE INTO budget VALUES(?,?,?)", (session["uid"], num("lim"), num("goal")))
        flash("Budget saved.")
    return redirect("/")

@app.route("/tax", methods=["GET", "POST"])
def tax():
    if not session.get("uid"):
        return redirect("/login")
    result = None
    if request.method == "POST":
        f = request.form
        result = tax_agent(num("income"), f["regime"], "salaried" in f, num("deductions"))
    return render_template("tax.html", result=result)

@app.route("/report")
def report():
    if not session.get("uid"):
        return redirect("/login")
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Type", "Date", "Category / Source", "Amount", "Note"])
    safe = lambda t: "'" + t if t and t[0] in "=+-@" else t  # block spreadsheet formulas
    for r in db("SELECT * FROM income WHERE user_id=?", (session["uid"],)):
        w.writerow(["Income", r["got_on"], safe(r["source"]), r["amount"], ""])
    for r in db("SELECT * FROM expenses WHERE user_id=?", (session["uid"],)):
        w.writerow(["Expense", r["spent_on"], safe(r["category"]), r["amount"], safe(r["note"])])
    return app.response_class(out.getvalue(), mimetype="text/csv",
                              headers={"Content-Disposition": "attachment; filename=report.csv"})

TABLES = {"expense": ("expenses", "category", "spent_on"), "income": ("income", "source", "got_on")}

@app.route("/edit/<kind>/<int:rid>", methods=["GET", "POST"])
def edit(kind, rid):
    if not session.get("uid") or kind not in TABLES:
        return redirect("/login")
    table, label, day = TABLES[kind]
    where, key = "WHERE rowid=? AND user_id=?", (rid, session["uid"])
    rows = db(f"SELECT * FROM {table} {where}", key)
    if not rows:
        abort(404)
    if request.method == "POST":
        f = request.form
        if "delete" in f:
            db(f"DELETE FROM {table} {where}", key)
            flash("Entry deleted.")
        elif num("amount") and f["label"].strip() and f["day"]:
            db(f"UPDATE {table} SET amount=?, {label}=?, {day}=? {where}",
               (num("amount"), f["label"].strip()[:30], f["day"], *key))
            flash("Entry updated.")
        else:
            flash("Enter valid details.")
        return redirect("/")
    r = rows[0]
    return render_template("edit.html", amount=r["amount"], label=r[label], day=r[day])

@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect("/login")

if __name__ == "__main__":
    app.run(debug=True)
