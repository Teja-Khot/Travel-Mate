from flask import Flask, render_template, request, jsonify, redirect, url_for, session, send_from_directory
from pymongo import MongoClient
from bson.objectid import ObjectId
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from datetime import datetime, timedelta
import os
import secrets
import re
import smtplib
from email.message import EmailMessage
import requests as http_requests
from urllib.parse import quote as url_quote
from dotenv import load_dotenv

# Load environment variables from .env if it exists
load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", secrets.token_hex(16))

# Support for MongoDB Atlas (Cloud) or Local
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/")
client = MongoClient(MONGO_URI)
db = client[os.getenv("DB_NAME", "gosolo_db")]

UPLOAD_FOLDER = "static/uploads"
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif"}

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB

@app.route("/manifest.json")
def serve_manifest():
    return send_from_directory("static", "manifest.json")

@app.route("/service-worker.js")
def serve_service_worker():
    return send_from_directory("static", "service-worker.js")

ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@gosolo.com")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "admin123")

SMTP_EMAIL = os.getenv("SMTP_EMAIL", "travelmategosolo@gmail.com")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "TravelMate@123")

# Fast2SMS API key
FAST2SMS_API_KEY = os.getenv("FAST2SMS_API_KEY", "")

def send_welcome_email(to_email, name):
    msg = EmailMessage()
    msg["Subject"] = "Welcome to Travel Mate 🌍"
    msg["From"] = SMTP_EMAIL
    msg["To"] = to_email

    msg.set_content(f"""
Hello {name},

Welcome to Travel Mate! 🌍✨

Find your perfect travel companion and explore new destinations together.

Happy Travelling,
Team Travel Mate
""")

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(SMTP_EMAIL, SMTP_PASSWORD)
        server.send_message(msg)

    print("✅ Welcome email sent to:", to_email)


def send_reset_email(to_email, reset_link):
    msg = EmailMessage()
    msg["Subject"] = "Password Reset - Travel Mate 🌍"
    msg["From"] = SMTP_EMAIL
    msg["To"] = to_email

    msg.set_content(f"""
Hello,

You requested to reset your password. Click the link below to set a new password:

{reset_link}

If you did not request this, please ignore this email.

Happy Travelling,
Team Travel Mate
""")

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(SMTP_EMAIL, SMTP_PASSWORD)
        server.send_message(msg)

    print("✅ Password reset email sent to:", to_email)


@app.route("/")
def landing():
    return render_template("index.html")

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return render_template("register.html")

    data = request.form if request.form else request.get_json()

    name = data.get("name")
    email = data.get("email")
    password = data.get("password")

    if not name or not email or not password:
        return jsonify({"success": False, "error": "All fields are required"}), 400

    email = email.lower()

    if db.users.find_one({"email": email}):
        return jsonify({"success": False, "error": "Email already registered"}), 400

    user_doc = {
        "name": name,
        "email": email,
        "password": generate_password_hash(password),

        "age": None,
        "gender": "",
        "pronouns": "",
        "bio": "",
        "married_status": "",
        "contact_number": "",
        "emergency_contact": {
            "name": "",
            "phone": "",
            "relation": ""
        },
        "instagram": "",
        "facebook": "",
        "profile_pic": "default.jpg",

        "created_at": datetime.now(),
        "updated_at": datetime.now()
    }

    user_id = db.users.insert_one(user_doc).inserted_id
    send_welcome_email(email, name)
    session["user_id"] = str(user_id)

    return jsonify({"success": True, "redirect": "/home"})



@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        data = request.get_json()

        email = data.get("email", "").lower()
        password = data.get("password", "")

        if email == ADMIN_EMAIL and password == ADMIN_PASSWORD:
            session.clear()
            session["admin_id"] = "ADMIN"
            return jsonify({
                "success": True,
                "role": "admin",
                "redirect": "/admin/dashboard"
            })
        user = db.users.find_one({"email": email})

        if not user or not check_password_hash(user["password"], password):
            return jsonify({"success": False, "error": "Invalid credentials"}), 401

        session.clear()
        session["user_id"] = str(user["_id"])

        warning = None
        if user.get("warning", {}).get("active"):
            warning = user["warning"]["message"]

        return jsonify({
            "success": True,
            "role": "user",
            "warning": warning,
            "redirect": "/home"
        })

    return render_template("login.html")

@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        data = request.get_json()
        email = data.get("email", "").lower()
        
        user = db.users.find_one({"email": email})
        if not user:
            return jsonify({"success": False, "error": "Email not found"}), 404

        token = secrets.token_hex(20)
        db.users.update_one(
            {"email": email},
            {"$set": {
                "reset_token": token,
                "reset_token_expiry": datetime.now() + timedelta(hours=1)
            }}
        )

        reset_link = request.host_url.rstrip("/") + "/reset-password/" + token
        
        try:
            send_reset_email(email, reset_link)
            return jsonify({"success": True, "message": "Password reset link sent to your email!"})
        except Exception as e:
            print(f"[WARNING] Email sending failed: {e}")
            # If email fails, return the link directly so user can still reset
            return jsonify({"success": True, "message": "Click the link below to reset your password.", "reset_link": reset_link})
        
    return render_template("forgot-password.html")

