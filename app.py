import os
import secrets
from contextlib import closing
from functools import wraps
import psycopg2
from psycopg2.extensions import make_dsn
from flask import Flask, abort, flash, jsonify, redirect, render_template, render_template_string, request, session, url_for
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
configured_secret = os.getenv("SECRET_KEY")
if configured_secret and len(configured_secret) < 32:
    raise RuntimeError("SECRET_KEY must have at least 32 characters")
app.secret_key = configured_secret or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("SESSION_COOKIE_SECURE") == "1",
)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

def database_dsn(url, host):
    if url or not host:
        return url
    return make_dsn(host=host, dbname=os.environ["POSTGRES_DB"], user=os.environ["POSTGRES_USER"],
                    password=os.environ["POSTGRES_PASSWORD"])


WRITE_DB = database_dsn(os.getenv("PRIMARY_DB_URL") or os.getenv("WRITE_DB_URL"), os.getenv("PRIMARY_DB_HOST"))
READ_DB = database_dsn(os.getenv("STANDBY_DB_URL") or os.getenv("READ_DB_URL"), os.getenv("STANDBY_DB_HOST"))
GITHUB_REPO_URL = os.getenv("GITHUB_REPO_URL", "")
MIN_ADMIN_PASSWORD_LENGTH = 16
PROJECT_FIELDS = (
    ("problem_solution", "Мәселе және MVP шешімі", 4),
    ("target_audience", "Мақсатты аудитория", 4),
    ("market_analysis", "Нарық талдауы және TAM SAM SOM есебі", 13),
    ("competitors", "Бәсекелестерді салыстыру", 12),
    ("mvp_conclusion", "MVP қорытындысы және келесі итерация", 9),
)


def get_write_conn():
    return psycopg2.connect(WRITE_DB, connect_timeout=3)


def get_read_conn():
    return psycopg2.connect(READ_DB, connect_timeout=3)


def _run_scalar_query(db_url, sql, read_only=False):
    conn = psycopg2.connect(db_url, connect_timeout=3)
    try:
        if read_only:
            conn.set_session(readonly=True, autocommit=True)
        cur = conn.cursor()
        cur.execute(sql)
        row = cur.fetchone()
        cur.close()
        return row[0] if row else None
    finally:
        conn.close()


# Health endpoint для проверки web-инстанса, PostgreSQL Primary и PostgreSQL Standby
@app.get("/health")
def health():
    instance_name = os.getenv("HOSTNAME", "unknown")
    try:
        primary_recovery = _run_scalar_query(WRITE_DB, "SELECT pg_is_in_recovery()", read_only=False)
        standby_recovery = _run_scalar_query(READ_DB, "SELECT pg_is_in_recovery()", read_only=True)

        if primary_recovery is not False or standby_recovery is not True:
            return jsonify({
                "status": "degraded",
                "instance": instance_name,
                "primary_recovery": primary_recovery,
                "standby_recovery": standby_recovery,
            }), 503

        return jsonify({
            "status": "ok",
            "instance": instance_name,
            "primary_recovery": primary_recovery,
            "standby_recovery": standby_recovery,
        }), 200
    except psycopg2.Error:
        app.logger.exception("Database health check failed")
        return jsonify({
            "status": "error",
            "instance": instance_name,
        }), 503


def init_admin():
    password = os.getenv("ADMIN_PASSWORD")
    if not WRITE_DB or not password:
        return
    if len(password) < MIN_ADMIN_PASSWORD_LENGTH:
        raise RuntimeError(f"ADMIN_PASSWORD must have at least {MIN_ADMIN_PASSWORD_LENGTH} characters")

    email = "admin@campus.kz"
    with closing(get_write_conn()) as conn, conn, conn.cursor() as cur:
        cur.execute("SELECT role, password_hash FROM users WHERE email = %s", (email,))
        row = cur.fetchone()
        if row and row[0] == "admin" and check_password_hash(row[1], password):
            return
        cur.execute("""
            INSERT INTO users (email, password_hash, full_name, role)
            VALUES (%s, %s, 'Жүйе әкімшісі', 'admin')
            ON CONFLICT (email) DO UPDATE SET password_hash = EXCLUDED.password_hash
            WHERE users.role = 'admin'
            RETURNING id
        """, (email, generate_password_hash(password)))
        if cur.fetchone() is None:
            raise RuntimeError("The demo admin email already belongs to a regular user")


init_admin()


# CSRF қорғанысы
@app.before_request
def csrf_protect():
    if request.endpoint == "health":
        return
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(16)
    if request.method == "POST":
        token = request.form.get("csrf_token")
        if not token or not secrets.compare_digest(token.encode(), session["csrf_token"].encode()):
            abort(400, description="CSRF токені қате немесе жарамсыз!")


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            flash("Бұл бетке өту үшін жүйеге кіріңіз.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login"))
        if session.get("role") != "admin":
            abort(403)
        return view(*args, **kwargs)
    return wrapped


