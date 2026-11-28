import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import streamlit as st
from app_core import connect, extract, insert_referral, change_status, extra_fields, record_followup, update_planned, proposed_visit_week, extract_timeframe

st.set_page_config(page_title="VangaLink | Demo", page_icon="🏥", layout="wide")

def ensure_identity_columns():
    con = connect()
    try:
        con.execute("PRAGMA busy_timeout=15000")
        con.execute("BEGIN IMMEDIATE")
        existing = {r["name"] for r in con.execute("PRAGMA table_info(referrals)")}
        for column in ("patient_name", "identity_status", "patient_type"):
            if column not in existing:
                con.execute(f"ALTER TABLE referrals ADD COLUMN {column} TEXT")
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()

def save_identity(ref_id, name, status, patient_type):
    con = connect()
    try:
        con.execute(
            "UPDATE referrals SET patient_name=?, identity_status=?, patient_type=? WHERE id=? AND status='Arrivé'",
            (name.strip() or None, status, patient_type, ref_id),
        )
        con.commit()
    finally:
        con.close()

ensure_identity_columns()
VANGA_TZ = ZoneInfo("Africa/Kinshasa")
CASES = [
    ("Maternal hypertension", "Hypertension maternelle", "HC07",
     "Femme enceinte de 35 semaines, TA 180/110, maux de tête sévères. Sulfate de magnésium administré. Départ en moto depuis HC07 à 10h20."),
    ("Obstetric bleeding", "Saignement obstétrical", "HC12",
     "Femme enceinte de 38 semaines, saignement vaginal abondant. TA 90/60. Ocytocine administrée. Départ en moto depuis HC12 à 11h35."),
    ("Newborn feeding difficulty", "Difficulté à téter du nouveau-né", "CS05",
     "Nouveau-né de 3 jours, ne tète plus, très faible. Gentamicine non administrée. Transfert depuis CS05 en voiture."),
    ("Planned high-risk pregnancy", "Grossesse à risque — référence planifiée", "HC12",
     "Patiente AM, 29 ans, enceinte de 30 SA. Antécédent de césarienne. Référence planifiée depuis HC12 pour évaluation vers 36 SA. Pas de symptôme aigu signalé."),
]
UI = {
    "pathway": ("Referral pathway (selected by sender)", "Type de référence (choisi par l’émetteur)"),
    "emergency": ("Emergency referral", "Référence urgente"),
    "planned": ("Planned high-risk referral", "Référence planifiée à risque"),
    "planned_list": ("Planned high-risk referrals", "Références planifiées à risque"),
    "planned_week": ("Proposed gestational week", "Semaine de grossesse proposée"),
    "planned_warning": ("A proposed week is NOT a confirmed appointment. Timing requires clinical agreement.", "La semaine proposée n’est PAS un rendez-vous confirmé. Le calendrier exige un accord clinique."),
    "appointment": ("Appointment status", "Statut du rendez-vous"),
    "confirmed_week": ("Confirmed visit week (if agreed)", "Semaine de visite confirmée (si convenue)"),
    "save_appointment": ("Save appointment response", "Enregistrer la réponse du rendez-vous"),
    "planned_no_alert": ("Planned referrals do not use emergency acknowledgement reminders.", "Les références planifiées n’utilisent pas les rappels d’urgence."),
    "requested_timing": ("Requested attendance", "Délai de venue demandé"),
    "confirmed_timing": ("Hospital-confirmed attendance window", "Délai de venue confirmé par l’hôpital"),
    "confirm_timing": ("Save hospital response", "Enregistrer la réponse de l’hôpital"),
    "timing_note": ("Reported timeframe, not an arrival prediction. Hospital confirmation is separate.", "Délai demandé, pas une prédiction d’arrivée. La confirmation hospitalière est distincte."),
    "subtitle": ("Maternal and newborn referral coordination · Demonstration", "Coordination des références maternelles et néonatales · Démonstration"),
    "warning": ("Fictional data only. No real SMS is sent or received. Do not enter real patient information.", "Données fictives uniquement. Aucun SMS réel envoyé ou reçu. Ne saisissez aucune information de patient réel."),
    "help": ("How to test", "Comment tester"),
    "help_steps": ("1. Open SMS simulator and choose a fictional case.  2. Click Simulate receipt.  3. Return to Dashboard, acknowledge the referral and record arrival.", "1. Ouvrez Simulateur SMS et choisissez un cas fictif.  2. Cliquez sur Simuler la réception.  3. Revenez au Tableau de bord, accusez réception et enregistrez l’arrivée."),
    "shared": ("Messages are simulated in the browser. The public demo uses temporary storage shared between visitors. Original French SMS text is always preserved.", "Les SMS sont simulés dans le navigateur. La démonstration utilise une base temporaire partagée. Le SMS français original reste disponible."),
    "tools": ("Demo tools", "Outils de démonstration"),
    "reset_info": ("Reset deletes ALL fictional referrals, including those created by teammates.", "La remise à zéro supprime TOUTES les références fictives, y compris celles des collègues."),
    "confirm": ("I understand that all demo referrals will be deleted", "Je confirme vouloir effacer toutes les références fictives"),
    "reset": ("Reset demo", "Réinitialiser la démonstration"),
    "reset_done": ("Demo referrals cleared.", "Références fictives effacées."),
    "dashboard": ("Hospital dashboard", "Tableau de bord"),
    "simulator": ("SMS simulator", "Simulateur SMS"),
    "sim_title": ("Simulate a message from a rural health centre", "Simuler un SMS depuis un centre de santé"),
    "example": ("Choose a fictional case", "Choisir un cas fictif"),
    "sender": ("Sending facility (fictional)", "Centre émetteur fictif"),
    "message": ("Original SMS (French)", "SMS original (français)"),
    "extracted": ("Extracted information — unverified", "Informations extraites — non vérifiées"),
    "facility": ("Health centre", "Centre"),
    "gestation": ("Gestation", "Grossesse"),
    "bp": ("Blood pressure", "Tension artérielle"),
    "concern": ("Reported concern", "Motif signalé"),
    "treatment": ("Medication mentioned", "Médicament mentionné"),
    "transport": ("Transport", "Transport"),
    "departure": ("Departure time", "Départ"),
    "missing": ("Not provided", "Non précisé"),
    "caution": ("Text extraction is not clinically validated. Medication mentions do not establish administration. Check the original SMS.", "Extraction non validée. La mention d’un médicament ne prouve pas son administration. Vérifiez le SMS original."),
    "submit": ("Simulate SMS receipt", "Simuler la réception"),
    "need_fields": ("Enter a sending facility and message.", "Renseignez le centre et le message."),
    "created": ("Fictional referral #{id} created. Open the dashboard.", "Référence fictive #{id} créée. Ouvrez le tableau de bord."),
    "refresh": ("Updates every 5 seconds. New referrals are highlighted immediately; reminder times are configurable and do NOT indicate clinical urgency.", "Actualisation toutes les 5 secondes. Les nouvelles références sont signalées immédiatement ; les délais de rappel sont configurables et ne représentent PAS un triage clinique."),
    "new": ("New", "Nouvelles"),
    "ack": ("Acknowledged", "Accusées"),
    "arrived": ("Arrived", "Arrivées"),
    "active": ("Active referrals", "Références actives"),
    "none_active": ("No active referrals.", "Aucune référence active."),
    "arrived_section": ("Arrived referrals ({n})", "Références arrivées ({n})"),
    "none_arrived": ("No arrivals recorded.", "Aucune arrivée enregistrée."),
    "ack_button": ("Acknowledge", "Accuser réception"),
    "arrival_button": ("Record arrival", "Enregistrer l’arrivée"),
    "details": ("Show details", "Voir les détails"),
    "hide_details": ("Hide details", "Masquer les détails"),
    "wait": ("Awaiting acknowledgement: {duration}", "En attente d’accusé : {duration}"),
    "new_alert": ("NEW REFERRAL - acknowledgement needed", "NOUVELLE RÉFÉRENCE - accusé requis"),
    "reminder_settings": ("Demo reminder settings (minutes)", "Réglages des rappels de démonstration (minutes)"),
    "first_reminder": ("First reminder", "Premier rappel"),
    "second_reminder": ("Second reminder", "Deuxième rappel"),
    "reminder_help": ("Communication reminders only. Urgent care and phone escalation must not wait for a timer.", "Rappels de communication uniquement. Les soins urgents et les appels ne doivent pas attendre un minuteur."),
    "warning_wait": ("Unacknowledged for {duration}", "Sans accusé depuis {duration}"),
    "late_wait": ("Unacknowledged for {duration} — check communication", "Sans accusé depuis {duration} — vérifier la communication"),
    "identity": ("Identity", "Identité"),
    "identity_section": ("Patient identification on arrival", "Identification à l’arrivée"),
    "patient_name": ("Fictional patient name", "Nom fictif du patient"),
    "patient_type": ("Patient type", "Type de patient"),
    "verification": ("Identity verification status", "Statut de vérification"),
    "verified_check": ("I confirm identity was checked in this fictional scenario", "Je confirme avoir vérifié l’identité dans ce scénario fictif"),
    "save_identity": ("Save identification", "Enregistrer l’identification"),
    "initials": ("Patient initials (reported)", "Initiales (déclarées)"),
    "age": ("Patient age (reported)", "Âge (déclaré)"),
    "attempt": ("First SMS attempt (reported)", "Première tentative SMS (déclarée)"),
    "delay": ("Approximate interval before receipt", "Intervalle approximatif avant réception"),
    "callback": ("Request callback", "Demander un rappel"),
    "escalate": ("Record communication escalation", "Enregistrer une escalade"),
    "followup_note": ("Reason / note", "Motif / note"),
    "callback_saved": ("Callback requested — logged only, no call placed", "Rappel demandé — enregistré uniquement, aucun appel effectué"),
    "escalation_saved": ("Escalation logged (no alert sent)", "Escalade enregistrée (aucune alerte envoyée)"),
    "identity_saved": ("Identification saved successfully.", "Identification enregistrée avec succès."),
    "ack_saved": ("Referral acknowledged.", "Référence accusée."),
    "arrival_saved": ("Arrival recorded.", "Arrivée enregistrée."),
    "verify_error": ("Enter a fictional name and confirm the identity check to mark verified.", "Renseignez un nom fictif et confirmez la vérification."),
    "received": ("Received", "Reçue"),
    "ack_time": ("Acknowledged", "Accusée"),
    "arrival_time": ("Arrived", "Arrivée"),
    "sms_original": ("Original SMS — verify against source", "SMS original — à vérifier"),
    "safety": ("Automatically extracted details are unverified. Never delay urgent care for this software.", "Informations extraites non vérifiées. Ne jamais retarder les soins urgents pour ce logiciel."),
    "baby": ("Possible newborn — confirm", "Nouveau-né présumé — à confirmer"),
    "baby_age": ("Reported newborn age", "Âge déclaré du nouveau-né"),
    "mother": ("Mother", "Mère"),
    "unknown_type": ("Not specified", "Non précisé"),
    "newborn": ("Newborn", "Nouveau-né"),
    "pending": ("Pending", "En attente"),
    "uncertain": ("Identity uncertain", "Identité incertaine"),
    "verified": ("Identity verified", "Identité vérifiée"),
    "reported": ("Reported", "Déclaré"),
    "no_name": ("Not recorded", "Non renseigné"),
    "no_time": ("Pending", "En attente"),
}
TIMING_LABELS = {
    "urgent": ("Urgent / immediate assessment requested", "Urgent / évaluation immédiate demandée"),
    "today": ("Expected today", "Attendu aujourd’hui"),
    "48h": ("Within 48 hours", "Sous 48 heures"),
    "7d": ("Within 7 days", "Sous 7 jours"),
    "14d": ("Within 2 weeks", "Sous 2 semaines"),
    "later": ("Later / specific gestational week", "Plus tard / semaine gestationnelle"),
    "unspecified": ("Not specified", "Non précisé"),
}
def timing_label(code):
    return TIMING_LABELS.get(code or "unspecified", TIMING_LABELS["unspecified"])[0 if lang == "English" else 1]

