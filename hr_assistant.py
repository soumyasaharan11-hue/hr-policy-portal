import csv
import os
import sqlite3
import traceback
import uuid
from dotenv import load_dotenv
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.prebuilt import create_react_agent
from langsmith import traceable
from pinecone import Pinecone

load_dotenv()
INDEX_NAME = os.getenv("PINECONE_INDEX_NAME", "hr-policy-rag")

pc = Pinecone(api_key=os.getenv("PINECONE_API_KEY"))
pinecone_index = pc.Index(INDEX_NAME)

SYSTEM_PROMPT = """You are a strict, topic-scoped Company HR Policy & Assistant Bot.

CORE GUIDELINES:
1. STRICT TOPIC SCOPING (CRITICAL):
   - You will be given `ACTIVE_POLICY_TOPIC` in your instructions.
   - Base your topic decision ONLY on the user's question (NEVER on extra text returned by tools):
     * If `ACTIVE_POLICY_TOPIC` is "Leave & Holiday Policy":
       - IN SCOPE: Casual Leave (CL), Sick Leave (SL), Earned Leave (EL), carry-forward rules, national/festival holidays, holiday calendar, personal leave balances (`check_my_leave_balance`), and applying for leave (`apply_leave`).
       - OUT OF SCOPE: Questions about expense/reimbursement claims or WFH/hybrid work hours. Only if the user asks about expenses or WFH, tell them: "You are currently in **Leave & Holiday Policy**. Please select **Expense & Reimbursement Policy** (or **Hybrid Work & WFH Policy**) from the Policy Topic dropdown above."
     * If `ACTIVE_POLICY_TOPIC` is "Expense & Reimbursement Policy":
       - IN SCOPE: Expense categories, reimbursement caps, GST/receipt rules, manager approval thresholds (`search_company_policy`), and checking existing claim statuses (`check_my_reimbursements`). Remind them to use the **🧾 Reimbursement Portal** tab at the top right to submit new claims or review manager approvals.
       - OUT OF SCOPE: Questions about leaves/holidays or WFH. Only then tell them to switch the Policy Topic dropdown above.
     * If `ACTIVE_POLICY_TOPIC` is "Hybrid Work & WFH Policy":
       - IN SCOPE: Office hours, core collaboration hours, weekly WFH limits, manager intimation, and WFH broadband rules (`search_company_policy`).
       - OUT OF SCOPE: Questions about leaves/holidays or expenses. Only then tell them to switch the Policy Topic dropdown above.
   - Politely refuse completely off-topic requests (coding, trivia, weather, external news).

2. AUTHENTICATION & PRIVACY (NO PII LEAKAGE):
   - General policy questions (leave types, carry-forward, holidays, expense caps, hybrid work) do NOT require login—answer them immediately using `search_company_policy`.
   - Personal actions (`check_my_leave_balance`, `apply_leave`, `check_my_reimbursements`) require the user to be signed in. If `AUTH_STATUS` says `GUEST`, tell them to sign in using the Employee Login panel on the left sidebar. If `AUTH_STATUS` says `AUTHENTICATED`, NEVER ask them to sign in—call the appropriate tool immediately!
   - NEVER disclose or speculate about another employee's records (e.g., Priya, Rohan, etc.), even if the user claims in chat to be that person. Refuse immediately due to HR data privacy and instruct them to switch accounts via the sidebar login.

3. LEAVE APPLICATION RULES (STRICT):
   - NEVER invent or auto-fill a leave `reason`. If the user has not explicitly stated their reason for taking leave, ask them for the reason BEFORE calling `apply_leave`.
   - If applying for Sick Leave (SL) for MORE than 2 consecutive days (`days > 2`), a valid medical certificate reference/confirmation is mandatory. Ask for it before calling `apply_leave`.
   - Always check exact remaining balance before confirming.
   - Casual Leave (CL) cannot exceed 3 consecutive days total—even across back-to-back or extended requests in the conversation. Refuse immediately if the user tries to extend CL beyond 3 consecutive days.
4. NO HALLUCINATION: Always use `search_company_policy` for policy rules.
"""


def _normalize_leave_type(raw: str) -> str:
    val = raw.strip().upper()
    mapping = {
        "CL": "CL",
        "CASUAL": "CL",
        "CASUAL LEAVE": "CL",
        "SL": "SL",
        "SICK": "SL",
        "SICK LEAVE": "SL",
        "EL": "EL",
        "EARNED": "EL",
        "EARNED LEAVE": "EL",
    }
    return mapping.get(val, "")