# Ортақ HTML шаблоны
BASE_HTML = """
<!DOCTYPE html>
<html lang="kk">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{{ title }} — Smart Campus</title>
<link rel="stylesheet" href="{{ url_for('static', filename='style.css', v=3) }}">
<script src="{{ url_for('static', filename='site.js') }}" defer></script>
</head>
<body>
<header>
    <div class="nav">
        <a href="/" class="logo">🎓 Smart Campus</a>
        <div class="links">
            <a href="/">Басты бет</a>
            <a href="/products">Каталог</a>
            <a href="/about">Жоба туралы</a>
            <a href="/survey">Сауалнама</a>
            <a href="/contacts">Байланыстар</a>
            {% if session.get('role') == 'admin' %}
                <a href="{{ url_for('admin_project') }}" class="admin-link">Жоба паспорты</a>
                <a href="/admin/products" class="admin-link">⚙️ Өнімдер</a>
                <a href="/admin/offices" class="admin-link">🏢 Кеңселер</a>
                <a href="/admin/users" class="admin-link">👥 Пайдаланушылар</a>
                <a href="/admin/surveys" class="admin-link">📊 Жауаптар</a>
            {% endif %}
            {% if session.get('user_id') %}
                <a href="/profile">👤 {{ session.get('full_name') }}</a>
                <form method="post" action="{{ url_for('logout') }}">
                    <input type="hidden" name="csrf_token" value="{{ session['csrf_token'] }}">
                    <button type="submit" class="nav-logout">Шығу</button>
                </form>
            {% else %}
                <a href="/login">Кіру</a>
                <a href="/register" class="nav-register">Тіркелу</a>
            {% endif %}
        </div>
    </div>
</header>

<div class="container">
    {% with messages = get_flashed_messages(with_categories=true) %}
        {% for category, msg in messages %}
            <div class="alert alert-{{ category }}">{{ msg }}</div>
        {% endfor %}
    {% endwith %}
    {{ content | safe }}
</div>

<footer>
    &copy; 2026 Smart Campus Portal | PostgreSQL Primary-Standby Replication
</footer>
</body>
</html>
"""


def render_page(title, content, **kwargs):
    inner = render_template_string(content, csrf_token=session.get("csrf_token"), **kwargs)
    return render_template_string(BASE_HTML, title=title, content=inner)


@app.get("/about")
def about():
    content = render_template("about.html")
    return render_template_string(BASE_HTML, title="Жоба туралы", content=content)


@app.route("/admin/project", methods=["GET", "POST"])
@admin_required
def admin_project():
    fields = ("project_name", *(field for field, _, _ in PROJECT_FIELDS))
    status = 200
    try:
        with closing(get_write_conn()) as conn, conn, conn.cursor() as cur:
            if request.method == "POST":
                profile = {field: request.form.get(field, "").strip() for field in fields}
                if any(not profile[field] or len(profile[field]) > (160 if field == "project_name" else 8000)
                       for field in fields):
                    flash("Барлық өрісті толтырып, рұқсат етілген ұзындықты сақтаңыз.", "error")
                    status = 400
                else:
                    cur.execute("""
                        INSERT INTO project_profile (id, project_name, problem_solution, target_audience,
                            market_analysis, competitors, mvp_conclusion)
                        VALUES (1, %(project_name)s, %(problem_solution)s, %(target_audience)s,
                            %(market_analysis)s, %(competitors)s, %(mvp_conclusion)s)
                        ON CONFLICT (id) DO UPDATE SET
                            project_name = EXCLUDED.project_name,
                            problem_solution = EXCLUDED.problem_solution,
                            target_audience = EXCLUDED.target_audience,
                            market_analysis = EXCLUDED.market_analysis,
                            competitors = EXCLUDED.competitors,
                            mvp_conclusion = EXCLUDED.mvp_conclusion,
                            updated_at = CURRENT_TIMESTAMP
                    """, profile)
            else:
                cur.execute("""
                    SELECT project_name, problem_solution, target_audience, market_analysis, competitors, mvp_conclusion
                    FROM project_profile WHERE id = 1
                """)
                profile = dict(zip(fields, cur.fetchone() or ()))
    except psycopg2.Error:
        app.logger.exception("Project profile database operation failed")
        abort(503, description="Жоба паспорты уақытша қолжетімсіз.")

    if request.method == "POST" and status == 200:
        flash("Жоба паспорты сақталды.", "success")
        return redirect(url_for("admin_project"))

    content = render_template("admin_project.html", profile=profile, fields=PROJECT_FIELDS,
                              csrf_token=session["csrf_token"])
    return render_template_string(BASE_HTML, title="Жоба паспорты", content=content), status