@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    user = db.users.find_one({
        "reset_token": token,
        "reset_token_expiry": {"$gt": datetime.now()}
    })

    if not user:
        return "Invalid or expired token", 400

    if request.method == "POST":
        data = request.get_json()
        new_password = data.get("new_password") or data.get("password")
        if not new_password:
            return jsonify({"success": False, "error": "Password can't be empty"}), 400

        db.users.update_one(
            {"_id": user["_id"]},
            {"$set": {
                "password": generate_password_hash(new_password)
            }, "$unset": {
                "reset_token": "",
                "reset_token_expiry": ""
            }}
        )

        return jsonify({"success": True, "message": "Password updated successfully"})

    return render_template("reset-password.html", token=token)

@app.route("/profile")
def profile():
    if "user_id" not in session:
        return redirect(url_for("login"))

    user = db.users.find_one({"_id": ObjectId(session["user_id"])})

    # --- SAFETY: Add missing fields so Jinja doesn’t crash ---
    user.setdefault("emergency_contact", {"name": "", "phone": "", "relation": ""})
    user.setdefault("contact_number", "")
    user.setdefault("instagram", "")
    user.setdefault("facebook", "")
    user.setdefault("gender", "")
    user.setdefault("pronouns", "")
    user.setdefault("married_status", "")
    user.setdefault("age", "")
    user.setdefault("bio", "")

    uid = user["_id"]
    
    trips = list(db.trip_plans.find({"user_id": uid}))
    
    # Separate upcoming vs past trips
    today_str = datetime.now().strftime("%Y-%m-%d")
    upcoming_trips = [t for t in trips if t.get("startDate", "") >= today_str]
    
    str_itins = list(db.trip_itineraries.find({"user_id": str(uid)}))
    obj_itins = list(db.trip_itineraries.find({"user_id": uid}))
    itineraries = str_itins + obj_itins
    
    accepted_docs = db.companion_requests.find({
        "$or": [
            {"sender_id": uid, "status": "accepted"},
            {"receiver_id": uid, "status": "accepted"}
        ]
    })
    
    companions = []
    comp_ids = set()
    for req in accepted_docs:
        cid = req["receiver_id"] if req["sender_id"] == uid else req["sender_id"]
        if cid not in comp_ids:
            comp_ids.add(cid)
            c_user = db.users.find_one({"_id": cid})
            if c_user:
                companions.append(c_user)

    return render_template("profile.html", current_user=user, 
                           trips=trips, itineraries=itineraries, companions=companions, 
                           trips_count=len(trips), upcoming_trips_count=len(upcoming_trips),
                           itins_count=len(itineraries), comps_count=len(companions))


@app.route("/update-profile", methods=["POST"])
def update_profile():
    if "user_id" not in session:
        return jsonify({"success": False, "error": "Not logged in"}), 401

    user_id = ObjectId(session["user_id"])

    # Handle profile picture upload
    profile_pic = None
    if "profile_pic" in request.files:
        file = request.files["profile_pic"]
        if file and file.filename != "":
            filename = secure_filename(file.filename)
            filepath = os.path.join(app.config["UPLOAD_FOLDER"], filename)
            file.save(filepath)
            profile_pic = filename

    # Normal fields
    data = request.form

    update_data = {
        "age": data.get("age"),
        "gender": data.get("gender"),
        "pronouns": data.get("pronouns"),
        "bio": data.get("bio"),
        "married_status": data.get("married_status"),
        "contact_number": data.get("contact_number"),

        "emergency_contact": {
            "name": data.get("emergency_name"),
            "phone": data.get("emergency_phone"),
            "relation": data.get("emergency_relation"),
        },

        "instagram": data.get("instagram"),
        "facebook": data.get("facebook"),
        "updated_at": datetime.now(),
    }

    if profile_pic:
        update_data["profile_pic"] = profile_pic

    db.users.update_one({"_id": user_id}, {"$set": update_data})

    return jsonify({"success": True, "message": "Profile updated successfully!"})


#  DASHBOARD ROUTE
@app.route("/home")
def home():
    if "user_id" not in session:
        return redirect(url_for("login"))

    uid = ObjectId(session["user_id"])
    current_user = db.users.find_one({"_id": uid})

    # 1️ Pending companion requests
    pending_requests = db.companion_requests.count_documents({
        "receiver_id": uid,
        "status": "pending"
    })

    # 2️ Matched companions (accepted requests)
    accepted = list(db.companion_requests.find({
        "$or": [
            {"sender_id": uid, "status": "accepted"},
            {"receiver_id": uid, "status": "accepted"}
        ]
    }))
    total_companions = len(accepted)

    # 3️ Active chats (users you have messages with)
    chat_users = db.messages.distinct("sender", {"receiver": uid})
    chat_users += db.messages.distinct("receiver", {"sender": uid})
    active_chats = len(set(chat_users))

    # 4️ Upcoming trips
    upcoming_trips = db.trip_plans.count_documents({
        "user_id": uid
    })

    return render_template(
        "dashboard.html",
        current_user=current_user,
        pending_requests=pending_requests,
        total_companions=total_companions,
        active_chats=active_chats,
        upcoming_trips=upcoming_trips
    )

#  PLAN TRIP / INTERESTS
@app.route("/plan-trip")
def plan_trip():
    if "user_id" not in session:
        return redirect(url_for("login"))
    return render_template("plan-trip.html")


