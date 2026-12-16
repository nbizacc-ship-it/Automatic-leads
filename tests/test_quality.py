from app.engine.quality import blocker

def test_blocker():
    assert blocker("support@clerk.com", "clerk.com", "Decision Maker")
    assert blocker("informationrights@companieshouse.gov.uk", "gov.uk", "x")
    assert blocker("accountholderservices@optum.com", "optum.com", "x")
    assert blocker("lauren.johnson@adweek.com", "adweek.com", "Advertising Is a Top Priority for Best Buy’s New CEO")
    assert blocker("x.y@acme.com", "acme.com", "Advertising Is a Top Priority for Best Buy’s New CEO")  # headline title
    assert blocker("careers@acme.com", "acme.com", "Recruiting inbox", "Viktron: AI builders")       # hiring inbox, wrong campaign
    assert blocker("careers@acme.com", "acme.com", "Recruiting inbox", "FindMyFuture: employers") is None
    assert blocker("jane.doe@acme.com", "acme.com", "Partner | New York | Joined 2013") is None
    assert blocker("mac@needmomentum.com", "needmomentum.com", "Founder") is None

if __name__ == "__main__":
    test_blocker(); print("quality pass")