# 1. БАСТЫ БЕТ (GET /)
@app.route("/")
def index():
    content = """
    <div class="card hero">
        <h1 class="hero-title">Smart Campus</h1>
        <p class="hero-summary">
            Кампус қызметтерін бір жерден табыңыз. Кітапхана мен студенттік қолдау туралы біліп, керек кеңсені картадан қараңыз.
        </p>
        <a href="/products" class="btn btn-inverse">Қызметтерді көру</a>
    </div>
    <div class="grid">
        <div class="card">
            <h3>Кітапхана</h3>
            <p class="muted">Кітапты, оқу залын және топтық жұмыс орнын қалай табуға болатынын біліңіз.</p>
        </div>
        <div class="card">
            <h3>Студенттік қолдау</h3>
            <p class="muted">Бейімделу, анықтама алу және кампус ішіндегі бағыттар бойынша ақпарат табыңыз.</p>
        </div>
        <div class="card">
            <h3>Кері байланыс</h3>
            <p class="muted">Пайдаланған қызметіңізді бағалап, келесі нұсқада нені жақсарту керегін айтыңыз.</p>
        </div>
    </div>
    """
    return render_page("Басты бет", content)


# 2. ТІРКЕЛУ, КІРУ, ШЫҒУ (/register, /login, /logout)
@app.route("/register", methods=["GET", "POST"])
def register():
    lab_target_audience = False
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        lab_target_audience = request.form.get("lab_target_audience") == "yes"

        if not full_name or not email or not password:
            flash("Барлық міндетті өрістерді толтырыңыз!", "error")
        elif password != confirm:
            flash("Парольдер сәйкес келмейді!", "error")
        elif len(password) < 6:
            flash("Пароль кемінде 6 таңбадан тұруы тиіс!", "error")
        else:
            pw_hash = generate_password_hash(password)
            try:
                with closing(get_write_conn()) as conn, conn, conn.cursor() as cur:
                    cur.execute("""
                        INSERT INTO users (email, password_hash, full_name, role,
                                           registered_via_site, lab_target_audience)
                        VALUES (%s, %s, %s, 'user', true, %s)
                    """, (email, pw_hash, full_name, lab_target_audience))
                flash("Тіркелу сәтті аяқталды! Енді жүйеге кіріңіз.", "success")
                return redirect(url_for("login"))
            except psycopg2.IntegrityError:
                flash("Бұл email тіркелген! Басқа email қолданыңыз.", "error")
            except Exception:
                app.logger.exception("Database operation failed in %s", request.endpoint)
                flash("Сұрауды орындау мүмкін болмады. Кейін қайталап көріңіз.", "error")

    content = """
    <div class="card register-card">
        <h2 class="form-title">Жаңа аккаунт тіркеу</h2>
        <form method="POST">
            <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
            <label for="full_name">Аты-жөніңіз *</label>
            <input id="full_name" name="full_name" required placeholder="Мысалы: Әлихан Бөкейхан">
            <label for="email">Email мекенжайы *</label>
            <input id="email" name="email" type="email" required placeholder="student@university.kz">
            <label for="password">Пароль (кемінде 6 таңба) *</label>
            <input id="password" name="password" type="password" required>
            <label for="confirm_password">Парольді растау *</label>
            <input id="confirm_password" name="confirm_password" type="password" required>
            <p class="registration-notice muted" id="registration-notice">
                Аты-жөніңіз бен email мекенжайыңыз аккаунт ашу және жүйеге кіру үшін қолданылады.
                Пароль хэш түрінде сақталады. Пилотқа қатысу ерікті, есепте тек жиынтық сан көрсетіледі.
            </p>
            <label class="registration-opt-in">
                <input type="checkbox" name="lab_target_audience" value="yes"
                       aria-describedby="registration-notice" {% if lab_target_audience %}checked{% endif %}>
                Мен ЕҰУ-дың бірінші курс студентімін және тіркелуімді пилот нәтижесіне қосуға келісемін.
            </label>
            <button type="submit" class="btn btn-block">Тіркелу</button>
        </form>
    </div>
    """
    return render_page("Тіркелу", content, lab_target_audience=lab_target_audience)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        try:
            conn = get_write_conn()
            cur = conn.cursor()
            cur.execute("SELECT id, email, password_hash, full_name, role FROM users WHERE email = %s", (email,))
            user = cur.fetchone()
            cur.close()
            conn.close()

            if (user and (user[4] != "admin" or len(password) >= MIN_ADMIN_PASSWORD_LENGTH)
                    and check_password_hash(user[2], password)):
                session.clear()
                session["user_id"] = user[0]
                session["email"] = user[1]
                session["full_name"] = user[3]
                session["role"] = user[4]
                flash(f"Қош келдіңіз, {user[3]}!", "success")
                return redirect(url_for("index"))
            else:
                flash("Email немесе пароль қате!", "error")
        except Exception:
            app.logger.exception("Database operation failed in %s", request.endpoint)
            flash("Сұрауды орындау мүмкін болмады. Кейін қайталап көріңіз.", "error")

    content = """
    <div class="card login-card">
        <h2 class="form-title">Жүйеге кіру</h2>
        <form method="POST">
            <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
            <label for="email">Email *</label>
            <input id="email" name="email" type="email" required placeholder="admin@campus.kz">
            <label for="password">Пароль *</label>
            <input id="password" name="password" type="password" autocomplete="current-password" required>
            <button type="submit" class="btn btn-block">Кіру</button>
        </form>
    </div>
    """
    return render_page("Кіру", content)


