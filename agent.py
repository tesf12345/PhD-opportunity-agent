import os
import json
import time
import smtplib
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from duckduckgo_search import DDGS
from google import genai
from google.genai import types

SEEN_FILE = "seen_opportunities.json"

QUERIES = [
    "PhD fellowship climate resilience Africa",
    "doctoral grant watershed management rural development",
    "call for papers cooperatives rural climate",
    "call for papers climate change adaptation Africa",
    "PhD scholarship agriculture rural livelihoods Africa",
    "fellowship natural resource governance common pool resources"
]

RSS_FEEDS = [
    "https://www.opportunitiesforafricans.com/category/fellowships/feed/",
    "https://www.opportunitiesforafricans.com/category/scholarships/phd/feed/"
]

def load_seen():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            return set(json.load(f))
    return set()

def save_seen(seen_set):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(list(seen_set)), f, indent=2)

def fetch_rss_results(seen_urls, seen_in_run):
    rss_items = []
    headers = {"User-Agent": "Mozilla/5.0"}
    for feed_url in RSS_FEEDS:
        try:
            req = urllib.request.Request(feed_url, headers=headers)
            with urllib.request.urlopen(req, timeout=15) as resp:
                xml_data = resp.read()
            root = ET.fromstring(xml_data)
            for item in root.findall(".//item")[:10]:
                title = (item.findtext("title") or "").strip()
                url = (item.findtext("link") or "").strip()
                desc = (item.findtext("description") or "").strip()[:400]
                if url and url not in seen_urls and url not in seen_in_run:
                    seen_in_run.add(url)
                    rss_items.append({"title": title, "url": url, "snippet": desc})
        except Exception as e:
            print(f"RSS warning for {feed_url}: {e}")
    return rss_items

def fetch_web_results(seen_urls):
    seen_in_run = set()
    candidates = fetch_rss_results(seen_urls, seen_in_run)
    print(f"Fetched {len(candidates)} items from RSS feeds.")

    with DDGS() as ddgs:
        for q in QUERIES:
            try:
                results = list(ddgs.text(q, max_results=5))
                for r in results:
                    url = r.get("href", "").strip()
                    if url and url not in seen_urls and url not in seen_in_run:
                        seen_in_run.add(url)
                        candidates.append({
                            "title": r.get("title", ""),
                            "url": url,
                            "snippet": r.get("body", "")
                        })
                time.sleep(3)
            except Exception as e:
                print(f"Search warning for query '{q}': {e}")
    return candidates

def evaluate_batch(client, candidates, today_str):
    if not candidates:
        return []

    prompt = f"""
You are an academic opportunity scout for a PhD candidate and Assistant Professor in Ethiopia (East Africa).
Research focus: Role of cooperatives in sustainable watershed management, climate-resilient rural livelihoods, common-pool resource governance, Social-Ecological Systems, agriculture, and rural finance.
Today's date is {today_str}.

Evaluate the candidate search results below. Find active PhD fellowships, visiting researcher positions, doctoral grants, funded workshops, or international conference Calls for Papers (CFPs).
Exclude anything with an expired deadline relative to {today_str} or strictly restricted to non-African citizens.

Return ONLY a valid JSON array of qualifying objects (return [] if none qualify) with this exact structure:
[
  {{
    "title": "Exact title",
    "type": "Fellowship | Grant | Conference CFP | Summer School",
    "deadline": "YYYY-MM-DD or Rolling or Not specified",
    "funding": "Fully Funded | Partial/Travel Grant | Unfunded/Unknown",
    "url": "Exact URL from candidate",
    "score": 7,
    "summary": "One concise sentence on fit, eligibility for Ethiopian/African PhD researchers, and funding."
  }}
]
Include opportunities scoring 5 to 10 in relevance and eligibility.

CANDIDATES:
{json.dumps(candidates, indent=2)}
"""
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(temperature=0.2),
    )
    text = response.text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0].strip()
    try:
        return json.loads(text)
    except Exception as e:
        print(f"JSON parse warning: {e}")
        return []

def send_email(opportunities, today_str, total_checked):
    sender = os.environ["GMAIL_ADDRESS"]
    password = os.environ["GMAIL_APP_PASSWORD"]

    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"Daily PhD Scout ({len(opportunities)} Matches) - {today_str}"
    msg["From"] = sender
    msg["To"] = sender

    if opportunities:
        lines = [f"<h3>Top PhD Fellowships, Grants & CFPs for {today_str}</h3><ul>"]
        for item in opportunities:
            lines.append(
                f"<li><b>[{item.get('type')}] {item.get('title')}</b> (Score: {item.get('score')}/10)<br>"
                f"<b>Deadline:</b> {item.get('deadline')} | <b>Funding:</b> {item.get('funding')}<br>"
                f"{item.get('summary')}<br>"
                f"<a href='{item.get('url')}'>{item.get('url')}</a></li><br>"
            )
        lines.append("</ul>")
    else:
        lines = [
            f"<h3>Daily PhD Scout Report - {today_str}</h3>",
            f"<p>Your agent ran successfully and scanned <b>{total_checked}</b> new links today, "
            f"but none matched your PhD criteria with an active deadline.</p>"
        ]

    msg.attach(MIMEText("\n".join(lines), "html"))

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(sender, password)
        server.sendmail(sender, sender, msg.as_string())

def main():
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    today_str = date.today().isoformat()
    seen_urls = load_seen()

    candidates = fetch_web_results(seen_urls)
    print(f"Total candidate links fetched: {len(candidates)}")

    matches = evaluate_batch(client, candidates, today_str)
    new_matches = []
    for item in matches:
        url = item.get("url", "").strip()
        if url and url not in seen_urls and item.get("score", 0) >= 5:
            seen_urls.add(url)
            new_matches.append(item)

    save_seen(seen_urls)
    send_email(new_matches, today_str, len(candidates))
    print(f"Email sent with {len(new_matches)} opportunities.")

if __name__ == "__main__":
    main()
