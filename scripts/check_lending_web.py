"""Run from the repository root with python -m scripts.check_lending_web. No live network."""
import os
from playwright.sync_api import sync_playwright
from backend.tests.test_company_lending import prepare_journey, setup_desk, WEB, BASE, CSRF_COOKIE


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
        for width in (375,1366):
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
            page.goto(WEB+BASE+"index.html")
            def click(title):
                page.get_by_role("button",name=title,exact=True).click()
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
            print("PASS",width,"registration, documents, KYC, draft, score, submission and agreement PDF")
            page.close()
        browser.close()


if __name__ == "__main__":
    run()
