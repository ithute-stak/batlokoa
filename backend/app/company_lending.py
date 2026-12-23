"""Staff-only LoanHub facade. No arbitrary URLs, forwarded credentials or tenant hints."""
import logging
import hashlib
import json
import re
import secrets
from contextlib import nullcontext
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
from starlette.concurrency import run_in_threadpool
from fastapi import APIRouter, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from .loanhub_staff_verifier import StaffIdentityUnverified, StaffVerificationTemporary, StaffVerificationThrottled, StaffVerificationUnavailable
from .staff_login_routes import COOKIE, CSRF_COOKIE, NO_STORE, _config

router = APIRouter(prefix="/api/v1/staff/lending", include_in_schema=False)
UI = Path(__file__).with_name("lending_ui")
MANAGERS = {"COMPANY_OWNER", "COMPANY_ADMIN", "COMPANY_OWNER_COPY"}
VOTERS = MANAGERS | {"BRANCH_MANAGER"}
ANALYSTS = VOTERS | {"CREDIT_ANALYST"}
LENDERS = ANALYSTS | {"LOAN_OFFICER"}
FINANCE = MANAGERS | {"FINANCE_OFFICER","TREASURY_OFFICER"}
CASHIERS = FINANCE | {"BRANCH_MANAGER","COLLECTIONS_OFFICER"}
MODES = {"read", "origination", "cash", "full"}
FIELDS = {
    "clients": "id account_reference full_name status",
    "products": "id name min_amount max_amount min_term_months max_term_months interest_method interest_rate_percent processing_fee is_active",
    "applications": "id application_reference status borrower_name account_reference product_name requested_amount approved_amount term_count purpose installment_due_dates kyc_status contract_status loan_reference channel application_type credit_committee_required created_at",
    "cases": "id case_reference application_reference status borrower_name requested_amount term_count required_votes maker_checker_required final_decision",
    "loans": "id loan_reference folio_number principal_amount total_repayable amount_paid balance status is_overdue first_payment_due maturity_date disbursed_at repayment_period installment_amount",
    "contracts": "id contract_number status version created_at",
    "settlements": "id status settlement_date quote_expires_at original_balance settlement_amount unearned_interest_rebate",
    "receipts": "payment_id receipt_number payment_purpose payment_method amount completed_at",
}
LIST = {"loans":"loans/", "clients":"company-clients", "products":"loan-products/",
        "cases":"credit-committee/cases", "applications":"professional/direct-applications",
        "contracts":"origination/contracts"}


DOCUMENTS = {"national_id", "passport", "payslip", "bank_statement", "proof_of_residence",
             "employment_letter", "cdas_affordability", "loan_agreement", "other"}
TYPES = {"application/pdf": ("pdf", b"%PDF-"), "image/jpeg": ("jpg", bytes.fromhex("ffd8ff")),
         "image/png": ("png", bytes.fromhex("89504e470d0a1a0a"))}
DOC_FIELDS = "id reference document_type mime_type size_bytes created_at"
RESULT_FIELDS = ("assessment_number assessed_at affordability verified_income household_expenses "
                 "existing_debt_installments proposed_installment maximum_affordable_installment "
                 "headroom dti_percent checks bureau_score policy_score recommendation "
                 "decision_reference reasons conditions")


class Registration(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    branch_id: UUID
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    national_id: str = Field(pattern=r"^[0-9]{12}$")
    phone: str = Field(pattern=r"^(?:[+]?(?:266))?[0-9]{8}$")
    date_of_birth: date
    gender: str = Field(pattern="^(male|female|other)$")
    district: str = Field(min_length=1, max_length=100)
    physical_address: str = Field(min_length=3, max_length=500)
    employment_status: str = Field(pattern="^(employed|self_employed|unemployed|student|pensioner)$")
    employer_name: str | None = Field(default=None, max_length=200)
    monthly_income: Decimal = Field(ge=0, max_digits=15, decimal_places=2)
    existing_loan_total: Decimal = Field(ge=0, max_digits=15, decimal_places=2)
    consent_to_share_profile: bool = Field(strict=True)
    consent_to_credit_checks: bool = Field(strict=True)


class BranchDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=150)
    district: str = Field(min_length=1, max_length=100)
    town: str | None = Field(default=None, max_length=100)
    address: str | None = Field(default=None, max_length=500)
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=150, pattern=r"^[^@ ]+@[^@ ]+[.][^@ ]+$")


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str = Field(max_length=40)
    branch_id: UUID | None


class Command(BaseModel):
    branch: BranchDraft | None = None
    assignment: Assignment | None = None
    registration: Registration | None = None
    verified_income: Decimal | None = Field(default=None, gt=0, max_digits=15, decimal_places=2)
    household_expenses: Decimal | None = Field(default=None, ge=0, max_digits=15, decimal_places=2)
    existing_debt_installments: Decimal | None = Field(default=None, ge=0, max_digits=15, decimal_places=2)
    policy_id: UUID | None = None

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    version: StrictInt | None = Field(default=None, gt=0)
    target: UUID | None = None
    product: UUID | None = None
    quote: UUID | None = None
    key: UUID | None = None
    search: str = Field(default="", max_length=120)
    page: StrictInt = Field(default=0, ge=0, le=10000)
    amount: Decimal | None = Field(default=None, gt=0, max_digits=15, decimal_places=2)
    dates: list[date] = Field(default_factory=list, max_length=120)
    note: str = Field(default="", max_length=1000)
    choice: str = Field(default="", max_length=30)
    risk: str = Field(default="", max_length=10)
    evidence: str = Field(default="", max_length=120)
    confirm: str = Field(default="", max_length=150)
    acknowledged: bool = Field(default=False, strict=True)
    revision: str = Field(default="", max_length=100)
    identity_verified: bool = Field(default=False, strict=True)
    address_verified: bool = Field(default=False, strict=True)
    phone_verified: bool = Field(default=False, strict=True)
    screening_clear: bool = Field(default=False, strict=True)
    expected_balance: Decimal | None = Field(default=None, ge=0, max_digits=15, decimal_places=2)
    period: date | None = None
    name: str = Field(default="", max_length=150)
    min_amount: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    max_amount: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    min_term_months: int | None = Field(default=None, ge=1, le=120)
    max_term_months: int | None = Field(default=None, ge=1, le=120)
    processing_fee: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    interest_rate_percent: Decimal | None = Field(default=None, ge=0, le=100, decimal_places=3)


