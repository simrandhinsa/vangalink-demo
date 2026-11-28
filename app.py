from datetime import datetime, timezone
import streamlit as st
from app_core import connect, extract, insert_referral, change_status

st.set_page_config(page_title='VangaLink | Démonstration', page_icon='🏥', layout='wide')
st.title('🏥 VangaLink')
st.caption('Coordination des références maternelles et néonatales · Prototype de démonstration')
st.warning('Données fictives uniquement. Aucun SMS réel envoyé ou reçu. Ne saisissez aucune information de patient réel.')

with st.expander('ℹ️ Comment tester cette démonstration', expanded=True):
    st.markdown('**1.** Ouvrez **Simulateur SMS** et saisissez un message fictif en français.  **2.** Cliquez sur **Simuler la réception**.  **3.** Revenez au **Tableau de bord** pour accuser réception et enregistrer l’arrivée.')
    st.caption('Dans une future version, les SMS seraient transmis par une passerelle téléphonique. Ici, ils sont simulés dans le navigateur.')

dashboard_tab, simulator_tab = st.tabs(['🏥 Tableau de bord', '📨 Simulateur SMS'])

with simulator_tab:
    st.subheader('Simuler un SMS depuis un centre de santé')
    sender = st.text_input('Centre émetteur fictif', value='HC07')
    message = st.text_area('Message en français', value='Femme enceinte de 35 semaines, TA 180/110, maux de tête sévères. Sulfate de magnésium administré. Départ en moto depuis HC07 à 10h20.', height=125)
    fields = extract(message)
    st.markdown('#### Aperçu des informations repérées')
    left, right = st.columns(2)
    for i, (key, label) in enumerate([
        ('facility', 'Centre'), ('gestation', 'Grossesse'), ('bp', 'Tension artérielle'),
        ('concern', 'Motif signalé'), ('treatment', 'Médicament mentionné'),
        ('transport', 'Transport'), ('departure', 'Départ')
    ]):
        (left if i % 2 == 0 else right).write(f'**{label} :** {fields[key] or "Non précisé"}')
    st.caption('Extraction automatique indicative. Toute information clinique doit être vérifiée à partir du message original et auprès du centre émetteur.')
    if st.button('📨 Simuler la réception', type='primary'):
        if not sender.strip() or not message.strip():
            st.error('Veuillez renseigner le centre et le message.')
        else:
            ref_id = insert_referral(sender.strip(), message.strip())
            st.success(f'Référence fictive #{ref_id} créée. Ouvrez « Tableau de bord ».')

with dashboard_tab:
    st.caption('Actualisation automatique toutes les 5 secondes. Les délais affichés sont des indicateurs de démonstration, pas des seuils de triage clinique.')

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
            received = None
            try:
                received = datetime.fromisoformat(r['received_at'])
                if received.tzinfo is None:
                    received = received.replace(tzinfo=timezone.utc)
            except (ValueError, TypeError):
                pass
            wait_mins = max(0, int((datetime.now(timezone.utc) - received).total_seconds() // 60)) if received and status == 'Nouveau' else None
            label = f"#{r['id']} · {r['facility'] or r['sender']} · {r['concern'] or 'Motif non précisé'} · {status}"
            with st.expander(label, expanded=status == 'Nouveau'):
                if wait_mins is not None:
                    if wait_mins >= 10:
                        st.error(f'🔴 Sans accusé de réception depuis {wait_mins} min — vérifier la communication.')
                    elif wait_mins >= 5:
                        st.warning(f'🟠 Sans accusé de réception depuis {wait_mins} min.')
                    else:
                        st.info(f'En attente d’accusé de réception · {wait_mins} min')
                left, right = st.columns(2)
                with left:
                    st.write(f"**Centre :** {r['facility'] or r['sender']}")
                    st.write(f"**Grossesse :** {r['gestation'] or 'Non précisée'}")
                    st.write(f"**TA :** {r['bp'] or 'Non précisée'}")
                with right:
                    st.write(f"**Transport :** {r['transport'] or 'Non précisé'}")
                    st.write(f"**Départ :** {r['departure'] or 'Non précisé'}")
                    st.write(f"**Médicament mentionné :** {r['treatment'] or 'Non précisé'}")
                st.markdown('**Chronologie de la référence**')
                st.caption(f"Reçue (UTC) : {r['received_at']}  |  Accusée (UTC) : {r['acknowledged_at'] or 'En attente'}  |  Arrivée (UTC) : {r['arrived_at'] or 'En attente'}")
                if r['acknowledged_at'] and received:
                    try:
                        acknowledged = datetime.fromisoformat(r['acknowledged_at'])
                        if acknowledged.tzinfo is None:
                            acknowledged = acknowledged.replace(tzinfo=timezone.utc)
                        delta = max(0, int((acknowledged - received).total_seconds() // 60))
                        st.caption(f'Délai de réception → accusé : {delta} min')
                    except (ValueError, TypeError):
                        pass
                with st.expander('Afficher le SMS original'):
                    st.code(r['original'], language=None)
                st.caption('Les champs extraits ne sont pas validés. La prise en charge urgente ne doit jamais attendre une alerte numérique.')
                if status == 'Nouveau':
                    if st.button('Accuser réception', key=f"ack_{r['id']}", type='primary'):
                        change_status(r['id'], 'Nouveau', 'Accusé', 'acknowledged_at')
                        st.rerun(scope='fragment')
                elif status == 'Accusé':
                    st.info(f"SMS de confirmation simulé : référence #{r['id']} reçue par Vanga. Aucune réponse réelle envoyée.")
                    if st.button('Marquer arrivée', key=f"arr_{r['id']}"):
                        change_status(r['id'], 'Accusé', 'Arrivé', 'arrived_at')
                        st.rerun(scope='fragment')
                else:
                    st.success('Arrivée enregistrée')
    live_dashboard()
