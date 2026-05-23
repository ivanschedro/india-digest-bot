import feedparser, requests, datetime, re, urllib3, json
from groq import Groq
from deep_translator import GoogleTranslator

import os
BOT_TOKEN  = os.environ.get("BOT_TOKEN", "YOUR_BOT_TOKEN")
CHAT_ID    = os.environ.get("CHAT_ID", "YOUR_CHAT_ID")
GROQ_KEY   = os.environ.get("GROQ_KEY", "YOUR_GROQ_KEY")
MAX_PER_TOPIC = 4

groq_client = Groq(api_key=GROQ_KEY)
translator  = GoogleTranslator(source="en", target="ru")

INDIA_WORDS = ["india", "indian", "modi", "delhi", "new delhi", "jaishankar", "bjp"]
SKIP_WORDS  = ["cricket","ipl","football","tennis","sport","match","tournament","bollywood","film","recipe","weather","horoscope"]

TOPICS = {
    "ВНЕШНЯЯ ПОЛИТИКА": ["foreign policy","diplomatic","diplomacy","bilateral","relations","summit","treaty","agreement","visit","china","pakistan","russia","usa","us ","europe","asean","brics","quad","g20","united nations","nato","sanctions","ambassador","mea","geopolit","indo-pacific","alliance","strategic"],
    "БЕЗОПАСНОСТЬ И ОБОРОНА": ["military","defence","defense","army","navy","air force","missile","nuclear","weapon","terror","attack","intelligence","soldier","troop","combat","strike","ceasefire","drone","border dispute"],
    "ПОЛИТИКА": ["parliament","lok sabha","rajya sabha","election","government","minister","policy","law","court","opposition","party","bill","reform","coalition","chief minister","constitution","protest"],
    "ЭКОНОМИКА": ["trade deal","trade war","tariff","export","import","wto","fdi","foreign investment","supply chain","semiconductor","energy","oil","gas","mineral","imf","world bank","rupee","exchange rate","gdp","inflation","budget"],
}

HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh) Chrome/124.0 Safari/537.36"}
RSS_FEEDS = [
    ("The Hindu",       "https://www.thehindu.com/feeder/default.rss"),
    ("Times of India",  "https://timesofindia.indiatimes.com/rssfeedstopstories.cms"),
    ("Al Jazeera",      "https://www.aljazeera.com/xml/rss/all.xml"),
    ("The Diplomat",    "https://thediplomat.com/feed/"),
    ("BBC India",       "https://feeds.bbci.co.uk/news/world/asia/india/rss.xml"),
    ("Foreign Affairs", "https://www.foreignaffairs.com/rss.xml"),
    ("Foreign Policy",  "https://foreignpolicy.com/feed"),
]

def analyze(title, summary):
    try:
        prompt = f"""You are a political analyst. Given this India news:
Title: {title}
Text: {summary[:300]}
Respond ONLY with valid JSON:
{{"importance": <1-10>, "summary_ru": "<2 sentences in Russian: only what happened and who is involved>"}}
Importance: 8-10=front page, 5-7=significant, 1-4=minor"""
        r = groq_client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=200
        )
        text = re.sub(r"```json|```", "", r.choices[0].message.content.strip())
        data = json.loads(text)
        return int(data.get("importance", 5)), data.get("summary_ru", "")
    except:
        try:
            return 5, translator.translate((title + ". " + summary)[:300])
        except:
            return 5, title

def translate_title(title):
    try:
        return translator.translate(title[:200])
    except:
        return title

def fetch_feed(source, url):
    try:
        r = requests.get(url, headers=HEADERS, timeout=15, verify=False)
        feed = feedparser.parse(r.content)
        print(f"  {source}: {len(feed.entries)} записей")
        return feed
    except Exception as e:
        print(f"  {source}: ошибка — {e}")
        return None

def get_date(entry):
    for attr in ("published_parsed", "updated_parsed"):
        t = getattr(entry, attr, None)
        if t:
            try:
                return datetime.date(t.tm_year, t.tm_mon, t.tm_mday)
            except:
                pass
    return None

def is_relevant(text):
    if not any(w in text for w in INDIA_WORDS):
        return False
    if any(w in text for w in SKIP_WORDS):
        return False
    return True

def classify(text):
    for topic, keywords in TOPICS.items():
        if any(kw in text for kw in keywords):
            return topic
    return None

def normalize(title):
    t = re.sub(r"[^a-z0-9 ]", "", title.lower())
    stop = {"the","a","an","in","of","to","and","for","is","on","at","by","with"}
    return set(w for w in t.split() if w not in stop)

def is_duplicate(title, seen):
    words = normalize(title)
    for s in seen:
        if words and len(words & normalize(s)) / len(words) > 0.6:
            return True
    return False

def fetch_news():
    today = datetime.date.today()
    yesterday = today - datetime.timedelta(days=1)
    result = {t: [] for t in TOPICS}
    seen_links = set()
    seen_titles = {t: [] for t in TOPICS}
    for source, url in RSS_FEEDS:
        feed = fetch_feed(source, url)
        if not feed or not feed.entries:
            continue
        for e in feed.entries:
            title = e.get("title", "").strip()
            link  = e.get("link", "").strip()
            if not title or link in seen_links:
                continue
            summary = re.sub(r"<[^>]+>", "", e.get("summary", e.get("description", ""))).strip()
            text = (title + " " + summary).lower()
            if not is_relevant(text):
                continue
            topic = classify(text)
            if not topic:
                continue
            date = get_date(e)
            if date not in (today, yesterday):
                continue
            if len(result[topic]) >= MAX_PER_TOPIC:
                continue
            if is_duplicate(title, seen_titles[topic]):
                continue
            seen_links.add(link)
            seen_titles[topic].append(title)
            result[topic].append({"title": title, "summary": summary, "link": link, "date": date})
    return result

def build_message(topic, items):
    analyzed = []
    for item in items:
        importance, desc_ru = analyze(item["title"], item["summary"])
        analyzed.append({**item, "importance": importance, "desc_ru": desc_ru})
    analyzed.sort(key=lambda x: -x["importance"])
    top = [a for a in analyzed if a["importance"] >= 3][:3]
    if not top:
        top = analyzed[:2]
    msg = f"<b>{topic}</b>\n"
    for item in top:
        title_ru = translate_title(item["title"])

        msg += f"\n<b>{item['title']}</b>\n\n"
        msg += f"{item['desc_ru']}\n\n"
        msg += f"{item['link']}\n"
    return msg

def send_telegram(text):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    while text:
        chunk = text[:4000]
        if len(text) > 4000:
            cut = max(chunk.rfind("\n\n"), chunk.rfind("\n"))
            if cut > 0:
                chunk = text[:cut]
        text = text[len(chunk):].lstrip()
        r = requests.post(url, data={"chat_id": CHAT_ID, "text": chunk, "parse_mode": "HTML", "disable_web_page_preview": True}, verify=False)
        if r.ok:
            print("Сообщение отправлено!")
        else:
            print(f"Ошибка: {r.text}")

urllib3.disable_warnings()
print("Собираю новости...")
news = fetch_news()
for topic, items in news.items():
    if items:
        send_telegram(build_message(topic, items))
    else:
        print(f"Нет новостей: {topic}")