@app.route("/select-interests")
def select_interests():
    if "user_id" not in session:
        return redirect(url_for("login"))
    return render_template("select-interests.html")


@app.route("/save-trip-plan", methods=["POST"])
def save_trip_plan():
    if "user_id" not in session:
        return jsonify({"success": False, "error": "Login required"}), 401

    data = request.get_json()

    required = ["source", "destination", "startDate", "endDate", "budgetType", "interests"]
    for field in required:
        if field not in data:
            return jsonify({"success": False, "error": f"Missing field: {field}"}), 400

    trip_doc = {
        "user_id": ObjectId(session["user_id"]),
        "source": data["source"],
        "destination": data["destination"],
        "startDate": data["startDate"],
        "endDate": data["endDate"],
        "budgetType": data["budgetType"],
        "interests": data["interests"],
        "created_at": datetime.now()
    }

    inserted = db.trip_plans.insert_one(trip_doc)

    return jsonify({
        "success": True,
        "trip_id": str(inserted.inserted_id)
    })

'''
#  LOAD T5 MODEL
print("[MODEL] Loading itinerary model...")
MODEL_PATH = "models/itinerary_model"
tokenizer = T5Tokenizer.from_pretrained(MODEL_PATH)
model = T5ForConditionalGeneration.from_pretrained(MODEL_PATH)

DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")
model = model.to(DEVICE)

print("[MODEL] Model loaded!")


#  AI ITINERARY GENERATOR
def generate_itinerary_model(destination, days, interests):
    try:
        prompt = f"Generate itinerary for {destination} for {days} days with interests: {', '.join(interests)}."

        input_ids = tokenizer.encode(prompt, return_tensors="pt", max_length=128, truncation=True).to(DEVICE)

        output_ids = model.generate(
            input_ids, max_length=350, num_beams=4, early_stopping=True
        )

        return tokenizer.decode(output_ids[0], skip_special_tokens=True)

    except Exception as e:
        print("MODEL ERROR:", e)
        return ""

#  PARSE ITINERARY TEXT
def parse_itinerary_text(text, days):
    if not text.strip():
        return {}

    itinerary = {}
    clean = text.replace("–", "-").replace("—", "-")

    parts = re.split(r"(?:Day|day|DAY)[\s\-:]*([0-9]{1,2})", clean)

    if len(parts) <= 1:
        return {}

    for i in range(1, len(parts), 2):
        try:
            day_num = int(parts[i])
        except:
            continue

        content = parts[i + 1].strip()
        sentences = [s.strip() for s in re.split(r"\.\s+|\n+", content) if s.strip()]

        activity_list = []
        for s in sentences:
            activity_list.append(
                {"slot": "Activity", "time": "", "place": s.split("(")[0], "description": s}
            )

        itinerary[f"Day_{day_num}"] = {"day_number": day_num, "activities": activity_list}

    return itinerary



#  GENERATE ITINERARY ROUTE
@app.route("/generate-itinerary", methods=["POST"])
def generate_itinerary():
    data = request.get_json()

    destination = data["destination"]
    days = int(data["days"])
    interests = data["interests"]
    user_id = data.get("user_id")

    raw_text = generate_itinerary_model(destination, days, interests)
    print("\nMODEL RAW OUTPUT:", raw_text)

    parsed = parse_itinerary_text(raw_text, days)

    if not parsed:
        print("⚠ MODEL returned empty → using fallback")
        fallback = {
            "Nature": ["Hill viewpoint", "Waterfall", "Forest trail"],
            "Adventure": ["Trekking trail", "Rafting", "Rock climbing"],
            "Culture": ["Temple visit", "Heritage walk", "Local market"],
            "Other": ["Sightseeing", "Shopping", "Cafe visit"],
        }

        parsed = {}
        for d in range(1, days + 1):
            acts = []
            for interest in interests:
                place = fallback.get(interest, ["Sightseeing"])[0]
                acts.append(
                    {"slot": "Activity", "time": "", "place": place, "description": f"Visit {place}"}
                )
            parsed[f"Day_{d}"] = {"day_number": d, "activities": acts}

    doc = {
        "user_id": ObjectId(user_id) if user_id else None,
        "destination": destination,
        "days": days,
        "interests": interests,
        "itinerary_text": raw_text,
        "itinerary": parsed,
        "created_at": datetime.now(),
    }

    inserted = db.trip_itineraries.insert_one(doc)

    return jsonify(
        {"status": "success", "itinerary_id": str(inserted.inserted_id), "itinerary": parsed}
    )



#  GET ITINERARY
@app.route("/get-itinerary/<id>")
def get_itinerary(id):
    doc = db.trip_itineraries.find_one({"_id": ObjectId(id)})
    if not doc:
        return jsonify({"status": "error"}), 404

    doc["_id"] = str(doc["_id"])
    return jsonify({"status": "success", "itinerary": doc})
'''

#  SHOW ITINERARY PAGE
@app.route("/itinerary")
def itinerary_page():
    return render_template("itinerary.html")

import os
from bson import ObjectId
from datetime import datetime
from werkzeug.utils import secure_filename

# ensure upload folders
UPLOAD_FOLDER = "static/uploads"
POSTS_FOLDER = os.path.join(UPLOAD_FOLDER, "posts")
os.makedirs(POSTS_FOLDER, exist_ok=True)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER

