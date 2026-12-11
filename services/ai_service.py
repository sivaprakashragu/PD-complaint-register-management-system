from __future__ import annotations

import re
from typing import Any

try:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline

    SKLEARN_AVAILABLE = True
except ImportError:
    SKLEARN_AVAILABLE = False

# Curated training corpus for Police Complaint Classification
_CATEGORY_TRAINING_DATA: list[tuple[str, str]] = [
    # Eve-teasing
    ("men following me near bus stop passing vulgar comments and harassing", "Eve-teasing"),
    ("eve teasing outside college gate whistling and inappropriate gestures", "Eve-teasing"),
    ("stalker following woman on street catcalling and verbal harassment", "Eve-teasing"),
    ("group of boys harassing girls at market street", "Eve-teasing"),
    # Assault
    ("physical attack beaten with sticks injured bleeding", "Assault"),
    ("neighbor hit me punched my face causing injury", "Assault"),
    ("assaulted by unknown men at night sustained head injury", "Assault"),
    ("violent fight attacked with iron rod hospital emergency", "Assault"),
    # Threat
    ("receiving death threats over phone blackmailing to harm family", "Threat"),
    ("criminal intimidation threatening to kill if money not paid", "Threat"),
    ("extortion threat calls warning of dire consequences", "Threat"),
    ("someone threatened me with knife and warned not to report", "Threat"),
    # Rob
    ("phone and wallet stolen snatched on bike robbery", "Rob"),
    ("house burglary lock broken cash and gold jewelry stolen", "Rob"),
    ("armed robbery at shop stole cash register", "Rob"),
    ("motorcycle stolen from parking lot theft report", "Rob"),
    # Cheating
    ("online job scam cheated out of money fake promise", "Cheating"),
    ("fraudulent investment scheme took advance payment and disappeared", "Cheating"),
    ("cheating in land deal forged documents took deposit", "Cheating"),
    ("impersonated bank official cheated money", "Cheating"),
    # Illegal
    ("illegal alcohol selling gambling den operating near school", "Illegal"),
    ("illegal construction encroachment on public road", "Illegal"),
    ("smuggling drugs narcotics activity in abandoned building", "Illegal"),
    ("illegal loud noise late night nuisance", "Illegal"),
    # Cyber Crime
    ("hacked social media account posting fake photos cyber bullying", "Cyber Crime"),
    ("phishing link bank account debited unauthorized upi transaction", "Cyber Crime"),
    ("online blackmail morphing photos cyber harassment", "Cyber Crime"),
    ("otp fraud credit card cyber theft", "Cyber Crime"),
    # Domestic Dispute
    ("domestic violence husband beating wife dowry harassment", "Domestic Dispute"),
    ("family dispute physical abuse inside home seeking protection", "Domestic Dispute"),
    ("in-laws harassing and locking out of house", "Domestic Dispute"),
    ("elder abuse and domestic quarrel at residence", "Domestic Dispute"),
    # Missing Person
    ("my child is missing since morning unable to find", "Missing Person"),
    ("elderly father went for walk did not return missing person", "Missing Person"),
    ("teenage girl missing from school last seen afternoon", "Missing Person"),
    ("missing brother phone switched off since yesterday", "Missing Person"),
    # Others
    ("lost passport and driving license general diary report", "Others"),
    ("street light not working dark alley safety concern", "Others"),
    ("abandoned suspicious vehicle parked for days", "Others"),
    ("noise complaint and traffic obstruction in neighborhood", "Others"),
]

_PRIORITY_TRAINING_DATA: list[tuple[str, str]] = [
    # Emergency
    ("armed attack bleeding badly life in danger right now", "Emergency"),
    ("child missing kidnapped abducted urgent help needed", "Emergency"),
    ("death threat with weapon outside my house immediate danger", "Emergency"),
    ("active robbery assault severe injury emergency", "Emergency"),
    # High
    ("domestic violence beaten threatened to harm again", "High"),
    ("house burglary jewelry stolen lock broken today", "High"),
    ("stalking and eve teasing daily near college", "High"),
    ("threatening phone calls extortion demand", "High"),
    # Medium
    ("online upi fraud lost money yesterday cyber crime", "Medium"),
    ("cheating in business contract dispute", "Medium"),
    ("motorcycle stolen from market parking", "Medium"),
    ("illegal gambling activity in neighborhood", "Medium"),
    # Low
    ("lost document certificate general report", "Low"),
    ("abandoned vehicle parked on street for a week", "Low"),
    ("minor noise disturbance late evening", "Low"),
    ("street light broken requesting patrol", "Low"),
]

_EMERGENCY_KEYWORDS = {
    "kill",
    "murder",
    "kidnap",
    "abduct",
    "weapon",
    "gun",
    "knife",
    "bleeding",
    "blood",
    "unconscious",
    "missing child",
    "rape",
    "suicide",
    "bomb",
    "hostage",
    "emergency",
    "urgent",
    "critical",
    "dying",
}