class Denied(Exception):
    def __init__(self, status):
        self.status = status


def require(ok, status=422):
    if not ok:
        raise Denied(status)


def pick(row, keys):
    return {key: row.get(key) for key in keys.split()}


def compact(row, kind):
    return pick(row, FIELDS[kind])


def canonical(value):
    return str(UUID(str(value)))


def safe_json(value):
    return json.loads(json.dumps(value, default=str, allow_nan=False))


OVERVIEWS = {"dashboard-overview", "portfolio-overview", "branch-overview", "staff-overview", "role-overview"}


class Desk:
    def __init__(self, client, cfg, employee, record, mode):
        self.client, self.actor, self.mode = client, employee, mode
        self.company = str(employee.company_id)
        self.role = employee.role
        self.wide = employee.company_wide_scope
        require(employee.active and self.role in (LENDERS | CASHIERS) and
                employee.company_id == cfg.verifier._company_id and
                (self.role in MANAGERS if self.wide else len(employee.branch_ids) == 1), 403)
        self.staff_context = getattr(cfg.verifier, "_use_staff_context", True)
        self.root = cfg.loanhub_origin.rstrip("/") + "/api/v1/"
        self.headers = {"Authorization":"Bearer " + record.access_token,
                        "X-Company-ID":self.company, "X-Active-Role":self.role.lower()}

    def call(self, path, method="GET", body=None, params=None, pdf=False, upload=None, attachment=False):
        response = self.client.request(method, self.root + path, headers=self.headers,
                                       **({"data":body, "files":upload} if upload else {"json":body}),
                                       params=params, follow_redirects=False, timeout=25)
        if response.status_code in (400, 401, 403, 404, 409, 422, 429):
            raise Denied(response.status_code)
        require(response.status_code in (200, 201) and len(response.content) <= 24_000_000, 502)
        mime = response.headers.get("content-type", "").split(";")[0].lower()
        if attachment:
            require(mime in TYPES and response.content.startswith(TYPES[mime][1]), 502)
            return Response(response.content, media_type=mime, headers={
                **NO_STORE, "Content-Disposition": f'attachment; filename="Client-document.{TYPES[mime][0]}"',
                "X-Content-Type-Options":"nosniff", "Content-Security-Policy":"sandbox"})
        if pdf:
            require(mime == "application/pdf" and response.content.startswith(b"%PDF-"), 502)
            return Response(response.content, media_type=mime, headers={
                **NO_STORE, "Content-Disposition":'attachment; filename="Batlokoa-document.pdf"',
                "X-Content-Type-Options":"nosniff"})
        require(mime == "application/json", 502)
        return json.loads(response.content, parse_float=Decimal)

    def scope(self, row, kind, target=None):
        require(canonical(row["company_id"]) == self.company, 403)
        if target:
            require(canonical(row["id"]) == str(target), 403)
        if kind == "contracts":
            require(self.wide, 403)
        elif kind != "products" and not self.wide:
            require(row.get("branch_id") and UUID(row["branch_id"]) in self.actor.branch_ids, 403)
        return row

    def one(self, kind, target):
        require(target)
        path = LIST[kind].rstrip("/") + "/" + str(target)
        return self.scope(self.call(path), kind, target)

    def facility(self, row):
        self.scope(row, "loans")
        item = compact(row, "loans")
        item["schedule"] = [pick(i, "id installment_number due_date total_due paid_amount status")
            for i in row["installments"] if not i.get("is_superseded") and not i.get("superseded_by_cycle_id")]
        return item

    def administration(self, op, q, write):
        owner = self.role == "COMPANY_OWNER"
        manage = write and self.wide and (owner or self.role == "COMPANY_ADMIN")
        roles = LENDERS | CASHIERS
        allowed = (roles - MANAGERS) | (MANAGERS - {"COMPANY_OWNER"} if owner else set())
        supported = LENDERS if self.staff_context else roles
        if op == "admin-roles":
            return {"roles": [{
                "role": role, "scope": "Company" if role in MANAGERS else "Branch",
                "assignable": manage and role in allowed and role in supported,
                "sign_in": "Supported" if role in supported else "Unavailable with attendance",
                "administration": ("Branches and staff" if role == "COMPANY_OWNER" else
                                   "Branches and branch staff" if role == "COMPANY_ADMIN" else
                                   "View directory" if role in VOTERS else "Permissions only"),
                "lending": [name for name, group in [
                    ("Portfolio", roles), ("Applications", LENDERS), ("Assessment", ANALYSTS),
                    ("Committee", VOTERS)] if role in group],
            } for role in sorted(roles)]}

        require((self.wide and self.role in MANAGERS) or self.role == "BRANCH_MANAGER", 403)

        def project(row, staff, target=None):
            uid = canonical(row["id"])
            require(canonical(row["company_id"]) == self.company and
                    (target is None or uid == str(target)), 403)
            require(type(row["is_active"]) is bool, 502)
            branch = row["branch_id"] if staff else uid
            if branch is not None:
                branch = canonical(branch)
            require(self.wide or (branch and UUID(branch) in self.actor.branch_ids), 403)
            if staff:
                user = row["user"]
                person = user.get("person") or {}
                require(canonical(user["id"]) == canonical(row["user_id"]), 403)
                role = row["role"].upper()
                editable = (manage and UUID(user["id"]) != self.actor.user_id and
                            role in allowed and user["role"].upper() in allowed)
                out = dict(id=uid, role=role, branch_id=branch, is_active=row["is_active"],
                           name=" ".join(filter(None, [person.get("first_name"), person.get("last_name")]))
                                or "Member " + uid[:8],
                           account_active=user["is_active"], verified=user["is_verified"], editable=editable)
                snapshot = [out, row["updated_at"], row["user_id"], user["role"], row["is_primary"]]
            else:
                require(type(row["is_headquarters"]) is bool, 502)
                out = pick(row, "id name district town address phone email is_active is_headquarters")
                snapshot = out
            out["revision"] = hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()
            return out

        staff = op in {"admin-staff", "staff-assign", "staff-suspend", "staff-restore"}
        path = "company-staff/" if staff else "branches/"
        if op in {"admin-staff", "admin-branches"}:
            batch = self.call(path, params={"skip": q.page * 100, "limit": 100})
            require(isinstance(batch, list) and len(batch) <= 100, 502)
            return {"rows": [project(row, staff) for row in batch], "at_limit": len(batch) == 100}

        require(manage and q.acknowledged, 403)
        if op == "branch-create":
            require(q.branch and not q.target)
            data = q.branch.model_dump()
            result = project(self.call(path, "POST", dict(data, company_id=self.company)), False)
            require(not result["is_headquarters"] and result["name"] == data["name"], 502)
            return result

        require(q.target and q.revision)
        path += str(q.target)
        old = project(self.call(path), staff, q.target)
        require(old["revision"] == q.revision, 409)
        method = "PUT"
        if staff:
            require(old["editable"], 403)
            if op == "staff-assign":
                require(q.assignment and q.assignment.role in allowed & supported, 403)
                role = q.assignment.role
                branch = q.assignment.branch_id
                data = dict(role=role.lower(), branch_id=str(branch) if branch else None)
            else:
                role, branch = old["role"], old["branch_id"]
                data = dict(is_active=op == "staff-restore")
                require(old["is_active"] != data["is_active"], 409)
            if op != "staff-suspend":
                require(role in supported, 403)
                require((role in MANAGERS) == (branch is None))
                if branch:
                    dest = project(self.call("branches/" + str(branch)), False, branch)
                    require(dest["is_active"], 409)
        elif op == "branch-edit":
            require(q.branch)
            data = q.branch.model_dump()
        else:
            enable = op == "branch-activate"
            require(enable or not old["is_headquarters"], 403)
            require(old["is_active"] != enable, 409)
            path += "/activate" if enable else "/deactivate"
            method, data = "PATCH", None
        saved = project(self.call(path, method, data), staff, q.target)
        expected = data if data is not None else {"is_active": op == "branch-activate"}
        require(all(saved[k] == (v.upper() if k == "role" else v) for k, v in expected.items()), 502)
        return saved

    def portfolio_page(self, page):
        # Keep schedules and personal data out of the index. Fetch a fresh
        # scoped loan only when staff open its detail dialog.
        today = datetime.now(ZoneInfo("Africa/Maseru")).date()
        loans = self.call("loans/", params={"skip": page * 100, "limit": 100})
        require(isinstance(loans, list) and len(loans) <= 100, 502)
        rows, seen = [], set()
        for loan in loans:
            self.scope(loan, "loans")
            uid = canonical(loan["id"])
            require(uid not in seen, 502)
            seen.add(uid)
            item = pick(loan, "loan_reference folio_number status maturity_date risk_level origination_channel")
            require(isinstance(loan["is_overdue"], bool) and isinstance(item["status"], str), 502)
            item.update(id=uid, branch_id=canonical(loan["branch_id"]) if loan.get("branch_id") else None)
            for key in ("balance", "amount_paid", "principal_amount"):
                amount = Decimal(str(loan[key]))
                require(amount.is_finite() and abs(amount) < 10**13 and amount == amount.quantize(Decimal(".01")), 502)
                item[key] = format(amount, ".2f")
            live = loan["status"] in ("active", "defaulted") and Decimal(item["balance"]) > 0
            oldest = upcoming = None
            if live:
                for entry in loan["installments"]:
                    if (entry.get("is_superseded") or entry.get("superseded_by_cycle_id")
                            or entry["status"] in ("waived", "paid")
                            or Decimal(str(entry["total_due"])) <= Decimal(str(entry["paid_amount"]))):
                        continue
                    due = date.fromisoformat(entry["due_date"])
                    if due < today:
                        oldest = min(oldest or due, due)
                    else:
                        upcoming = min(upcoming or due, due)
            item.update(is_overdue=live and loan["is_overdue"],
                        days_late=(today - oldest).days if oldest and loan["is_overdue"] else None,
                        next_due=upcoming.isoformat() if upcoming else None)
            rows.append(item)
        return {"rows": rows, "at_limit": len(rows) == 100, "as_of": today.isoformat()}

    def directory_page(self, op, page):
        staff = op == "staff-coverage"
        require(not staff or (self.wide and self.role in MANAGERS), 403)
        path = "company-staff/" if staff else "branches/"
        data = self.call(path, params={"limit": 100, "skip": page * 100})
        require(isinstance(data, list) and len(data) <= 100, 502)
        rows = []
        for record in data:
            require(canonical(record["company_id"]) == self.company, 403)
            uid = canonical(record["id"])
            require(isinstance(record["is_active"], bool), 502)
            if staff:
                branch = canonical(record["branch_id"]) if record.get("branch_id") else None
                rows.append(dict(id=uid, branch_id=branch, role=record["role"],
                                 active=record["is_active"] and record["user"]["is_active"] is True))
            elif self.wide or UUID(uid) in self.actor.branch_ids:
                require(isinstance(record["name"], str) and record["name"].strip(), 502)
                rows.append(dict(id=uid, name=record["name"].strip(), active=record["is_active"]))
        return {"rows": rows, "at_limit": len(data) == 100}

    def listing(self, op, q):
        params = {}
        if op == "clients":
            params = {"limit":100}
            if q.search:
                params["search"] = q.search
            if not self.wide:
                params["branch_id"] = str(next(iter(self.actor.branch_ids)))
        if op in ("loans", "products"):
            params = {"skip":q.page * 100, "limit":100}
        if op == "contracts":
            require(self.wide, 403)
        rows = self.call(LIST[op], params=params)
        require(isinstance(rows, list), 502)
        results = []
        seen = set()
        for row in rows:
            self.scope(row, op)
            uid = canonical(row["id"])
            require(uid not in seen, 502)
            seen.add(uid)
            results.append(self.facility(row) if op=="loans" else compact(row,op))
        cap = {"clients":100, "applications":500, "contracts":500, "cases":250}.get(op, 100)
        return {"rows":results, "at_limit":len(results) >= cap}

    def branches(self):
        from .staff_registration_branches_routes import _verified_branches
        return _verified_branches(self.call("branches/", params={"limit":100}), self.actor)

    def onboarding(self, op, q, can_write, upload):
        if op == "branches":
            return {"rows":self.branches()}
        if op == "register":
            require(can_write, 403)
            reg = q.registration
            require(reg and q.acknowledged and reg.consent_to_share_profile and reg.consent_to_credit_checks)
            require(reg.date_of_birth < date.today())
            require(any(b["id"] == str(reg.branch_id) for b in self.branches()), 403)
            body = reg.model_dump(mode="json", exclude_none=True)
            # Never issue reusable customer credentials to a staff browser.
            body["has_existing_loans"] = reg.existing_loan_total > 0
            row = self.scope(self.call("company-clients/assisted-onboarding", "POST", body), "clients")
            require(row["branch_id"] == str(reg.branch_id), 403)
            return pick(row,"id account_reference full_name status opening_fee_amount opening_fee_currency opening_fee_status")
        client = self.one("clients", q.target)
        path = f"company-clients/{q.target}"
        if op == "upload":
            require(can_write and client["status"]=="active", 403)
            require(upload and q.choice in DOCUMENTS and q.confirm == client["account_reference"])
            content, mime = upload
            require(mime in TYPES and content.startswith(TYPES[mime][1]))
            files = {"file":(q.choice+"."+TYPES[mime][0],content,mime)}
            result = self.call(path+"/documents","POST",
                               {"document_type":q.choice,"is_confidential":"true"}, upload=files)
            require(result["is_confidential"] is True and result["document_type"]==q.choice,502)
            return pick(result,DOC_FIELDS)
        profile = self.call(path+"/profile")
        self.scope(profile["client"],"clients",q.target)
        docs = [pick(row,DOC_FIELDS) for row in profile["documents"] if row["mime_type"] in TYPES]
        if op == "documents":
            return {"rows":docs}
        require(q.quote and any(item["id"]==str(q.quote) for item in docs),403)
        return self.call(path+f"/files/{q.quote}/content",attachment=True)

    def underwriting(self, op, q, can_write):
        app = self.one("applications",q.target)
        path = f"origination/applications/{q.target}/underwriting"
        if op == "score":
            require(can_write and self.role in ANALYSTS,403)
            require(app["application_reference"]==q.confirm and app["status"] in ("draft","submitted","under_review"),409)
            require(q.acknowledged and q.revision and q.policy_id and q.verified_income and q.evidence
                    and q.household_expenses is not None and q.existing_debt_installments is not None)
            data = pick(q.model_dump(mode="json"),"revision policy_id verified_income household_expenses existing_debt_installments evidence")
            result = self.call(path,"POST",dict(data,reference=q.confirm,verified=True))
        else:
            result = self.call(path)
        self.scope(result,"applications",q.target)
        latest = pick(result["latest"],RESULT_FIELDS) if result["latest"] else None
        if op=="score":
            require(latest,502)
            return latest
        return {"latest":latest,"revision":result["revision"],
                "policies":[pick(p,"id name version") for p in result["policies"]]}

    def complete_pages(self, op):
        """Fetch bounded, scoped read pages under this request's verified identity."""
        rows, seen, as_of = [], set(), None
        for page in range(100):
            batch = self.run(op, Command(page=page))
            if page == 0:
                as_of = batch.get("as_of")
            require(as_of == batch.get("as_of"), 409)
            for row in batch["rows"]:
                require(row["id"] not in seen, 409)
                seen.add(row["id"])
                rows.append(row)
            if not batch["at_limit"]:
                return {"items": rows, "date": as_of}
        raise Denied(502)  # Never present partial balances or directories.

    def overview(self, op):
        data = {"access": self.run("access", Command())}
        if op in {"branch-overview", "staff-overview", "role-overview"}:
            data["policy"] = self.run("admin-roles", Command())
            if op != "role-overview":
                data["directory"] = self.complete_pages("admin-branches")
            if op == "staff-overview":
                data["members"] = self.complete_pages("admin-staff")
            return data

        data["book"] = self.complete_pages("portfolio")
        optional = ["branch-directory"]
        if op == "dashboard-overview":
            if self.wide and self.role in MANAGERS:
                optional.append("staff-coverage")
            if self.role in LENDERS:
                optional.extend(["application-summary", "committee-summary"])
        for key in optional:
            try:
                if key.endswith("-summary"):
                    data[key] = self.run(key, Command())
                else:
                    data[key] = self.complete_pages(key)["items"]
            except Denied as exc:
                if exc.status in (401, 429):
                    raise
                data[key] = None
            except (httpx.HTTPError, KeyError, TypeError, ValueError, ArithmeticError, AttributeError):
                data[key] = None
        return data

    def run(self, op, q, upload=None):
        if op in OVERVIEWS:
            return self.overview(op)
        can_write = self.mode in ("origination", "full")
        cash = self.mode in ("cash", "full")
        if op == "access":
            return {"verify_kyc":can_write and self.role in MANAGERS, "role":self.role, "wide":self.wide, "write":can_write, "cash":cash,
                    "analyst":self.role in ANALYSTS, "voter":self.role in VOTERS,
                    "finance":self.role in FINANCE, "cashier":self.role in CASHIERS, "lender":self.role in LENDERS,
                    "configure":self.role in {"COMPANY_OWNER","COMPANY_ADMIN"}}
        if op in {"admin-branches", "admin-staff", "admin-roles", "branch-create", "branch-edit",
                  "branch-activate", "branch-deactivate", "staff-assign", "staff-suspend", "staff-restore"}:
            return self.administration(op, q, can_write)
        if op in ("application-summary", "committee-summary"):
            require(self.role in LENDERS, 403)
            source = "applications" if op == "application-summary" else "cases"
            data = self.listing(source, q)
            counts = {}
            for item in data["rows"]:
                state = item["status"]
                require(isinstance(state, str) and state, 502)
                counts[state] = counts.get(state, 0) + 1
            return {"counts": counts, "at_limit": data["at_limit"]}
        if op == "portfolio":
            return self.portfolio_page(q.page)
        if op == "portfolio-detail":
            loan = self.one("loans", q.target)
            return {**self.facility(loan), **pick(loan, "risk_level origination_channel")}
        if op in ("branch-directory", "staff-coverage"):
            return self.directory_page(op, q.page)
        if self.role not in LENDERS:
            require(op in {"loans","reference","loan-information","repayment-schedule","payment-history",
                           "receipts","receipt-pdf","preview","repay","statement","payments",
                           "integrity","disburse","settle","settlements","quote","pending","decide"},403)
        if op in ("register","branches","documents","upload","document"):
            return self.onboarding(op,q,can_write,upload)
        if op in ("underwriting","score"):
            return self.underwriting(op,q,can_write)
        if op in ("new-product","activate","deactivate"):
            require(can_write and self.role in {"COMPANY_OWNER","COMPANY_ADMIN"}, 403)
            if op == "new-product":
                require(len(q.name)>=2 and q.min_amount and q.max_amount and q.min_amount<=q.max_amount
                        and q.min_term_months and q.max_term_months and q.min_term_months<=q.max_term_months
                        and q.processing_fee is not None and q.interest_rate_percent is not None
                        and q.choice in ("micro_loan","simple_interest","flat_rate","compound_interest",
                                         "reducing_balance","daily_accrual_reducing"))
                body = pick(q.model_dump(mode="json"), "name min_amount max_amount min_term_months max_term_months processing_fee interest_rate_percent")
                result = self.call("loan-products/","POST", dict(body,interest_method=q.choice,is_active=False))
            else:
                product = self.one("products", q.target)
                require(q.confirm == product["name"],409)
                result = self.call(f"loan-products/{q.target}/{op}", "PATCH")
            return compact(self.scope(result,"products",q.target),"products")
        if op=="reference":
            require(re.fullmatch(r"[a-zA-Z0-9_-]{1,100}",q.search))
            loan=self.call("loans/by-reference/"+q.search)
            require(loan["loan_reference"].upper()==q.search.upper(),403)
            return self.facility(loan)
        if op in ("issue-access", "revoke-access"):
            require(can_write and self.role in MANAGERS and q.acknowledged and q.target and q.confirm, 403)
            action = "issue" if op == "issue-access" else "revoke"
            result = self.call(f"borrower-portal/company/accounts/{q.target}/activation/{action}",
                               "POST", {"account_reference":q.confirm})
            if action == "issue":
                require(re.fullmatch("[0-9a-f]{32}", result["activation_code"]), 502)
                return pick(result, "activation_code expires_in")
            return pick(result, "status")
        if op in ("kyc", "verify-kyc"):
            write = op == "verify-kyc"
            if write:
                require(can_write and self.role in MANAGERS, 403)
            client = self.one("clients", q.target)
            require(client["status"] == "active", 409)
            path = f"company-clients/{q.target}/kyc-review"
            if write:
                require(q.confirm == client["account_reference"], 409)
                require(q.revision and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{3,119}", q.evidence))
                require(q.identity_verified and q.address_verified and q.phone_verified and q.screening_clear)
                body = pick(q.model_dump(), "revision evidence identity_verified address_verified phone_verified screening_clear")
                result = self.call(path, "PATCH", dict(body, account_reference=q.confirm))
            else:
                result = self.call(path)
            self.scope(result, "clients", q.target)
            return pick(result, "status eligible identity_verified address_verified phone_verified reviewed_at expires_at revision")
        if op=="client-loans":
            client=self.one("clients",q.target)
            borrower=canonical(client["borrower_id"])
            loans=self.call("loans/",params={"borrower_id":borrower,"limit":500})
            require(len(loans)<500 and all(canonical(row["borrower_id"])==borrower for row in loans),502)
            return {"rows":[self.facility(row) for row in loans]}
        if op in LIST:
            return self.listing(op, q)
        if op in ("statement", "payments"):
            require(q.period and q.period.year >= 2000)
            if op == "payments":
                return self.call("loans/reports/monthly-payments.pdf",
                                 params={"month":q.period.strftime("%Y-%m")}, pdf=True)
            require(q.choice in ("weekly","monthly"))
            return self.call("loans/reports/loan-cash-statement.pdf",
                             params={"period":q.choice,"start":q.period.isoformat()}, pdf=True)
        require(q.target)
        uid = str(q.target)
        if op in ("company-review","company-sign"):
            require(can_write and self.role in MANAGERS and self.wide,403)
            contract = next((row for row in self.listing("contracts",q)["rows"] if row["id"]==uid),None)
            require(contract and contract["status"]=="borrower_signed",409)
            path=f"borrower-portal/company/agreements/{uid}/"
            body=None
            if op=="company-sign":
                require(q.confirm==contract["contract_number"] and q.version==contract["version"],409)
                require(q.quote and q.acknowledged and len(q.name)>=2)
                body=dict(review_id=str(q.quote),version=q.version,signature_name=q.name,consent=True)
            data=self.call(path+op.split("-")[1],"POST",body)
            require(data["company_id"]==self.company and data["agreement"]["id"]==uid,403)
            if op=="company-review":
                require(data["agreement"]["can_sign"] is True and data["agreement"]["version"]==contract["version"],409)
                return pick(data,"review_id pdf")
            return pick(data["agreement"],"number status version company_signed_at")
        if op == "contract-pdf":
            require(self.role in LENDERS, 403)
            return self.call(f"origination/contracts/{uid}/pdf", pdf=True)
        if op == "create":
            require(can_write, 403)
            client = self.one("clients", q.target)
            require(client["status"] == "active" and client["branch_id"] and q.confirm == client["account_reference"])
            product = self.one("products", q.product)
            require(product["is_active"] is True and q.amount and len(q.note) >= 3)
            require(Decimal(product["min_amount"]) <= q.amount <= Decimal(product["max_amount"]))
            require(product["min_term_months"] <= len(q.dates) <= product["max_term_months"])
            require(q.dates == sorted(set(q.dates)) and q.dates[0] > datetime.now(ZoneInfo("Africa/Maseru")).date())
            row = self.call("origination/applications", "POST", dict(
                borrower_id=canonical(client["borrower_id"]), branch_id=canonical(client["branch_id"]),
                product_id=str(q.product), requested_amount=str(q.amount), purpose=q.note,
                term_count=len(q.dates), installment_due_dates=[d.isoformat() for d in q.dates]))
            return compact(self.scope(row, "applications"), "applications")
        if op in ("workspace","submit","review","intake","approve","reject"):
            app = self.one("applications", q.target)
            if op == "workspace":
                data = self.call(f"origination/applications/{uid}/workspace")
                row = self.scope(data["application"], "applications", q.target)
                return {**compact(row, "applications"),
                        **pick(data["duplicate_check"], "has_open_application has_active_loan")}
            require(can_write, 403)
            require(q.confirm == app["application_reference"] and not app.get("loan_id"), 409)
            if op == "submit":
                require(app["channel"] == "credit_origination" and app["status"] == "draft", 409)
                result = self.call(f"origination/applications/{uid}/submit","POST")
            else:
                require(app["status"] in ("submitted","under_review"), 409)
                if op == "intake":
                    require(self.role in ANALYSTS, 403)
                    case = self.call(f"credit-committee/intake/{uid}", "POST")
                    return compact(self.scope(case, "cases"), "cases")
                require(len(q.note) >= 3)
                if op != "review":
                    require(self.role in VOTERS, 403)
                body = {"notes":q.note} if op == "review" else {"reason":q.note}
                if op == "approve":
                    require(q.amount and q.amount <= Decimal(app["requested_amount"]) and app["product_id"]
                            and app["application_type"] == "new_loan" and app["installment_due_dates"])
                    body = dict(approved_amount=str(q.amount), product_id=app["product_id"],
                                installment_due_dates=app["installment_due_dates"], decision_notes=q.note)
                result = self.call(f"professional/direct-applications/{uid}/{op}", "POST", body)
                if op == "approve":
                    result = result["application"]
            return compact(self.scope(result, "applications", q.target), "applications")
        if op in ("memo","assessment","vote","finalize"):
            case = self.one("cases", q.target)
            path = f"credit-committee/cases/{uid}/"
            if op == "memo":
                return self.call(path+"credit-memo.pdf", pdf=True)
            require(can_write and self.role in ANALYSTS, 403)
            require(q.confirm == case["case_reference"] and len(q.note) >= 10)
            if op == "assessment":
                require(q.risk in ("low","medium","high","critical") and q.choice in ("approve","refer","reject"))
                result = self.call(path+op,"POST",dict(risk_grade=q.risk,recommendation=q.choice,rationale=q.note))
                return pick(result,"risk_grade recommendation")
            require(self.role in VOTERS, 403)
            if op == "vote":
                require(q.choice in ("approve","reject","abstain"))
                result = self.call(path+op,"PUT",dict(decision=q.choice, rationale=q.note))["case"]
            else:
                result = self.call(path+op,"POST",{"reason":q.note})
            return compact(self.scope(result,"cases",q.target),"cases")
        return self.loan_action(op, q, uid, can_write, cash)

    def loan_action(self, op, q, uid, can_write, cash):
        loan = self.one("loans", q.target)
        path = f"loans/{uid}/"
        ref = loan["loan_reference"]
        if op in ("loan-information","payment-history","repayment-schedule"):
            return self.call(path+"documents/"+op+".pdf", pdf=True)
        if op == "receipt-pdf":
            require(q.quote)
            return self.call(path+f"payment-slips/by-payment/{q.quote}.pdf", pdf=True)
        if op == "reschedule":
            require(can_write, 403)
            require(q.quote and q.period and len(q.note)>=3 and q.confirm==ref)
            require(any(str(q.quote)==i["id"] and not i.get("is_superseded") and
                        not i.get("superseded_by_cycle_id") for i in loan["installments"]),409)
            result = self.call(path+f"installments/{q.quote}/due-date","PATCH",
                               dict(new_due_date=q.period.isoformat(), agreement_note=q.note))
            return compact(self.scope(result,"loans",q.target),"loans")
        if op in ("pending","decide"):
            require(self.role in FINANCE,403)
            review = self.call(path+"early-settlements/review")
            if op=="pending":
                return {"review":review}
            require(cash and review and q.confirm==ref and q.choice in ("confirm","reject"),403)
            require(review["approval_id"]==str(q.quote) and review["can_"+q.choice] is True,409)
            require(3<=len(q.note)<=500 and len(q.evidence)>=3)
            result=self.call(path+f"early-settlements/review/{q.quote}", "POST",
                             dict(approve=q.choice=="confirm",reason=q.note,receipt=q.evidence))
            return pick(result,"status")
        if op == "receipts":
            rows = self.call(path+"payment-slips")
            return {"rows":[compact(row,"receipts") for row in rows]}
        if op == "integrity":
            report = self.call(path+"disbursement-integrity")
            require(report["loan_id"] == uid, 403)
            return pick(report,"passed drift")
        if op == "contract":
            require(can_write and self.role in VOTERS | {"LOAN_OFFICER"}, 403)
            require(q.confirm == ref and loan["status"] == "approved", 409)
            require(q.acknowledged and len(q.name)<=200)
            row = self.call(f"origination/loans/{uid}/contract","POST",{
                "template_style":"loanhub_standard", "include_mandate":False, "witness_name":q.name or None})
            require(row["company_id"] == self.company and row["loan_id"] == uid, 403)
            return compact(row,"contracts")
        if op == "settlements":
            require(self.role in FINANCE, 403)
            rows = self.call(path+"early-settlements")
            require(all(x["loan_id"] == uid and x["company_id"] == self.company for x in rows), 403)
            return {"rows":[compact(x,"settlements") for x in rows]}
        require(op in ("preview","repay","quote","settle","disburse"),404)
        require(self.role in CASHIERS, 403)
        if op=="repay":
            require(cash,403)
        if op in ("preview","repay"):
            require(q.amount)
            body = dict(loan_reference=ref, amount_tendered=str(q.amount), payment_method="cash",
                        overpayment_action="give_change")
            preview = self.call("loans/repayments/preview","POST",body)
            require(preview["loan_id"] == uid and preview["loan_reference"] == ref, 403)
            if op == "preview":
                return pick(preview,"amount_tendered amount_applied change_amount loan_balance_before loan_balance_after early_settlement_required")
            require(preview["early_settlement_required"] is False and q.expected_balance ==
                    Decimal(preview["loan_balance_after"]) and Decimal(preview["change_amount"]) == 0, 409)
        require(cash, 403)
        require(q.confirm == ref, 409)
        if op == "quote":
            require(self.role in FINANCE, 403)
            quote = self.call(path+"early-settlements/quote","POST",
                              {"settlement_date":datetime.now(ZoneInfo("Africa/Maseru")).date().isoformat()})
            require(quote["loan_id"] == uid and quote["company_id"] == self.company, 403)
            return compact(quote,"settlements")
        require(q.key and q.acknowledged and len(q.evidence) >= 3 and q.amount)
        common = dict(payment_method="cash", proof_reference=q.evidence, idempotency_key="bfs-"+str(q.key))
        if op == "repay":
            result = self.call("loans/repayments","POST",{**body, **common})
        elif op == "disburse":
            require(self.role in FINANCE, 403)
            require(loan["status"] == "approved" and not loan.get("disbursed_at") and
                    not loan.get("is_top_up") and q.amount == Decimal(loan["principal_amount"]), 409)
            report = self.call(path+"disbursement-integrity")
            require(report["loan_id"] == uid and report["passed"] is True and not report.get("drift"), 409)
            result = self.call(path+"disburse","POST",common)
        elif op == "settle":
            require(self.role in FINANCE, 403)
            require(q.quote and len(q.note) >= 3)
            quotes = self.call(path+"early-settlements")
            require(any(row["id"] == str(q.quote) and row["company_id"] == self.company
                        and row["loan_id"] == uid and Decimal(row["settlement_amount"]) == q.amount
                        for row in quotes), 409)
            result = self.call(path+f"early-settlements/{q.quote}/pay", "POST",
                      dict(payment_method="cash", borrower_acknowledged=True,
                           cash_received_confirmed=True, cash_received_amount=str(q.amount),
                           cash_evidence_reference=q.evidence, agreement_note=q.note,
                           idempotency_key=common["idempotency_key"]))
            if result.get("approval_id"):
                return {"status":"pending_review"}
            result = result["payment"]
        else:
            raise Denied(404)
        require(result.get("status") and result.get("payment_id"), 502)
        return pick(result,"status receipt_number provider_reference")


@router.get("/{asset}")
def screen(asset: str, request: Request):
    if asset not in ("workspace.html", "index.html", "app.css", "app.js", "portfolio.js", "administration.js") or getattr(request.app.state, "lending_mode", "") not in MODES:
        return Response(status_code=404)
    # Only the integrated staff surface can be framed, and only by this origin.
    ancestors = "'self'" if asset == "workspace.html" else "'none'"
    if asset == "workspace.html":
        asset = "index.html"
    return FileResponse(UI / asset, headers={**NO_STORE, "X-Content-Type-Options":"nosniff",
        "Content-Security-Policy":f"default-src 'self'; frame-ancestors {ancestors}; base-uri 'none'; form-action 'none'; object-src 'none'"})


@router.post("/upload/{account}/{category}")
async def upload_document(request: Request, account: UUID, category: str):
    mime = request.headers.get("content-type", "")
    limit = 5 * 1024 * 1024
    if category not in DOCUMENTS or mime not in TYPES:
        return Response(status_code=415, headers=NO_STORE)
    if (not re.fullmatch(r"[0-9]{1,8}",request.headers.get("content-length",""))
            or int(request.headers["content-length"]) > limit):
        return Response(status_code=413, headers=NO_STORE)
    cfg = _config(request)
    if not cfg or getattr(request.app.state, "lending_mode","") not in ("origination","full"):
        return Response(status_code=403,headers=NO_STORE)
    if (request.headers.get("origin") != cfg.public_origin.rstrip("/")
            or request.headers.get("sec-fetch-site")!="same-origin"
            or not request.cookies.get(COOKIE) or not request.headers.get("x-csrf-token")):
        return Response(status_code=403,headers=NO_STORE)
    content = bytearray()
    async for chunk in request.stream():
        if len(content)+len(chunk)>limit:
            return Response(status_code=413, headers=NO_STORE)
        content.extend(chunk)
    ref=request.headers.get("x-account-reference","")
    if not ref or len(ref)>150:
        return Response(status_code=422, headers=NO_STORE)
    q=Command(target=account,choice=category,confirm=ref)
    return await run_in_threadpool(_dispatch,"upload",request,q,(bytes(content),mime))


@router.post("/{op}")
def command(op: str, request: Request, q: Command):
    if op not in OVERVIEWS:
        return _dispatch(op, request, q)
    reference = secrets.token_hex(8)
    status = 500
    try:
        response = _dispatch(op, request, q)
        status = response.status_code
        response.headers["X-Batlokoa-Request"] = reference
        return response
    finally:
        logging.getLogger("uvicorn.error").info(
            "lending overview=%s status=%s reference=%s", op, status, reference
        )


def _dispatch(op, request, q, upload=None):
    mode = getattr(request.app.state,"lending_mode","")
    cfg = _config(request)
    try:
        require(mode in MODES and cfg and not cfg.verifier._allow_unverified_company_owner, 503)
        require(request.headers.get("origin") == cfg.public_origin.rstrip("/") and
                request.headers.get("sec-fetch-site") == "same-origin" and not request.query_params
                and not any(k in request.headers for k in ("authorization","x-company-id","x-active-role","x-branch-id")),403)
        cookie = request.cookies.get(COOKIE,"")
        record = cfg.store.resolve(cookie)
        require(record,401)
        csrf = request.headers.get("x-csrf-token","")
        require(csrf and csrf.isascii() and request.cookies.get(CSRF_COOKIE) == csrf
                and secrets.compare_digest(csrf,record.csrf_token),403)
        employee = cfg.verifier.verify(record.access_token)
        # Attendance staff-context checks membership, but does not assert verified identity.
        if cfg.verifier._use_staff_context:
            from .loanhub_staff_verifier import LoanHubStaffVerifier
            verified = LoanHubStaffVerifier(origin=cfg.loanhub_origin,
                public_key=cfg.verifier._public_key, batlokoa_company_id=cfg.verifier._company_id,
                client=cfg.verifier._client, company_lending=True).verify(record.access_token)
            require(verified.user_id==employee.user_id and verified.role==employee.role and
                    verified.branch_ids==employee.branch_ids and verified.company_id==employee.company_id,403)
        with (nullcontext(cfg.client) if cfg.client else httpx.Client(trust_env=False)) as client:
            result = Desk(client,cfg,employee,record,mode).run(op,q,upload)
        if op == "access" or op in OVERVIEWS:
            permissions = result if op == "access" else result["access"]
            permissions["create_staff"] = (employee.role == "COMPANY_OWNER" and permissions["write"] and
                                      getattr(request.app.state, "staff_account_creation_enabled", False) is True)
        if isinstance(result,Response):
            return result
        return JSONResponse(safe_json(result), headers=NO_STORE)
    except StaffIdentityUnverified:
        # A valid attendance session does not confer lending privileges.
        return JSONResponse({"code":"STAFF_IDENTITY_UNVERIFIED"},status_code=403,headers=NO_STORE)
    except StaffVerificationThrottled as exc:
        return JSONResponse({"code":"STAFF_RATE_LIMITED"}, status_code=429,
                            headers={**NO_STORE, "Retry-After":str(max(1,exc.retry_after))})
    except StaffVerificationTemporary:
        status = 503
    except StaffVerificationUnavailable:
        cfg.store.revoke(cookie)
        status = 401
    except Denied as exc:
        status = exc.status
    except (httpx.HTTPError,KeyError,TypeError,ValueError,ArithmeticError,AttributeError):
        status = 502
    return JSONResponse({"code":"LENDING_REQUEST_FAILED"},status_code=status,headers=NO_STORE)
