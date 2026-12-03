"""Edit sources/keywords here. URLs were chosen as the likely careers/notice pages;
run `python monitor.py --check-sources` to confirm each one loads and yields links."""
SOURCES = [
    {"org": "RBI", "discover": False, "urls": ["https://www.rbi.org.in/pressreleases_rss.xml", "https://www.rbi.org.in/", "https://opportunities.rbi.org.in/Scripts/Vacancies.aspx"]},
    {"org": "SEBI", "discover": False, "urls": ["https://www.sebi.gov.in/sebiweb/about/AboutAction.do?doVacancies=yes",
                              "https://www.sebi.gov.in/sebiweb/about/AboutAction.do?doResults=yes",
                              "https://www.sebi.gov.in/sebiweb/about/AboutAction.do?doInternships=yes",
                              "https://www.sebi.gov.in/"]},
    {"org": "NABARD", "discover": False, "urls": ["https://www.nabard.org/careers-notices1.aspx?cid=693&id=26", "https://www.nabard.org/careers.aspx", "https://www.nabard.org/"]},
    {"org": "IFSCA", "discover": False, "urls": ["https://ifsca.gov.in/Career", "https://ifsca.gov.in/"]},
    {"org": "PFRDA", "discover": False, "urls": ["https://www.pfrda.org.in/"]},
]
# These sites fill their lists with JavaScript, so a plain download is empty. They are opened in a headless browser.
RENDER_HOSTS = ("ifsca.gov.in", "nabard.org", "opportunities.rbi.org.in")
ALLOWED_DOMAINS = ("rbi.org.in", "sebi.gov.in", "nabard.org", "ifsca.gov.in", "pfrda.org.in")
# A link is relevant only if it has recruitment/exam context and is not noise.
RELEVANT = (r"recruit|vacanc|exam|admit card|call letter|hall ticket|interview|appointment of|engagement of|"
            r"post of|grade\s*[abc]\b|assistant manager|young professional|intern(ship)?\b|online test|"
            r"phase[- ]?(i|ii|iii|1|2|3)\b|shortlist|document verification|advertisement")
NOISE = r"auction|treasury|\btenders?\b|\bbids?\b|empanel|\brfp\b|quotation|press release"
TYPE_RULES = [  # first match wins
    ("Admit Card", r"admit card|call letter|hall ticket"),
    ("Interview", r"interview|document verification"),
    ("Result", r"\bresults?\b|shortlist|final selection|merit list"),
    ("Exam Date", r"exam(ination)?\s*(date|schedule|calendar)|schedule of|date of (online )?(exam|test)|reschedul|postpone"),
    ("Notice / Corrigendum", r"corrigendum|addendum|clarification|advance intimation|notice"),
    ("Application", r"apply|application|recruit|vacanc|advertisement|engagement|appointment"),
    ("Exam", r"exam|online test|phase"),
]
VERIFY_SSL = True            # set False only if a gov site has a broken certificate chain
ALERT_ON_FIRST_RUN = False   # False = silently baseline items already on the sites
MAX_ALERTS_PER_RUN = 15
MAX_ENRICH_PER_RUN = 25
ALERT_AFTER_FAILS = 6        # consecutive failed runs (~2h) before a health-alert email

# Strong signals that a link is a specific recruitment document even if its text is vague.
URL_HINT = r"careernotices|careerfiles|careerdetail|/document/career/"
# Pages linked from a configured page that look like career/notice sections are crawled one level deep.
DISCOVER = r"career|recruit|vacanc|opportunit|notices|job"
MAX_DISCOVERED = 8

# Dedicated vacancy-list pages: every link inside a table row on these pages is treated as a notice.
LISTING_PAGES = ("https://ifsca.gov.in/Career", "https://opportunities.rbi.org.in/Scripts/Vacancies.aspx")