_HIGH_KEYWORDS = {
    "assault",
    "beaten",
    "attack",
    "threat",
    "blackmail",
    "extortion",
    "robbery",
    "burglary",
    "domestic violence",
    "stalking",
    "harassment",
    "missing",
    "stolen",
    "snatched",
}

_CATEGORY_KEYWORDS: dict[str, set[str]] = {
    "Missing Person": {"missing", "kidnap", "abduct", "disappeared", "runaway", "lost child"},
    "Cyber Crime": {"upi", "otp", "phishing", "hacked", "cyber", "online fraud", "instagram", "facebook", "whatsapp"},
    "Domestic Dispute": {"husband", "wife", "dowry", "domestic", "in-laws", "family abuse"},
    "Assault": {"beat", "beaten", "hit", "punch", "bleeding", "injured", "assault", "fight", "rod"},
    "Eve-teasing": {"eve-teasing", "eve teasing", "catcall", "stalking", "harassing girls", "molest"},
    "Threat": {"threat", "blackmail", "extortion", "intimidat", "kill"},
    "Rob": {"rob", "stolen", "theft", "burglary", "snatched", "snatching", "pickpocket", "jewelry"},
    "Cheating": {"cheat", "scam", "fraud", "fake job", "forged", "deposit"},
    "Illegal": {"illegal", "gambling", "smuggling", "drugs", "narcotics", "liquor", "encroachment"},
}


class ComplaintAnalyzer:
    """Predicts complaint category and priority using TF-IDF + LogisticRegression with rule boosts."""

    def __init__(self) -> None:
        self.cat_pipeline = None
        self.prio_pipeline = None
        if SKLEARN_AVAILABLE:
            self.cat_pipeline = Pipeline(
                [
                    ("tfidf", TfidfVectorizer(ngram_range=(1, 2), stop_words="english")),
                    ("clf", LogisticRegression(max_iter=500)),
                ]
            )
            self.cat_pipeline.fit(
                [text for text, _ in _CATEGORY_TRAINING_DATA],
                [label for _, label in _CATEGORY_TRAINING_DATA],
            )

            self.prio_pipeline = Pipeline(
                [
                    ("tfidf", TfidfVectorizer(ngram_range=(1, 2), stop_words="english")),
                    ("clf", LogisticRegression(max_iter=500)),
                ]
            )
            self.prio_pipeline.fit(
                [text for text, _ in _PRIORITY_TRAINING_DATA],
                [label for _, label in _PRIORITY_TRAINING_DATA],
            )

    def analyze(self, description: str, title_hint: str = "") -> dict[str, Any]:
        combined = f"{title_hint} {description}".strip()
        lower = combined.lower()

        if not combined:
            return {
                "category": "Others",
                "priority": "Medium",
                "confidence": 0.0,
                "urgent_signals": [],
                "method": "default",
            }

        urgent_signals = [kw for kw in sorted(_EMERGENCY_KEYWORDS) if kw in lower]
        high_signals = [kw for kw in sorted(_HIGH_KEYWORDS) if kw in lower]

        # Category prediction
        predicted_category = "Others"
        confidence = 55.0
        method = "keywords"

        if self.cat_pipeline is not None:
            probs = self.cat_pipeline.predict_proba([combined])[0]
            classes = self.cat_pipeline.classes_
            best_idx = int(probs.argmax())
            predicted_category = str(classes[best_idx])
            confidence = round(float(probs[best_idx]) * 100, 1)
            method = "ml_tfidf"

        # Keyword reinforcement when ML confidence is modest or exact domain match exists
        for cat, kws in _CATEGORY_KEYWORDS.items():
            if any(kw in lower for kw in kws):
                if confidence < 45.0 or cat in ("Missing Person", "Cyber Crime", "Domestic Dispute"):
                    predicted_category = cat
                    confidence = max(confidence, 78.0)
                break

        # Priority prediction
        predicted_priority = "Medium"
        if self.prio_pipeline is not None:
            predicted_priority = str(self.prio_pipeline.predict([combined])[0])

        if urgent_signals:
            predicted_priority = "Emergency"
        elif high_signals and predicted_priority == "Low":
            predicted_priority = "High"
        elif high_signals and predicted_priority == "Medium" and len(high_signals) >= 2:
            predicted_priority = "High"

        return {
            "category": predicted_category,
            "priority": predicted_priority,
            "confidence": confidence,
            "urgent_signals": urgent_signals or high_signals[:3],
            "method": method,
        }


_analyzer = ComplaintAnalyzer()


def classify_complaint(description: str, title_hint: str = "") -> dict[str, Any]:
    """Classify a complaint description into category and priority."""
    return _analyzer.analyze(description, title_hint)


