"""BusinessPilot AI classroom UI. Local demo only; no production authentication."""
import os
import streamlit as st
import database as db
from tools import CONFIG, BusinessTools
from agent import MODEL, respond, confirm_reply

st.set_page_config(page_title="BusinessPilot AI", page_icon="🤖", layout="wide")
db.initialize()
st.sidebar.title("BusinessPilot AI")
st.sidebar.caption("Aicademy 360 | Classroom edition")
business = st.sidebar.selectbox("Business", list(CONFIG), format_func=lambda k: CONFIG[k]["name"])
mode = st.sidebar.radio("Agent mode", ["Offline demo (rules)", "Live Groq AI"],
                        index=1 if os.getenv("GROQ_API_KEY", "").strip() else 0)
page = st.sidebar.radio("Workspace", ["Customer chat", "Dashboard", "Appointments", "Customers", "Conversations", "Agent logs", "Human support", "Business settings"])
st.sidebar.info("Fictional customer data only. Local classroom prototype; no real customer authentication.")
config = CONFIG[business]
st.title(config["name"])
st.caption(f"BusinessPilot AI  •  {config['type']}  •  PKR  •  Asia/Karachi")

if page == "Customer chat":
    st.subheader("Talk to your front desk")
    personas = {"C001":"Ahmed", "C002":"Sara", "C003":"Ali"}
    customer = st.selectbox("Demo customer identity", list(personas), format_func=personas.get,
                           help="Demo identity selector, not authentication.")
    name = personas[customer]
    tools = BusinessTools(db.DB_PATH,business,customer)
    db.register(db.DB_PATH,business,customer,name)
    if mode == "Offline demo (rules)":
        st.warning("Offline rehearsal: deterministic rules, no LLM calls. Use the guide's example prompts.")
    else:
        st.caption(f"Live AI model: {MODEL}. Messages and relevant tool results are sent to Groq.")
    history = db.history(db.DB_PATH,business,customer)
    if not history:
        with st.chat_message("assistant"):
            st.write(f"Welcome, {name}! Ask me about services or appointments.")
    for message in history:
        with st.chat_message(message["role"]):
            st.write(message["content"])
    pending = tools.pending()
    if pending:
        st.info("Review the proposed action. Nothing is committed until you confirm.")
        st.json(pending)
        left,right = st.columns(2)
        if left.button("Confirm action", type="primary", key=f"confirm_{business}_{customer}"):
            confirm_reply(tools)
            st.rerun()
        if right.button("Discard", key=f"discard_{business}_{customer}"):
            tools.discard()
            db.log(db.DB_PATH,business,customer,"discard_action",{"status":"Discarded"})
            db.save_message(db.DB_PATH,business,customer,"assistant","Proposed action discarded.")
            st.rerun()
    text = st.chat_input("Type a message...", max_chars=1500, disabled=bool(pending))
    if text:
        with st.spinner("Processing your request..."):
            respond(tools,name,text,mode)
        st.rerun()
    with st.expander("Try these sample messages"):
        service = next(iter(config["services"]))
        st.code(f"List services\nWhat slots are available tomorrow?\nBook {service} tomorrow at 5 PM\nMy bookings\nMove my appointment to tomorrow at 4 PM\nCancel my appointment\nI need a human manager",language=None)
else:
    data = db.dashboard(db.DB_PATH,business)
    st.button("Refresh data")  # Streamlit reruns the script when clicked.
    if page == "Dashboard":
        active = [b for b in data["bookings"] if b["status"] == "Confirmed"]
        cols = st.columns(4)
        cols[0].metric("Demo customers",len(data["customers"]))
        cols[1].metric("Confirmed bookings",len(active))
        cols[2].metric("Customer messages",sum(m["role"]=="user" for m in data["messages"]))
        cols[3].metric("Booked service value (not revenue)",f"Rs. {sum(b['price'] for b in active):,}")
        st.subheader("Confirmed appointment records")
        st.dataframe(active, use_container_width=True, hide_index=True)
        st.subheader("Recent tool activity")
        st.dataframe(data["logs"][:10],use_container_width=True,hide_index=True)
    elif page == "Business settings":
        st.subheader("Configuration (read-only)")
        st.json(config)
        st.caption("Edit business_config.json, then restart Streamlit to change the catalog. Prices are examples.")
    else:
        key = {"Appointments":"bookings","Customers":"customers","Conversations":"messages","Agent logs":"logs","Human support":"tickets"}[page]
        st.subheader(page)
        if data[key]:
            st.dataframe(data[key],use_container_width=True,hide_index=True)
        else:
            st.info("No records yet. Use the customer chat to generate demo data.")
