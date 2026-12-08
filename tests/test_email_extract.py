from asimo_outreach.email_extract import extract_company_emails, is_role_address, syntax_ok
from asimo_outreach.find_emails import CONTACT_PATHS


HTML = """
<html>
  <head>
    <style>.mail { color: red; } hidden-style@salon.by</style>
    <script>var x = "hidden@salon.by";</script>
  </head>
  <body>
    <p>Напишите нам: Info@Salon.by.</p>
    <a href="mailto:sales@salon.by">отдел продаж</a>
    <p>ivan.petrov@salon.by</p>
    <p>director@salon.by</p>
    <p>hr@salon.by</p>
    <p>noreply@salon.by</p>
    <p>info.minsk@salon.by</p>
    <p>office@bad.test</p>
    <p>info@salon.by</p>
    <p>не адрес: info@@salon.by и info@localhost</p>
  </body>
</html>
"""


def _mx(domain: str) -> bool:
    return domain != "bad.test"


def test_extracts_published_emails_and_drops_noreply_duplicates_and_bad_mx():
    report = extract_company_emails([("https://salon.by/", HTML)], mx_lookup=_mx)
    assert report.emails[0] == "info@salon.by"
    assert "info.minsk@salon.by" in report.emails
    assert "sales@salon.by" in report.emails
    assert "ivan.petrov@salon.by" in report.emails
    assert "director@salon.by" in report.emails
    assert "hr@salon.by" in report.emails
    assert "noreply@salon.by" not in report.emails
    assert "hidden@salon.by" not in report.emails
    assert "hidden-style@salon.by" not in report.emails
    assert "office@bad.test" not in report.emails
    assert report.duplicates >= 1
    assert report.skipped_personal == 1
    assert report.skipped_mx == 1


def test_pages_are_deduped_case_insensitively():
    pages = [
        ("https://salon.by/", "office@salon.by"),
        ("https://salon.by/contacts", "Office@Salon.by и sales@salon.by"),
    ]
    report = extract_company_emails(pages, mx_lookup=lambda domain: True)
    assert report.emails == ["sales@salon.by", "office@salon.by"]
    assert report.duplicates == 1


def test_syntax_rules():
    assert syntax_ok("info@salon.by")
    assert syntax_ok("info@салон.бел")
    assert not syntax_ok("info@localhost")
    assert not syntax_ok("info@@salon.by")
    assert not syntax_ok("info@salon")
    assert not syntax_ok("not-an-email")
    assert not syntax_ok("info+tag@salon.by")
    assert not is_role_address("ivan.petrov@salon.by")
    assert is_role_address("info@salon.by")
    assert is_role_address("sales-ru@salon.by")
    assert not is_role_address("noreply@salon.by")


def test_idn_email_is_kept_when_mx_exists():
    html = "<p>Почта info@салон.бел</p>"
    seen = []

    def mx(domain: str) -> bool:
        seen.append(domain)
        return True

    report = extract_company_emails([("https://салон.бел/", html)], mx_lookup=mx)
    assert report.emails == ["info@салон.бел"]
    assert seen == ["салон.бел"]


def test_contact_paths_are_the_agreed_set():
    assert CONTACT_PATHS == ("/", "/contacts", "/kontakty", "/about")


def test_find_emails_stores_only_checked_role_addresses(tmp_path):
    from asimo_outreach.db import Database
    from asimo_outreach.find_emails import find_company_emails
    from asimo_outreach.net import FetchResult

    db = Database(tmp_path / "outreach.db")
    db.insert_company(
        {
            "dedupe_key": "web:lilia.example.com",
            "name": "Салон красоты Лилия",
            "website": "https://lilia.example.com",
            "city": "Минск",
            "country": "BY",
            "industry": "beauty",
            "source": "test",
            "description": "",
            "oked": "",
            "category": "Салон красоты",
        }
    )

    class Fetcher:
        def get(self, url: str) -> FetchResult:
            if url.rstrip("/").endswith("lilia.example.com"):
                page = HTML.replace("Salon.by", "lilia.example.com").replace("salon.by", "lilia.example.com")
                return FetchResult(url, 200, page, False, None)
            return FetchResult(url, 404, "", False, None)

    stats = find_company_emails(db, fetcher=Fetcher(), mx_lookup=lambda domain: domain != "bad.test")
    stored = db.emails_for_company(1)
    assert stored[0].startswith("director@") or "info@lilia.example.com" in stored
    assert "info@lilia.example.com" in stored
    assert "director@lilia.example.com" in stored
    assert "ivan.petrov@lilia.example.com" in stored
    assert "noreply@lilia.example.com" not in stored
    assert stats.emails == 6
    assert stats.skipped_personal == 1
    db.close()
