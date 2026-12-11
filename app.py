from __future__ import annotations

import io
import mimetypes
import os
import uuid
from collections import Counter
from functools import wraps
from xml.sax.saxutils import escape

from dotenv import load_dotenv
from flask import (
    Flask,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from reportlab.graphics.shapes import Circle, Drawing, Polygon
from reportlab.lib import colors, pagesizes
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from supabase import Client, create_client
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

load_dotenv()

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "dev-secret-key-change-me")
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024

UPLOAD_FOLDER = os.environ.get("UPLOAD_FOLDER", "uploads")
STORAGE_BUCKET = "complaint-files"
ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}
MAX_IMAGE_BYTES = 5 * 1024 * 1024

VALID_STATUSES = {"Pending", "In Process", "Closed"}
ADMIN_PANEL_ROLES = {"admin", "staff"}
_supabase_client: Client | None = None


def get_supabase() -> Client:
    """Return a cached Supabase client initialized from environment variables."""
    global _supabase_client
    if _supabase_client is None:
        url = os.environ.get("SUPABASE_URL")
        key = (
            os.environ.get("SUPABASE_SECRET_KEY")
            or os.environ.get("SUPABASE_KEY")
            or os.environ.get("SUPABASE_PUBLISHABLE_KEY")
        )
        if not url or not key:
            raise RuntimeError(
                "Missing SUPABASE_URL or SUPABASE_SECRET_KEY/SUPABASE_KEY in .env."
            )
        _supabase_client = create_client(url, key)
    return _supabase_client


def format_timestamp(value: str | None) -> str:
    """Format an ISO timestamp string into 'YYYY-MM-DD HH:MM' for display."""
    if not value:
        return ""
    return str(value)[:16].replace("T", " ")


def verify_password(stored_password: str, plain_password: str) -> tuple[bool, bool]:
    """Verify password and return (is_valid, needs_rehash) for legacy plain-text rows."""
    if stored_password.startswith(("scrypt:", "pbkdf2:")):
        return check_password_hash(stored_password, plain_password), False
    return stored_password == plain_password, True


