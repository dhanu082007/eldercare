import os
import time
import threading
import base64
import urllib.parse
import urllib.request
import urllib.error
from xml.sax.saxutils import escape as xml_escape
from datetime import datetime, date, timedelta
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, session
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "change-this-development-key")
app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv("DATABASE_URL", "sqlite:///eldercare.db")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db = SQLAlchemy(app)

# Background missed-task monitor. Calls/SMS are sent only when Twilio credentials
# are configured in the server environment; no existing account/settings are changed.
_alert_lock = threading.Lock()

FOOD_GUIDE = {
    "Diabetes": {
        "description": "High blood glucose levels due to problems with insulin production or use.",
        "consume": "Millets, oats, green vegetables, beans, whole grains and moderate portions of fruit.",
        "limit": "Sugary drinks, sweets, cakes, refined grains and excessive portions of white rice."
    },
    "Hypertension": {
        "description": "Blood pressure remains consistently higher than normal.",
        "consume": "Vegetables, fruits, beans, oats and unsalted nuts, where suitable.",
        "limit": "Excess salt, pickles, papad, packaged snacks and highly processed foods."
    },
    "Heart disease": {
        "description": "Conditions affecting the heart and its ability to pump blood.",
        "consume": "Oats, vegetables, fruits, whole grains, walnuts and fish if appropriate.",
        "limit": "Deep-fried foods, excess saturated fat, processed meat and highly processed foods."
    },
    "Osteoporosis": {
        "description": "Bones become weak and fragile, increasing fracture risk.",
        "consume": "Milk, curd, paneer, ragi, sesame seeds and other suitable calcium-rich foods.",
        "limit": "Excess salt and excessive caffeine."
    },
    "Chronic Kidney Disease": {
        "description": "A gradual reduction in kidney function.",
        "consume": "A diet selected according to kidney function, blood tests and clinician advice.",
        "limit": "Salt and foods high in potassium, phosphorus or protein only when the clinician restricts them."
    },
    "Anaemia": {
        "description": "Reduced healthy red blood cells or haemoglobin.",
        "consume": "Lentils, beans, leafy vegetables, eggs and iron-rich foods; vitamin-C foods can aid absorption.",
        "limit": "Tea or coffee immediately alongside iron-rich meals."
    },
    "Osteoarthritis": {
        "description": "Joint cartilage wears down, causing pain and stiffness.",
        "consume": "Vegetables, fruits, whole grains, fish and adequate protein.",
        "limit": "Excessive sugary foods and highly processed fried foods."
    },
    "COPD": {
        "description": "A long-term lung condition that can make breathing difficult.",
        "consume": "Suitable protein sources, fruits and vegetables; smaller meals may help some people.",
        "limit": "Foods that trigger bloating or worsen individual symptoms."
    },
    "Constipation": {
        "description": "Difficulty passing stools due to reduced bowel movement or other causes.",
        "consume": "Papaya, guava, vegetables, oats, whole grains and adequate fluids if permitted.",
        "limit": "Excessive processed foods and low-fibre eating patterns."
    },
    "Gout": {
        "description": "Uric acid crystals can accumulate in joints.",
        "consume": "Low-fat dairy, fruits, vegetables, rice and whole grains.",
        "limit": "Organ meat, excessive red meat, certain seafood and sugary drinks."
    }
}

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="family")