@app.post("/logout")
def logout():
    session.clear()
    flash("Сіз жүйеден сәтті шықтыңыз.", "success")
    return redirect(url_for("index"))


@app.route("/profile")
@login_required
def profile():
    content = """
    <div class="card narrow-card">
        <h2>Жеке профиль</h2>
        <p class="section-form"><b>Аты-жөні:</b> {{ session.get('full_name') }}</p>
        <p><b>Email:</b> {{ session.get('email') }}</p>
        <p><b>Рөлі:</b> {{ session.get('role') }}</p>
    </div>
    """
    return render_page("Жеке профиль", content)


# 3. КАТАЛОГ ЖӘНЕ ӨНІМ БЕТІ (Standby серверінен оқу)
@app.route("/products")
def products():
    q = request.args.get("q", "").strip()
    items = []
    try:
        conn = get_read_conn()
        cur = conn.cursor()
        if q:
            cur.execute("""
                SELECT slug, name, summary, price, image_url FROM products
                WHERE is_active = true AND (name ILIKE %s OR summary ILIKE %s)
                ORDER BY id DESC
            """, (f"%{q}%", f"%{q}%"))
        else:
            cur.execute("SELECT slug, name, summary, price, image_url FROM products WHERE is_active = true ORDER BY id DESC")
        items = cur.fetchall()
        cur.close()
        conn.close()
    except Exception:
        app.logger.exception("Database operation failed in %s", request.endpoint)
        flash("Сұрауды орындау мүмкін болмады. Кейін қайталап көріңіз.", "error")

    content = """
    <div class="card">
        <div class="catalog-header">
            <div>
                <h2>📦 Өнімдер каталогы</h2>
                <small class="muted">Деректер көзі: PostgreSQL Standby (Read-only)</small>
            </div>
            <form method="GET" class="catalog-search">
                <input name="q" value="{{ q }}" placeholder="Өнім атауы бойынша іздеу..." class="search-field">
                <button type="submit" class="btn">Іздеу</button>
            </form>
        </div>
    </div>
    <div class="grid">
        {% for p in items %}
        <div class="card">
            {% if p[4] %}
                <img src="{{ p[4] }}" alt="{{ p[1] }}" class="prod-img" loading="lazy">
            {% endif %}
            <h3>{{ p[1] }}</h3>
            <p class="product-summary">{{ p[2] }}</p>
            <p class="product-price">
                {{ "{:,.0f}".format(p[3]) if p[3] else "Келісімді" }} ₸
            </p>
            <a href="/products/{{ p[0] }}" class="btn">Толық бетке өту</a>
        </div>
        {% else %}
        <div class="card"><p>Белсенді өнімдер табылмады.</p></div>
        {% endfor %}
    </div>
    """
    return render_page("Каталог", content, items=items, q=q)


@app.route("/products/<slug>")
def product_detail(slug):
    product = None
    try:
        conn = get_read_conn()
        cur = conn.cursor()
        cur.execute("SELECT id, slug, name, summary, description, price, image_url FROM products WHERE slug = %s AND is_active = true", (slug,))
        product = cur.fetchone()
        cur.close()
        conn.close()
    except Exception:
        app.logger.exception("Database operation failed in %s", request.endpoint)
        flash("Сұрауды орындау мүмкін болмады. Кейін қайталап көріңіз.", "error")

    if not product:
        abort(404)

    paragraphs = product[4].split("\n\n")
    content = """
    <div class="card">
        <a href="/products" class="back-link">← Каталогқа қайту</a>
        <div class="product-detail-grid">
            {% if product[6] %}
                <div>
                    <img src="{{ product[6] }}" alt="{{ product[2] }}" class="product-detail-image">
                </div>
            {% endif %}
            <div>
                <h1 class="product-detail-title">{{ product[2] }}</h1>
                <p class="product-detail-price">
                    Бағасы: {{ "{:,.0f}".format(product[5]) if product[5] else "Сұраныс бойынша" }} ₸
                </p>
                {% for para in paragraphs %}
                    <p class="product-description">{{ para }}</p>
                {% endfor %}
                <div class="product-actions">
                    <a href="/survey?product_id={{ product[0] }}" class="btn">⭐ Пікір қалдыру (Сауалнама)</a>
                    <a href="/contacts" class="btn btn-dark">📞 Кеңес алу</a>
                </div>
            </div>
        </div>
    </div>
    """
    return render_page(product[2], content, product=product, paragraphs=paragraphs)