def allowed_image(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_IMAGE_EXTENSIONS


def save_complaint_image(sb: Client, file_storage) -> tuple[str | None, str | None]:
    """Save an uploaded complaint image to Supabase Storage or local uploads/ fallback."""
    if not file_storage or not file_storage.filename:
        return None, None

    safe_name = secure_filename(file_storage.filename)
    if not safe_name or not allowed_image(safe_name):
        return None, "Unsupported image format. Allowed: PNG, JPG, JPEG, GIF, WEBP."

    raw = file_storage.read()
    if not raw:
        return None, None
    if len(raw) > MAX_IMAGE_BYTES:
        return None, "Image exceeds 5 MB limit."

    unique_name = f"{uuid.uuid4().hex[:12]}_{safe_name}"
    content_type = file_storage.mimetype or mimetypes.guess_type(safe_name)[0] or "image/jpeg"

    try:
        sb.storage.from_(STORAGE_BUCKET).upload(
            path=unique_name,
            file=raw,
            file_options={"content-type": content_type},
        )
        return f"supabase:{unique_name}", None
    except Exception:
        os.makedirs(UPLOAD_FOLDER, exist_ok=True)
        local_path = os.path.join(UPLOAD_FOLDER, unique_name)
        with open(local_path, "wb") as out:
            out.write(raw)
        return f"local:{unique_name}", None


app.jinja_env.filters["format_dt"] = format_timestamp


def can_staff_modify(complaint: dict) -> bool:
    """Admins can access all complaints; staff can only modify complaints assigned to them."""
    role = session.get("role")
    if role == "admin":
        return True
    if role == "staff":
        return complaint.get("assigned_staff_id") == session.get("user_id")
    return False


# ------------------- LOGIN REQUIRED DECORATOR -------------------
def login_required(role=None):
    if isinstance(role, (set, tuple, list)):
        allowed_roles = set(role)
    elif role is not None:
        allowed_roles = {role}
    else:
        allowed_roles = None

    def wrapper(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if "user_id" not in session:
                return redirect(url_for("login"))
            if allowed_roles and session.get("role") not in allowed_roles:
                return "Unauthorized Access", 403
            return f(*args, **kwargs)

        return decorated_function

    return wrapper


# ------------------- HOME -------------------
@app.route("/")
def home():
    if "user_id" in session:
        if session.get("role") in ADMIN_PANEL_ROLES:
            return redirect(url_for("admin_panel"))
        return redirect(url_for("complaint_page"))
    return redirect(url_for("login"))


# ------------------- REGISTER -------------------
@app.route("/register", methods=["GET", "POST"])
def register():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if len(username) < 3 or len(password) < 4:
            error = "Username must be at least 3 characters and password at least 4 characters."
            return render_template("register.html", error=error)

        sb = get_supabase()
        existing = sb.table("users").select("id").eq("username", username).limit(1).execute()
        if existing.data:
            error = "Username already exists. Please choose another."
            return render_template("register.html", error=error)

        sb.table("users").insert(
            {
                "username": username,
                "password": generate_password_hash(password),
                "role": "user",
            }
        ).execute()

        flash("Account created successfully! Please log in.", "success")
        return redirect(url_for("login"))

    return render_template("register.html", error=error)


# ------------------- LOGIN -------------------
@app.route("/login", methods=["GET", "POST"])
def login():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        sb = get_supabase()
        res = (
            sb.table("users")
            .select("id, username, password, role")
            .eq("username", username)
            .limit(1)
            .execute()
        )
        user = res.data[0] if res.data else None

        if user:
            is_valid, needs_rehash = verify_password(user["password"], password)
            if is_valid:
                if needs_rehash:
                    sb.table("users").update(
                        {"password": generate_password_hash(password)}
                    ).eq("id", user["id"]).execute()

                session["user_id"] = user["id"]
                session["username"] = user["username"]
                session["role"] = user["role"]

                if user["role"] in ADMIN_PANEL_ROLES:
                    return redirect(url_for("admin_panel"))
                return redirect(url_for("complaint_page"))

        error = "Invalid username or password"

    return render_template("login.html", error=error)


# ------------------- LOGOUT -------------------
@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))


# ------------------- ADD COMPLAINT (USER ONLY) -------------------
@app.route("/add", methods=["POST"])
@login_required(role="user")
def add_complaint():
    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip()
    contact = request.form.get("contact", "").strip()
    ctype = request.form.get("type", "").strip()
    description = request.form.get("description", "").strip()

    if not all([name, email, contact, ctype, description]):
        flash("Please fill in all complaint fields.", "error")
        return redirect(url_for("complaint_page"))

    sb = get_supabase()
    image_path, img_error = save_complaint_image(sb, request.files.get("image"))
    if img_error:
        flash(img_error, "error")
        return redirect(url_for("complaint_page"))

    payload = {
        "user_id": session["user_id"],
        "name": name,
        "email": email,
        "contact": contact,
        "type": ctype,
        "description": description,
        "status": "Pending",
    }
    if image_path:
        payload["image_path"] = image_path

    try:
        sb.table("complaints").insert(payload).execute()
    except Exception as exc:
        if image_path and ("PGRST204" in str(exc) or "image_path" in str(exc)):
            payload.pop("image_path", None)
            sb.table("complaints").insert(payload).execute()
            flash(
                "Complaint saved, but image_path column is missing in Supabase. Run the updated schema.sql to store images.",
                "error",
            )
            return redirect(url_for("view_complaints"))
        raise

    flash("Complaint submitted successfully!", "success")
    return redirect(url_for("view_complaints"))