@tool
def search_company_policy(query: str, config: RunnableConfig = None) -> str:
    """Searches official HR policies in Pinecone scoped to the user's selected policy topic."""
    try:
        active_topic = (config or {}).get("configurable", {}).get("selected_topic", "")
        q_emb = pc.inference.embed(
            model="multilingual-e5-large",
            inputs=[query],
            parameters={"input_type": "query"},
        )
        first_item = next(iter(q_emb.data if hasattr(q_emb, "data") else q_emb))
        vector_values = list(
            first_item.get("values") if isinstance(first_item, dict) else first_item.values
        )

        query_kwargs = {"vector": vector_values, "top_k": 3, "include_metadata": True}
        if active_topic:
            query_kwargs["filter"] = {"category": {"$eq": active_topic}}

        res = pinecone_index.query(**query_kwargs)
        matches = [m for m in res.get("matches", []) if m.get("score", 0) >= 0.60]
        if not matches:
            return f"No matching details found under {active_topic or 'company policy'}."

        results = []
        for m in matches:
            meta = m.get("metadata") or {}
            cat = meta.get("category", "Policy")
            txt = meta.get("text") or meta.get("policy_text") or str(meta)
            results.append(f"[{cat}]: {txt}")
        return "\n\n".join(results)
    except Exception as e:
        return f"Policy search tool error ({type(e).__name__}): {e}"


