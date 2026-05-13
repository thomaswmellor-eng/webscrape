import requests
import pandas as pd
from bs4 import BeautifulSoup
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
from pathlib import Path
import re
import time


# =========================
# CONFIGURATION
# =========================

BASE_DIR = Path(__file__).resolve().parent.parent

INPUT_FILE = BASE_DIR / "input" / "liens_cabinets.csv"
OUTPUT_CSV = BASE_DIR / "output" / "homepage_analysis.csv"
OUTPUT_XLSX = BASE_DIR / "output" / "homepage_analysis.xlsx"

MAX_WORKERS = 5
REQUEST_TIMEOUT = 25

HEADERS = {
    "User-Agent": "test/1.0 - research - contact: test@gmail.com",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
    "Connection": "keep-alive",
}

STOPWORDS_FR = set("""
le la les un une des du de d au aux en et ou mais donc or ni car
je tu il elle nous vous ils elles ce ces cet cette se sa son ses
sur sous dans par pour avec sans plus moins très etre être avoir fait
font faire comme qui que quoi dont où ne pas est sont a à
vos votre nos notre leurs leur afin ainsi
""".split())

STOPWORDS_EN = set("""
the a an and or but of in on for with without to from by is are was were
this that these those it its they them we you he she as at be have has
our your their into about more
""".split())

STOPWORDS = STOPWORDS_FR | STOPWORDS_EN

CTA_KEYWORDS = [
    "contact", "contacter", "nous contacter",
    "échanger", "echanger", "échange", "parler",
    "expert", "rendez-vous", "rdv",
    "télécharger", "telecharger", "download",
    "s'inscrire", "inscription", "newsletter",
    "webinar", "webinaire",
    "livre blanc", "white paper",
    "découvrir", "decouvrir", "en savoir plus",
    "demander", "audit", "diagnostic",
    "prendre contact", "book a call", "get in touch"
]

LEXIQUES = {
    "transformation": [
        "transformation", "transformer", "changement", "change",
        "transition", "évolution", "evolution", "digitalisation",
        "mutation", "change management"
    ],
    "performance": [
        "performance", "efficacité", "efficacite", "optimisation",
        "excellence", "productivité", "productivite", "résultat",
        "resultat", "impact", "efficiency"
    ],
    "strategie": [
        "stratégie", "strategie", "strategy", "vision", "trajectoire",
        "roadmap", "feuille de route", "priorités", "priorites"
    ],
    "management": [
        "management", "manager", "leadership", "gouvernance",
        "organisation", "équipe", "equipe", "collaborateurs",
        "people", "culture"
    ],
    "projet": [
        "projet", "projets", "project", "projects", "pmo",
        "pilotage", "risque", "risques", "planning", "délais",
        "delais", "portefeuille", "delivery"
    ],
    "preuve": [
        "client", "clients", "référence", "reference", "references",
        "cas client", "case study", "résultat", "resultat",
        "impact", "chiffre", "témoignage", "temoignage",
        "trusted", "success story"
    ]
}


# =========================
# UTILITY FUNCTIONS
# =========================

def clean_text(text):
    return re.sub(r"\s+", " ", text or "").strip()


def normalize_url(url):
    url = str(url).strip()
    if not url:
        return ""
    if not url.startswith("http://") and not url.startswith("https://"):
        url = "https://" + url
    return url


def normalize_domain(url):
    try:
        parsed = urlparse(url)
        domain = parsed.netloc.lower()
        if domain.startswith("www."):
            domain = domain[4:]
        return domain
    except Exception:
        return ""


def guess_name_from_domain(url):
    domain = normalize_domain(url)
    if not domain:
        return ""
    name = domain.split(".")[0]
    name = name.replace("-", " ").replace("_", " ")
    return name.title()


def get_base_url(url):
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}"


def tokenize(text):
    text = str(text).lower()
    text = re.sub(r"[^a-zàâçéèêëîïôûùüÿñæœ -]", " ", text)
    words = [w.strip() for w in text.split() if len(w.strip()) > 2]
    words = [w for w in words if w not in STOPWORDS]
    return words


def get_ngrams(words, n=2):
    return [" ".join(words[i:i+n]) for i in range(len(words)-n+1)]


def top_items(items, limit=20):
    counter = Counter(items)
    return " | ".join([f"{word}:{count}" for word, count in counter.most_common(limit)])