@app.route("/complaint_image/<int:id>")
@login_required()
def complaint_image(id: int):
    sb = get_supabase()
    query = sb.table("complaints").select("id, user_id, assigned_staff_id, image_path").eq("id", id)
    if session.get("role") not in ADMIN_PANEL_ROLES:
        query = query.eq("user_id", session["user_id"])

    res = query.limit(1).execute()
    if not res.data or not res.data[0].get("image_path"):
        return "Image Not Found", 404

    if session.get("role") == "staff" and not can_staff_modify(res.data[0]):
        return "Unauthorized Access", 403

    stored = str(res.data[0]["image_path"])
    if stored.startswith("supabase:"):
        key = stored[len("supabase:") :]
        data = sb.storage.from_(STORAGE_BUCKET).download(key)
        mime = mimetypes.guess_type(key)[0] or "image/jpeg"
        return send_file(io.BytesIO(data), mimetype=mime, download_name=key)

    if stored.startswith("local:"):
        filename = stored[len("local:") :]
        full_path = os.path.join(UPLOAD_FOLDER, filename)
        if not os.path.isfile(full_path):
            return "Image Not Found", 404
        mime = mimetypes.guess_type(filename)[0] or "image/jpeg"
        return send_file(full_path, mimetype=mime, download_name=filename)

    return "Image Not Found", 404


@app.route("/complaint")
@login_required(role="user")
def complaint_page():
    return render_template("complaint.html")


# ------------------- ADMIN ANALYSIS PAGE (ADMIN & STAFF) -------------------
@app.route("/admin")
@login_required(role=ADMIN_PANEL_ROLES)
def admin_panel():
    sb = get_supabase()
    res = sb.table("complaints").select("*").execute()
    complaints = res.data or []
    if session.get("role") == "staff":
        complaints = [c for c in complaints if c.get("assigned_staff_id") == session.get("user_id")]

    total = len(complaints)
    completed = sum(1 for c in complaints if c.get("status") == "Closed")
    in_process = sum(1 for c in complaints if c.get("status") == "In Process")
    pending = sum(1 for c in complaints if c.get("status") == "Pending")
    remaining = total - completed
    completion_pct = round((completed / total) * 100, 1) if total else 0.0
    cat_counts = Counter(c.get("type", "Others") for c in complaints)

    analysis = {
        "total": total,
        "completed": completed,
        "remaining": remaining,
        "pending": pending,
        "in_process": in_process,
        "completion_pct": completion_pct,
        "category_labels": list(cat_counts.keys()),
        "category_values": list(cat_counts.values()),
    }

    return render_template("admin_analysis.html", analysis=analysis, role=session.get("role"))


@app.route("/admin/update_status/<int:id>", methods=["POST"])
@login_required(role=ADMIN_PANEL_ROLES)
def admin_update_status(id: int):
    status = request.form.get("status", "Pending").strip()
    if status not in VALID_STATUSES:
        flash("Invalid status value.", "error")
        return redirect(url_for("view_complaints"))

    sb = get_supabase()
    existing = sb.table("complaints").select("id, assigned_staff_id").eq("id", id).limit(1).execute()
    if not existing.data:
        flash("Complaint not found.", "error")
        return redirect(url_for("view_complaints"))

    if not can_staff_modify(existing.data[0]):
        flash("Unauthorized: You can only update status for complaints assigned to you.", "error")
        return redirect(url_for("view_complaints"))

    sb.table("complaints").update({"status": status}).eq("id", id).execute()
    flash(f"Complaint #{id} status updated to {status}.", "success")
    return redirect(url_for("view_complaints"))


@app.route("/admin/assign_staff/<int:id>", methods=["POST"])
@login_required(role="admin")
def admin_assign_staff(id: int):
    raw_staff_id = request.form.get("staff_id", "").strip()
    staff_id = int(raw_staff_id) if raw_staff_id.isdigit() else None

    sb = get_supabase()
    try:
        sb.table("complaints").update({"assigned_staff_id": staff_id}).eq("id", id).execute()
        if staff_id:
            sres = sb.table("users").select("username").eq("id", staff_id).limit(1).execute()
            sname = sres.data[0]["username"] if sres.data else f"#{staff_id}"
            flash(f"Complaint #{id} assigned to staff '{sname}'.", "success")
        else:
            flash(f"Complaint #{id} unassigned.", "success")
    except Exception as exc:
        err = str(exc)
        if "PGRST204" in err or "assigned_staff_id" in err:
            flash(
                "Run the updated schema.sql in Supabase SQL Editor first to add the assigned_staff_id column.",
                "error",
            )
        else:
            flash(f"Could not assign staff: {err}", "error")

    return redirect(url_for("view_complaints"))