class Patient(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    age = db.Column(db.Integer, nullable=False)
    phone = db.Column(db.String(30), default="")
    family_phone = db.Column(db.String(30), default="")
    diseases = db.Column(db.Text, default="")
    family_user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    caretaker_name = db.Column(db.String(100), default="")
    caretaker_phone = db.Column(db.String(30), default="")
    doctor_name = db.Column(db.String(100), default="")
    doctor_phone = db.Column(db.String(30), default="")
    doctor_notes = db.Column(db.Text, default="")

class Medicine(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey("patient.id"), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    dose = db.Column(db.String(100), nullable=False)
    quantity = db.Column(db.String(50), default="1 tablet")
    time = db.Column(db.String(5), nullable=False)
    food_relation = db.Column(db.String(30), default="As prescribed")
    instructions = db.Column(db.String(250), default="")
    stock_remaining = db.Column(db.Integer, default=0, nullable=False)
    active = db.Column(db.Boolean, default=True)

class Meal(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey("patient.id"), nullable=False)
    name = db.Column(db.String(80), nullable=False)
    time = db.Column(db.String(5), nullable=False)

class Appointment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey("patient.id"), nullable=False)
    doctor = db.Column(db.String(100), default="")
    scheduled_at = db.Column(db.DateTime, nullable=False)
    notes = db.Column(db.String(250), default="")

class Confirmation(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, nullable=False)
    item_type = db.Column(db.String(20), nullable=False)
    item_id = db.Column(db.Integer, nullable=False)
    due_date = db.Column(db.Date, nullable=False)
    confirmed_at = db.Column(db.DateTime, nullable=True)
    alert_sent = db.Column(db.Boolean, default=False)

def current_user():
    return db.session.get(User, session.get("user_id"))

def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_user():
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper

def owned_patient(patient_id):
    p = db.session.get(Patient, patient_id)
    u = current_user()
    if not p or not u or p.family_user_id != u.id:
        return None
    return p

def today_confirmation(patient_id, item_type, item_id):
    return Confirmation.query.filter_by(patient_id=patient_id, item_type=item_type,
        item_id=item_id, due_date=date.today()).first()

def _twilio_request(endpoint, fields):
    """Submit a form-encoded request to Twilio using server-side credentials."""
    sid = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
    token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
    if not sid or not token:
        raise RuntimeError("Twilio credentials are not configured")
    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/{endpoint}"
    payload = urllib.parse.urlencode(fields).encode("utf-8")
    auth = base64.b64encode(f"{sid}:{token}".encode()).decode()
    req = urllib.request.Request(url, data=payload, headers={
        "Authorization": f"Basic {auth}",
        "Content-Type": "application/x-www-form-urlencoded"
    })
    with urllib.request.urlopen(req, timeout=15) as response:
        return response.status


def notify_caregiver_for_missed_tasks(patient=None):
    """Call and SMS the caregiver once for each overdue, unconfirmed task."""
    sid = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
    token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
    from_number = os.getenv("TWILIO_FROM_NUMBER", "").strip()
    if not (sid and token and from_number):
        return
    if not _alert_lock.acquire(blocking=False):
        return
    try:
        patients = [patient] if patient else Patient.query.all()
        now = datetime.now()
        for p in patients:
            caregiver_phone = (p.family_phone or p.caretaker_phone or "").strip()
            if not caregiver_phone:
                continue
            scheduled_items = []
            scheduled_items.extend(("medicine", x) for x in Medicine.query.filter_by(patient_id=p.id, active=True).all())
            scheduled_items.extend(("meal", x) for x in Meal.query.filter_by(patient_id=p.id).all())
            for item_type, item in scheduled_items:
                try:
                    due = datetime.combine(date.today(), datetime.strptime(item.time, "%H:%M").time())
                except (TypeError, ValueError):
                    app.logger.warning("Invalid scheduled time for patient %s item %s", p.id, item.id)
                    continue
                if now <= due + timedelta(minutes=30):
                    continue
                confirmation = today_confirmation(p.id, item_type, item.id)
                if confirmation and confirmation.confirmed_at:
                    continue
                if confirmation and confirmation.alert_sent:
                    continue
                if not confirmation:
                    confirmation = Confirmation(patient_id=p.id, item_type=item_type,
                        item_id=item.id, due_date=date.today(), alert_sent=False)
                    db.session.add(confirmation)
                    db.session.flush()
                task_label = "medicine" if item_type == "medicine" else "meal"
                message = (f"ElderCare alert: {p.name} has not confirmed {item.name} "
                           f"({task_label}), scheduled at {item.time} today.")
                call_sent = sms_sent = False
                try:
                    _twilio_request("Calls.json", {
                        "To": caregiver_phone, "From": from_number,
                        "Twiml": f"<Response><Say>{xml_escape(message)}</Say></Response>"
                    })
                    call_sent = True
                except Exception:
                    app.logger.exception("Caregiver call failed for patient %s", p.id)
                try:
                    _twilio_request("Messages.json", {
                        "To": caregiver_phone, "From": from_number, "Body": message
                    })
                    sms_sent = True
                except Exception:
                    app.logger.exception("Caregiver SMS failed for patient %s", p.id)
                # Persist a single alert attempt if either channel accepted it. This
                # prevents repeat calls when one channel succeeds and the other fails.
                if call_sent or sms_sent:
                    confirmation.alert_sent = True
                    db.session.commit()
                else:
                    db.session.rollback()
    finally:
        _alert_lock.release()


def _missed_task_monitor():
    while True:
        try:
            with app.app_context():
                notify_caregiver_for_missed_tasks()
        except Exception:
            app.logger.exception("Missed-task caregiver monitor failed")
        time.sleep(30)


def start_missed_task_monitor():
    # Avoid starting two monitor threads under Flask's development reloader.
    if app.debug and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        return
    if not getattr(app, "_missed_task_monitor_started", False):
        app._missed_task_monitor_started = True
        threading.Thread(target=_missed_task_monitor, daemon=True,
                         name="eldercare-missed-task-monitor").start()


def status_for(patient_id, item_type, item_id, due_time):
    c = today_confirmation(patient_id, item_type, item_id)
    due = datetime.combine(date.today(), datetime.strptime(due_time, "%H:%M").time())
    if c and c.confirmed_at:
        return {"status": "Taken" if item_type == "medicine" else "Completed",
                "confirmed_at": c.confirmed_at.strftime("%I:%M %p"), "overdue": False}
    return {"status": "Missed" if datetime.now() > due + timedelta(minutes=30) else "Pending",
            "confirmed_at": None, "overdue": datetime.now() > due + timedelta(minutes=30)}

@app.route("/")
def index():
    if current_user():
        return redirect(url_for("dashboard"))
    return render_template("welcome.html")

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name, email, password = request.form["name"].strip(), request.form["email"].lower().strip(), request.form["password"]
        if User.query.filter_by(email=email).first():
            flash("An account with that email already exists.", "error")
        elif len(password) < 8:
            flash("Use a password with at least 8 characters.", "error")
        else:
            u = User(name=name, email=email, password_hash=generate_password_hash(password))
            db.session.add(u); db.session.commit()
            session["user_id"] = u.id
            flash("Account created. Add the patient profile to get started.", "success")
            return redirect(url_for("dashboard"))
    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = User.query.filter_by(email=request.form["email"].lower().strip()).first()
        if u and check_password_hash(u.password_hash, request.form["password"]):
            session["user_id"] = u.id
            return redirect(url_for("dashboard"))
        flash("Email or password is incorrect.", "error")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.route("/dashboard")
@login_required
def dashboard():
    u = current_user()
    patients = Patient.query.filter_by(family_user_id=u.id).all()
    patient_id = request.args.get("patient_id", type=int)
    p = owned_patient(patient_id) if patient_id else (patients[0] if patients else None)
    if p:
        meds = Medicine.query.filter_by(patient_id=p.id, active=True).order_by(Medicine.time).all()
        meals = Meal.query.filter_by(patient_id=p.id).order_by(Meal.time).all()
        appointments = Appointment.query.filter_by(patient_id=p.id).order_by(Appointment.scheduled_at).all()
    else:
        meds, meals, appointments = [], [], []
    return render_template("dashboard.html", user=u, patients=patients, patient=p,
        medicines=meds, meals=meals, appointments=appointments, food_guide=FOOD_GUIDE,
        status_for=status_for, date=date, datetime=datetime)

@app.route("/patient/add", methods=["POST"])
@login_required
def add_patient():
    p = Patient(name=request.form["name"].strip(), age=request.form.get("age", type=int),
        phone=request.form.get("phone",""), diseases=",".join(request.form.getlist("diseases")),
        family_phone=request.form.get("family_phone", ""),
        family_user_id=current_user().id, caretaker_name=request.form.get("caretaker_name",""),
        caretaker_phone=request.form.get("caretaker_phone",""), doctor_name=request.form.get("doctor_name",""),
        doctor_phone=request.form.get("doctor_phone",""), doctor_notes=request.form.get("doctor_notes",""))
    if not p.age or p.age < 1 or p.age > 120:
        flash("Enter a valid age.", "error")
        return redirect(url_for("dashboard"))
    try:
        db.session.add(p)
        # Flush first so SQLite assigns p.id before creating related meal rows.
        db.session.flush()
        for name, time in [("Breakfast","08:00"),("Lunch","13:00"),("Evening snack","17:00"),("Dinner","20:00")]:
            db.session.add(Meal(patient_id=p.id, name=name, time=time))
        db.session.commit()
        flash("Patient profile saved successfully. Your dashboard is ready.", "success")
    except Exception:
        db.session.rollback()
        app.logger.exception("Could not save patient profile")
        flash("The profile could not be saved. Please check the details and try again.", "error")
    return redirect(url_for("dashboard"))

@app.route("/medicine/add", methods=["POST"])
@login_required
def add_medicine():
    p = owned_patient(request.form.get("patient_id", type=int))
    if not p: return "Not found", 404
    db.session.add(Medicine(patient_id=p.id, name=request.form["name"].strip(),
        dose=request.form["dose"].strip(), quantity=request.form.get("quantity","1 tablet"),
        time=request.form["time"], food_relation=request.form.get("food_relation","As prescribed"),
        instructions=request.form.get("instructions",""),
        stock_remaining=max(0, request.form.get("stock_remaining", type=int) or 0)))
    db.session.commit()
    flash("Medicine schedule added.", "success")
    return redirect(url_for("dashboard", patient_id=p.id))

@app.route("/medicine/<int:medicine_id>/stock", methods=["POST"])
@login_required
def update_medicine_stock(medicine_id):
    medicine = db.session.get(Medicine, medicine_id)
    p = owned_patient(medicine.patient_id) if medicine else None
    if not p:
        return "Not found", 404
    amount = request.form.get("amount", type=int)
    if amount is None or amount < 1 or amount > 10000:
        flash("Enter a valid number of tablets to add.", "error")
        return redirect(url_for("dashboard", patient_id=p.id))
    medicine.stock_remaining = (medicine.stock_remaining or 0) + amount
    db.session.commit()
    flash(f"Added {amount} tablet(s) to {medicine.name}. Remaining stock: {medicine.stock_remaining}.", "success")
    return redirect(url_for("dashboard", patient_id=p.id))

@app.route("/meal/update", methods=["POST"])
@login_required
def update_meal():
    p = owned_patient(request.form.get("patient_id", type=int))
    if not p: return "Not found", 404
    meal = db.session.get(Meal, request.form.get("meal_id", type=int))
    if not meal or meal.patient_id != p.id: return "Not found", 404
    meal.time = request.form["time"]
    db.session.commit()
    return redirect(url_for("dashboard", patient_id=p.id))

@app.route("/appointment/add", methods=["POST"])
@login_required
def add_appointment():
    p = owned_patient(request.form.get("patient_id", type=int))
    if not p: return "Not found", 404
    try:
        when = datetime.strptime(request.form["scheduled_at"], "%Y-%m-%dT%H:%M")
    except ValueError:
        flash("Enter a valid appointment date and time.", "error")
        return redirect(url_for("dashboard", patient_id=p.id))
    db.session.add(Appointment(patient_id=p.id, doctor=request.form.get("doctor",p.doctor_name),
        scheduled_at=when, notes=request.form.get("notes","")))
    db.session.commit()
    flash("Appointment added.", "success")
    return redirect(url_for("dashboard", patient_id=p.id))

@app.route("/patient/<int:patient_id>/care")
@login_required
def patient_care(patient_id):
    p = owned_patient(patient_id)
    if not p: return "Not found", 404
    meds = Medicine.query.filter_by(patient_id=p.id, active=True).order_by(Medicine.time).all()
    meals = Meal.query.filter_by(patient_id=p.id).order_by(Meal.time).all()
    return render_template("patient.html", patient=p, medicines=meds, meals=meals,
        status_for=status_for, food_guide=FOOD_GUIDE, date=date)

@app.route("/confirm", methods=["POST"])
@login_required
def confirm():
    p = owned_patient(request.json.get("patient_id"))
    if not p: return jsonify(ok=False, error="Patient not found"), 404
    item_type, item_id = request.json.get("item_type"), request.json.get("item_id")
    model = Medicine if item_type == "medicine" else Meal if item_type == "meal" else None
    item = db.session.get(model, item_id) if model else None
    if not item or item.patient_id != p.id:
        return jsonify(ok=False, error="Scheduled item not found"), 404
    c = today_confirmation(p.id, item_type, item.id)
    first_confirmation_today = not c or c.confirmed_at is None
    if not c:
        c = Confirmation(patient_id=p.id, item_type=item_type, item_id=item.id, due_date=date.today())
        db.session.add(c)
    if first_confirmation_today and item_type == "medicine":
        if (item.stock_remaining or 0) < 1:
            return jsonify(ok=False, error=f"No tablets remaining for {item.name}. Please ask a family member to update the stock."), 409
        item.stock_remaining -= 1
    c.confirmed_at = datetime.now()
    db.session.commit()
    return jsonify(ok=True, status="Taken" if item_type == "medicine" else "Completed",
                    stock_remaining=item.stock_remaining if item_type == "medicine" else None,
                    confirmed_at=c.confirmed_at.strftime("%I:%M %p"))

@app.route("/api/patient/<int:patient_id>/status")
@login_required
def api_status(patient_id):
    p = owned_patient(patient_id)
    if not p: return jsonify(error="Not found"), 404
    data = []
    for m in Medicine.query.filter_by(patient_id=p.id, active=True).all():
        data.append({"type":"medicine","id":m.id,"name":m.name,"time":m.time,
                     "stock_remaining":m.stock_remaining or 0,
                     **status_for(p.id,"medicine",m.id,m.time)})
    for meal in Meal.query.filter_by(patient_id=p.id).all():
        data.append({"type":"meal","id":meal.id,"name":meal.name,"time":meal.time,**status_for(p.id,"meal",meal.id,meal.time)})
    return jsonify(patient=p.name, items=data)

@app.route("/api/patient/<int:patient_id>/weekly")
@login_required
def api_weekly(patient_id):
    p = owned_patient(patient_id)
    if not p: return jsonify(error="Not found"), 404
    start = date.today() - timedelta(days=6)
    meds = Medicine.query.filter_by(patient_id=p.id, active=True).all()
    meals = Meal.query.filter_by(patient_id=p.id).all()
    scheduled = (len(meds) + len(meals)) * 7
    confirmed = Confirmation.query.filter(Confirmation.patient_id==p.id,
        Confirmation.due_date>=start, Confirmation.due_date<=date.today(),
        Confirmation.confirmed_at.isnot(None)).count()
    return jsonify(start=str(start), end=str(date.today()), confirmed=confirmed,
        scheduled=scheduled, percentage=round(confirmed/scheduled*100,1) if scheduled else 0)

@app.route("/api/alerts/<int:patient_id>")
@login_required
def api_alerts(patient_id):
    p = owned_patient(patient_id)
    if not p: return jsonify(error="Not found"), 404
    notify_caregiver_for_missed_tasks(p)
    alerts = []
    for m in Medicine.query.filter_by(patient_id=p.id, active=True).all():
        s = status_for(p.id,"medicine",m.id,m.time)
        if s["overdue"]: alerts.append({"type":"medicine","name":m.name,"time":m.time,"message":f"{m.name} has not been confirmed."})
    for meal in Meal.query.filter_by(patient_id=p.id).all():
        s = status_for(p.id,"meal",meal.id,meal.time)
        if s["overdue"]: alerts.append({"type":"meal","name":meal.name,"time":meal.time,"message":f"{meal.name} has not been confirmed."})
    return jsonify(alerts=alerts, emergency_contacts=[
        {"name":p.caretaker_name,"phone":p.caretaker_phone},
        {"name":"Family contact","phone":p.family_phone or p.phone}
    ])

@app.route("/api/emergency/<int:patient_id>", methods=["POST"])
@login_required
def emergency(patient_id):
    p = owned_patient(patient_id)
    if not p: return jsonify(ok=False), 404
    # The browser cannot silently place a phone call. Return verified contact numbers
    # so the UI can present explicit call links requiring the user's tap.
    return jsonify(ok=True, contacts=[
        {"name":p.caretaker_name or "Caretaker","phone":p.caretaker_phone},
        {"name":"Family member","phone":p.family_phone or p.phone}
    ])

@app.route("/api/me")
@login_required
def api_me():
    u = current_user()
    return jsonify(id=u.id, name=u.name, email=u.email, role=u.role)

@app.route("/api/patient/<int:patient_id>")
@login_required
def api_patient_profile(patient_id):
    p = owned_patient(patient_id)
    if not p:
        return jsonify(error="Patient not found"), 404
    return jsonify(id=p.id, name=p.name, age=p.age, phone=p.phone,
        family_phone=p.family_phone, diseases=[x for x in p.diseases.split(",") if x],
        caretaker={"name":p.caretaker_name,"phone":p.caretaker_phone},
        doctor={"name":p.doctor_name,"phone":p.doctor_phone,"notes":p.doctor_notes})

@app.route("/health")
def health():
    return jsonify(status="ok", service="ElderCare API")

with app.app_context():
    db.create_all()
    # Additive migration: preserve existing local databases created by earlier ZIP versions.
    from sqlalchemy import inspect, text
    inspector = inspect(db.engine)
    if "patient" in inspector.get_table_names():
        columns = {c["name"] for c in inspector.get_columns("patient")}
        if "family_phone" not in columns:
            with db.engine.begin() as connection:
                connection.execute(text("ALTER TABLE patient ADD COLUMN family_phone VARCHAR(30) DEFAULT ''"))
    if "medicine" in inspector.get_table_names():
        medicine_columns = {c["name"] for c in inspector.get_columns("medicine")}
        if "stock_remaining" not in medicine_columns:
            with db.engine.begin() as connection:
                connection.execute(text("ALTER TABLE medicine ADD COLUMN stock_remaining INTEGER NOT NULL DEFAULT 0"))

@app.before_request
def ensure_missed_task_monitor():
    start_missed_task_monitor()

if __name__ == "__main__":
    app.run(debug=True)