def score_lexique(text, keywords):
    text_lower = str(text).lower()
    score = 0
    for keyword in keywords:
        score += text_lower.count(keyword.lower())
    return score


# =========================
# ROBOTS.TXT
# =========================

def check_robots_permission(url):
    try:
        base_url = get_base_url(url)
        robots_url = base_url + "/robots.txt"
        rp = RobotFileParser()
        rp.set_url(robots_url)
        rp.read()
        allowed = rp.can_fetch(HEADERS["User-Agent"], url)
        if allowed:
            return True, robots_url, "autorise_par_robots"
        return False, robots_url, "bloque_par_robots"
    except Exception as e:
        return True, "", f"robots_inaccessible_ou_erreur: {e}"


# =========================
# FETCH HOMEPAGE
# =========================

def fetch_homepage(url):
    session = requests.Session()
    session.headers.update(HEADERS)

    allowed, robots_url, robots_reason = check_robots_permission(url)

    if not allowed:
        return None, {
            "status_code": "",
            "url_finale": "",
            "robots_url": robots_url,
            "mode_collecte": "bloque_robots",
            "erreur": robots_reason
        }

    try:
        response = session.get(url, timeout=REQUEST_TIMEOUT, allow_redirects=True)

        content_type = response.headers.get("Content-Type", "")
        status_code = response.status_code
        url_finale = response.url

        if status_code == 403:
            return None, {
                "status_code": status_code,
                "url_finale": url_finale,
                "robots_url": robots_url,
                "mode_collecte": "bloque_serveur",
                "erreur": "403_forbidden"
            }

        if status_code == 429:
            return None, {
                "status_code": status_code,
                "url_finale": url_finale,
                "robots_url": robots_url,
                "mode_collecte": "bloque_serveur",
                "erreur": "429_trop_de_requetes"
            }

        if status_code >= 500:
            return None, {
                "status_code": status_code,
                "url_finale": url_finale,
                "robots_url": robots_url,
                "mode_collecte": "erreur_serveur",
                "erreur": f"erreur_serveur_{status_code}"
            }

        if "text/html" not in content_type.lower():
            return None, {
                "status_code": status_code,
                "url_finale": url_finale,
                "robots_url": robots_url,
                "mode_collecte": "contenu_non_html",
                "erreur": content_type
            }

        response.raise_for_status()

        return response.text, {
            "status_code": status_code,
            "url_finale": url_finale,
            "robots_url": robots_url,
            "mode_collecte": "automatique_homepage",
            "erreur": ""
        }

    except requests.exceptions.Timeout:
        return None, {
            "status_code": "",
            "url_finale": "",
            "robots_url": robots_url,
            "mode_collecte": "timeout",
            "erreur": "timeout"
        }

    except Exception as e:
        return None, {
            "status_code": "",
            "url_finale": "",
            "robots_url": robots_url,
            "mode_collecte": "erreur_requete",
            "erreur": str(e)
        }


# =========================
# EXTRACTION HOMEPAGE
# =========================

def detect_social_links(links):
    linkedin = []
    other_socials = []
    for link in links:
        l = link.lower()
        if "linkedin.com" in l:
            linkedin.append(link)
        elif any(s in l for s in ["twitter.com", "x.com", "youtube.com", "instagram.com", "facebook.com"]):
            other_socials.append(link)
    return list(set(linkedin)), list(set(other_socials))


def detect_ctas(soup):
    ctas = []
    candidates = soup.find_all(["a", "button"])
    for el in candidates:
        text = clean_text(el.get_text(" ", strip=True))
        if not text:
            continue
        lower = text.lower()
        if any(keyword in lower for keyword in CTA_KEYWORDS):
            ctas.append(text)
    return list(dict.fromkeys(ctas))