# Ensure these lines exist once in app.py
UPLOAD_FOLDER = os.path.join("static", "uploads", "posts")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER

ALLOWED_EXT = {"png", "jpg", "jpeg", "gif", "mp4", "webm", "mov"}
MAX_CONTENT_LENGTH = 50 * 1024 * 1024  # 50MB
app.config['MAX_CONTENT_LENGTH'] = MAX_CONTENT_LENGTH


def allowed_file(filename):
    if not filename:
        return False
    ext = filename.rsplit(".", 1)[-1].lower()
    return ext in ALLOWED_EXT

# Helper functions
def get_latest_trip_for_user(user_id):
    """Return the latest trip document for a user, or None."""
    return db.trip_plans.find_one({"user_id": ObjectId(user_id)}, sort=[("created_at", -1)])

def dates_overlap(a_start, a_end, b_start, b_end):
    """Check overlap between two date strings 'YYYY-MM-DD' (inclusive)."""
    try:
        A = datetime.fromisoformat(a_start)
        B = datetime.fromisoformat(a_end)
        C = datetime.fromisoformat(b_start)
        D = datetime.fromisoformat(b_end)
    except Exception:
        return False
    return not (B < C or D < A)

def compute_match_score(my_trip, other_trip, my_interests, other_interests):
    """Simple scoring: +40 for same destination, +40 for overlapping dates, +20 for shared interests (proportional)."""
    score = 0
    if not my_trip or not other_trip:
        intersect = set(my_interests or []).intersection(set(other_interests or []))
        return min(100, int(100 * (len(intersect) / (len(my_interests or [1]))))) if my_interests else 0

    if my_trip.get("destination") and other_trip.get("destination") and my_trip["destination"].lower() == other_trip["destination"].lower():
        score += 40

    if dates_overlap(my_trip.get("startDate",""), my_trip.get("endDate",""), other_trip.get("startDate",""), other_trip.get("endDate","")):
        score += 40

    # interest match: up to 20 points
    shared = set(my_interests or []).intersection(set(other_interests or []))
    if my_interests:
        score += int(20 * (len(shared) / max(1, len(my_interests))))
    return min(100, score)

def are_matched(user_a, user_b):
    """Return True if there is an accepted companion_request between user_a and user_b (in either direction)."""
    q = {"$or": [
            {"sender_id": ObjectId(user_a), "receiver_id": ObjectId(user_b), "status": "accepted"},
            {"sender_id": ObjectId(user_b), "receiver_id": ObjectId(user_a), "status": "accepted"}
        ]}
    return db.companion_requests.find_one(q) is not None


# Route: render companions page
@app.route("/discover_companions")
def discover_companions():
    if "user_id" not in session:
        return redirect("/login")

    current_user_id = ObjectId(session["user_id"])
    current_user = db.users.find_one({"_id": current_user_id})

    # 1️ Get current user's trip
    my_trip = db.trip_plans.find_one(
        {"user_id": current_user_id},
        sort=[("created_at", -1)]
    )

    matched_companions = []
    unmatched_companions = []

    if my_trip:
        my_start = my_trip["startDate"]
        my_end = my_trip["endDate"]
        my_interests = set(my_trip.get("interests", []))
        my_days = (datetime.fromisoformat(my_end) - datetime.fromisoformat(my_start)).days + 1

        potential_trips = list(db.trip_plans.find({
            "destination": {"$regex": f"^{my_trip['destination']}$", "$options": "i"},
            "user_id": {"$ne": current_user_id}
        }))

        for trip in potential_trips:
            other_user = db.users.find_one({"_id": trip["user_id"]})
            if not other_user:
                continue

            other_days = (
                datetime.fromisoformat(trip["endDate"]) -
                datetime.fromisoformat(trip["startDate"])
            ).days + 1

            common_interests = my_interests & set(trip.get("interests", []))

            if (
                my_start == trip["startDate"] and
                my_end == trip["endDate"] and
                my_days == other_days and
                common_interests
            ):
                other_user["match_score"] = 100
                matched_companions.append(other_user)
            else:
                other_user["match_score"] = len(common_interests) * 20
                unmatched_companions.append(other_user)

    # 2️ AUTO-ACCEPT MATCHES
    for u in matched_companions:
        exists = db.companion_requests.find_one({
            "$or": [
                {"sender_id": current_user_id, "receiver_id": u["_id"]},
                {"sender_id": u["_id"], "receiver_id": current_user_id}
            ]
        })
        if not exists:
            db.companion_requests.insert_one({
                "sender_id": current_user_id,
                "receiver_id": u["_id"],
                "status": "accepted",
                "created_at": datetime.utcnow()
            })

    # 3️ POSTS
    accepted_ids = get_accepted_companion_ids(current_user_id)
    allowed_user_ids = accepted_ids + [current_user_id]

    posts = list(db.posts.find({
        "user_id": {"$in": allowed_user_ids}
    }).sort("created_at", -1))

    for post in posts:
        owner = db.users.find_one({"_id": post["user_id"]})
        post["owner_name"] = owner.get("name", "Unknown") if owner else "Unknown"
        post["owner_pic"] = owner.get("profile_pic", "default.jpg") if owner else "default.jpg"
        post["likes_count"] = len(post.get("likes", []))
        post["user_id_str"] = str(post["user_id"])

    # 4️ STATS
    match_count = len(accepted_ids)

    request_count = db.companion_requests.count_documents({
        "receiver_id": current_user_id,
        "status": "pending"
    })

    trip_count = db.trip_plans.count_documents({
        "user_id": current_user_id
    })

    # 5️ RENDER
    return render_template(
        "companions.html",
        current_user=current_user,
        matched_companions=matched_companions,
        unmatched_companions=unmatched_companions,
        posts=posts,
        match_count=match_count,
        request_count=request_count,
        trip_count=trip_count
    )


