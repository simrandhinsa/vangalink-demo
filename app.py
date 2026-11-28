from datetime import datetime, timezone
import re
from zoneinfo import ZoneInfo
import streamlit as st
from app_core import connect, extract, insert_referral, change_status


def ensure_identity_columns():
    """Safely add patient-identification columns."""
    con = connect()

    try:
        con.execute("PRAGMA busy_timeout=15000")

        # Prevent two sessions from changing the schema simultaneously.
        con.execute("BEGIN IMMEDIATE")

        existing = {
            row["name"]
            for row in con.execute("PRAGMA table_info(referrals)")
        }

        for col in (
            "patient_name",
            "identity_status",
            "patient_type",
        ):
            if col not in existing:
                con.execute(
                    f"ALTER TABLE referrals ADD COLUMN {col} TEXT"
                )

        con.commit()

    except Exception:
        con.rollback()
        raise

    finally:
        con.close()


def save_identity(ref_id, patient_name, identity_status, patient_type):
    con = connect()
    try:
        con.execute(
            '''UPDATE referrals
               SET patient_name=?, identity_status=?, patient_type=?
               WHERE id=? AND status='Arrivé' ''',
            (patient_name.strip() or None, identity_status, patient_type, ref_id)
        )
        con.commit()
    finally:
        con.close()


def inferred_newborn(row):
    if row['patient_type'] == 'Nouveau-né':
        return True
    if row['patient_type'] == 'Mère':
        return False
    return bool(re.search(r'\\b(?:nouveau[- ]n[eé]|nourrisson|b[eé]b[eé])\\b',
                          row['original'], re.IGNORECASE))


def newborn_age(message):
    match = re.search(r'\\b(?:de|[aâ]g[eé] de)\\s*(\\d{1,2})\\s*(?:jours?|j)\\b',
                      message, re.IGNORECASE)
    return f'{match.group(1)} jours' if match else 'Non précisé'


ensure_identity_columns()

VANGA_TZ = ZoneInfo('Africa/Kinshasa')
EXAMPLES = {
    'Hypertension pendant la grossesse': ('HC07', 'Femme enceinte de 35 semaines, TA 180/110, maux de tête sévères. Sulfate de magnésium administré. Départ en moto depuis HC07 à 10h20.'),
    'Saignement obstétrical': ('HC12', 'Femme enceinte de 38 semaines, saignement vaginal abondant depuis 30 min. TA 90/60. Ocytocine administrée. Départ en moto depuis HC12 à 11h35.'),
    'Nouveau-né avec difficulté à téter': ('CS05', 'Nouveau-né de 3 jours, ne tète plus, très faible. Gentamicine non administrée. Transfert depuis CS05 en voiture.'),
}

def readable_time(value):
    if not value:
        return 'En attente'
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        dt = dt.astimezone(VANGA_TZ)
        return dt.strftime('%d/%m/%Y à %H:%M')
    except (TypeError, ValueError):
        return 'Date indisponible'

def seconds_between(a, b):
    try:
        start, end = datetime.fromisoformat(a), datetime.fromisoformat(b)
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        if end.tzinfo is None:
            end = end.replace(tzinfo=timezone.utc)
        return max(0, int((end - start).total_seconds()))
    except (ValueError, TypeError):
        return None

def duration(seconds):
    if seconds is None:
        return 'Non disponible'
    if seconds < 60:
        return f'{seconds} s'
    return f'{seconds // 60} min {seconds % 60:02d} s'

st.set_page_config(page_title='VangaLink | Démonstration', page_icon='🏥', layout='wide')
st.title('🏥 VangaLink')
st.caption('Coordination des références maternelles et néonatales · Prototype de démonstration')
st.warning('Données fictives uniquement. Aucun SMS réel envoyé ou reçu. Ne saisissez aucune information de patient réel.')

with st.expander('ℹ️ Comment tester cette démonstration', expanded=True):
    st.markdown('**1.** Ouvrez **Simulateur SMS** et choisissez un exemple.  **2.** Cliquez sur **Simuler la réception**.  **3.** Revenez au **Tableau de bord**, accusez réception puis enregistrez l’arrivée.')
    st.caption('Les SMS sont simulés dans le navigateur. Le site public utilise une base de données de démonstration temporaire et partagée entre visiteurs. Les noms fictifs sont saisis uniquement après l’arrivée.')