# 4. САУАЛНАМА (GET/POST /survey -> Primary DB)
@app.route("/survey", methods=["GET", "POST"])
def survey():
    if request.method == "POST":
        if not session.get("user_id"):
            return redirect(url_for("login"))
        product_id = request.form.get("product_id")
        rating = request.form.get("rating")
        intent = request.form.get("intent", "").strip()
        comment = request.form.get("comment", "").strip()

        if not product_id or not rating or not intent:
            flash("Барлық міндетті өрістерді толтырыңыз!", "error")
        else:
            try:
                rating_int = int(rating)
                if not (1 <= rating_int <= 5):
                    raise ValueError("Баға 1 мен 5 аралығында болуы тиіс.")
                conn = get_write_conn()
                cur = conn.cursor()
                cur.execute(
                    "INSERT INTO survey_responses (user_id, product_id, rating, intent, comment) VALUES (%s, %s, %s, %s, %s)",
                    (session["user_id"], product_id, rating_int, intent, comment)
                )
                conn.commit()
                cur.close()
                conn.close()
                flash("Сауалнама жауабыңыз сәтті сақталды! Рақмет!", "success")
                return redirect(url_for("products"))
            except Exception:
                app.logger.exception("Database operation failed in %s", request.endpoint)
                flash("Сұрауды орындау мүмкін болмады. Кейін қайталап көріңіз.", "error")

    selected_id = request.args.get("product_id", "")
    prods = []
    try:
        conn = get_read_conn()
        cur = conn.cursor()
        cur.execute("SELECT id, name FROM products WHERE is_active = true ORDER BY name")
        prods = cur.fetchall()
        cur.close()
        conn.close()
    except Exception:
        pass

    content = """
    <div class="card narrow-card">
        <h2 class="survey-title">Кампус қызметтері туралы сауалнама</h2>
        <p>Қызметті қаншалықты оңай тапқаныңызды және қай тұсын жақсартуға болатынын айтыңыз.</p>
        {% if session.get('user_id') %}
        <form method="POST">
            <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
            <label for="product_id">Өнімді таңдаңыз *</label>
            <select id="product_id" name="product_id" required>
                <option value="">-- Таңдаңыз --</option>
                {% for p in prods %}
                    <option value="{{ p[0] }}" {% if selected_id == p[0]|string %}selected{% endif %}>{{ p[1] }}</option>
                {% endfor %}
            </select>
            <label for="rating">Бағалау (1–5) *</label>
            <select id="rating" name="rating" required>
                <option value="5">5 — Өте жақсы</option>
                <option value="4">4 — Жақсы</option>
                <option value="3">3 — Қанағаттанарлық</option>
                <option value="2">2 — Нашар</option>
                <option value="1">1 — Өте нашар</option>
            </select>
            <label for="intent">Қолдану ниетіңіз *</label>
            <select id="intent" name="intent" required>
                <option value="Енгізуді жоспарлаймыз">Университетке енгізуді жоспарлаймыз</option>
                <option value="Демо нұсқасын сынау">Демо нұсқасын сынап көргім келеді</option>
                <option value="Тек танысу">Тек ақпарат ретінде танысудамын</option>
            </select>
            <label for="comment">Қосымша пікіріңіз</label>
            <textarea id="comment" name="comment" rows="4" placeholder="Ұсыныстарыңыз бен ескертулеріңіз..."></textarea>
            <button type="submit" class="btn btn-block">Жауапты жіберу</button>
        </form>
        {% else %}
        <a href="{{ url_for('login') }}" class="btn">Жауап беру үшін кіру</a>
        {% endif %}
    </div>
    """
    return render_page("Сауалнама", content, prods=prods, selected_id=selected_id)


# 5. БАЙЛАНЫСТАР ЖӘНЕ КАРТА (GET /contacts -> Standby DB)
@app.route("/contacts")
def contacts():
    offices = []
    try:
        conn = get_read_conn()
        cur = conn.cursor()
        cur.execute("SELECT id, name, address, latitude, longitude, phone, email FROM offices ORDER BY id")
        offices = cur.fetchall()
        cur.close()
        conn.close()
    except Exception:
        app.logger.exception("Database operation failed in %s", request.endpoint)
        flash("Сұрауды орындау мүмкін болмады. Кейін қайталап көріңіз.", "error")

    content = """
    <div class="card">
        <h2>Байланыстар және кампус картасы</h2>
        <p>Кампус кеңселерінің мекенжайы мен байланыс деректерін төменнен қараңыз. Қызмет туралы ұсынысыңыз болса, <a href="{{ url_for('survey') }}">сауалнамаға</a> жазыңыз.</p>
        {% if repo %}
        <p class="repository-line">
            <a href="{{ repo }}" target="_blank" rel="noopener noreferrer" class="repository-link">GitHub-тағы жоба репозиторийі</a>
        </p>
        {% endif %}
    </div>
    <div class="grid">
        {% for o in offices %}
        <div class="card">
            <h3>{{ o[1] }}</h3>
            <p class="office-address"><b>Мекенжай:</b> {{ o[2] }}</p>
            <p><b>Телефон:</b> {{ o[5] or 'Көрсетілмеген' }}</p>
            <p><b>Email:</b> {{ o[6] or 'Көрсетілмеген' }}</p>
            <p class="office-coordinates">Координаттар: {{ o[3] }}, {{ o[4] }}</p>
            <iframe title="Кеңсе картасы — {{ o[1] }}" width="100%" height="250" class="office-map" loading="lazy"
                src="https://www.openstreetmap.org/export/embed.html?bbox={{ o[4]|float - 0.01 }},{{ o[3]|float - 0.01 }},{{ o[4]|float + 0.01 }},{{ o[3]|float + 0.01 }}&layer=mapnik&marker={{ o[3] }},{{ o[4] }}">
            </iframe>
        </div>
        {% else %}
        <div class="card"><p>Кеңселер туралы ақпарат әзірге жоқ.</p></div>
        {% endfor %}
    </div>
    """
    repo = GITHUB_REPO_URL if GITHUB_REPO_URL.startswith("https://github.com/") else ""
    return render_page("Байланыстар", content, offices=offices, repo=repo)


