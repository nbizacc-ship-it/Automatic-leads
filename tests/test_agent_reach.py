import asyncio, os, stat, tempfile
from app.config import settings
from app.engine import discovery

def test_search():
    d = tempfile.mkdtemp(); fake = os.path.join(d, "ar")
    open(fake, "w").write('#!/bin/sh\necho \'{"items":[{"title":"Acme","url":"https://www.acme.io/about?x=1","text":"Mail ann@acme.io or info@acme.io or x@other.com"},{"title":"bad","url":""}]}\'\n')
    os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
    settings.agent_reach_bin = fake
    got = asyncio.run(discovery.search_agent_reach("q", 5))
    assert got == [{"title": "Acme", "url": "https://www.acme.io/about", "domain": "acme.io", "emails": ["ann@acme.io", "info@acme.io"]}], got
    settings.agent_reach_bin = "/nonexistent"
    assert asyncio.run(discovery.search_agent_reach("q", 5)) == []     # missing command: falls through to Bing
    settings.agent_reach_bin = ""
    assert asyncio.run(discovery.search_agent_reach("q", 5)) == []

if __name__ == "__main__":
    test_search(); print("agent reach pass")

def test_own_and_queries():
    assert discovery._own("ann@stanford.edu", "careers.stanford.edu")
    assert discovery._own("ann@acme.io", "acme.io") and discovery._own("a@mail.acme.io", "acme.io")
    assert not discovery._own("ann@gmail.com", "acme.io")
    q = asyncio.run(discovery._search_queries_for_icp("Campus offices. Queries: a b c; d e f"))
    assert q == ["a b c", "d e f"], q
    assert ".edu" not in "".join(discovery.NON_COMPANY_HOSTS)

if __name__ == "__main__":
    test_own_and_queries(); print("own pass")
