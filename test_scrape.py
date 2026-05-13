import sys
import os
sys.path.insert(0, os.path.dirname(__file__))

from scrape import (
    normalize_url,
    normalize_domain,
    tokenize,
    detect_emails,
    extract_homepage_data,
)


# --- normalize_url ---

def test_normalize_url_adds_https_when_no_scheme():
    assert normalize_url("example.com") == "https://example.com"

def test_normalize_url_preserves_https():
    assert normalize_url("https://example.com") == "https://example.com"

def test_normalize_url_preserves_http():
    assert normalize_url("http://example.com") == "http://example.com"

def test_normalize_url_returns_empty_for_blank():
    assert normalize_url("") == ""
    assert normalize_url("   ") == ""


# --- normalize_domain ---

def test_normalize_domain_strips_www():
    assert normalize_domain("https://www.example.com/page") == "example.com"

def test_normalize_domain_lowercases():
    assert normalize_domain("https://EXAMPLE.COM") == "example.com"

def test_normalize_domain_no_www():
    assert normalize_domain("https://example.com") == "example.com"

def test_normalize_domain_empty():
    assert normalize_domain("") == ""


# --- tokenize ---

def test_tokenize_removes_stopwords():
    words = tokenize("le management est important")
    assert "le" not in words
    assert "est" not in words
    assert "management" in words

def test_tokenize_removes_short_words():
    words = tokenize("we do big things")
    assert "we" not in words
    assert "do" not in words
    assert "big" in words
    assert "things" in words

def test_tokenize_lowercases():
    words = tokenize("Transformation DIGITALE")
    assert "transformation" in words
    assert "digitale" in words

def test_tokenize_strips_punctuation():
    words = tokenize("expertise, stratégie!")
    assert "expertise" in words
    assert "stratégie" in words


# --- detect_emails ---

def test_detect_emails_finds_email():
    result = detect_emails("contact us at hello@example.com for info")
    assert "hello@example.com" in result

def test_detect_emails_finds_multiple():
    result = detect_emails("alice@foo.com and bob@bar.org")
    assert "alice@foo.com" in result
    assert "bob@bar.org" in result

def test_detect_emails_deduplicates():
    result = detect_emails("info@ex.com info@ex.com")
    assert result.count("info@ex.com") == 1

def test_detect_emails_returns_empty_when_none():
    assert detect_emails("no email here") == []


# --- extract_homepage_data ---

FIXTURE_HTML = """
<html>
<head>
    <title>Acme Consulting</title>
    <meta name="description" content="We help companies transform.">
</head>
<body>
    <h1>Strategy & Transformation</h1>
    <h2>Our expertise</h2>
    <p>Contact us at info@acme.com or visit our blog for insights.</p>
    <a href="https://www.linkedin.com/company/acme">LinkedIn</a>
    <a href="https://www.facebook.com/acme">Facebook</a>
    <a href="/contact">Nous contacter</a>
    <button>Book a call</button>
    <script>var x = "wp-content";</script>
</body>
</html>
"""

FIXTURE_FETCH_INFO = {
    "url_finale": "https://www.acme.com/",
    "status_code": 200,
    "mode_collecte": "automatique_homepage",
    "robots_url": "https://www.acme.com/robots.txt",
    "erreur": "",
}


def test_extract_returns_required_keys():
    result = extract_homepage_data("Acme", "https://acme.com", FIXTURE_HTML, FIXTURE_FETCH_INFO)
    for key in ["title", "meta_description", "h1", "h2", "texte_homepage",
                "emails_detectes", "linkedin_detecte", "ctas_detectes",
                "technologies_detectees", "nom_cabinet", "url_initiale"]:
        assert key in result, f"missing key: {key}"


def test_extract_reads_title_and_meta():
    result = extract_homepage_data("Acme", "https://acme.com", FIXTURE_HTML, FIXTURE_FETCH_INFO)
    assert result["title"] == "Acme Consulting"
    assert "transform" in result["meta_description"]


def test_extract_detects_headings():
    result = extract_homepage_data("Acme", "https://acme.com", FIXTURE_HTML, FIXTURE_FETCH_INFO)
    assert "Strategy" in result["h1"]
    assert "expertise" in result["h2"]


def test_extract_finds_email_in_text():
    result = extract_homepage_data("Acme", "https://acme.com", FIXTURE_HTML, FIXTURE_FETCH_INFO)
    assert "info@acme.com" in result["emails_detectes"]


def test_extract_detects_linkedin():
    result = extract_homepage_data("Acme", "https://acme.com", FIXTURE_HTML, FIXTURE_FETCH_INFO)
    assert "linkedin.com" in result["linkedin_detecte"]


def test_extract_detects_ctas():
    result = extract_homepage_data("Acme", "https://acme.com", FIXTURE_HTML, FIXTURE_FETCH_INFO)
    ctas = result["ctas_detectes"].lower()
    assert "contacter" in ctas or "book a call" in ctas


def test_extract_detects_technology():
    result = extract_homepage_data("Acme", "https://acme.com", FIXTURE_HTML, FIXTURE_FETCH_INFO)
    assert "WordPress" in result["technologies_detectees"]


def test_extract_presence_flags():
    result = extract_homepage_data("Acme", "https://acme.com", FIXTURE_HTML, FIXTURE_FETCH_INFO)
    assert result["presence_contact"] is True
    assert result["presence_insights_blog"] is True