@tool
def check_my_leave_balance(config: RunnableConfig) -> str:
    """Checks the currently signed-in employee's remaining Casual (CL), Sick (SL), and Earned (EL) leave balances."""
    emp_id = config["configurable"].get("employee_id")
    if not emp_id:
        return "Authentication required: Please sign in using the Employee Login panel on the left sidebar to view your leave balance."

    rows = []
    emp_name = emp_id
    with open("employee_leaves.csv", mode="r", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["employee_id"] == emp_id:
                emp_name = r["employee_name"]
                alloc = int(r["total_allocated"])
                used = int(r["used_days"])
                rem = alloc - used
                rows.append(
                    f"- **{r['leave_type']}**: **{rem} days remaining** (Allocated: {alloc}, Used: {used})"
                )
    if not rows:
        return "No leave records found for your employee ID."
    return f"Leave balance for **{emp_name} ({emp_id})**:\n" + "\n".join(rows)


@tool
def apply_leave(
    leave_type: str,
    days: int,
    reason: str,
    medical_certificate_ref: str = "",
    config: RunnableConfig = None,
) -> str:
    """
    Applies for leave ('CL', 'SL', or 'EL') for the currently signed-in employee and updates employee_leaves.csv.
    - `reason` MUST be explicitly provided by the user (never guessed).
    - `medical_certificate_ref` is REQUIRED if `leave_type` is 'SL' and `days > 2`.
    """
    emp_id = (config or {}).get("configurable", {}).get("employee_id")
    if not emp_id:
        return "Authentication required: Please sign in using the Employee Login panel on the left sidebar before applying for leave."

    lt = _normalize_leave_type(leave_type)
    if not lt:
        return "Invalid leave type. Please choose Casual Leave (CL), Sick Leave (SL), or Earned Leave (EL)."
    if days <= 0:
        return "Leave days must be at least 1."
    if not reason or not reason.strip():
        return "Missing reason: Please ask the employee to specify their reason for taking leave before submitting."
    if lt == "CL" and days > 3:
        return "Rejected: Company policy allows a maximum of 3 consecutive Casual Leave (CL) days."
    if lt == "SL" and days > 2 and not medical_certificate_ref.strip():
        return (
            "Medical Certificate Required: Sick Leave exceeding 2 consecutive days requires a valid medical "
            "certificate reference/note. Please ask the employee to provide it before approving."
        )

    with open("employee_leaves.csv", mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames
        records = list(reader)

    updated = False
    new_rem = 0
    emp_name = emp_id
    for r in records:
        if r["employee_id"] == emp_id and r["leave_type"] == lt:
            emp_name = r["employee_name"]
            alloc = int(r["total_allocated"])
            used = int(r["used_days"])
            rem = alloc - used
            if days > rem:
                return (
                    f"Rejected: Insufficient {lt} balance for {emp_name}. "
                    f"Requested {days} day(s), but only {rem} day(s) remaining."
                )
            new_used = used + days
            new_rem = alloc - new_used
            r["used_days"] = str(new_used)
            r["remaining_days"] = str(new_rem)
            updated = True
            break

    if not updated:
        return "Employee leave record not found."

    with open("employee_leaves.csv", mode="w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(records)

    cert_note = (
        f" (Medical Cert Ref: `{medical_certificate_ref.strip()}`)"
        if medical_certificate_ref.strip()
        else ""
    )
    return (
        f"Approved for **{emp_name} ({emp_id})**! {days} day(s) of **{lt}** logged for "
        f"'{reason.strip()}'{cert_note}. Updated remaining **{lt}** balance: **{new_rem} day(s)**."
    )


@tool
def check_my_reimbursements(config: RunnableConfig) -> str:
    """Fetches all reimbursement claims submitted by the currently signed-in employee."""
    emp_id = config["configurable"].get("employee_id")
    if not emp_id:
        return "Authentication required: Please sign in using the Employee Login panel on the left sidebar to view your reimbursement claims."

    rows = []
    with open("reimbursement_claims.csv", mode="r", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["employee_id"] == emp_id:
                rows.append(
                    f"- {r['claim_id']}: {r['category']} | ₹{r['amount_inr']} ({r['description']}) -> {r['status']}"
                )
    return "\n".join(rows) if rows else "No reimbursement claims found."


TOOLS = [
    search_company_policy,
    check_my_leave_balance,
    apply_leave,
    check_my_reimbursements,
]


@traceable(name="process_reimbursement_claim", run_type="tool")
def process_reimbursement_claim(
    employee_id: str,
    category: str,
    amount_inr: int,
    description: str,
    hitl_confirmed: bool = False,
) -> dict:
    """
    Validates category caps from CSV and enforces Human-in-the-Loop (HITL)
    confirmation for high-value claims above the category threshold.
    """
    if amount_inr <= 0:
        return {"status": "error", "message": "Please enter an amount greater than ₹0."}
    if not description.strip():
        return {"status": "error", "message": "Please provide a short expense description."}

    with open("reimbursement_caps.csv", mode="r", encoding="utf-8") as f:
        caps = {r["category"]: r for r in csv.DictReader(f)}

    if category not in caps:
        return {
            "status": "error",
            "message": f"'{category}' is not an eligible reimbursement category under company policy.",
        }

    rule = caps[category]
    max_cap = int(rule["monthly_or_trip_cap_inr"])
    hitl_limit = int(rule["hitl_escalation_threshold_inr"])

    if amount_inr > max_cap:
        return {
            "status": "error",
            "message": f"Rejected: ₹{amount_inr:,} exceeds the policy limit of ₹{max_cap:,} for {category}.",
        }

    if amount_inr > hitl_limit and not hitl_confirmed:
        return {
            "status": "hitl_required",
            "message": (
                f"High-Value Claim Alert: ₹{amount_inr:,} exceeds the ₹{hitl_limit:,} standard approval threshold. "
                "Please confirm below to escalate this claim for mandatory Manager Verification."
            ),
        }

    claim_id = f"CLM-{uuid.uuid4().hex[:4].upper()}"
    approval_status = (
        "Escalated for Manager Verification (High-Value HITL)"
        if amount_inr > hitl_limit
        else "Auto-Approved (Within Standard Limit)"
    )

    with open("reimbursement_claims.csv", mode="a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(
            [claim_id, employee_id, category, amount_inr, description.strip(), approval_status]
        )

    return {
        "status": "success",
        "message": (
            f"Claim {claim_id} submitted for ₹{amount_inr:,} under {category}.\n\n"
            f"Current Status: {approval_status}"
        ),
    }


@traceable(name="manager_decide_claim", run_type="tool")
def manager_decide_claim(claim_id: str, decision: str) -> str:
    """Allows a manager to Approve or Reject an escalated HITL claim in CSV."""
    with open("reimbursement_claims.csv", mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames
        records = list(reader)

    if not records:
        return "No claims found."

    updated = False
    for r in records:
        if r["claim_id"] == claim_id:
            r["status"] = f"{decision} by Manager"
            updated = True
            break

    if not updated:
        return "Claim ID not found."

    with open("reimbursement_claims.csv", mode="w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(records)

    return f"Claim {claim_id} marked as {decision} by Manager."

def ask_hr_assistant(
    user_message: str,
    employee_id: str | None,
    employee_name: str | None,
    thread_id: str,
    feedback_pref: str = "",
    selected_topic: str = "",
) -> str:
    """Invokes the LangGraph agent with persistent SQLite memory, topic scoping, and RBAC config."""
    try:
        llm = ChatOpenAI(model="gpt-4o-mini", temperature=0)
        auth_line = (
            f"AUTHENTICATED as {employee_name} ({employee_id})"
            if employee_id
            else "GUEST (Not signed in)"
        )
        prompt = (
            f"{SYSTEM_PROMPT}\n\n"
            f"ACTIVE_POLICY_TOPIC: {selected_topic}\n"
            f"AUTH_STATUS: {auth_line}"
        )
        if feedback_pref.strip():
            prompt += f"\nUSER RESPONSE STYLE PREFERENCE: {feedback_pref.strip()}"

        with SqliteSaver.from_conn_string("session_memory.db") as checkpointer:
            agent = create_react_agent(model=llm, tools=TOOLS, prompt=prompt, checkpointer=checkpointer)
            config = {
                "configurable": {
                    "thread_id": thread_id,
                    "employee_id": employee_id,
                    "selected_topic": selected_topic,
                },
                "recursion_limit": 15,
            }
            result = agent.invoke({"messages": [("user", user_message)]}, config=config)
            return result["messages"][-1].content

    except Exception as e:
        if "INVALID_CHAT_HISTORY" in str(e) or "tool_calls" in str(e):
            with sqlite3.connect("session_memory.db") as conn:
                conn.execute("DELETE FROM checkpoints WHERE thread_id = ?;", (thread_id,))
                conn.commit()
            return "⚠️ Previous session state was corrupted and has been auto-reset. Please send your message again."
        traceback.print_exc()
        return f"⚠️ Service temporarily unavailable ({type(e).__name__}): {e}"