def answer_chatbot_query(
    message: str,
    user_id: int,
    role: str,
    sb,
) -> dict[str, Any]:
    """Handle complaint registration help and live complaint status queries."""
    text = (message or "").strip()
    lower = text.lower()

    if not text:
        return {
            "reply": "Hi! I can help you register a complaint, suggest a category/priority, or check your complaint status. Try asking: 'status of PD-2026-00001' or 'how do I upload evidence?'",
        }

    # Check if user asked about a specific complaint code or numeric ID
    code_match = re.search(r"\b(PD-\d{4}-\d{1,6})\b", text, re.IGNORECASE)
    id_match = re.search(r"(?:#|id\s*[:#]?\s*|complaint\s+)(\d+)\b", text, re.IGNORECASE)

    if code_match or id_match:
        query = sb.table("complaints").select(
            "id, complaint_code, user_id, assigned_staff_id, type, status, priority, sla_deadline, is_escalated, created_at"
        )
        if code_match:
            query = query.eq("complaint_code", code_match.group(1).upper())
        else:
            query = query.eq("id", int(id_match.group(1)))

        if role == "user":
            query = query.eq("user_id", user_id)
        elif role == "staff":
            query = query.eq("assigned_staff_id", user_id)

        res = query.limit(1).execute()
        if not res.data:
            return {
                "reply": "I couldn't find a matching complaint that you have permission to view. Please verify the complaint ID or code (for example: PD-2026-00001).",
            }

        c = res.data[0]
        hist_res = (
            sb.table("complaint_history")
            .select("stage, description, created_at")
            .eq("complaint_id", c["id"])
            .order("id", desc=True)
            .limit(1)
            .execute()
        )
        latest = hist_res.data[0] if hist_res.data else None
        latest_note = (
            f" Latest update: {latest['stage']} — {latest['description']}."
            if latest
            else ""
        )
        esc_note = " (Escalated for priority review)" if c.get("is_escalated") else ""
        return {
            "reply": (
                f"Complaint {c.get('complaint_code') or '#' + str(c['id'])} ({c['type']}) is currently "
                f"**{c['status']}** with **{c.get('priority', 'Medium')}** priority{esc_note}.{latest_note}"
            ),
            "complaint_id": c["id"],
        }

    if any(w in lower for w in ("emergency", "danger", "urgent", "helpline", "100", "112")):
        return {
            "reply": "If someone is in immediate danger, call **100** or **112** right away. For urgent online complaints, select or let our AI set priority to **Emergency** (6-hour SLA).",
        }

    if any(w in lower for w in ("status", "track", "my complaint", "latest", "recent")):
        q = sb.table("complaints").select("id, complaint_code, type, status, priority")
        if role == "user":
            q = q.eq("user_id", user_id)
        elif role == "staff":
            q = q.eq("assigned_staff_id", user_id)
        res = q.order("id", desc=True).limit(3).execute()
        rows = res.data or []
        if not rows:
            return {"reply": "You don't have any complaints on record yet. Open 'Submit Complaint' to file one."}
        summary = "; ".join(
            f"{r.get('complaint_code') or '#' + str(r['id'])} ({r['type']}): {r['status']} [{r.get('priority', 'Medium')}]"
            for r in rows
        )
        return {
            "reply": f"Here are your latest complaints: {summary}. Ask about a specific code like 'status of {rows[0].get('complaint_code') or '#' + str(rows[0]['id'])}' for details.",
        }

    if any(w in lower for w in ("register", "submit", "file", "upload", "evidence", "pdf", "image")):
        return {
            "reply": (
                "To submit a complaint: open **Submit Complaint**, fill in your contact details, choose a category "
                "(or click **AI Detect Category & Priority** after typing your description), attach supporting images/PDFs "
                "(up to 5 MB each), and submit. You will receive a unique tracking code like `PD-2026-00001`."
            ),
        }

    if any(w in lower for w in ("sla", "deadline", "escalat", "how long", "time")):
        return {
            "reply": (
                "Our standard SLA response deadlines by priority are: **Emergency: 6 hours**, **High: 24 hours**, "
                "**Medium: 48 hours**, and **Low: 72 hours**. Unresolved complaints past their deadline are automatically escalated."
            ),
        }

    if any(w in lower for w in ("edit", "cancel", "reopen", "feedback", "rating")):
        return {
            "reply": (
                "You can **Edit** or **Cancel** a complaint while it is still Pending/Verified, **Reopen** a resolved/closed "
                "complaint if the issue persists, and submit a **1–5 Star Rating & Feedback** once it is resolved."
            ),
        }

    # Otherwise offer AI classification on the text if it looks like a complaint description
    if len(text.split()) >= 5:
        pred = classify_complaint(text)
        return {
            "reply": (
                f"Based on your description, our AI suggests Category: **{pred['category']}** "
                f"and Priority: **{pred['priority']}** ({pred['confidence']}% confidence). "
                "You can paste this description into the Submit Complaint form to file it."
            ),
        }

    return {
        "reply": (
            "I can help with: (1) Checking complaint status (e.g., 'status of PD-2026-00001'), "
            "(2) Suggesting a category & priority from your description, (3) SLA deadlines, or (4) Uploading evidence & submitting feedback."
        ),
    }
