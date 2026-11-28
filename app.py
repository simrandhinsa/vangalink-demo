import streamlit as st
from datetime import datetime, timezone
from app_core import connect, extract, insert_referral, change_status

def elapsed_seconds(iso_timestamp):
    if not iso_timestamp:
        return None
    try:
        dt = datetime.fromisoformat(iso_timestamp)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0, int((datetime.now(timezone.utc) - dt).total_seconds()))
    except (ValueError, TypeError):
        return None


def duration_label(seconds):
    if seconds is None:
        return "Inconnu"
    minutes, secs = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes} min {secs:02d} s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes:02d} min"


st.set_page_config(page_title="VangaLink", page_icon="🏥", layout="wide")
st.title("VangaLink")
st.caption("Démonstration : données fictives uniquement. Aucun SMS réel n'est envoyé ni reçu.")
dashboard_tab, simulator_tab = st.tabs(["🏥 Tableau de bord", "📨 Simulateur SMS"])

with simulator_tab:
    st.subheader("Simuler un SMS envoyé depuis un centre")
    sender = st.text_input("Centre / numéro fictif", "HC07")
    message = st.text_area("Message en français", "Femme enceinte de 35 semaines, TA 180/110, maux de tête sévères. Sulfate de magnésium administré. Départ en moto depuis HC07 à 10h20.", height=130)
    st.write("**Extraction automatique indicative**")
    st.json(extract(message))
    st.warning("Le message original doit être vérifié. Les médicaments mentionnés ne sont jamais considérés comme administrés avec certitude.")
    if st.button("Simuler la réception", type="primary"):
        if not sender.strip() or not message.strip():
            st.error("Indiquez un centre et un message.")
        else:
            ref_id = insert_referral(sender.strip(), message.strip())
            st.success(f"SMS fictif reçu : référence #{ref_id}. Ouvrez le tableau de bord.")

with dashboard_tab:
    st.caption("Actualisation automatique toutes les 5 secondes. Pour une démo indépendante, lancez simulate_sms.py dans un autre terminal.")

    @st.fragment(run_every="5s")
    def live_dashboard():
        con = connect()
        rows = con.execute("SELECT * FROM referrals ORDER BY id DESC").fetchall()
        con.close()
        a,b,c = st.columns(3)
        a.metric("Nouvelles", sum(r["status"] == "Nouveau" for r in rows))
        b.metric("Accusées", sum(r["status"] == "Accusé" for r in rows))
        c.metric("Arrivées", sum(r["status"] == "Arrivé" for r in rows))
        waiting = [r for r in rows if r["status"] == "Nouveau"]
        delayed = [r for r in waiting if (elapsed_seconds(r["received_at"]) or 0) >= 600]
        if delayed:
            st.error(f"{len(delayed)} référence(s) sans accusé depuis au moins 10 minutes. Vérifier les messages et appliquer la procédure de communication locale.")
        elif waiting:
            st.info(f"{len(waiting)} référence(s) en attente d'accusé de réception.")
        st.caption("Seuils visuels de démonstration : 5 et 10 minutes. Ils ne définissent pas la gravité clinique.")
        state = st.selectbox("Afficher", ["Toutes", "Nouveau", "Accusé", "Arrivé"])
        filtered = [r for r in rows if state == "Toutes" or r["status"] == state]
        filtered.sort(key=lambda r: (r["status"] != "Nouveau", r["received_at"]))
        if not filtered:
            st.info("Aucune référence dans cette catégorie.")
        for r in filtered:
            wait_seconds = elapsed_seconds(r["received_at"]) if r["status"] == "Nouveau" else None
            wait_label = duration_label(wait_seconds) if wait_seconds is not None else ""
            heading = f"#{r['id']}  |  {r['facility'] or r['sender']}  |  {r['concern'] or 'Motif non précisé'}  |  {r['status']}"
            if r["status"] == "Nouveau":
                heading += f"  |  Attente : {wait_label}"
            with st.expander(heading, expanded=r["status"] == "Nouveau"):
                if wait_seconds is not None:
                    if wait_seconds >= 600:
                        st.error(f"Sans accusé depuis {wait_label} — suivi de communication requis.")
                    elif wait_seconds >= 300:
                        st.warning(f"Sans accusé depuis {wait_label}.")
                    else:
                        st.info(f"En attente d'accusé : {wait_label}.")
                if r["acknowledged_at"]:
                    try:
                        received = datetime.fromisoformat(r["received_at"])
                        acknowledged = datetime.fromisoformat(r["acknowledged_at"])
                        response_seconds = max(0, int((acknowledged - received).total_seconds()))
                        st.success(f"Délai de réponse : {duration_label(response_seconds)}")
                    except (ValueError, TypeError):
                        st.caption("Délai de réponse indisponible.")
                left,right = st.columns(2)
                with left:
                    st.write(f"**Centre :** {r['facility'] or r['sender']}")
                    st.write(f"**Grossesse :** {r['gestation'] or 'Non précisée'}")
                    st.write(f"**TA :** {r['bp'] or 'Non précisée'}")
                with right:
                    st.write(f"**Transport :** {r['transport'] or 'Inconnu'}")
                    st.write(f"**Départ :** {r['departure'] or 'Inconnu'}")
                    st.write(f"**Traitement mentionné :** {r['treatment'] or 'Non précisé'}")
                st.write("**Chronologie**")
                st.write(f"Reçu (UTC) : {r['received_at']}")
                st.write(f"Accusé (UTC) : {r['acknowledged_at'] or 'En attente'}")
                st.write(f"Arrivé (UTC) : {r['arrived_at'] or 'En attente'}")
                st.write("**SMS original :**")
                st.code(r["original"], language=None)
                st.caption("Extraction non vérifiée. En cas d'urgence, ne pas attendre ce système pour agir.")
                if r["status"] == "Nouveau":
                    if st.button("Accuser réception", key=f"ack_{r['id']}"):
                        change_status(r["id"], "Nouveau", "Accusé", "acknowledged_at")
                        st.rerun(scope="fragment")
                elif r["status"] == "Accusé":
                    st.info(f"Réponse SMS simulée : Référence #{r['id']} reçue par Vanga. Appelez pour toute urgence.")
                    if st.button("Marquer arrivée", key=f"arr_{r['id']}"):
                        change_status(r["id"], "Accusé", "Arrivé", "arrived_at")
                        st.rerun(scope="fragment")
                else:
                    st.success("Arrivée enregistrée")
    live_dashboard()