# ------------------- COMPLAINTS VIEW (SEPARATE PAGE) -------------------
@app.route("/view")
@login_required()
def view_complaints():
    sb = get_supabase()
    role = session.get("role")
    query = sb.table("complaints").select("*")

    if role not in ADMIN_PANEL_ROLES:
        query = query.eq("user_id", session["user_id"])

    res = query.order("id", desc=True).execute()
    complaints = res.data or []

    staff_list = []
    scope = request.args.get("scope", "all").strip()
    if role in ADMIN_PANEL_ROLES:
        staff_res = (
            sb.table("users")
            .select("id, username")
            .eq("role", "staff")
            .order("username")
            .execute()
        )
        staff_list = staff_res.data or []
        staff_map = {s["id"]: s["username"] for s in staff_list}
        for c in complaints:
            c["assigned_staff_name"] = staff_map.get(c.get("assigned_staff_id"))
        if role == "staff" and scope == "mine":
            complaints = [c for c in complaints if c.get("assigned_staff_id") == session["user_id"]]

    return render_template(
        "view.html",
        complaints=complaints,
        staff_list=staff_list,
        role=role,
        scope=scope,
    )


# ------------------- STAFF ROLE MANAGEMENT (SEPARATE PAGE, ADMIN ONLY) -------------------
@app.route("/admin/staff")
@login_required(role="admin")
def manage_staff():
    sb = get_supabase()
    staff_res = (
        sb.table("users")
        .select("id, username, role, created_at")
        .in_("role", ["staff", "admin"])
        .order("id", desc=True)
        .execute()
    )
    return render_template("staff_manage.html", staff_users=staff_res.data or [], role=session.get("role"))


@app.route("/admin/grant_staff", methods=["POST"])
@login_required(role="admin")
def grant_staff():
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")

    if len(username) < 3:
        flash("Username must be at least 3 characters.", "error")
        return redirect(url_for("manage_staff"))

    sb = get_supabase()
    existing = sb.table("users").select("id, role").eq("username", username).limit(1).execute()

    try:
        if existing.data:
            target = existing.data[0]
            if target["role"] == "admin":
                flash(f"'{username}' is already an admin.", "error")
                return redirect(url_for("manage_staff"))
            update_payload = {"role": "staff"}
            if password:
                if len(password) < 4:
                    flash("Password must be at least 4 characters.", "error")
                    return redirect(url_for("manage_staff"))
                update_payload["password"] = generate_password_hash(password)
            sb.table("users").update(update_payload).eq("id", target["id"]).execute()
            flash(f"Granted staff access (admin panel) to '{username}'.", "success")
        else:
            if len(password) < 4:
                flash("Provide a password (min 4 chars) to create a new staff account.", "error")
                return redirect(url_for("manage_staff"))
            sb.table("users").insert(
                {
                    "username": username,
                    "password": generate_password_hash(password),
                    "role": "staff",
                }
            ).execute()
            flash(f"Created staff account '{username}' with admin panel access.", "success")
    except Exception as exc:
        err = str(exc)
        if "23514" in err or "check constraint" in err.lower():
            flash(
                "Run the updated schema.sql in Supabase SQL Editor first so the users table allows role='staff'.",
                "error",
            )
        else:
            flash(f"Could not grant staff access: {err}", "error")

    return redirect(url_for("manage_staff"))


@app.route("/admin/revoke_staff/<int:id>", methods=["POST"])
@login_required(role="admin")
def revoke_staff(id: int):
    if id == session["user_id"]:
        flash("You cannot revoke your own admin role.", "error")
        return redirect(url_for("manage_staff"))

    sb = get_supabase()
    res = sb.table("users").select("username, role").eq("id", id).limit(1).execute()
    if res.data and res.data[0]["role"] == "staff":
        sb.table("users").update({"role": "user"}).eq("id", id).execute()
        flash(f"Revoked staff access for '{res.data[0]['username']}'.", "success")
    return redirect(url_for("manage_staff"))