with st.sidebar:
    st.subheader('Outils de démonstration')
    st.caption('La remise à zéro supprime toutes les références fictives de la base partagée, y compris celles créées par vos collègues.')
    confirm_reset = st.checkbox('Je confirme vouloir effacer toutes les références fictives')
    if st.button('🗑️ Réinitialiser la démonstration', disabled=not confirm_reset):
        con = connect()
        try:
            con.execute('DELETE FROM referrals')
            con.commit()
        finally:
            con.close()
        st.success('Toutes les références fictives ont été effacées.')
        st.rerun()

dashboard_tab, simulator_tab = st.tabs(['🏥 Tableau de bord', '📨 Simulateur SMS'])

with simulator_tab:
    st.subheader('Simuler un SMS depuis un centre de santé')
    choice = st.selectbox('Choisir un cas fictif', list(EXAMPLES))
    if st.session_state.get('example_choice') != choice:
        st.session_state['example_choice'] = choice
        st.session_state['sender_input'], st.session_state['sms_input'] = EXAMPLES[choice]
    sender = st.text_input('Centre émetteur fictif', key='sender_input')
    message = st.text_area('Message en français', key='sms_input', height=125)
    fields = extract(message)
    st.markdown('#### Aperçu des informations repérées')
    left, right = st.columns(2)
    for i, (key, label) in enumerate([
        ('facility', 'Centre'), ('gestation', 'Grossesse'), ('bp', 'Tension artérielle'),
        ('concern', 'Motif signalé'), ('treatment', 'Médicament mentionné'),
        ('transport', 'Transport'), ('departure', 'Départ')
    ]):
        (left if i % 2 == 0 else right).write(f'**{label} :** {fields[key] or "Non précisé"}')
    st.caption('Extraction indicative : la présence d’un médicament dans le SMS ne prouve pas son administration. Vérifier le message original.')
    if st.button('📨 Simuler la réception', type='primary'):
        if not sender.strip() or not message.strip():
            st.error('Veuillez renseigner le centre et le message.')
        else:
            ref_id = insert_referral(sender.strip(), message.strip())
            st.success(f'Référence fictive #{ref_id} créée. Ouvrez « Tableau de bord ».')

