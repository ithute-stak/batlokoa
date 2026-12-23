"""Run from the repository root with python -m scripts.check_lending_web. No live network."""
import os
from uuid import uuid4
from playwright.sync_api import sync_playwright
from backend.tests.test_company_lending import admin_records, prepare_journey, setup_desk, WEB, BASE, CSRF_COOKIE


def check_portfolio(page, c, click):
    second = str(uuid4())
    directory = c.handlers["GET","branches/"]
    directory.append(dict(directory[0],id=second,name="North"))
    c.handlers["GET","company-staff/"] = [dict(**c.scope,id=str(uuid4()),role="company_owner",
        is_active=True,user={"is_active":True})]
    c.handlers["GET","credit-committee/cases"] = []
    loans = [dict(c.loan, id=str(uuid4()), loan_reference=f"SAMPLE-{i:03}", balance="0.01",
                  is_overdue=False, installments=[]) for i in range(100)]
    loans.append(dict(c.loan,branch_id=second,folio_number="=danger",risk_level="high",origination_channel="direct"))
    def batch(params):
        offset = int(params["skip"])
        assert params["limit"] == "100"
        return loans[offset:offset+100]
    c.handlers["GET","loans/"] = batch
    page.goto(WEB+BASE+"index.html")
    page.get_by_text("M 126.56",exact=True).wait_for()
    page.get_by_text("Company owner · 1 / 1",exact=True).wait_for()
    page.get_by_text("Draft · 1",exact=True).wait_for()
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    page.get_by_label("Filter branch").select_option(label="North")
    click("View portfolio")
    assert page.locator("#records tbody tr").count()==1
    with page.expect_download() as exported:
        click("Export CSV")
    csv = exported.value.path().read_text()
    assert "TEST-0001" in csv and "'=danger" in csv and "SAMPLE-" not in csv
    click("Reset filters")
    assert page.locator("#records tbody tr").count()==25
    page.get_by_label("Filter risk").select_option("high")
    page.get_by_label("Filter channel").select_option("direct")
    assert page.locator("#records tbody tr").count()==1
    click("Reset filters")
    page.get_by_label("Loan reference or folio").fill("TEST-0001")
    assert page.locator("#records tbody tr").count()==1
    click("Refresh")
    page.get_by_text("1–1 of 1",exact=True).wait_for()
    click("Open")
    page.get_by_text("Current repayment schedule").wait_for()
    assert not page.get_by_role("button",name="Record repayment").count()
    click("Close")
    c.handlers["GET","loans/"] = loans[:100]
    click("Refresh")
    page.get_by_text("Records changed while loading.",exact=False).wait_for()
    assert not page.locator("#metrics .metric").count()
    c.handlers["GET","loans/"] = [c.loan]
    directory.pop()
    click("Company dashboard")
    page.get_by_text("1 active or defaulted",exact=True).wait_for()


def check_administration(page,c,click):
    original = c.handlers.copy()
    branch, member = admin_records(c)
    click("Roles and permissions")
    page.get_by_text("Company owner copy",exact=True).wait_for()
    click("Branches")
    page.get_by_text("North office",exact=True).wait_for()
    click("Details")
    click("Edit branch")
    page.get_by_label("Town",exact=True).fill("Hlotse")
    click("Review changes")
    c.handlers["PUT","branches/"+branch["id"]]=dict(branch,town="Hlotse")
    click("Confirm edit branch")
    page.locator("dialog").wait_for(state="hidden")
    click("Staff directory")
    page.locator("#records").get_by_text("Sample Officer",exact=True).wait_for()
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    click("Details")
    click("Change assignment")
    page.locator('select[name=role]').select_option("CREDIT_ANALYST")
    click("Review changes")
    path="company-staff/"+member["id"]
    c.handlers["PUT",path]=dict(member,role="credit_analyst")
    click("Confirm change assignment")
    page.locator("dialog").wait_for(state="hidden")
    page.locator("#records").get_by_text("Sample Officer",exact=True).wait_for()
    assert ("PUT",path,dict(role="credit_analyst",branch_id=branch["id"])) in c.seen
    c.handlers=original


