# 🏢 Enterprise HR Policy Assistant & Expense Reimbursement Portal

An AI-powered **Corporate HR Policy Chatbot & Expense Reimbursement Portal** built with **LangGraph**, **OpenAI (`gpt-4o-mini`)**, **Pinecone Vector Search**, **LangSmith Observability**, and **Streamlit**.

---

## ✨ Key Features

1. **Topic-Scoped Policy RAG (`Pinecone` + `multilingual-e5-large`)**
   - Guided topic selector covering **Leave & Holiday Policy**, **Expense & Reimbursement Policy**, and **Hybrid Work & WFH Policy**.
   - Metadata-filtered retrieval ensures strict domain boundaries and zero cross-topic hallucination.
2. **Role-Based Access Control (RBAC) & Anti-Impersonation Guardrails**
   - **Guest Mode:** Immediate access to general company policies without login.
   - **Authenticated Session (`Employee ID + PIN`):** Scopes personal tools (`check_my_leave_balance`, `apply_leave`, `check_my_reimbursements`) strictly to the verified user via LangGraph `RunnableConfig`, preventing prompt-injection impersonation or cross-employee PII leaks.
3. **Rule-Enforced Leave Management**
   - Validates real-time balances (`CL`, `SL`, `EL`), blocks auto-guessed leave reasons, enforces Casual Leave consecutive limits (`≤ 3 days`), and requires a **Medical Certificate reference** for Sick Leave exceeding 2 consecutive days.
4. **3-Tier Expense Reimbursement & Human-in-the-Loop (HITL) Console**
   - **Auto-Approved:** Claims within standard category thresholds.
   - **HITL Manager Verification:** High-value claims require explicit user escalation and appear in the live **Manager Approval Console** (`Approve` / `Reject`).
   - **Policy Guardrail Rejection:** Claims exceeding category ceilings or unlisted categories are blocked automatically.
5. **Persistent Memory & End-to-End Observability**
   - Conversation state persisted per `(employee_id, topic)` thread using `SqliteSaver`.
   - Full LangGraph agent & `@traceable` tool telemetry logged in **LangSmith**.

---

## 🏗️ Project Structure

```text
capstone/
├── app.py                     # Streamlit UI (Sidebar Auth, Policy Chatbot, HITL Reimbursement Portal)
├── hr_assistant.py            # LangGraph ReAct Agent, Pinecone RAG, RBAC Tools & @traceable logic
├── index_policies.py          # Script to embed and upsert company_policies.csv into Pinecone
├── requirements.txt           # Python dependencies
├── .gitignore                 # Excludes .env, venv/, and local SQLite DBs
└── data/
    ├── company_policies.csv   # Official HR policy handbook ingested into Pinecone
    ├── employee_leaves.csv    # Employee credentials (PIN) & live leave balances
    ├── reimbursement_caps.csv # Category hard limits & HITL escalation thresholds
    └── reimbursement_claims.csv # Submitted claims & manager approval statuses
```

---

## 🚀 Local Setup & Run

1. **Clone the repository & create a virtual environment:**
   ```bash
   git clone https://github.com<YOUR-GITHUB-USERNAME>/hr-policy-portal.git
   cd hr-policy-portal
   python -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   pip install -r requirements.txt
   ```

2. **Configure environment variables (`.env`):**
   ```env
   OPENAI_API_KEY=sk-...
   PINECONE_API_KEY=pcsk_...
   PINECONE_INDEX_NAME=hr-policy-rag
   LANGCHAIN_TRACING_V2=true
   LANGCHAIN_API_KEY=lsv2_...
   LANGCHAIN_PROJECT=hr-policy-capstone
   ```

3. **Index HR policies into Pinecone (run once or when `company_policies.csv` changes):**
   ```bash
   python index_policies.py
   ```

4. **Launch the Streamlit portal:**
   ```bash
   streamlit run app.py
   ```

---

## 🔐 Demo Credentials

| Employee Name | Employee ID | PIN |
| :--- | :--- | :--- |
| **Soumya Saharan** | `EMP-101` | `1111` |
| **Priya Nair** | `EMP-102` | `2222` |
| **Rohan Verma** | `EMP-103` | `3333` |
| **Ananya Iyer** | `EMP-104` | `4444` |
| **Kabir Mehta** | `EMP-105` | `5555` |