with dashboard_tab:
    st.caption('Actualisation toutes les 5 secondes. Les alertes à 5 et 10 minutes sont des seuils de démonstration, pas des règles de triage clinique.')

    @st.fragment(run_every='5s')
    def live_dashboard():
        con = connect()
        try:
            rows = con.execute('SELECT * FROM referrals ORDER BY id DESC').fetchall()
        finally:
            con.close()
        a, b, c = st.columns(3)
        a.metric('🟠 Nouvelles', sum(r['status'] == 'Nouveau' for r in rows))
        b.metric('🔵 Accusées', sum(r['status'] == 'Accusé' for r in rows))
        c.metric('🟢 Arrivées', sum(r['status'] == 'Arrivé' for r in rows))
        state = st.selectbox('Filtrer les références', ['Toutes', 'Nouveau', 'Accusé', 'Arrivé'])
        filtered = [r for r in rows if state == 'Toutes' or r['status'] == state]
        if not filtered:
            st.info('Aucune référence à afficher. Utilisez le simulateur SMS pour créer un exemple.')
        for r in filtered:
            status = r['status']
            wait_seconds = seconds_between(r['received_at'], datetime.now(timezone.utc).isoformat()) if status == 'Nouveau' else None
            baby = inferred_newborn(r)
            patient_label = r['patient_type'] if r['patient_type'] in ('Mère', 'Nouveau-né') else ('Nouveau-né présumé' if baby else 'Type à confirmer')
            identity_label = r['identity_status'] or 'Identité non vérifiée'
            label = f"#{r['id']} · {r['facility'] or r['sender']} · {patient_label} · {r['concern'] or 'Motif non précisé'} · {status}"
            if status == 'Arrivé':
                label += f" · {identity_label}"
            with st.expander(label, expanded=status == 'Nouveau'):
                if wait_seconds is not None:
                    if wait_seconds >= 600:
                        st.error(f'🔴 Sans accusé depuis {duration(wait_seconds)} — vérifier la communication.')
                    elif wait_seconds >= 300:
                        st.warning(f'🟠 Sans accusé depuis {duration(wait_seconds)}.')
                    else:
                        st.info(f'En attente d’accusé · {duration(wait_seconds)}')
                left, right = st.columns(2)
                with left:
                    st.write(f"**Centre :** {r['facility'] or r['sender']}")
                    if baby:
                        st.write(f"**Âge du nouveau-né (déclaré) :** {newborn_age(r['original'])}")
                        st.write("**Type de patient :** Nouveau-né présumé — à confirmer" if r['patient_type'] != 'Nouveau-né' else "**Type de patient :** Nouveau-né (saisi à l'arrivée)")
                    else:
                        st.write(f"**Grossesse :** {r['gestation'] or 'Non précisée'}")
                        st.write(f"**TA :** {r['bp'] or 'Non précisée'}")
                with right:
                    st.write(f"**Transport :** {r['transport'] or 'Non précisé'}")
                    st.write(f"**Départ :** {r['departure'] or 'Non précisé'}")
                    st.write(f"**Médicament mentionné :** {r['treatment'] or 'Non précisé'}")
                st.markdown('**Chronologie de la référence (heure locale de Vanga)**')
                x, y, z = st.columns(3)
                x.caption('Reçue'); x.write(readable_time(r['received_at']))
                y.caption('Accusée'); y.write(readable_time(r['acknowledged_at']))
                z.caption('Arrivée'); z.write(readable_time(r['arrived_at']))
                if r['acknowledged_at']:
                    st.caption(f"Délai de réception → accusé : {duration(seconds_between(r['received_at'], r['acknowledged_at']))}")
                with st.expander('Afficher le SMS original'):
                    st.code(r['original'], language=None)
                st.caption('Les champs extraits ne sont pas validés. La prise en charge urgente ne doit jamais attendre une alerte numérique.')
                if status == 'Nouveau':
                    if st.button('✓ Accuser réception', key=f"ack_{r['id']}", type='primary', use_container_width=True):
                        change_status(r['id'], 'Nouveau', 'Accusé', 'acknowledged_at')
                        st.rerun(scope='fragment')
                elif status == 'Accusé':
                    st.info(f"Confirmation SMS simulée : référence #{r['id']} reçue par Vanga. Aucun SMS réel envoyé.")
                    if st.button('✓ Enregistrer l’arrivée', key=f"arr_{r['id']}", type='primary', use_container_width=True):
                        change_status(r['id'], 'Accusé', 'Arrivé', 'arrived_at')
                        st.rerun(scope='fragment')
                else:
                    st.success('Arrivée enregistrée')
                    st.markdown('#### Identification à l’arrivée')
                    if r['patient_name']:
                        st.write(f"**Nom fictif enregistré :** {r['patient_name']}")
                    st.write(f"**Statut :** {r['identity_status'] or 'En attente'}")
                    st.caption('Vérifier l’identité avec la personne, les accompagnants et les documents disponibles. Le numéro de référence n’est pas une preuve d’identité.')
                    with st.form(key=f"identity_{r['id']}"):
                        ptype = st.selectbox(
                            'Type de patient',
                            ['Non précisé', 'Mère', 'Nouveau-né'],
                            index=['Non précisé', 'Mère', 'Nouveau-né'].index(r['patient_type']) if r['patient_type'] in ('Non précisé', 'Mère', 'Nouveau-né') else 0
                        )
                        pname = st.text_input(
                            'Nom fictif du patient (facultatif)',
                            value=r['patient_name'] or '',
                            max_chars=100
                        )
                        identity = st.selectbox(
                            'Statut de vérification',
                            ['En attente', 'Identité incertaine', 'Identité vérifiée'],
                            index=['En attente', 'Identité incertaine', 'Identité vérifiée'].index(r['identity_status']) if r['identity_status'] in ('En attente', 'Identité incertaine', 'Identité vérifiée') else 0
                        )
                        verified = st.checkbox('Je confirme avoir vérifié l’identité dans ce scénario fictif', value=False)
                        submitted = st.form_submit_button('Enregistrer l’identification')
                        if submitted:
                            if identity == 'Identité vérifiée' and (not pname.strip() or not verified):
                                st.error('Pour marquer « Identité vérifiée », saisir un nom fictif et confirmer la vérification.')
                            else:
                                save_identity(r['id'], pname, identity, ptype)
                                st.success('Identification fictive enregistrée.')
                                st.rerun(scope='fragment')
                    if r['identity_status']:
                        st.caption(f"Statut enregistré : {r['identity_status']} · {r['patient_type'] or 'Type non précisé'}")

    live_dashboard()