def tr(key, **kwargs):
    return UI[key][0 if lang == "English" else 1].format(**kwargs)

def translated_value(value):
    if value is None or value == "":
        return tr("missing")
    if lang != "English":
        return str(value)
    text = str(value)
    mapping = [
        ("Hypertension / céphalées mentionnées", "Hypertension / headache reported"),
        ("Saignement mentionné", "Bleeding reported"),
        ("Difficulté d’alimentation mentionnée", "Feeding difficulty reported"),
        ("Difficulté respiratoire mentionnée", "Breathing difficulty reported"),
        ("Convulsions / éclampsie mentionnées", "Convulsions / eclampsia reported"),
        ("administration non vérifiée", "administration unverified"),
        ("Sulfate de magnésium", "Magnesium sulfate"),
        ("Ocytocine", "Oxytocin"),
        ("Gentamicine", "Gentamicin"),
        ("Ampicilline", "Ampicillin"),
        ("Moto", "Motorcycle"),
        ("Voiture", "Car"),
        ("Vélo", "Bicycle"),
        ("À pied", "Walking"),
        ("semaines", "weeks"),
        ("jours", "days"),
        ("Nouveau-né", "Newborn"),
        ("Mère", "Mother"),
        ("En attente", "Pending"),
        ("Identité incertaine", "Identity uncertain"),
        ("Identité vérifiée", "Identity verified"),
        ("Non précisé", "Not provided"),
    ]
    for fr, en in mapping:
        text = text.replace(fr, en)
    return text