def get_accepted_companion_ids(current_user_id):
    accepted = db.companion_requests.find({
        "$or": [
            {"sender_id": current_user_id, "status": "accepted"},
            {"receiver_id": current_user_id, "status": "accepted"}
        ]
    })

    ids = set()
    for r in accepted:
        if r["sender_id"] == current_user_id:
            ids.add(r["receiver_id"])
        else:
            ids.add(r["sender_id"])
    return list(ids)


def save_matches_to_db(user_id, matched_companions):
    # Remove old matches for this user
    db.matches.delete_many({"user_id": user_id})

    # Insert new matches
    for u in matched_companions:
        db.matches.insert_one({
            "user_id": user_id,
            "companion_id": str(u["_id"]),
            "companion_name": u.get("name"),
            "score": u.get("match_score"),
            "destination": u["trip"]["destination"],
            "startDate": u["trip"]["startDate"],
            "endDate": u["trip"]["endDate"],
            "status": "matched"
        })

# Route: create a post (image/video + caption)
@app.route("/create-post", methods=["POST"])
def create_post():
    if "user_id" not in session:
        return jsonify({"success": False, "error": "Login required"}), 401

    user_id = session["user_id"]
    caption = request.form.get("caption", "")

    media_file = request.files.get("media")
    filename = None

    if media_file and media_file.filename:
        original = secure_filename(media_file.filename)
        filename = f"{datetime.utcnow().timestamp()}_{original}"
        save_path = os.path.join("static/uploads/posts", filename)
        media_file.save(save_path)

    new_post = {
        "user_id": ObjectId(user_id),
        "caption": caption,
        "media": filename,
        "created_at": datetime.utcnow(),
        "likes": [],
    }

    print("SAVING POST:", new_post)
    inserted = db.posts.insert_one(new_post)

    return jsonify({"success": True, "post_id": str(inserted.inserted_id)})

# Route: like / unlike post
@app.route("/like-post", methods=["POST"])
def like_post():
    if "user_id" not in session:
        return jsonify({"success": False, "error": "Login required"}), 401

    data = request.get_json()
    post_id = data.get("post_id")
    if not post_id:
        return jsonify({"success": False, "error": "post_id required"}), 400

    user_oid = ObjectId(session["user_id"])
    post = db.posts.find_one({"_id": ObjectId(post_id)})
    if not post:
        return jsonify({"success": False, "error": "Post not found"}), 404

    likes = post.get("likes", [])
    if user_oid in likes:
        # unlike
        db.posts.update_one({"_id": ObjectId(post_id)}, {"$pull": {"likes": user_oid}})
        return jsonify({"success": True, "liked": False, "likes_count": len(likes)-1})
    else:
        db.posts.update_one({"_id": ObjectId(post_id)}, {"$push": {"likes": user_oid}})
        return jsonify({"success": True, "liked": True, "likes_count": len(likes)+1})

# Route: send companion request
@app.route("/send-companion-request", methods=["POST"])
def send_companion_request():
    if "user_id" not in session:
        return jsonify({"success": False, "error": "Login required"}), 401

    data = request.get_json()
    receiver_id = data.get("receiver_id")
    message = data.get("message", "")

    if not receiver_id:
        return jsonify({"success": False, "error": "receiver_id required"}), 400

    sender_oid = ObjectId(session["user_id"])
    receiver_oid = ObjectId(receiver_id)

    # prevent duplicate pending requests
    existing = db.companion_requests.find_one({
        "sender_id": sender_oid,
        "receiver_id": receiver_oid,
        "status": {"$in": ["pending", "accepted"]}
    })
    if existing:
        return jsonify({"success": False, "error": "Request already sent or already matched"}), 400

    req_doc = {
        "sender_id": sender_oid,
        "receiver_id": receiver_oid,
        "message": message,
        "status": "pending",
        "created_at": datetime.utcnow()
    }
    db.companion_requests.insert_one(req_doc)
    return jsonify({"success": True, "message": "Request sent"})

# Route: respond to request (accept/reject)
@app.route("/respond-companion-request", methods=["POST"])
def respond_companion_request():
    if "user_id" not in session:
        return jsonify({"success": False}), 401

    data = request.get_json()
    request_id = data.get("request_id")
    action = data.get("action")

    req = db.companion_requests.find_one({"_id": ObjectId(request_id)})
    if not req:
        return jsonify({"success": False}), 404

    if str(req["receiver_id"]) != session["user_id"]:
        return jsonify({"success": False}), 403

    db.companion_requests.update_one(
        {"_id": ObjectId(request_id)},
        {"$set": {
            "status": "accepted" if action == "accept" else "rejected",
            "responded_at": datetime.utcnow()
        }}
    )

    return jsonify({"success": True})