def check_panel(browser, width, flutter=False):
    from pathlib import Path
    from urllib.parse import urlsplit
    from backend.app.loanhub_staff_verifier import StaffIdentityUnverified

    c = setup_desk()
    c.app.state.lending_mode = "origination"
    prepare_journey(c)
    admin_records(c)
    c.handlers["GET","credit-committee/cases"] = []
    page = browser.new_page(viewport={"width":width, "height":850})
    page.set_default_timeout(15000 if flutter else 4000)
    page.context.add_cookies([dict(name=CSRF_COOKIE,value=c.csrf,url=WEB,secure=True)])
    errors, logins, reads = [], [], []
    page.on("pageerror",lambda error: errors.append(str(error)))
    def handle(route):
        req = route.request
        path = urlsplit(req.url).path
        if not req.url.startswith(WEB+"/"):
            return route.abort()
        if path == "/api/v1/staff/session":
            return route.fulfill(json=dict(authenticated=True, role=c.role, company_id=str(c.company),
                                           branch_ids=[],company_wide_scope=True))
        if path.startswith(BASE):
            if req.method == "POST":
                reads.append(path.removeprefix(BASE))
                if reads == ["dashboard-overview"] and not flutter:
                    return route.fulfill(status=429,headers={"Retry-After":"1"},json={"code":"STAFF_RATE_LIMITED"})
            response = c.client.request(req.method,req.url,content=req.post_data_buffer,
                headers={k:v for k,v in req.all_headers().items() if k in
                    ("x-csrf-token","origin","sec-fetch-site","content-type")})
            headers = dict(response.headers)
            headers["x-frame-options"] = "DENY"  # production edge, CSP governs modern browsers
            return route.fulfill(status=response.status_code,headers=headers,body=response.content)
        if path.startswith("/api/"):
            logins.append(path)
            return route.abort()
        if flutter:
            root = Path("build/company").resolve()
            file = (root / (path.lstrip("/") or "index.html")).resolve()
            if root in file.parents and file.is_file():
                return route.fulfill(path=file)
            return route.abort()
        return route.fulfill(content_type="text/html",body=f"""
            <iframe title="Loan management" style="border:0;width:95vw;height:95vh" src="{BASE}workspace.html"></iframe>
        """)

    page.route("**/*",handle)
    page.goto(WEB+"/")
    if flutter:
        page.locator("flt-semantics-placeholder").evaluate("el=>el.click()")
        page.get_by_role("button",name="Loan management",exact=False).first.click()
    frame = page.frame_locator('iframe[title="Loan management"]')
    frame.get_by_role("heading",name="Company dashboard",exact=True).wait_for()
    assert frame.locator("aside").is_hidden()
    def go(page_key):
        page.locator("iframe").evaluate("""(f,k)=>{
            f.dataset.destination=k;f.dispatchEvent(new Event('batlokoa-navigate'))
        }""",page_key)
    if flutter:
        page.get_by_text("Branches",exact=True).first.click()
    else:
        go("admin-branches")
    frame.get_by_role("heading",name="Branches",exact=True).wait_for()
    frame.get_by_text("North office",exact=True).wait_for()
    go("loans")
    frame.get_by_role("button",name="Open",exact=True).click()
    assert not frame.get_by_text("Record repayment",exact=True).count()
    frame.get_by_role("button",name="Close",exact=True).click()
    go("clients")
    frame.get_by_role("button",name="Open",exact=True).click()
    assert not frame.get_by_text("KYC review",exact=True).count()
    assert len(page.context.pages)==1 and page.url==WEB+"/"
    assert not errors and not logins, (errors,logins)
    assert reads.count("dashboard-overview") == (1 if flutter else 2)
    assert reads.count("branch-overview") == reads.count("portfolio-overview") == 1
    assert not set(reads).intersection({"access","portfolio","staff-coverage","branch-directory","admin-roles"})
    if flutter:
        page.reload()
        frame.get_by_role("heading",name="Company dashboard",exact=True).wait_for()
        page.locator("flt-semantics-placeholder").evaluate("el=>el.click()")
    else:
        go("dashboard")
    receipt = frame.locator("#receipt")
    receipt.get_by_text("Gateway 200").wait_for()
    before = receipt.inner_text()
    with page.expect_response(lambda r: r.url.endswith("/dashboard-overview")) as refreshed:
        if flutter:
            page.get_by_text("Loans",exact=True).first.click()
        else:
            page.locator("iframe").evaluate("f=>f.dispatchEvent(new Event('batlokoa-refresh'))")
    ref = refreshed.value.headers["x-batlokoa-request"]
    assert len(ref)==16 and ref not in before
    receipt.get_by_text(ref).wait_for()
    for section,endpoint in [("loans","portfolio"),("admin-branches","branch"),
                             ("admin-staff","staff"),("admin-roles","role")]:
        go(section)
        receipt.get_by_text("Gateway 200").wait_for()
        with page.expect_response(lambda r: r.url.endswith("/"+endpoint+"-overview")) as response:
            frame.locator("#reload").click()
        receipt.get_by_text(response.value.headers["x-batlokoa-request"]).wait_for()
    assert not errors and not logins, (errors,logins)
    if flutter:
        page.get_by_text("Home",exact=True).first.click()
        page.locator("iframe").wait_for(state="detached")
    else:
        c.role="LOAN_OFFICER"
        page.reload()
        frame.get_by_role("heading",name="Company dashboard",exact=True).wait_for()
        assert "admin-staff" not in page.locator("iframe").get_attribute("data-pages")
        go("admin-staff")
        assert page.locator("iframe").get_attribute("data-selected")=="dashboard"
        page.context.clear_cookies()
        frame.get_by_text("Sign in again through Staff home",exact=True).wait_for()
        assert page.locator("iframe").get_attribute("data-pages")==""
        def unverified(token):
            raise StaffIdentityUnverified()
        c.app.state.staff_login_config.verifier.verify = unverified
        page.context.add_cookies([dict(name=CSRF_COOKIE,value=c.csrf,url=WEB,secure=True)])
        page.reload()
        frame.get_by_text("Staff verification required",exact=True).wait_for()
        assert not page.locator("iframe").get_attribute("data-pages")
    print("PASS",width,"single staff session and embedded lending", "Flutter" if flutter else "gateway")
    page.close()
    c.client.close()
    c.app.state.staff_login_config.client.close()