# 6. ӘКІМШІЛІК БӨЛІМ (/admin/*)
@app.route("/admin/products", methods=["GET", "POST"])
@admin_required
def admin_products():
    if request.method == "POST":
        action = request.form.get("action")
        try:
            conn = get_write_conn()
            cur = conn.cursor()
            if action == "create":
                slug = request.form.get("slug", "").strip()
                name = request.form.get("name", "").strip()
                summary = request.form.get("summary", "").strip()
                description = request.form.get("description", "").strip()
                price = request.form.get("price") or None
                image_url = request.form.get("image_url", "").strip()
                if not slug or not name or not summary or not description:
                    flash("Барлық міндетті өрістерді толтырыңыз!", "error")
                else:
                    cur.execute("""
                        INSERT INTO products (slug, name, summary, description, price, image_url, is_active)
                        VALUES (%s, %s, %s, %s, %s, %s, true)
                    """, (slug, name, summary, description, price, image_url))
                    conn.commit()
                    flash("Жаңа өнім Primary серверіне қосылды!", "success")
            elif action == "toggle":
                pid = request.form.get("id")
                cur.execute("UPDATE products SET is_active = NOT is_active WHERE id = %s", (pid,))
                conn.commit()
                flash("Өнім мәртебесі жаңартылды!", "success")
            elif action == "edit":
                pid = request.form.get("id")
                name = request.form.get("name", "").strip()
                summary = request.form.get("summary", "").strip()
                description = request.form.get("description", "").strip()
                price = request.form.get("price") or None
                cur.execute("""
                    UPDATE products SET name=%s, summary=%s, description=%s, price=%s WHERE id=%s
                """, (name, summary, description, price, pid))
                conn.commit()
                flash("Өнім деректері сәтті өзгертілді!", "success")
            cur.close()
            conn.close()
        except Exception:
            app.logger.exception("Database operation failed in %s", request.endpoint)
            flash("Сұрауды орындау мүмкін болмады. Кейін қайталап көріңіз.", "error")
        return redirect(url_for("admin_products"))

    prods = []
    try:
        conn = get_write_conn()
        cur = conn.cursor()
        cur.execute("SELECT id, slug, name, summary, description, price, is_active FROM products ORDER BY id DESC")
        prods = cur.fetchall()
        cur.close()
        conn.close()
    except Exception:
        app.logger.exception("Database operation failed in %s", request.endpoint)
        flash("Сұрауды орындау мүмкін болмады. Кейін қайталап көріңіз.", "error")

    content = """
    <div class="card">
        <h2>⚙️ Админ: Жаңа өнім қосу (Primary DB)</h2>
        <form method="POST" class="section-form">
            <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
            <input type="hidden" name="action" value="create">
            <div class="grid">
                <div>
                    <label for="slug">Бірегей Slug (латынша) *</label>
                    <input id="slug" name="slug" required placeholder="smart-library-2026">
                </div>
                <div>
                    <label for="name">Өнім атауы *</label>
                    <input id="name" name="name" required placeholder="Ақылды кітапхана жүйесі">
                </div>
                <div>
                    <label for="price">Бағасы (₸)</label>
                    <input id="price" name="price" type="number" step="0.01" placeholder="120000">
                </div>
                <div>
                    <label for="image_url">Сурет сілтемесі (URL)</label>
                    <input id="image_url" name="image_url" placeholder="https://...">
                </div>
            </div>
            <label for="summary">Қысқаша сипаттама *</label>
            <input id="summary" name="summary" required maxlength="300">
            <label for="description">Толық сипаттама (кемінде екі абзац) *</label>
            <textarea id="description" name="description" rows="4" required></textarea>
            <button type="submit" class="btn">Өнімді жариялау</button>
        </form>
    </div>

    <div class="card">
        <h2>📋 Барлық өнімдерді басқару</h2>
        <div class="table-scroll" tabindex="0" role="region" aria-label="Өнімдер">
            <table>
                <thead>
                    <tr><th>ID</th><th>Slug</th><th>Атауы / Өңдеу</th><th>Мәртебесі</th><th>Әрекет</th></tr>
                </thead>
                <tbody>
                    {% for p in prods %}
                    <tr>
                        <td>{{ p[0] }}</td>
                        <td>{{ p[1] }}</td>
                        <td>
                            <form method="POST" class="table-form">
                                <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
                                <input type="hidden" name="action" value="edit">
                                <input type="hidden" name="id" value="{{ p[0] }}">
                                <input name="name" value="{{ p[2] }}" required class="table-field">
                                <input name="summary" value="{{ p[3] }}" required class="table-field">
                                <textarea name="description" rows="2" required class="table-field">{{ p[4] }}</textarea>
                                <input name="price" type="number" step="0.01" value="{{ p[5] or '' }}" class="table-field">
                                <button type="submit" class="btn btn-sm">Сақтау</button>
                            </form>
                        </td>
                        <td>{{ "✅ Белсенді" if p[6] else "🚫 Жасырын" }}</td>
                        <td>
                            <form method="POST" class="table-form">
                                <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
                                <input type="hidden" name="action" value="toggle">
                                <input type="hidden" name="id" value="{{ p[0] }}">
                                <button type="submit" class="btn btn-sm btn-secondary">
                                    {{ "Жасыру" if p[6] else "Жариялау" }}
                                </button>
                            </form>
                        </td>
                    </tr>
                    {% endfor %}
                </tbody>
            </table>
        </div>
    </div>
    """
    return render_page("Өнімдерді басқару", content, prods=prods)