# Route: fetch companion requests for current user
@app.route("/my-chats")
def my_chats():
    if "user_id" not in session:
        return redirect("/login")

    current_user_id = ObjectId(session["user_id"])

    # 1️ Find accepted companions
    accepted = list(db.companion_requests.find({
        "$or": [
            {"sender_id": current_user_id, "status": "accepted"},
            {"receiver_id": current_user_id, "status": "accepted"}
        ]
    }))

    companion_ids = set()
    for r in accepted:
        if r["sender_id"] == current_user_id:
            companion_ids.add(r["receiver_id"])
        else:
            companion_ids.add(r["sender_id"])

    chats = []

    # 2️ Build chat list with unread count
    for cid in companion_ids:
        user = db.users.find_one({"_id": cid})
        if not user:
            continue

        unread_count = db.messages.count_documents({
            "sender": cid,
            "receiver": current_user_id,
            "read": False
        })

        chats.append({
            "user_id": str(cid),
            "name": user.get("name"),
            "profile_pic": user.get("profile_pic", "default.jpg"),
            "unread": unread_count
        })

    return render_template("chat.html", chats=chats)


@app.route("/send-message", methods=["POST"])
def send_message():
    if "user_id" not in session:
        return jsonify({"success": False})

    sender = ObjectId(session["user_id"])
    receiver = ObjectId(request.form.get("receiver_id"))
    text = request.form.get("text")

    media_file = request.files.get("media")
    filename = None

    if media_file:
        safe = secure_filename(media_file.filename)
        filename = f"{datetime.utcnow().timestamp()}_{safe}"
        save_path = os.path.join("static/uploads/chat_media", filename)
        os.makedirs("static/uploads/chat_media", exist_ok=True)
        media_file.save(save_path)

    db.messages.insert_one({
        "sender": sender,
        "receiver": receiver,
        "text": text,
        "media": filename,
        "timestamp": datetime.utcnow(),
        "read":False
    })

    return jsonify({"success": True})

@app.route("/chat/<user_id>")
def chat_window(user_id):
    if "user_id" not in session:
        return redirect("/login")

    current_user = ObjectId(session["user_id"])
    other_user = ObjectId(user_id)

    #  MARK RECEIVED MESSAGES AS READ
    db.messages.update_many(
        {"sender": other_user, "receiver": current_user, "read": False},
        {"$set": {"read": True}}
    )

    messages = list(db.messages.find({
        "$or": [
            {"sender": current_user, "receiver": other_user},
            {"sender": other_user, "receiver": current_user}
        ]
    }).sort("timestamp", 1))

    companion = db.users.find_one({"_id": other_user})
    return render_template("chat_window.html",companion=companion,messages=messages,chat_user_id=str(other_user))

    

@app.route("/api/companion-requests")
def api_companion_requests():
    if "user_id" not in session:
        return jsonify({"success": False}), 401

    me = ObjectId(session["user_id"])
    cursor = db.companion_requests.find({
        "receiver_id": me,
        "status": "pending"
    }).sort("created_at", -1)

    requests = []
    for r in cursor:
        sender = db.users.find_one({"_id": r["sender_id"]})
        requests.append({
            "request_id": str(r["_id"]),
            "sender_id": str(r["sender_id"]),
            "sender_name": sender.get("name",""),
            "sender_pic": sender.get("profile_pic","default.jpg"),
            "message": r.get("message",""),
            "created_at": r.get("created_at")
        })

    return jsonify({"success": True, "requests": requests})

@app.route("/requests")
def requests_page():
    if "user_id" not in session:
        return redirect("/login")

    current_user_id = ObjectId(session["user_id"])

    # 1️ Incoming pending requests
    incoming = list(db.companion_requests.aggregate([
        {"$match": {"receiver_id": current_user_id, "status": "pending"}},
        {"$lookup": {
            "from": "users",
            "localField": "sender_id",
            "foreignField": "_id",
            "as": "sender"
        }},
        {"$unwind": "$sender"},
        {"$project": {
            "request_id": {"$toString": "$_id"},
            "sender_id": {"$toString": "$sender._id"},
            "sender_name": "$sender.name",
            "sender_pic": "$sender.profile_pic",
            "message": {"$ifNull": ["$message", ""]}
        }}
    ]))

    # 2️ Users already interacted
    blocked_ids = db.companion_requests.distinct("sender_id", {"receiver_id": current_user_id})
    blocked_ids += db.companion_requests.distinct("receiver_id", {"sender_id": current_user_id})
    blocked_ids.append(current_user_id)

    # 3️ Unmatched users list
    unmatched = list(db.users.find({
        "_id": {"$nin": blocked_ids}
    }))

    return render_template(
        "requests.html",
        incoming=incoming,
        unmatched=unmatched
    )