# ------------------- DELETE (ADMIN & ASSIGNED STAFF) -------------------
@app.route("/delete/<int:id>")
@login_required(role=ADMIN_PANEL_ROLES)
def delete(id):
    sb = get_supabase()
    existing = sb.table("complaints").select("id, assigned_staff_id").eq("id", id).limit(1).execute()
    if not existing.data:
        flash("Complaint not found.", "error")
        return redirect(url_for("view_complaints"))
    if not can_staff_modify(existing.data[0]):
        flash("Unauthorized: You cannot delete another staff member's complaint.", "error")
        return redirect(url_for("view_complaints"))

    sb.table("complaints").delete().eq("id", id).execute()
    flash("Complaint deleted.", "success")
    return redirect(url_for("view_complaints"))


# ------------------- EDIT (ADMIN & ASSIGNED STAFF) -------------------
@app.route("/edit/<int:id>")
@login_required(role=ADMIN_PANEL_ROLES)
def edit(id):
    sb = get_supabase()
    res = sb.table("complaints").select("*").eq("id", id).limit(1).execute()
    if not res.data:
        flash("Complaint not found.", "error")
        return redirect(url_for("view_complaints"))
    if not can_staff_modify(res.data[0]):
        flash("Unauthorized: You cannot edit another staff member's complaint.", "error")
        return redirect(url_for("view_complaints"))

    return render_template("edit.html", complaint=res.data[0])


# ------------------- UPDATE (ADMIN & ASSIGNED STAFF) -------------------
@app.route("/update/<int:id>", methods=["POST"])
@login_required(role=ADMIN_PANEL_ROLES)
def update(id):
    sb = get_supabase()
    existing = sb.table("complaints").select("id, assigned_staff_id").eq("id", id).limit(1).execute()
    if not existing.data:
        flash("Complaint not found.", "error")
        return redirect(url_for("view_complaints"))
    if not can_staff_modify(existing.data[0]):
        flash("Unauthorized: You cannot modify another staff member's complaint.", "error")
        return redirect(url_for("view_complaints"))

    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip()
    contact = request.form.get("contact", "").strip()
    ctype = request.form.get("type", "").strip()
    description = request.form.get("description", "").strip()
    status = request.form.get("status", "Pending").strip()

    if status not in VALID_STATUSES:
        status = "Pending"

    sb = get_supabase()
    sb.table("complaints").update(
        {
            "name": name,
            "email": email,
            "contact": contact,
            "type": ctype,
            "description": description,
            "status": status,
        }
    ).eq("id", id).execute()

    flash("Complaint updated successfully!", "success")
    return redirect(url_for("view_complaints"))


# ------------------- PDF DOWNLOADS -------------------
@app.route("/download_pdf_filtered", methods=["POST"])
@login_required()
def download_pdf_filtered():
    start_date = request.form.get("start_date", "").strip()
    end_date = request.form.get("end_date", "").strip()
    status_filter = request.form.get("status", "").strip()

    if not start_date or not end_date or start_date > end_date:
        flash("Please choose a valid date range (From date must be on or before To date).", "error")
        return redirect(url_for("view_complaints"))

    sb = get_supabase()
    query = (
        sb.table("complaints")
        .select("*")
        .gte("created_at", f"{start_date}T00:00:00")
        .lte("created_at", f"{end_date}T23:59:59")
    )

    if status_filter in VALID_STATUSES:
        query = query.eq("status", status_filter)

    if session.get("role") not in ADMIN_PANEL_ROLES:
        query = query.eq("user_id", session["user_id"])

    res = query.order("id", desc=True).execute()
    rows = res.data or []
    if session.get("role") == "staff":
        rows = [c for c in rows if c.get("assigned_staff_id") == session["user_id"]]
    status_note = f" [{status_filter}]" if status_filter in VALID_STATUSES else ""
    return generate_pdf(rows, f"Filtered Complaint Report ({start_date} to {end_date}){status_note}")


