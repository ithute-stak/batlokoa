"""Run from the repository root with python -m scripts.check_lending_web. No live network."""
import os
from playwright.sync_api import sync_playwright
from backend.tests.test_company_lending import setup_desk, WEB, BASE, CSRF_COOKIE


def run():
    c=setup_desk()
    path="company-clients/"+c.person["id"]+"/kyc-review"
    review=dict(**c.scope,id=c.person["id"],revision="test",eligible=True,status="not_started")
    c.handlers["GET",path]=review
    c.handlers["PATCH",path]=dict(review,status="verified",eligible=False)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"),headless=True)
        for width in (375,1366):
            page=browser.new_page(viewport=dict(width=width,height=850))
            page.set_default_timeout(4000)
            errors=[]
            page.on("pageerror",lambda error: errors.append(str(error)))
            page.context.add_cookies([dict(name=CSRF_COOKIE,value=c.csrf,url=WEB,secure=True)])
            def handle(route):
                req=route.request
                if not req.url.startswith(WEB+BASE):
                    return route.abort()
                response=c.client.request(req.method,req.url,content=req.post_data,
                    headers={k:v for k,v in req.all_headers().items() if k in
                        ("x-csrf-token","origin","sec-fetch-site","content-type")})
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
            click("KYC review")
            click("Record verification")
            page.locator('[name=evidence]').fill("CASE-1234")
            for name in ("identity_verified","address_verified","phone_verified","screening_clear"):
                page.locator(f'[name={name}]').check()
            click("Review")
            click("Confirm · Verify KYC")
            page.get_by_text("LoanHub response").wait_for()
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
            click("Submit for review")
            click("Review")
            click("Confirm · Submit for review")
            page.locator("article").get_by_text("Submitted",exact=True).wait_for()
            click("Close")
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            assert not errors, errors
            print("PASS",width,"portfolio, schedule, client search, draft, review submission")
            page.close()
        browser.close()


if __name__ == "__main__":
    run()