@app.route("/companion/<user_id>")
def view_companion_profile(user_id):
    if "user_id" not in session:
        return redirect("/login")

    # 🔹 LOGGED-IN USER (VIEWER)
    current_user = db.users.find_one(
        {"_id": ObjectId(session["user_id"])}
    )

    # 🔹 COMPANION BEING VIEWED
    companion = db.users.find_one(
        {"_id": ObjectId(user_id)}
    )
    if not companion:
        return "User not found", 404

    # 🔹 POSTS
    posts = list(
        db.posts.find({"user_id": ObjectId(user_id)})
        .sort("created_at", -1)
    )

    # 🔹 TRIP COUNT
    trip_count = db.trip_plans.count_documents(
        {"user_id": ObjectId(user_id)}
    )

    return render_template(
        "companion_profile.html",
        companion=companion,
        posts=posts,
        trip_count=trip_count,
        current_user=current_user   
    )


@app.route("/sos")
def sos_page():
    if "user_id" not in session:
        return redirect("/login")

    user = db.users.find_one({"_id": ObjectId(session["user_id"])})

    emergency = user.get("emergency_contact", {})
    return render_template(
        "sos.html",
        current_user=user,
        emergency=emergency
    )

@app.route("/send-sos-alert", methods=["POST"])
def send_sos_alert():
    if "user_id" not in session:
        return jsonify({"success": False, "error": "Not logged in"}), 401

    user = db.users.find_one({"_id": ObjectId(session["user_id"])})
    if not user:
        return jsonify({"success": False, "error": "User not found"}), 404

    data = request.get_json()
    alert_type = data.get("type", "general")
    latitude = data.get("latitude")
    longitude = data.get("longitude")

    emergency = user.get("emergency_contact", {})
    ec_name = emergency.get("name", "Unknown")
    ec_phone = emergency.get("phone", "")

    if not ec_phone:
        return jsonify({"success": False, "error": "No emergency contact set. Please add one in your profile."}), 400

    # Build location info
    location_text = "Location unavailable"
    map_link = ""
    if latitude and longitude:
        map_link = f"https://www.google.com/maps?q={latitude},{longitude}"
        location_text = f"Lat: {latitude}, Lon: {longitude}"

    # Build SOS message
    sos_message = f"SOS EMERGENCY! {user.get('name', 'User')} needs help urgently! "
    if map_link:
        sos_message += f"Location: {map_link}"
    else:
        sos_message += "Location not available."

    # ---- CHANNEL 1: Send actual SMS via Fast2SMS ----
    sms_sent = False
    sms_error = ""
    if FAST2SMS_API_KEY:
        try:
            sms_resp = http_requests.post(
                "https://www.fast2sms.com/dev/bulkV2",
                headers={"authorization": FAST2SMS_API_KEY},
                data={
                    "route": "q",
                    "message": sos_message,
                    "language": "english",
                    "flash": 0,
                    "numbers": ec_phone
                },
                timeout=10
            )
            resp_data = sms_resp.json()
            if resp_data.get("return"):
                sms_sent = True
                print(f"[SMS] SOS SMS sent to {ec_phone} via Fast2SMS")
            else:
                sms_error = resp_data.get("message", "SMS failed")
                print(f"[WARNING] Fast2SMS error: {sms_error}")
        except Exception as e:
            sms_error = str(e)
            print(f"[WARNING] Fast2SMS failed: {e}")
    else:
        sms_error = "Fast2SMS API key not configured"

    # ---- CHANNEL 2: Try email notification ----
    email_sent = False
    try:
        msg = EmailMessage()
        msg["Subject"] = "SOS ALERT TRIGGERED - Travel Mate"
        msg["From"] = SMTP_EMAIL
        msg["To"] = user.get("email", "")
        email_body = f"SOS EMERGENCY ALERT!\n\nUser: {user.get('name')}\nTime: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\nEmergency Contact: {ec_name} ({ec_phone})\nLocation: {location_text}\n"
        if map_link:
            email_body += f"Map: {map_link}\n"
        msg.set_content(email_body)
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
            server.login(SMTP_EMAIL, SMTP_PASSWORD)
            server.send_message(msg)
        email_sent = True
    except Exception as e:
        print(f"[WARNING] SOS email failed: {e}")

    # ---- Store SOS alert in database ----
    sos_record = {
        "user_id": user["_id"],
        "user_name": user.get("name", "Unknown"),
        "user_email": user.get("email", ""),
        "user_phone": user.get("contact_number", ""),
        "emergency_contact_name": ec_name,
        "emergency_contact_phone": ec_phone,
        "alert_type": alert_type,
        "location": location_text,
        "map_link": map_link,
        "latitude": latitude,
        "longitude": longitude,
        "timestamp": datetime.now(),
        "sms_sent": sms_sent,
        "email_sent": email_sent,
        "status": "delivered" if sms_sent else "pending_whatsapp"
    }
    db.sos_alerts.insert_one(sos_record)

    # ---- Build WhatsApp link (always returned as fallback) ----
    wa_link = f"https://wa.me/91{ec_phone}?text={url_quote(sos_message)}"

    # Build status message
    delivery_methods = []
    if sms_sent:
        delivery_methods.append("SMS delivered")
    if email_sent:
        delivery_methods.append("Email sent")
    delivery_methods.append("WhatsApp ready")

    status_msg = f"SOS Alert to {ec_name} ({ec_phone})! {', '.join(delivery_methods)}"

    return jsonify({
        "success": True,
        "message": status_msg,
        "whatsapp_link": wa_link,
        "sms_sent": sms_sent,
        "email_sent": email_sent,
        "sms_error": sms_error,
        "emergency_name": ec_name,
        "emergency_phone": ec_phone
    })


