
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
import streamlit as st

DB = Path(__file__).with_name("referrals.db")

def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def connect():
    con = sqlite3.connect(DB, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("""CREATE TABLE IF NOT EXISTS referrals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sender TEXT NOT NULL, original TEXT NOT NULL,
        facility TEXT, gestation TEXT, bp TEXT, concern TEXT,
        treatment TEXT, transport TEXT, departure TEXT,
        status TEXT NOT NULL DEFAULT 'Nouveau',
        received_at TEXT NOT NULL, acknowledged_at TEXT, arrived_at TEXT
    )""")
    con.execute("BEGIN IMMEDIATE")
    existing = {r[1] for r in con.execute("PRAGMA table_info(referrals)")}
    for col in ("patient_initials","patient_age","attempt_time","callback_requested_at","callback_note","escalated_at","escalation_note","referral_pathway","proposed_week","appointment_status","confirmed_week","feedback_status","feedback_recorded_at","feedback_delivered_at","requested_timeframe","confirmed_timeframe"):
        if col not in existing:
            con.execute(f"ALTER TABLE referrals ADD COLUMN {col} TEXT")
    con.commit()
    return con

def extract(message):
    t = message.lower()
    code = re.search(r"\b(hc|cs)\s*[-:]?\s*(\d+)\b", t)
    named = re.search(r"\bcentre de sant[eé]\s+(?:de\s+|du\s+|d['’]\s*)?([a-z][a-z0-9_-]{1,24})\b", t)
    facility = (code.group(1).upper() + code.group(2)) if code else (
        "Centre de santé de " + named.group(1).capitalize() if named else None
    )
    gest = re.search(r"\b(\d{1,2})\s*(?:sa|semaines?|sem\.?|weeks?)\b", t)
    bps = re.findall(r"\b(\d{2,3})\s*/\s*(\d{2,3})\b", t)
    valid = list(dict.fromkeys(f"{int(a)}/{int(b)}" for a,b in bps if 50 <= int(a) <= 300 and 20 <= int(b) <= 200))
    bp = valid[0] if len(valid) == 1 else ("Plusieurs valeurs — à vérifier" if valid else None)
    transport = next((v for p,v in [
        (r"\bmoto\b|motocyc", "Moto"), (r"\bambulance\b", "Ambulance"),
        (r"\bvoiture\b|\bauto\b", "Voiture"), (r"\bv[eé]lo\b", "Vélo"),
        (r"\b[aà] pied\b", "À pied")] if re.search(p,t)), None)
    concern = next((v for p,v in [
        (r"convulsion|[eé]clamps", "Convulsions / éclampsie mentionnées"),
        (r"saign|h[eé]morrag", "Saignement mentionné"),
        (r"c[eé]phal|maux de t[eê]te|hypertension|tension [eé]lev", "Hypertension / céphalées mentionnées"),
        (r"ne respire pas|difficult[eé] respir|respiration difficile", "Difficulté respiratoire mentionnée"),
        (r"ne t[eè]te (?:pas|plus)|refus de t[eé]ter|ne mange pas", "Difficulté d’alimentation mentionnée")
    ] if re.search(p,t)), None)
    drugs = []
    for pattern,name in [
        (r"\bmgso4\b|sulfate de magn[eé]sium", "Sulfate de magnésium"),
        (r"\bgentamicine\b", "Gentamicine"),
        (r"\bampicilline\b", "Ampicilline"),
        (r"\bocytocine\b", "Ocytocine")
    ]:
        if re.search(pattern,t):
            drugs.append(name + " (administration non vérifiée)")
    departure_match = re.search(
        r"\b(?:d[eé]part|parti(?:e)?|quitt[eé]|en route)\b[^.!?\n]{0,100}?\b(?:[aà]\s*)?(\d{1,2})\s*[h:]\s*(\d{2})\b", t
    )
    departure = None
    if departure_match:
        h,m = map(int,departure_match.groups())
        if h <= 23 and m <= 59:
            departure = f"{h:02d}h{m:02d}"
    return dict(
        facility=facility, gestation=f"{gest.group(1)} semaines" if gest else None,
        bp=bp, concern=concern, treatment=" ; ".join(drugs) if drugs else None,
        transport=transport, departure=departure
    )

def extra_fields(message):
    initials = re.search(r"\b(?i:patiente?|initiales?|patient)\s*[:=]?\s*([A-Z]{2,4})\b", message)
    age = re.search(r"\b(?:[aâ]g[eé]e?\s*[:=]?\s*|patiente?\s+[A-Z]{2,4}\s*,?\s*)(\d{1,3})\s*ans\b", message, re.I)
    attempt = re.search(r"\b(?:sms\s+tent[eé]|tentative\s+d['’]envoi|premi[eè]re\s+tentative)\s*(?:[aà]\s*)?(\d{1,2})\s*[h:]\s*(\d{2})\b", message, re.I)
    time = None
    if attempt and int(attempt.group(1)) < 24 and int(attempt.group(2)) < 60:
        time = f"{int(attempt.group(1)):02d}:{int(attempt.group(2)):02d}"
    return dict(patient_initials=initials.group(1) if initials else None,
                patient_age=age.group(1) if age and 0 < int(age.group(1)) < 120 else None,
                attempt_time=time)

def record_followup(ref_id, kind, note):
    columns = {"callback": ("callback_requested_at", "callback_note"),
               "escalation": ("escalated_at", "escalation_note")}
    if kind not in columns:
        raise ValueError("Invalid followup")
    stamp, detail = columns[kind]
    con = connect()
    try:
        con.execute(f"UPDATE referrals SET {stamp}=?, {detail}=? WHERE id=?", (now(), note.strip()[:300], ref_id))
        con.commit()
    finally:
        con.close()

def proposed_visit_week(message):
    # Reported plan only; never interpreted as a clinical recommendation.
    match = re.search(
        r"\b(?:vers|autour de|[aà]|pour)\s*(\d{1,2})\s*(?:sa|semaines?)\b",
        message, re.I
    )
    return int(match.group(1)) if match and 1 <= int(match.group(1)) <= 43 else None

def update_planned(ref_id, status, confirmed_week=None):
    if status not in ("Awaiting scheduling", "Appointment confirmed", "Clarification needed"):
        raise ValueError("Invalid appointment status")
    con = connect()
    try:
        con.execute(
            "UPDATE referrals SET appointment_status=?, confirmed_week=? WHERE id=? AND referral_pathway='planned'",
            (status, confirmed_week if status == "Appointment confirmed" else None, ref_id)
        )
        con.commit()
    finally:
        con.close()

def record_operational_feedback(ref_id, status):
    if status not in ("Prepared", "Delivered", "Unable to contact"):
        raise ValueError("Invalid feedback status")
    con = connect()
    try:
        timestamp = now()
        con.execute(
            """UPDATE referrals SET feedback_status=?, feedback_recorded_at=?,
            feedback_delivered_at=? WHERE id=?""",
            (status, timestamp, timestamp if status == "Delivered" else None, ref_id)
        )
        con.commit()
    finally:
        con.close()

TIMEFRAMES = ("urgent", "today", "48h", "7d", "14d", "later", "unspecified")

def extract_timeframe(message):
    """Conservative extraction of explicitly requested attendance timing."""
    text = message.lower()
    # Split into clauses; do not treat a negated urgency statement as urgent.
    clauses = re.split(r"[.!?;\n]+", text)
    patterns = [
        (r"\b(?:urgence|urgent(?:e)?|imm[eé]diat(?:e)?|d[eè]s maintenant)\b", "urgent"),
        (r"\b(?:aujourd['’]hui|ce jour)\b", "today"),
        (r"\b(?:48\s*(?:h|heures?)|deux jours)\b", "48h"),
        (r"\b(?:dans\s+(?:les?\s+)?(?:7\s+jours|une\s+semaine)|sous\s+une\s+semaine)\b", "7d"),
        (r"\b(?:dans\s+(?:les?\s+)?(?:14\s+jours|deux\s+semaines)|dans\s+les\s+deux\s+prochaines\s+semaines)\b", "14d"),
        (r"\b(?:vers|autour\s+de)\s*\d{1,2}\s*(?:sa|semaines?)\b", "later"),
    ]
    found = set()
    for clause in clauses:
        for pattern, category in patterns:
            for match in re.finditer(pattern, clause):
                before = clause[max(0, match.start() - 28):match.start()]
                if category == "urgent" and re.search(
                    r"(?:pas\s+d['’]?\s*|non\s+|sans\s+|aucune?\s+|pas\s+)\s*$", before
                ):
                    continue
                # Avoid treating "no urgency currently" as an attendance request.
                if category == "urgent" and re.search(
                    r"\b(?:pas\s+d['’]?\s*urgence|non\s+urgent|sans\s+urgence|aucune\s+urgence)\b",
                    clause
                ):
                    continue
                found.add(category)
    if len(found) == 1:
        return next(iter(found))
    # Unknown or conflicting timeframes should not be silently resolved.
    return "unspecified"


def set_confirmed_timeframe(ref_id, value):
    if value not in TIMEFRAMES:
        raise ValueError("Invalid timeframe")
    con = connect()
    try:
        con.execute("UPDATE referrals SET confirmed_timeframe=? WHERE id=?", (value, ref_id))
        con.commit()
    finally:
        con.close()

def insert_referral(sender, message, pathway="emergency", requested_timeframe=None):
    if pathway not in ("emergency", "planned"):
        raise ValueError("Invalid referral pathway")
    if requested_timeframe is None:
        requested_timeframe = extract_timeframe(message)
    if requested_timeframe not in TIMEFRAMES:
        raise ValueError("Invalid timeframe")
    fields = extract(message)
    extras = extra_fields(message)
    target_week = proposed_visit_week(message) if pathway == "planned" else None
    con = connect()
    try:
        cur = con.execute("""INSERT INTO referrals
            (sender,original,facility,gestation,bp,concern,treatment,transport,departure,received_at,patient_initials,patient_age,attempt_time,referral_pathway,proposed_week,appointment_status,requested_timeframe)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (sender, message, fields["facility"], fields["gestation"], fields["bp"],
             fields["concern"], fields["treatment"], fields["transport"], fields["departure"], now(), extras["patient_initials"], extras["patient_age"], extras["attempt_time"], pathway, target_week, "Awaiting scheduling" if pathway == "planned" else None, requested_timeframe))
        con.commit()
        return cur.lastrowid
    finally:
        con.close()

def change_status(ref_id, expected, new_status, timestamp_field):
    con = connect()
    try:
        con.execute(
            f"UPDATE referrals SET status=?, {timestamp_field}=? WHERE id=? AND status=?",
            (new_status, now(), ref_id, expected)
        )
        con.commit()
    finally:
        con.close()