def detect_emails(text):
    emails = re.findall(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", text)
    return list(set(emails))


def detect_technologies(html):
    html_lower = html.lower()
    techs = []
    checks = {
        "WordPress": ["wp-content", "wp-includes"],
        "Webflow": ["webflow"],
        "Drupal": ["drupal"],
        "Wix": ["wixstatic", "wix.com"],
        "Squarespace": ["squarespace"],
        "Next.js": ["__next", "next-data"],
        "React": ["react", "react-dom"],
        "Vue.js": ["vue.js", "__vue__"],
        "NuxtJS": ["nuxt", "__nuxt"],
        "HubSpot": ["hubspot", "hs-scripts", "hsforms"],
        "Google Analytics": ["google-analytics.com", "gtag("],
        "Google Tag Manager": ["googletagmanager.com", "gtm.js"],
        "Matomo": ["matomo"],
        "Hotjar": ["hotjar"],
        "Cookiebot": ["cookiebot"],
        "Axeptio": ["axeptio"],
        "Didomi": ["didomi"],
        "Cloudflare": ["cloudflare"]
    }
    for tech, markers in checks.items():
        if any(marker in html_lower for marker in markers):
            techs.append(tech)
    return list(set(techs))


def keyword_presence(text, keywords):
    text_lower = str(text).lower()
    return any(k in text_lower for k in keywords)


def extract_homepage_data(nom_cabinet, url_initiale, html, fetch_info):
    soup = BeautifulSoup(html, "html.parser")

    title = clean_text(soup.title.get_text()) if soup.title else ""

    meta_description = ""
    meta = soup.find("meta", attrs={"name": "description"})
    if meta:
        meta_description = clean_text(meta.get("content", ""))

    h1 = [clean_text(x.get_text(" ", strip=True)) for x in soup.find_all("h1")]
    h2 = [clean_text(x.get_text(" ", strip=True)) for x in soup.find_all("h2")]

    links = []
    for a in soup.find_all("a", href=True):
        href = a.get("href", "")
        if href.startswith("http"):
            links.append(href)

    linkedin_links, other_socials = detect_social_links(links)
    ctas = detect_ctas(soup)
    techs = detect_technologies(html)

    soup_for_text = BeautifulSoup(html, "html.parser")
    for tag in soup_for_text(["script", "style", "noscript"]):
        tag.decompose()

    visible_text = clean_text(soup_for_text.get_text(" ", strip=True))
    words = tokenize(visible_text)
    bigrams = get_ngrams(words, 2)
    emails = detect_emails(visible_text)

    presence_newsletter = keyword_presence(visible_text, ["newsletter", "inscrivez-vous", "subscribe"])
    presence_contact = keyword_presence(visible_text, ["contact", "nous contacter", "get in touch"])
    presence_formulaire = keyword_presence(html, ["<form", "formulaire", "hs-form", "contact-form"])
    presence_insights_blog = keyword_presence(visible_text, ["insights", "blog", "publications", "articles", "ressources"])
    presence_clients_refs = keyword_presence(visible_text, ["clients", "références", "references", "ils nous font confiance", "trusted by"])
    presence_expertise_services = keyword_presence(visible_text, ["expertise", "expertises", "services", "solutions"])

    scores_lexiques = {
        f"score_{name}": score_lexique(visible_text, keywords)
        for name, keywords in LEXIQUES.items()
    }

    return {
        "nom_cabinet": nom_cabinet,
        "url_initiale": url_initiale,
        "url_finale": fetch_info.get("url_finale", ""),
        "domaine": normalize_domain(fetch_info.get("url_finale", url_initiale)),
        "status_code": fetch_info.get("status_code", ""),
        "mode_collecte": fetch_info.get("mode_collecte", ""),
        "robots_url": fetch_info.get("robots_url", ""),
        "erreur": fetch_info.get("erreur", ""),

        "title": title,
        "meta_description": meta_description,
        "h1": " | ".join(h1),
        "h2": " | ".join(h2),

        "longueur_texte_caracteres": len(visible_text),
        "nombre_mots": len(words),
        "top_mots": top_items(words, 25),
        "top_bigrammes": top_items(bigrams, 20),

        "linkedin_detecte": " | ".join(linkedin_links),
        "autres_reseaux_detectes": " | ".join(other_socials),
        "emails_detectes": " | ".join(emails),
        "ctas_detectes": " | ".join(ctas),
        "technologies_detectees": " | ".join(techs),

        "presence_newsletter": presence_newsletter,
        "presence_contact": presence_contact,
        "presence_formulaire": presence_formulaire,
        "presence_insights_blog": presence_insights_blog,
        "presence_clients_references": presence_clients_refs,
        "presence_expertise_services": presence_expertise_services,

        **scores_lexiques,

        "texte_homepage": visible_text
    }


# =========================
# PROCESS ONE SITE
# =========================

def process_site(row):
    url_initiale = normalize_url(row.get("url", ""))
    nom_cabinet = str(row.get("nom_cabinet", "")).strip()

    if not url_initiale:
        return {
            "nom_cabinet": nom_cabinet,
            "url_initiale": "",
            "mode_collecte": "url_vide",
            "erreur": "url_vide"
        }

    if not nom_cabinet:
        nom_cabinet = guess_name_from_domain(url_initiale)

    print(f"Analyse homepage : {nom_cabinet} - {url_initiale}")

    html, fetch_info = fetch_homepage(url_initiale)

    if html is None:
        return {
            "nom_cabinet": nom_cabinet,
            "url_initiale": url_initiale,
            "url_finale": fetch_info.get("url_finale", ""),
            "domaine": normalize_domain(url_initiale),
            "status_code": fetch_info.get("status_code", ""),
            "mode_collecte": fetch_info.get("mode_collecte", ""),
            "robots_url": fetch_info.get("robots_url", ""),
            "erreur": fetch_info.get("erreur", "")
        }

    return extract_homepage_data(nom_cabinet, url_initiale, html, fetch_info)


# =========================
# EXPORT
# =========================

def export_results(df):
    (BASE_DIR / "output").mkdir(exist_ok=True)

    df.to_csv(OUTPUT_CSV, index=False, encoding="utf-8-sig")

    with pd.ExcelWriter(OUTPUT_XLSX, engine="openpyxl") as writer:
        cols_without_text = [c for c in df.columns if c != "texte_homepage"]
        df[cols_without_text].to_excel(writer, sheet_name="Synthese", index=False)

        text_cols = ["nom_cabinet", "url_initiale", "url_finale", "texte_homepage"]
        existing_text_cols = [c for c in text_cols if c in df.columns]
        df[existing_text_cols].to_excel(writer, sheet_name="Textes homepage", index=False)

        if "mode_collecte" in df.columns:
            blocked_df = df[df["mode_collecte"] != "automatique_homepage"]
            blocked_df[cols_without_text].to_excel(writer, sheet_name="Blocages erreurs", index=False)

        tech_rows = []
        for _, row in df.iterrows():
            techs = str(row.get("technologies_detectees", ""))
            if techs.strip():
                for tech in techs.split(" | "):
                    if tech.strip():
                        tech_rows.append({
                            "nom_cabinet": row.get("nom_cabinet", ""),
                            "url_initiale": row.get("url_initiale", ""),
                            "technologie": tech.strip()
                        })
        pd.DataFrame(tech_rows).to_excel(writer, sheet_name="Technologies", index=False)

        cta_rows = []
        for _, row in df.iterrows():
            ctas = str(row.get("ctas_detectes", ""))
            if ctas.strip():
                for cta in ctas.split(" | "):
                    if cta.strip():
                        cta_rows.append({
                            "nom_cabinet": row.get("nom_cabinet", ""),
                            "url_initiale": row.get("url_initiale", ""),
                            "cta": cta.strip()
                        })
        pd.DataFrame(cta_rows).to_excel(writer, sheet_name="CTAs", index=False)

    print(f"Export CSV terminé : {OUTPUT_CSV}")
    print(f"Export Excel terminé : {OUTPUT_XLSX}")


# =========================
# MAIN
# =========================

def main():
    (BASE_DIR / "output").mkdir(exist_ok=True)

    input_df = pd.read_csv(INPUT_FILE).fillna("")
    rows = input_df.to_dict(orient="records")
    results = []

    print(f"{len(rows)} sites à analyser.")
    print(f"Parallélisation : {MAX_WORKERS} workers.")

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        future_to_url = {
            executor.submit(process_site, row): row.get("url", "")
            for row in rows
        }
        for future in as_completed(future_to_url):
            url = future_to_url[future]
            try:
                result = future.result()
                results.append(result)
            except Exception as e:
                results.append({
                    "nom_cabinet": "",
                    "url_initiale": url,
                    "mode_collecte": "erreur_execution",
                    "erreur": str(e)
                })
            time.sleep(0.2)

    df = pd.DataFrame(results)
    if "nom_cabinet" in df.columns:
        df = df.sort_values(by="nom_cabinet")

    export_results(df)


if __name__ == "__main__":
    main()