@app.route("/rate-user", methods=["POST"])
def rate_user():
    if "user_id" not in session:
        return jsonify({"success": False, "message": "Not logged in"}), 401
    
    data = request.get_json()
    target = data["user_id"]
    rating = int(data["rating"])
    comment = data["comment"]

    db.ratings.insert_one({
        "rater_id": ObjectId(session["user_id"]),
        "rated_id": ObjectId(target),
        "rating": rating,
        "comment": comment,
        "created_at": datetime.now()
    })

    return jsonify({"success": True, "message": "Rating submitted!"})

@app.route('/get-user-profile')
def get_user_profile():
    user_id = request.args.get('user_id')
    if not user_id: return jsonify({'success': False}), 400
    u = db.users.find_one({'_id': ObjectId(user_id)})
    if not u: return jsonify({'success': False}), 404
    u['_id'] = str(u['_id'])
    u.pop('password', None)
    return jsonify({'success': True, 'user': u})

@app.route("/report-user", methods=["POST"])
def report_user():
    if "user_id" not in session:
        return jsonify({"success": False}), 401

    data = request.get_json()

    reported_user_id = data.get("reported_user_id")
    reasons = data.get("reasons", [])
    other_text = data.get("other_text", "")

    if not reported_user_id:
        return jsonify({"success": False}), 400

    # prevent duplicate reports
    existing = db.reports.find_one({
        "reported_by_user_id": ObjectId(session["user_id"]),
        "reported_user_id": ObjectId(reported_user_id)
    })
    if existing:
        return jsonify({"success": False, "error": "Already reported"}), 400

    db.reports.insert_one({
        "reported_by_user_id": ObjectId(session["user_id"]),
        "reported_user_id": ObjectId(reported_user_id),
        "reason": reasons,
        "other_text": other_text,
        "created_at": datetime.now()
    })

    return jsonify({"success": True})

@app.route("/admin/dashboard")
def admin_dashboard():
    if "admin_id" not in session:
        return redirect("/login")

    users = list(db.users.find())

    for u in users:
        uid = u["_id"]
        u["_id"] = str(uid)

        # latest trip of user
        u["latest_trip"] = db.trip_plans.find_one(
            {"user_id": uid},
            sort=[("created_at", -1)]
        )

    return render_template("admin-dashboard.html", users=users)

@app.route("/admin/reports")
def admin_reports():
    if "admin_id" not in session:
        return redirect("/login")

    reports = list(db.reports.find())

    for r in reports:
        r["_id"] = str(r["_id"])
        r["reported_user"] = db.users.find_one({"_id": r["reported_user_id"]})
        r["reported_by"] = db.users.find_one({"_id": r["reported_by_user_id"]})

    return render_template("admin-reports.html", reports=reports)
@app.route("/admin/warn-user", methods=["POST"])
def warn_user():
    if "admin_id" not in session:
        return "Unauthorized", 403

    db.users.update_one(
        {"_id": ObjectId(request.form["user_id"])},
        {"$set": {
            "warning.active": True,
            "warning.message": request.form["message"],
            "warning.date": datetime.now()
        }}
    )
    return redirect("/admin/reports")

@app.route("/admin/delete-user/<user_id>")
def delete_user(user_id):
    if "admin_id" not in session:
        return "Unauthorized", 403

    uid = ObjectId(user_id)

    db.users.delete_one({"_id": uid})
    db.trip_plans.delete_many({"user_id": uid})
    db.reports.delete_many({"reported_user_id": uid})

    return redirect("/admin/reports")

import json
from flask import jsonify
from google import genai
client = genai.Client(api_key="AIzaSyBYwCFpJ941so-TwaggPs7khDIMu0AUtQQ")



@app.route('/generate-itinerary', methods=['POST'])
def generate_itinerary():
    try:
        data = request.get_json()

        destination = data.get("destination")
        days = data.get("days")
        interests = data.get("interests", [])
        user_id = data.get("user_id")

        if not destination or not days:
            return jsonify({"error": "Missing destination or days"}), 400

        prompt = f"""
Create a detailed {days}-day travel itinerary for {destination}.
Interests: {", ".join(interests)}

Include:
- Morning
- Afternoon
- Evening
- Food suggestions
"""

        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt
        )

        itinerary_text = response.text

        return jsonify({
            "status": "success",
            "itinerary": itinerary_text
        })

    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"error": str(e)}), 500

@app.route("/save-generated-itinerary", methods=["POST"])
def save_generated_itinerary():
    if "user_id" not in session:
        return jsonify({"success": False, "error": "Not logged in"}), 401
    
    data = request.get_json()
    itinerary_text = data.get("itinerary_text")
    destination = data.get("destination", "Saved Itinerary")
    days = data.get("days", 1)
    interests = data.get("interests", [])
    
    doc = {
        "user_id": ObjectId(session["user_id"]),
        "destination": destination,
        "days": days,
        "interests": interests,
        "itinerary_text": itinerary_text,
        "created_at": datetime.now()
    }
    db.trip_itineraries.insert_one(doc)
    return jsonify({"success": True})



@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect("/")

#  ERROR PAGES
@app.errorhandler(404)
def not_found(e):
    return render_template("404.html"), 404

if __name__ == "__main__":
    app.run(debug=True, port=5001)