@app.route("/download_single/<int:id>")
@login_required()
def download_single(id):
    sb = get_supabase()
    query = sb.table("complaints").select("*").eq("id", id)

    if session.get("role") not in ADMIN_PANEL_ROLES:
        query = query.eq("user_id", session["user_id"])

    res = query.limit(1).execute()
    if not res.data:
        return "Unauthorized Access", 403
    if session.get("role") == "staff" and not can_staff_modify(res.data[0]):
        return "Unauthorized Access", 403

    return generate_pdf(res.data, f"Complaint #{id} Report")


def _build_police_crest() -> Drawing:
    """Create a centered vector police crest emblem for the complaint PDF header."""
    drawing = Drawing(56, 52)
    drawing.hAlign = "CENTER"
    navy = colors.HexColor("#1B365D")
    gold = colors.HexColor("#C9A227")
    crimson = colors.HexColor("#B22222")

    drawing.add(Circle(28, 25, 19, fillColor=navy, strokeColor=colors.HexColor("#0F2342"), strokeWidth=1.2))
    drawing.add(Circle(28, 25, 14, fillColor=colors.white, strokeColor=gold, strokeWidth=1.5))
    drawing.add(Circle(28, 25, 9, fillColor=navy, strokeColor=navy, strokeWidth=0.5))
    drawing.add(
        Polygon(
            [28, 33, 30.5, 27.5, 36, 25, 30.5, 22.5, 28, 17, 25.5, 22.5, 20, 25, 25.5, 27.5],
            fillColor=gold,
            strokeColor=colors.white,
            strokeWidth=0.4,
        )
    )
    drawing.add(
        Polygon(
            [22, 43, 24, 49, 28, 46, 32, 49, 34, 43],
            fillColor=crimson,
            strokeColor=navy,
            strokeWidth=0.6,
        )
    )
    return drawing


def _build_pdf_header(subtitle_note: str, styles) -> list:
    """Build the centered crest, motto, title, and emergency notice block."""
    motto_style = ParagraphStyle(
        "Motto",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8.5,
        leading=11,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#222222"),
    )
    form_title_style = ParagraphStyle(
        "FormTitle",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=11,
        leading=14,
        alignment=TA_CENTER,
        spaceBefore=8,
        spaceAfter=6,
        textColor=colors.black,
    )
    notice_style = ParagraphStyle(
        "Notice",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8.5,
        leading=12,
        alignment=TA_CENTER,
        spaceAfter=14,
        textColor=colors.HexColor("#222222"),
    )

    items = [
        _build_police_crest(),
        Spacer(1, 4),
        Paragraph("Serving our communities to<br/>make them safer and stronger", motto_style),
        Paragraph("Online Complaint Form", form_title_style),
        Paragraph(
            f"{escape(subtitle_note)}  <font color='#C00000'>If you need urgent assistance please call 100 / 112</font>",
            notice_style,
        ),
    ]
    return items