@app.route("/admin/offices", methods=["GET", "POST"])
@admin_required
def admin_offices():
    if request.method == "POST":
        action = request.form.get("action")
        try:
            conn = get_write_conn()
            cur = conn.cursor()
            if action == "create":
                cur.execute("""
                    INSERT INTO offices (name, address, latitude, longitude, phone, email)
                    VALUES (%s, %s, %s, %s, %s, %s)
                """, (
                    request.form.get("name"), request.form.get("address"),
                    request.form.get("latitude"), request.form.get("longitude"),
                    request.form.get("phone"), request.form.get("email")
                ))
                conn.commit()
                flash("Жаңа кеңсе қосылды!", "success")
            elif action == "delete":
                cur.execute("DELETE FROM offices WHERE id = %s", (request.form.get("id"),))
                conn.commit()
                flash("Кеңсе өшірілді!", "success")
            cur.close()
            conn.close()
        except Exception:
            app.logger.exception("Database operation failed in %s", request.endpoint)
            flash("Сұрауды орындау мүмкін болмады. Кейін қайталап көріңіз.", "error")
        return redirect(url_for("admin_offices"))

    offices = []
    try:
        conn = get_write_conn()
        cur = conn.cursor()
        cur.execute("SELECT id, name, address, latitude, longitude, phone, email FROM offices ORDER BY id DESC")
        offices = cur.fetchall()
        cur.close()
        conn.close()
    except Exception:
        pass

    content = """
    <div class="card">
        <h2>🏢 Жаңа кеңсе қосу</h2>
        <form method="POST" class="section-form">
            <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
            <input type="hidden" name="action" value="create">
            <div class="grid">
                <div><label>Кеңсе атауы *</label><input name="name" required></div>
                <div><label>Мекенжай *</label><input name="address" required></div>
                <div><label>Ендік (Latitude) *</label><input name="latitude" type="number" step="0.000001" required placeholder="51.128200"></div>
                <div><label>Бойлық (Longitude) *</label><input name="longitude" type="number" step="0.000001" required placeholder="71.430400"></div>
                <div><label>Телефон</label><input name="phone"></div>
                <div><label>Email</label><input name="email" type="email"></div>
            </div>
            <button type="submit" class="btn">Кеңсені сақтау</button>
        </form>
    </div>
    <div class="card">
        <h2>Кеңселер тізімі</h2>
        <div class="table-scroll" tabindex="0" role="region" aria-label="Кеңселер">
            <table>
                <thead><tr><th>Атауы</th><th>Мекенжай</th><th>Координаттар</th><th>Әрекет</th></tr></thead>
                <tbody>
                    {% for o in offices %}
                    <tr>
                        <td>{{ o[1] }}</td><td>{{ o[2] }}</td><td>{{ o[3] }}, {{ o[4] }}</td>
                        <td>
                            <form method="POST" data-confirm="Кеңсені өшіруді растайсыз ба?" class="table-form">
                                <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
                                <input type="hidden" name="action" value="delete">
                                <input type="hidden" name="id" value="{{ o[0] }}">
                                <button type="submit" class="btn btn-danger btn-sm">Жою</button>
                            </form>
                        </td>
                    </tr>
                    {% endfor %}
                </tbody>
            </table>
        </div>
    </div>
    """
    return render_page("Кеңселерді басқару", content, offices=offices)