def newborn(row):
    if row["patient_type"] == "Nouveau-né":
        return True
    if row["patient_type"] == "Mère":
        return False
    return bool(re.search(r"\b(?:nouveau[- ]n[eé]|nourrisson|b[eé]b[eé])\b", row["original"], re.I))

def age_days(message):
    match = re.search(r"\b(?:de|[aâ]g[eé] de)\s*(\d{1,2})\s*(?:jours?|j)\b", message, re.I)
    return f"{match.group(1)} {'days' if lang == 'English' else 'jours'}" if match else tr("missing")

def time_local(value):
    if not value:
        return tr("no_time")
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(VANGA_TZ).strftime("%d/%m/%Y %H:%M")
    except (ValueError, TypeError):
        return tr("missing")

def elapsed(start, end=None):
    try:
        a = datetime.fromisoformat(start)
        b = datetime.fromisoformat(end) if end else datetime.now(timezone.utc)
        if a.tzinfo is None:
            a = a.replace(tzinfo=timezone.utc)
        if b.tzinfo is None:
            b = b.replace(tzinfo=timezone.utc)
        return max(0, int((b-a).total_seconds()))
    except (ValueError, TypeError):
        return None

def duration(seconds):
    if seconds is None:
        return tr("missing")
    return f"{seconds//60} min {seconds%60:02d} s" if seconds >= 60 else f"{seconds} s"