def _build_complaint_form_tables(c: dict, styles) -> list:
    """Build the two-box police complaint form layout for a single complaint record."""
    border_color = colors.HexColor("#555555")
    cell_style = ParagraphStyle(
        "FormCell",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        leading=13,
        alignment=TA_LEFT,
        textColor=colors.black,
    )
    bold_cell_style = ParagraphStyle(
        "FormCellBold",
        parent=cell_style,
        fontName="Helvetica-Bold",
    )
    section_header_style = ParagraphStyle(
        "SectionHeader",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=9.5,
        leading=12,
        alignment=TA_CENTER,
        textColor=colors.black,
    )

    complaint_id = escape(str(c.get("id", "")))
    submitted_at = escape(format_timestamp(c.get("created_at")) or "N/A")
    name = escape(str(c.get("name", "")))
    email = escape(str(c.get("email", "")))
    contact = escape(str(c.get("contact", "")))
    ctype = escape(str(c.get("type", "")))
    description = escape(str(c.get("description", ""))).replace("\n", "<br/>")
    current_status = str(c.get("status", "Pending"))

    status_lines = ["Status &amp; Department Action"]
    for option in ("Pending", "In Process", "Closed"):
        marker = "<b>[X]</b>" if current_status == option else "[ ]"
        status_lines.append(f"{marker} {escape(option)}")
    status_html = "<br/>".join(status_lines)

    details_data = [
        [Paragraph("COMPLAINT DETAILS", section_header_style), ""],
        [
            Paragraph("Complaint or reference number", cell_style),
            Paragraph(f"#{complaint_id}", cell_style),
        ],
        [
            Paragraph("Date(s) and Time(s) submitted", cell_style),
            Paragraph(submitted_at, cell_style),
        ],
        [
            Paragraph("Complainant full name", cell_style),
            Paragraph(name, cell_style),
        ],
        [
            Paragraph("Email address", cell_style),
            Paragraph(email, cell_style),
        ],
        [
            Paragraph("Contact number", cell_style),
            Paragraph(contact, cell_style),
        ],
        [
            Paragraph("Complaint category / type", cell_style),
            Paragraph(ctype, cell_style),
        ],
        [
            Paragraph(
                f"What is your complaint about? (Details below)<br/><br/>{description}",
                cell_style,
            ),
            "",
        ],
        [
            Paragraph("What is the current status of your complaint?", cell_style),
            Paragraph(status_html, cell_style),
        ],
    ]

    details_table = Table(details_data, colWidths=[215, 290])
    details_table.setStyle(
        TableStyle(
            [
                ("SPAN", (0, 0), (1, 0)),
                ("SPAN", (0, 7), (1, 7)),
                ("BOX", (0, 0), (-1, -1), 0.75, border_color),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, border_color),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 7), (1, 7), 8),
                ("BOTTOMPADDING", (0, 7), (1, 7), 14),
            ]
        )
    )

    summary_data = [
        [Paragraph("CASE &amp; RECORD SUMMARY (Official Use)", section_header_style), "", "", ""],
        [
            Paragraph("Reference ID", bold_cell_style),
            Paragraph("Category", bold_cell_style),
            Paragraph("Status", bold_cell_style),
            Paragraph("Date &amp; Time", bold_cell_style),
        ],
        [
            Paragraph(f"#{complaint_id}", cell_style),
            Paragraph(ctype, cell_style),
            Paragraph(escape(current_status), cell_style),
            Paragraph(submitted_at, cell_style),
        ],
        [
            Paragraph("Reviewed By:", cell_style),
            Paragraph("", cell_style),
            Paragraph("Remarks:", cell_style),
            Paragraph("", cell_style),
        ],
    ]

    summary_table = Table(summary_data, colWidths=[105, 130, 120, 150])
    summary_table.setStyle(
        TableStyle(
            [
                ("SPAN", (0, 0), (3, 0)),
                ("BOX", (0, 0), (-1, -1), 0.75, border_color),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, border_color),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 3), (-1, 3), 8),
                ("BOTTOMPADDING", (0, 3), (-1, 3), 8),
            ]
        )
    )

    return [details_table, Spacer(1, 0.25 * inch), summary_table]


def generate_pdf(complaints: list[dict], title: str):
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=pagesizes.A4,
        rightMargin=45,
        leftMargin=45,
        topMargin=36,
        bottomMargin=36,
    )

    elements = []
    styles = getSampleStyleSheet()

    if not complaints:
        elements.extend(_build_pdf_header(f"{title}.", styles))
        empty_table = Table(
            [[Paragraph("No complaints found for the selected criteria.", styles["Normal"])]],
            colWidths=[505],
        )
        empty_table.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#555555")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, -1), 12),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
                ]
            )
        )
        elements.append(empty_table)
    else:
        for idx, complaint in enumerate(complaints):
            if idx > 0:
                elements.append(PageBreak())
            elements.extend(
                _build_pdf_header(
                    f"Official record for {title} (Police Department Complaint Management System).",
                    styles,
                )
            )
            elements.extend(_build_complaint_form_tables(complaint, styles))

    doc.build(elements)
    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=True,
        download_name="complaints_report.pdf",
        mimetype="application/pdf",
    )


if __name__ == "__main__":
    app.run(debug=True)
