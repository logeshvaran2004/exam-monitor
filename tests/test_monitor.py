import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import monitor as m

HTML = """<a href="/careers/ad1.pdf">Recruitment of Grade A Officers - Notification dated 12 January 2026</a>
<a href="https://evil.com/x">Recruitment fake exam notice</a>
<a href="/t">Treasury Bills auction results</a><a href="/c">Admit Card for Phase I Online Exam</a>"""
class R:
    def __init__(s, t): s.text = t
def fetch(u, retries=1): return R(HTML)

def test_filtering_and_domain_gate():
    l = m.extract_links(HTML, "https://www.rbi.org.in/")
    assert len(l) == 2 and all(m.is_official(u) for u in l)

def test_classify():
    assert m.classify("Admit Card for Phase I Online Exam") == "Admit Card"
    assert m.classify("Recruitment of Officers") == "Application"

def test_dates_not_invented():
    t = "Last date to apply is 25th February 2026. Online exam will be held on 14 March 2026."
    d = m.extract_details("Recruitment", t)
    assert d["deadline"] == "2026-02-25" and d["exam_date"] == "2026-03-14"
    assert m.extract_details("Recruitment", "nothing here")["exam_date"] is None

def test_no_duplicates_and_baseline(tmp_path):
    c = m.connect(str(tmp_path / "t.db")); src = {"org": "RBI", "urls": ["https://www.rbi.org.in/"]}
    m.scan_source(c, src, fetch)
    assert c.execute("SELECT COUNT(*) FROM notifications WHERE alerted=1 AND seeded=1").fetchone()[0] == 2
    c.execute("DELETE FROM notifications WHERE title LIKE 'Admit%'"); c.commit()
    assert m.scan_source(c, src, fetch) == 1
    assert m.scan_source(c, src, fetch) == 0
    assert c.execute("SELECT alerted FROM notifications WHERE title LIKE 'Admit%'").fetchone()[0] == 0