def run():
    c=setup_desk()
    prepare_journey(c)
    path="company-clients/"+c.person["id"]+"/kyc-review"
    review=dict(**c.scope,id=c.person["id"],revision="test",eligible=True,status="not_started")
    c.handlers["GET",path]=review
    c.handlers["PATCH",path]=dict(review,status="verified",eligible=False,revision="saved",
        identity_verified=True,address_verified=True,phone_verified=True,reviewed_at="2026-12-01T10:00:00")
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"),headless=True)
        if os.getenv("CHECK_FLUTTER_STAFF") == "1":
            check_panel(browser,1366,flutter=True)
        for width in (375,1366):
            check_panel(browser,width)
            c.loan["status"]="active"
            page=browser.new_page(viewport=dict(width=width,height=850))
            page.set_default_timeout(4000)
            errors=[]
            page.on("pageerror",lambda error: errors.append(str(error)))
            page.context.add_cookies([dict(name=CSRF_COOKIE,value=c.csrf,url=WEB,secure=True)])
            def handle(route):
                req=route.request
                if not req.url.startswith(WEB+BASE):
                    return route.abort()
                response=c.client.request(req.method,req.url,content=req.post_data_buffer,
                    headers={k:v for k,v in req.all_headers().items() if k in
                        ("x-csrf-token","origin","x-account-reference","sec-fetch-site","content-type")})
                route.fulfill(status=response.status_code,headers=dict(response.headers),body=response.content)
            page.route("**/*",handle)

            def click(title):
                page.get_by_role("button",name=title,exact=True).click()
            check_portfolio(page,c,click)
            check_administration(page,c,click)
            click("Arrears")
            click("Open")
            page.get_by_text("Current repayment schedule").wait_for()
            assert page.locator("article tbody tr").count()==1
            click("Close")
            click("Clients")
            page.get_by_text("Synthetic Client").wait_for()
            click("Open")
            click("Close")
            click("Register client")
            for k,v in dict(national_id="000000000019",first_name="Demo",last_name="Applicant",
                            date_of_birth="1991-01-01",phone="50000018",district="Maseru",physical_address="Sample road",
                            monthly_income="7500",existing_loan_total="0").items():
                page.locator(f'[name={k}]').fill(v)
            for k in ("branch_id","gender","employment_status"):
                page.locator(f'[name={k}]').select_option(index=1)
            for k in ("consent_to_share_profile","consent_to_credit_checks","acknowledged"):
                page.locator(f'[name={k}]').check()
            click("Review")
            click("Confirm · Register client")
            click("Client documents")
            click("Upload confidential file")
            page.locator('[name=choice]').select_option("payslip")
            page.locator('[name=file]').set_input_files(dict(name="sample.pdf",mimeType="application/pdf",buffer=b"%PDF-1.4"))
            page.locator('[name=acknowledged]').check()
            click("Review")
            click("Confirm · Upload document")
            page.get_by_text("FILE-1").wait_for()
            click("Close")
            click("Open")
            c.handlers["GET",path]=review
            assert not page.get_by_text("Issue activation code",exact=True).count()
            click("KYC review")
            click("Record verification")
            page.locator('[name=evidence]').fill("CASE-1234")
            for name in ("identity_verified","address_verified","phone_verified","screening_clear"):
                page.locator(f'[name={name}]').check()
            click("Review")
            if width==1366:
                c.handlers["GET",path]=c.handlers["PATCH",path]
            click("Confirm · Verify KYC")
            page.get_by_text("KYC saved" if width==1366 else "KYC save unconfirmed",exact=True).wait_for()
            assert page.get_by_text("Issue activation code",exact=True).count()==int(width==1366)
            assert [method for method,url,_ in c.seen if url==path][-3:]==["GET","PATCH","GET"]
            assert any(method=="PATCH" and url==path and data["evidence"]=="CASE-1234"
                       for method,url,data in c.seen)
            click("Close")
            click("Open")
            click("New application")
            page.locator('[name=product]').select_option(index=1)
            page.locator('[name=amount]').fill("150.00")
            page.locator('[name=note]').fill("School fees")
            page.locator('[name=dates]').fill("2090-03-31")
            click("Review")
            click("Confirm · Create draft")
            page.get_by_text("LoanHub response").wait_for()
            click("Close")
            click("Applications")
            page.get_by_role('cell',name='ORG-1').wait_for()
            click("Open")
            click("Affordability and credit score")
            click("Assess affordability")
            page.locator('[name=policy_id]').select_option(index=1)
            for k,v in dict(verified_income="7500",household_expenses="2000",existing_debt_installments="0",evidence="CASE-1").items():
                page.locator(f'[name={k}]').fill(v)
            page.locator('[name=acknowledged]').check()
            click("Review")
            click("Confirm · Assess and score")
            page.get_by_text("DEC-TEST").wait_for()
            click("Close")
            click("Open")
            click("Submit for review")
            click("Review")
            click("Confirm · Submit for review")
            page.locator("article").get_by_text("Submitted",exact=True).wait_for()
            click("Close")
            c.loan["status"]="approved"
            click("Loan portfolio")
            click("Open")
            click("Generate loan agreement")
            page.locator('[name=acknowledged]').check()
            click("Review")
            click("Confirm · Generate loan agreement")
            with page.expect_download() as result:
                click("Download agreement PDF")
            assert result.value.suggested_filename.endswith(".pdf")
            click("Close")
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            assert not errors, errors
            print("PASS",width,"dashboard, portfolio, filters, export, registration, documents, KYC, draft, score, submission and agreement PDF")
            page.close()
        browser.close()


if __name__ == "__main__":
    run()
