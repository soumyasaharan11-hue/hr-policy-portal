import csv
import sqlite3
import streamlit as st
from dotenv import load_dotenv
from hr_assistant import ask_hr_assistant, manager_decide_claim, process_reimbursement_claim


load_dotenv()
st.set_page_config(
    page_title="Employee HR & Expense Portal",
    page_icon="🏢",
    layout="centered",
)


def load_employees() -> dict:
    employees = {}

    with open("data/employee_leaves.csv", mode="r", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            emp_id = r["employee_id"].strip()

            if emp_id not in employees:
                employees[emp_id] = {
                    "id": emp_id,
                    "name": r["employee_name"].strip(),
                    "pin": r["pin"].strip(),
                }

    return employees


employees_db = load_employees()

if "auth_user" not in st.session_state:
    st.session_state.auth_user = None


# Sidebar Authentication & RBAC
with st.sidebar:
    st.header("🔐 Employee Authentication")

    if st.session_state.auth_user is None:
        st.info(
            "Currently in **Guest Mode**. Sign in below to access balances, "
            "leave applications, and expenses."
        )

        emp_id_input = st.text_input(
            "Employee ID",
            placeholder="e.g., EMP-101",
        ).strip().upper()

        pin_input = st.text_input(
            "4-Digit PIN",
            type="password",
            placeholder="e.g., 1111",
        ).strip()

        if st.button("Sign In", type="primary", use_container_width=True):
            user_rec = employees_db.get(emp_id_input)

            if user_rec and user_rec["pin"] == pin_input:
                st.session_state.auth_user = {
                    "id": user_rec["id"],
                    "name": user_rec["name"],
                }
                st.session_state.messages = []
                st.session_state.pending_hitl_claim = None
                st.rerun()
            else:
                st.error("Invalid Employee ID or PIN.")

        with st.expander("Demo Credentials"):
            st.caption(
                "• **Soumya Saharan:** `EMP-101` / PIN `1111`\n"
                "• **Priya Nair:** `EMP-102` / PIN `2222`\n"
                "• **Rohan Verma:** `EMP-103` / PIN `3333`"
            )

    else:
        user = st.session_state.auth_user

        st.success(
            f"Signed in as:\n**{user['name']}** (`{user['id']}`)"
        )

        if st.button("Sign Out / Switch Employee", use_container_width=True):
            st.session_state.auth_user = None
            st.session_state.messages = []
            st.session_state.pending_hitl_claim = None
            st.rerun()


st.title("🏢 Employee HR & Expense Portal")
st.caption(
    f"Authenticated Session: **{st.session_state.auth_user['name']} "
    f"({st.session_state.auth_user['id']})**"
    if st.session_state.auth_user
    else "Guest Session — Sign in via sidebar for personal actions"
)

tab_chat, tab_reimb = st.tabs(
    ["💬 Company Policy Chatbot", "🧾 Reimbursement Portal"]
)


# Tab 1: Guided Policy Chatbot
with tab_chat:
    st.subheader("Select a Policy Topic")

    selected_topic = st.selectbox(
        "What would you like help with today?",
        [
            "-- Choose a Policy Category --",
            "Leave & Holiday Policy",
            "Expense & Reimbursement Policy",
            "Hybrid Work & WFH Policy",
        ],
    )

    if selected_topic != "-- Choose a Policy Category --":
        auth_user = st.session_state.auth_user
        current_emp_id = auth_user["id"] if auth_user else None
        current_emp_name = auth_user["name"] if auth_user else None

        topic_slug = selected_topic.split()[0].lower()
        current_thread_id = f"session_{current_emp_id or 'guest'}_{topic_slug}"

        # Reset chat display when switching policy topic or auth user
        state_key = f"{current_emp_id or 'guest'}_{topic_slug}"

        if st.session_state.get("active_chat_key") != state_key:
            st.session_state.active_chat_key = state_key
            st.session_state.messages = []

            greeting_name = (
                current_emp_name.split()[0]
                if current_emp_name
                else "there"
            )

            if selected_topic == "Leave & Holiday Policy":
                welcome = (
                    f"Hi {greeting_name}! You're in **Leave & Holiday Policy**. "
                    "Ask about CL, SL, EL, carry-forward rules, or tentative "
                    "national holidays"
                    + (
                        "—or check your leave balance and apply for leave "
                        "right here!"
                        if current_emp_id
                        else " (sign in on the left sidebar to check balances "
                        "or apply for leave)."
                    )
                )

            elif selected_topic == "Expense & Reimbursement Policy":
                welcome = (
                    f"Hi {greeting_name}! You're in **Expense & Reimbursement "
                    "Policy**. Ask me about eligible expense categories, GST "
                    "invoice rules, or approval limits—or check your existing "
                    "claim statuses. 👉 *To submit a new claim or review "
                    "Manager Approvals, switch to the **🧾 Reimbursement "
                    "Portal** tab at the top right.*"
                )

            else:
                welcome = (
                    f"Hi {greeting_name}! You're in **Hybrid Work & WFH Policy**. "
                    "Ask me about core collaboration hours, weekly WFH limits, "
                    "manager intimation, or broadband allowances."
                )

            st.session_state.messages = [
                {"role": "assistant", "content": welcome}
            ]

        if "feedback_pref" not in st.session_state:
            st.session_state.feedback_pref = ""

        for msg in st.session_state.messages:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])

        if prompt := st.chat_input(
            f"Ask a question about {selected_topic}..."
        ):
            st.session_state.messages.append(
                {"role": "user", "content": prompt}
            )

            with st.chat_message("user"):
                st.markdown(prompt)

            with st.chat_message("assistant"):
                with st.spinner("Checking company policies & records..."):
                    reply = ask_hr_assistant(
                        prompt,
                        employee_id=current_emp_id,
                        employee_name=current_emp_name,
                        thread_id=current_thread_id,
                        feedback_pref=st.session_state.feedback_pref,
                        selected_topic=selected_topic,
                    )
                    st.markdown(reply)

            st.session_state.messages.append(
                {"role": "assistant", "content": reply}
            )