with st.sidebar:
    lang = st.radio("Language / Langue", ["English", "Français"], horizontal=True)
    st.divider()
    st.subheader(tr("reminder_settings"))
    first_reminder = st.number_input(tr("first_reminder"), min_value=1, max_value=59, value=5, step=1, key="first_reminder")
    second_reminder = st.number_input(tr("second_reminder"), min_value=int(first_reminder)+1, max_value=120, value=max(10, int(first_reminder)+1), step=1, key="second_reminder")
    st.caption(tr("reminder_help"))
    st.divider()
    st.subheader(tr("tools"))
    st.caption(tr("reset_info"))
    confirm_reset = st.checkbox(tr("confirm"))
    if st.button(tr("reset"), disabled=not confirm_reset):
        con = connect()
        try:
            con.execute("DELETE FROM referrals")
            con.commit()
        finally:
            con.close()
        st.session_state.pop("open_referral_id", None)
        st.success(tr("reset_done"))
        st.rerun()

st.title("🏥 VangaLink")
st.caption(tr("subtitle"))
st.warning(tr("warning"))
with st.expander("ℹ️ " + tr("help"), expanded=False):
    st.markdown(tr("help_steps"))
    st.caption(tr("shared"))

dashboard_tab, simulator_tab, nurse_tab = st.tabs(["🏥 " + tr("dashboard"), "📨 " + tr("simulator"), "📱 VangaLink Nurse"])

with simulator_tab:
    st.subheader(tr("sim_title"))
    case_index = st.selectbox(tr("example"), range(len(CASES)),
        format_func=lambda i: CASES[i][0 if lang == "English" else 1])
    if st.session_state.get("case_index") != case_index:
        st.session_state["case_index"] = case_index
        st.session_state["sender_text"] = CASES[case_index][2]
        st.session_state["sms_text"] = CASES[case_index][3]
    pathway = st.radio(tr("pathway"), ["emergency", "planned"],
        index=1 if case_index == 3 else 0,
        format_func=lambda v: tr(v), horizontal=True,
        key=f"pathway_{case_index}")
    sender = st.text_input(tr("sender"), key="sender_text")
    message = st.text_area(tr("message"), key="sms_text", height=125)
    requested_timing = extract_timeframe(message)
    st.write(f"**{tr('requested_timing')} — {'extracted from SMS' if lang == 'English' else 'extrait du SMS'}:** {timing_label(requested_timing)}")
    fields = extract(message)
    extras = extra_fields(message)
    st.caption(tr("timing_note"))
    st.markdown("#### " + tr("extracted"))
    left, right = st.columns(2)
    for i, key in enumerate(("facility", "gestation", "bp", "concern", "treatment", "transport", "departure")):
        with (left if i % 2 == 0 else right):
            st.write(f"**{tr(key)}:** {translated_value(fields.get(key))}")
    st.write(f"**{tr('initials')}:** {extras['patient_initials'] or tr('missing')}")
    st.write(f"**{tr('age')}:** {extras['patient_age'] or tr('missing')}")
    st.write(f"**{tr('attempt')}:** {extras['attempt_time'] or tr('missing')}")
    if pathway == "planned":
        week = proposed_visit_week(message)
        st.write(f"**{tr('planned_week')}:** {week if week is not None else tr('missing')}")
        st.info(tr("planned_warning"))
    st.caption(tr("caution"))
    if st.button("📨 " + tr("submit"), type="primary"):
        if not sender.strip() or not message.strip():
            st.error(tr("need_fields"))
        else:
            ref_id = insert_referral(sender.strip(), message.strip(), pathway=pathway)
            st.success(tr("created", id=ref_id))