@app.route("/admin/users")
@admin_required
def admin_users():
    users = []
    try:
        conn = get_read_conn()
        cur = conn.cursor()
        cur.execute("SELECT id, email, full_name, role, created_at FROM users ORDER BY id DESC")
        users = cur.fetchall()
        cur.close()
        conn.close()
    except Exception:
        app.logger.exception("Database operation failed in %s", request.endpoint)
        flash("Сұрауды орындау мүмкін болмады. Кейін қайталап көріңіз.", "error")

    content = """
    <div class="card">
        <h2>👥 Тіркелген пайдаланушылар (Standby DB)</h2>
        <small class="muted">Қауіпсіздік талабы бойынша құпия сөздер мен хэштер жасырылған.</small>
        <div class="table-scroll" tabindex="0" role="region" aria-label="Пайдаланушылар">
            <table>
                <thead><tr><th>ID</th><th>Аты-жөні</th><th>Email</th><th>Рөлі</th><th>Тіркелген уақыты</th></tr></thead>
                <tbody>
                    {% for u in users %}
                    <tr><td>{{ u[0] }}</td><td>{{ u[2] }}</td><td>{{ u[1] }}</td><td><b>{{ u[3] }}</b></td><td>{{ u[4] }}</td></tr>
                    {% endfor %}
                </tbody>
            </table>
        </div>
    </div>
    """
    return render_page("Пайдаланушылар", content, users=users)


@app.route("/admin/surveys", methods=["GET", "POST"])
@admin_required
def admin_surveys():
    if request.method == "POST" and request.form.get("action") == "delete":
        try:
            conn = get_write_conn()
            cur = conn.cursor()
            cur.execute("DELETE FROM survey_responses WHERE id = %s", (request.form.get("id"),))
            conn.commit()
            cur.close()
            conn.close()
            flash("Сауалнама жауабы жойылды.", "success")
        except Exception:
            app.logger.exception("Database operation failed in %s", request.endpoint)
            flash("Сұрауды орындау мүмкін болмады. Кейін қайталап көріңіз.", "error")
        return redirect(url_for("admin_surveys"))

    prod_filter = request.args.get("product_id", "")
    rating_filter = request.args.get("rating", "")
    responses = []
    prods = []
    try:
        conn = get_read_conn()
        cur = conn.cursor()
        cur.execute("SELECT id, name FROM products ORDER BY name")
        prods = cur.fetchall()

        query = """
            SELECT sr.id, u.full_name, p.name, sr.rating, sr.intent, sr.comment, sr.created_at
            FROM survey_responses sr
            LEFT JOIN users u ON sr.user_id = u.id
            JOIN products p ON sr.product_id = p.id
            WHERE 1=1
        """
        params = []
        if prod_filter:
            query += " AND sr.product_id = %s"
            params.append(prod_filter)
        if rating_filter:
            query += " AND sr.rating = %s"
            params.append(rating_filter)
        query += " ORDER BY sr.id DESC"

        cur.execute(query, tuple(params))
        responses = cur.fetchall()
        cur.close()
        conn.close()
    except Exception:
        app.logger.exception("Database operation failed in %s", request.endpoint)
        flash("Сұрауды орындау мүмкін болмады. Кейін қайталап көріңіз.", "error")

    content = """
    <div class="card">
        <h2>📊 Сауалнама жауаптары (Standby DB)</h2>
        <form method="GET" class="survey-filters">
            <select name="product_id" class="product-filter">
                <option value="">Барлық өнімдер</option>
                {% for p in prods %}
                    <option value="{{ p[0] }}" {% if prod_filter == p[0]|string %}selected{% endif %}>{{ p[1] }}</option>
                {% endfor %}
            </select>
            <select name="rating" class="rating-filter">
                <option value="">Барлық бағалар</option>
                {% for r in [5,4,3,2,1] %}
                    <option value="{{ r }}" {% if rating_filter == r|string %}selected{% endif %}>{{ r }} жұлдыз</option>
                {% endfor %}
            </select>
            <button type="submit" class="btn">Сүзгілеу</button>
            <a href="/admin/surveys" class="btn btn-muted">Тазарту</a>
        </form>
        <div class="table-scroll" tabindex="0" role="region" aria-label="Сауалнама жауаптары">
            <table>
                <thead><tr><th>ID</th><th>Пайдаланушы</th><th>Өнім</th><th>Баға</th><th>Ниет</th><th>Пікір</th><th>Әрекет</th></tr></thead>
                <tbody>
                    {% for r in responses %}
                    <tr>
                        <td>{{ r[0] }}</td>
                        <td>{{ r[1] or 'Аноним' }}</td>
                        <td>{{ r[2] }}</td>
                        <td><b>{{ r[3] }} / 5</b></td>
                        <td>{{ r[4] }}</td>
                        <td>{{ r[5] or '-' }}</td>
                        <td>
                            <form method="POST" data-confirm="Бұл жауапты жоюды растайсыз ба?" class="table-form">
                                <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
                                <input type="hidden" name="action" value="delete">
                                <input type="hidden" name="id" value="{{ r[0] }}">
                                <button type="submit" class="btn btn-danger btn-sm">Жою</button>
                            </form>
                        </td>
                    </tr>
                    {% else %}
                    <tr><td colspan="7">Жауаптар табылмады.</td></tr>
                    {% endfor %}
                </tbody>
            </table>
        </div>
    </div>
    """
    return render_page("Сауалнама жауаптары", content, responses=responses, prods=prods, prod_filter=prod_filter, rating_filter=rating_filter)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