# Tab 2: Reimbursement Portal
with tab_reimb:
    if not st.session_state.auth_user:
        st.warning(
            "🔒 Please sign in using the **Employee Authentication** panel "
            "on the left sidebar to submit or view reimbursement claims."
        )

    else:
        auth_emp_id = st.session_state.auth_user["id"]
        auth_emp_name = st.session_state.auth_user["name"]

        st.subheader(
            f"Submit a New Reimbursement Claim ({auth_emp_name})"
        )

        with open(
            "data/reimbursement_caps.csv",
            mode="r",
            encoding="utf-8",
        ) as f:
            cap_rows = list(csv.DictReader(f))

        category_options = [
            r["category"] for r in cap_rows
        ] + ["Other / Unlisted Expense"]

        cap_lookup = {
            r["category"]: {
                "max": int(r["monthly_or_trip_cap_inr"]),
                "hitl": int(r["hitl_escalation_threshold_inr"]),
            }
            for r in cap_rows
        }

        selected_cat = st.selectbox(
            "Select Expense Category",
            options=category_options,
        )

        if selected_cat in cap_lookup:
            rules = cap_lookup[selected_cat]

            st.info(
                f"**{selected_cat} Policy:** Claims up to "
                f"**₹{rules['hitl']:,}** are processed directly. "
                f"Claims up to **₹{rules['max']:,}** require "
                "**Manager Verification (HITL)**."
            )
        else:
            st.warning(
                "Unlisted expenses are outside company reimbursement "
                "policy and will be rejected."
            )

        amount = st.number_input(
            "Expense Amount (₹)",
            min_value=1,
            max_value=100000,
            value=1500,
            step=100,
        )

        desc = st.text_input(
            "Expense Description & Invoice Reference",
            placeholder="e.g., Client visit cab fare - Uber Invoice #492",
        )

        if "pending_hitl_claim" not in st.session_state:
            st.session_state.pending_hitl_claim = None

        if st.button("Submit Reimbursement Claim", type="primary"):
            res = process_reimbursement_claim(
                employee_id=auth_emp_id,
                category=selected_cat,
                amount_inr=int(amount),
                description=desc,
                hitl_confirmed=False,
            )

            if res["status"] in ["success", "error"]:
                st.session_state.pending_hitl_claim = None

                if res["status"] == "success":
                    st.success(res["message"])
                else:
                    st.error(res["message"])

            elif res["status"] == "hitl_required":
                st.session_state.pending_hitl_claim = {
                    "category": selected_cat,
                    "amount_inr": int(amount),
                    "description": desc,
                    "hitl_limit": cap_lookup[selected_cat]["hitl"],
                }

        if st.session_state.pending_hitl_claim:
            claim_data = st.session_state.pending_hitl_claim

            st.warning(
                f"⚠️ **HITL Verification Required:** Your claim of "
                f"**₹{claim_data['amount_inr']:,}** exceeds standard "
                "thresholds and requires manager escalation."
            )

            c1, c2 = st.columns(2)

            with c1:
                if st.button("✅ Confirm & Escalate to Manager"):
                    res = process_reimbursement_claim(
                        employee_id=auth_emp_id,
                        category=claim_data["category"],
                        amount_inr=claim_data["amount_inr"],
                        description=claim_data["description"],
                        hitl_confirmed=True,
                    )

                    st.session_state.pending_hitl_claim = None
                    st.success(res["message"])

            with c2:
                if st.button("❌ Cancel Claim"):
                    st.session_state.pending_hitl_claim = None
                    st.info("High-value claim cancelled.")

        st.divider()
        st.subheader(
            f"{auth_emp_name}'s Submitted Reimbursement Claims"
        )

        with open(
            "data/reimbursement_claims.csv",
            mode="r",
            encoding="utf-8",
        ) as f:
            my_claims = [
                r
                for r in csv.DictReader(f)
                if r["employee_id"] == auth_emp_id
            ]

        st.dataframe(
            my_claims,
            use_container_width=True,
            hide_index=True,
        )

        with st.expander(
            "👔 Manager Approval Console (Human-in-the-Loop Demo)",
            expanded=True,
        ):
            pending_mgr = [
                c for c in my_claims if "Escalated" in c["status"]
            ]

            if not pending_mgr:
                st.caption(
                    "No escalated claims awaiting manager decision right now."
                )

            else:
                for claim in pending_mgr:
                    m1, m2, m3 = st.columns([4, 1, 1])

                    m1.markdown(
                        f"**{claim['claim_id']}** — {claim['category']} | "
                        f"**₹{int(claim['amount_inr']):,}** "
                        f"({claim['description']})"
                    )

                    if m2.button(
                        "✅ Approve",
                        key=f"approve_{claim['claim_id']}",
                    ):
                        manager_decide_claim(
                            claim["claim_id"],
                            "Approved",
                        )
                        st.rerun()

                    if m3.button(
                        "❌ Reject",
                        key=f"reject_{claim['claim_id']}",
                    ):
                        manager_decide_claim(
                            claim["claim_id"],
                            "Rejected",
                        )
                        st.rerun()