with nurse_tab:
    en = lang == "English"
    st.subheader("Nurse referral form" if en else "Formulaire de référence infirmier")
    st.info("Visual demo: the generated SMS is inserted directly into the hospital demo database. No real SMS is sent." if en else "Démonstration : le SMS généré est enregistré directement dans la base hospitalière. Aucun SMS réel n'est envoyé.")
    with st.form("nurse_form"):
        pathway_n = st.radio("Referral pathway" if en else "Type de référence", ["emergency", "planned"], format_func=lambda x: ("Emergency" if x=="emergency" else "Planned high-risk") if en else ("Urgence" if x=="emergency" else "Planifiée à risque"), horizontal=True)
        centre_n = st.text_input("Health centre" if en else "Centre de santé", "HC07")
        baby_n = st.checkbox("Newborn" if en else "Nouveau-né")
        initials_n = st.text_input("Initials (optional)" if en else "Initiales (facultatif)", "MK")
        age_n = st.number_input("Maternal age (years)" if en else "Âge maternel (ans)", 0, 110, 28)
        gest_n = st.number_input("Gestation (weeks)" if en else "Grossesse (SA)", 0, 43, 35)
        days_n = st.number_input("Newborn age (days)" if en else "Âge du bébé (jours)", 0, 60, 0)
        bp_n = st.text_input("Blood pressure (if known)" if en else "TA (si connue)", "")
        reason_n = st.text_area("Reason / observed signs" if en else "Motif / signes observés")
        treatment_n = st.text_area("Reported treatments" if en else "Traitements déclarés")
        transport_n = st.selectbox("Transport", ["", "Moto", "Ambulance", "Voiture", "À pied"])
        depart_n = st.text_input("Departure time (HHhMM, optional)" if en else "Heure de départ (HHhMM, facultatif)", "")
        timing_n = st.selectbox("Requested attendance (planned)" if en else "Venue souhaitée (planifiée)", ["", "aujourd'hui", "dans les 48 heures", "dans une semaine", "dans les deux prochaines semaines"])
        week_n = st.number_input("Target gestational week (optional)" if en else "Semaine de visite souhaitée (facultatif)", 0, 43, 0)
        attempt_n = st.text_input("First SMS attempt (HHhMM, optional)" if en else "Première tentative SMS (HHhMM, facultatif)", "")
        generate_n = st.form_submit_button("Generate French SMS" if en else "Générer le SMS français", type="primary")
    if generate_n:
        if not centre_n.strip() or not reason_n.strip():
            st.error("Health centre and reason are required." if en else "Le centre et le motif sont requis.")
        else:
            person = ("Nouveau-né" + (f" de {days_n} jours" if days_n else "") + (f", initiales {initials_n.upper()}" if initials_n else "")) if baby_n else ("Patiente " + (initials_n.upper() if initials_n else "") + (f", {age_n} ans" if age_n else "") + (f", enceinte de {gest_n} SA" if gest_n else ""))
            parts = ["Référence urgente" if pathway_n=="emergency" else "Référence planifiée", person]
            if bp_n.strip(): parts.append("TA "+bp_n.strip())
            parts.append("Motif: "+reason_n.strip())
            if treatment_n.strip(): parts.append("Traitements déclarés: "+treatment_n.strip())
            if pathway_n=="emergency":
                if transport_n: parts.append("Transport "+transport_n)
                if depart_n.strip(): parts.append("Départ en "+(transport_n or "transport")+" depuis "+centre_n.upper()+" à "+depart_n.strip())
            else:
                if timing_n: parts.append("Évaluation "+timing_n)
                elif week_n: parts.append(f"Évaluation vers {week_n} SA")
            if attempt_n.strip(): parts.append("SMS tenté à "+attempt_n.strip())
            parts.append("Depuis "+centre_n.upper())
            generated_n = ". ".join(parts)+"."
            st.session_state["nurse_generated"] = (centre_n.strip(), generated_n, pathway_n)
            st.session_state["nurse_sent"] = False
    if "nurse_generated" in st.session_state:
        centre_n, generated_n, pathway_n = st.session_state["nurse_generated"]
        st.markdown("#### French SMS preview" if en else "#### Aperçu du SMS français")
        st.code(generated_n, language=None)
        st.caption(f"{len(generated_n)} characters — may span multiple SMS segments." if en else f"{len(generated_n)} caractères — plusieurs segments SMS possibles.")
        if st.button("Send to hospital (DEMO)" if en else "Envoyer à l'hôpital (DÉMO)", type="primary", disabled=st.session_state.get("nurse_sent",False)):
            ref_id = insert_referral(centre_n, generated_n, pathway=pathway_n)
            st.session_state["nurse_sent"] = True
            st.session_state["nurse_last_id"] = ref_id
            st.rerun()
        if st.session_state.get("nurse_sent"):
            st.success(("Referral #{} is now in the hospital dashboard." if en else "Référence n°{} enregistrée au tableau de bord.").format(st.session_state["nurse_last_id"]))
        st.caption("No real SMS was sent. In deployment, the nurse would send this text from the phone's SMS app." if en else "Aucun SMS réel envoyé. En pratique, l'infirmier enverrait ce texte depuis l'application SMS.")

with dashboard_tab:
    st.caption(tr("refresh"))

    @st.fragment(run_every="5s")
    def live_dashboard():
        con = connect()
        try:
            rows = con.execute("SELECT * FROM referrals ORDER BY id DESC").fetchall()
        finally:
            con.close()
        flash = st.session_state.get("referral_flash")
        if flash:
            st.success(tr(flash))
        a, b, c = st.columns(3)
        a.metric("🟠 " + tr("new"), sum(r["status"] == "Nouveau" for r in rows))
        b.metric("🔵 " + tr("ack"), sum(r["status"] == "Accusé" for r in rows))
        c.metric("🟢 " + tr("arrived"), sum(r["status"] == "Arrivé" for r in rows))
        active = [r for r in rows if r["status"] != "Arrivé" and r["referral_pathway"] != "planned"]
        planned = [r for r in rows if r["status"] != "Arrivé" and r["referral_pathway"] == "planned"]
        arrived = [r for r in rows if r["status"] == "Arrivé"]
        active.sort(key=lambda r: -r["id"])  # Stable newest-first order, regardless of acknowledgement

        def card(r):
            rid = r["id"]
            is_baby = newborn(r)
            with st.container(border=True):
                heading, status_col = st.columns([4, 1])
                heading.markdown(f"**#{rid} · {r['facility'] or r['sender']} · {translated_value(r['concern'])}**")
                status_col.markdown("**" + {"Nouveau": tr("new"), "Accusé": tr("ack"), "Arrivé": tr("arrived")}.get(r["status"], r["status"]) + "**")
                st.caption(f"**{tr('requested_timing')} (SMS):** {timing_label(r['requested_timeframe'])}")
                summary = []
                if is_baby:
                    summary.extend([tr("baby"), age_days(r["original"])])
                else:
                    if r["gestation"]:
                        summary.append(translated_value(r["gestation"]))
                    if r["bp"]:
                        summary.append("BP " + r["bp"] if lang == "English" else "TA " + r["bp"])
                if r["patient_initials"]:
                    summary.append(tr("initials") + ": " + r["patient_initials"])
                if r["patient_age"]:
                    summary.append(str(r["patient_age"]) + (" years" if lang == "English" else " ans"))
                if r["transport"]:
                    summary.append(translated_value(r["transport"]))
                if r["departure"]:
                    summary.append(tr("departure") + " " + r["departure"])
                st.caption(" · ".join(summary))
                if r["status"] == "Nouveau":
                    st.info("🔔 " + tr("new_alert"))
                    waiting = elapsed(r["received_at"])
                    if waiting is not None:
                        if waiting >= int(second_reminder) * 60:
                            st.error("🔴 " + tr("late_wait", duration=duration(waiting)))
                        elif waiting >= int(first_reminder) * 60:
                            st.warning("🟠 " + tr("warning_wait", duration=duration(waiting)))
                        else:
                            st.caption(tr("wait", duration=duration(waiting)))
                if r["status"] == "Arrivé":
                    st.caption(tr("identity") + ": " + translated_value(r["identity_status"] or "En attente"))
                act, view = st.columns(2)
                if r["referral_pathway"] == "planned" and r["status"] == "Nouveau":
                    if act.button("✓ " + tr("ack_button"), key=f"planned_ack_{rid}", use_container_width=True):
                        change_status(rid, "Nouveau", "Accusé", "acknowledged_at")
                        st.session_state["open_referral_id"] = rid
                        st.rerun(scope="fragment")
                elif r["status"] == "Nouveau":
                    if act.button("✓ " + tr("ack_button"), key=f"ack_{rid}", type="primary", use_container_width=True):
                        change_status(rid, "Nouveau", "Accusé", "acknowledged_at")
                        st.session_state["open_referral_id"] = rid
                        st.session_state["referral_flash"] = "ack_saved"
                        st.toast(tr("ack_saved"), icon="✅")
                        st.rerun(scope="fragment")
                elif r["status"] == "Accusé":
                    if act.button("✓ " + tr("arrival_button"), key=f"arr_{rid}", type="primary", use_container_width=True):
                        change_status(rid, "Accusé", "Arrivé", "arrived_at")
                        st.session_state["open_referral_id"] = rid
                        st.session_state["referral_flash"] = "arrival_saved"
                        st.toast(tr("arrival_saved"), icon="✅")
                        st.rerun(scope="fragment")
                else:
                    act.caption(tr("arrived"))
                open_now = st.session_state.get("open_referral_id") == rid
                if view.button(tr("hide_details") if open_now else tr("details"), key=f"view_{rid}", use_container_width=True):
                    st.session_state["open_referral_id"] = None if open_now else rid
                    st.rerun(scope="fragment")

                if open_now:
                    st.divider()
                    left, right = st.columns(2)
                    with left:
                        st.write(f"**{tr('facility')}:** {r['facility'] or r['sender']}")
                        if is_baby:
                            st.write(f"**{tr('baby_age')}:** {age_days(r['original'])}")
                        else:
                            st.write(f"**{tr('gestation')}:** {translated_value(r['gestation'])}")
                            st.write(f"**{tr('bp')}:** {translated_value(r['bp'])}")
                    with right:
                        st.write(f"**{tr('transport')}:** {translated_value(r['transport'])}")
                        st.write(f"**{tr('departure')}:** {translated_value(r['departure'])}")
                        st.write(f"**{tr('treatment')}:** {translated_value(r['treatment'])}")
                    st.write(f"**{tr('initials')}:** {r['patient_initials'] or tr('missing')}")
                    st.write(f"**{tr('age')}:** {r['patient_age'] or tr('missing')}")
                    st.write(f"**{tr('attempt')}:** {r['attempt_time'] or tr('missing')}")
                    if r["attempt_time"]:
                        recv = datetime.fromisoformat(r["received_at"])
                        if recv.tzinfo is None:
                            recv = recv.replace(tzinfo=timezone.utc)
                        local = recv.astimezone(VANGA_TZ)
                        delta = local.hour * 60 + local.minute - int(r["attempt_time"][:2]) * 60 - int(r["attempt_time"][3:])
                        if 0 <= delta <= 720:
                            st.caption(f"{tr('delay')}: ~{delta} min (reported, same-day assumption)")
                        else:
                            st.caption(f"{tr('delay')}: {tr('missing')} (ambiguous date/time)")
                    x, y, z = st.columns(3)
                    x.caption(tr("received")); x.write(time_local(r["received_at"]))
                    y.caption(tr("ack_time")); y.write(time_local(r["acknowledged_at"]))
                    z.caption(tr("arrival_time")); z.write(time_local(r["arrived_at"]))
                    with st.expander(tr("sms_original")):
                        st.code(r["original"], language=None)
                    st.caption(tr("safety"))
                    # Optional callback request: no note or escalation form.
                    if r["callback_requested_at"]:
                        st.success(tr("callback_saved") + " · " + time_local(r["callback_requested_at"]))
                    else:
                        if st.button("☎ " + tr("callback"), key=f"cb_{rid}", use_container_width=True):
                            record_followup(rid, "callback", "")
                            st.rerun(scope="fragment")
                    # A centre code is not a callable number.
                    sender_number = str(r["sender"]).strip()
                    if re.fullmatch(r"\\+?\\d{8,15}", sender_number):
                        st.caption(("Sending phone: " if lang == "English" else "Téléphone émetteur : ") + sender_number)
                    else:
                        st.caption("Callback number not available — use verified facility directory." if lang == "English"
                                   else "Numéro de rappel indisponible — consulter le répertoire vérifié du centre.")
                    if r["referral_pathway"] == "planned":
                        st.markdown("#### " + tr("appointment"))
                        st.caption(tr("planned_warning"))
                        st.write(f"**{tr('planned_week')}:** {r['proposed_week'] or tr('missing')}")
                        appt_codes = ["Awaiting scheduling", "Appointment confirmed", "Clarification needed"]
                        appt_labels = {
                            "Awaiting scheduling": ("Awaiting scheduling", "En attente de planification"),
                            "Appointment confirmed": ("Appointment confirmed", "Rendez-vous confirmé"),
                            "Clarification needed": ("Clarification needed", "Précisions nécessaires"),
                        }
                        with st.form(key=f"appt_{rid}"):
                            status_appt = st.selectbox(tr("appointment"), appt_codes,
                                index=appt_codes.index(r["appointment_status"]) if r["appointment_status"] in appt_codes else 0,
                                format_func=lambda v: appt_labels[v][0 if lang == "English" else 1])
                            confirmed = st.number_input(tr("confirmed_week"), min_value=1, max_value=43,
                                value=int(r["confirmed_week"]) if r["confirmed_week"] else 36)
                            if st.form_submit_button(tr("save_appointment")):
                                update_planned(rid, status_appt, int(confirmed) if status_appt == "Appointment confirmed" else None)
                                st.toast(tr("save_appointment"), icon="✅")
                                st.rerun(scope="fragment")
                        if r["appointment_status"] == "Appointment confirmed":
                            st.write(f"**{tr('confirmed_week')}:** {r['confirmed_week']}")
                    if r["status"] == "Arrivé":
                        st.markdown("#### " + tr("identity_section"))
                        st.write(f"**{tr('patient_name')}:** {r['patient_name'] or tr('no_name')}")
                        st.write(f"**{tr('verification')}:** {translated_value(r['identity_status'] or 'En attente')}")
                        types = ["Non précisé", "Mère", "Nouveau-né"]
                        states = ["En attente", "Identité incertaine", "Identité vérifiée"]
                        type_keys = ["unknown_type", "mother", "newborn"]
                        state_keys = ["pending", "uncertain", "verified"]
                        with st.form(key=f"identity_{rid}"):
                            ptype = st.selectbox(tr("patient_type"), types,
                                index=types.index(r["patient_type"]) if r["patient_type"] in types else 0,
                                format_func=lambda v: tr(type_keys[types.index(v)]))
                            pname = st.text_input(tr("patient_name"), value=r["patient_name"] or "", max_chars=100)
                            identity = st.selectbox(tr("verification"), states,
                                index=states.index(r["identity_status"]) if r["identity_status"] in states else 0,
                                format_func=lambda v: tr(state_keys[states.index(v)]))
                            verified = st.checkbox(tr("verified_check"))
                            if st.form_submit_button(tr("save_identity"), use_container_width=True):
                                if identity == "Identité vérifiée" and (not pname.strip() or not verified):
                                    st.error(tr("verify_error"))
                                else:
                                    save_identity(rid, pname, identity, ptype)
                                    st.session_state["open_referral_id"] = rid
                                    st.session_state["referral_flash"] = "identity_saved"
                                    st.toast(tr("identity_saved"), icon="✅")
                                    st.rerun(scope="fragment")

        st.subheader(tr("active"))
        if not active:
            st.info(tr("none_active"))
        for r in active:
            card(r)
        st.subheader(tr("planned_list"))
        if not planned:
            st.caption(tr("missing"))
        for r in planned:
            card(r)
        with st.expander(
            tr("arrived_section", n=len(arrived)),
            expanded=any(r["id"] == st.session_state.get("open_referral_id") for r in arrived)
        ):
            if not arrived:
                st.caption(tr("none_arrived"))
            for r in arrived:
                card(r)

    live_dashboard()

