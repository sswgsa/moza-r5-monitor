import json
import os
import requests
from bs4 import BeautifulSoup

QUERY = "moza r5"
MIN_PRICE = 130
MAX_PRICE = 250

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

# Esclude accessori singoli, mod, solo pedaliere o annunci "cerco/scambio"
BLACKLIST_WORDS = [
    "mod", "molla", "freno", "brake", "pedaliera", "pedali", "pedals",
    "sr-p", "srp", "clutch", "frizione", "clamp", "morsetto", "supporto",
    "alimentatore", "power supply", "cavo", "cable", "adattatore", "adapter",
    "cerchio", "formula mod", "12 inch", "scambio", "cerco", "suche", "cherche", "busco"
]

SEEN_FILE = "seen_ads.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Accept-Language": "it-IT,it;q=0.9,en;q=0.8"
}


def load_seen():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            return set(json.load(f))
    return set()


def save_seen(seen_set):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(list(seen_set)), f, indent=2)


def is_valid_listing(title, price):
    title_lower = title.lower()
    if "moza" not in title_lower or "r5" not in title_lower:
        return False
    for bad_word in BLACKLIST_WORDS:
        if bad_word in title_lower:
            return False
    if price is not None and (price < MIN_PRICE or price > MAX_PRICE):
        return False
    return True


def send_telegram(msg):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        print(msg)
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    try:
        requests.post(
            url,
            data={"chat_id": TELEGRAM_CHAT_ID, "text": msg, "disable_web_page_preview": False},
            timeout=10
        )
    except Exception as e:
        print(f"Errore Telegram: {e}")


# 1. SUBITO.IT (Italia)
def check_subito(seen):
    url = f"https://hades.subito.it/v1/search/items?q={QUERY}&lim=30&start=0&ps={MIN_PRICE}&pe={MAX_PRICE}&sort=datedesc"
    r = requests.get(url, headers=HEADERS, timeout=15)
    if r.status_code != 200:
        return
    for item in r.json().get("ads", []):
        ad_id = f"subito_{item.get('urn')}"
        if ad_id in seen:
            continue
        title = item.get("subject", "")
        link = item.get("urls", {}).get("default", "")
        raw_price = next((f["values"][0]["key"] for f in item.get("features", []) if f["uri"] == "/price"), None)
        price = float(raw_price) if raw_price else None
        if is_valid_listing(title, price):
            seen.add(ad_id)
            send_telegram(f"🟠 [SUBITO] {title}\n💰 Prezzo: {price} €\n🔗 {link}")


# 2. WALLAPOP (Italia, Spagna, Portogallo)
def check_wallapop(seen):
    url = f"https://api.wallapop.com/api/v3/general/search?keywords={QUERY}&min_sale_price={MIN_PRICE}&max_sale_price={MAX_PRICE}&order_by=newest&country_code=IT"
    headers = {**HEADERS, "Accept": "application/json", "X-DeviceOS": "0"}
    r = requests.get(url, headers=headers, timeout=15)
    if r.status_code != 200:
        return
    for item in r.json().get("search_objects", []):
        ad_id = f"wallapop_{item.get('id')}"
        if ad_id in seen:
            continue
        title = item.get("title", "")
        price = float(item.get("price", 0))
        link = f"https://it.wallapop.com/item/{item.get('web_slug', '')}"
        if is_valid_listing(title, price):
            seen.add(ad_id)
            send_telegram(f"🟢 [WALLAPOP EU] {title}\n💰 Prezzo: {price} €\n🔗 {link}")


# 3. EBAY UNIONE EUROPEA (Italia, Germania, Francia, Spagna ecc. con spedizione)
def check_ebay_eu(seen):
    # LH_ItemCondition=3000 (Usato) | LH_PrefLoc=3 (Unione Europea) | _sop=10 (Appena inseriti)
    url = (
        f"https://www.ebay.it/sch/i.html?_nkw={QUERY.replace(' ', '+')}"
        f"&_udlo={MIN_PRICE}&_udhi={MAX_PRICE}&LH_ItemCondition=3000&LH_PrefLoc=3&_sop=10"
    )
    r = requests.get(url, headers=HEADERS, timeout=15)
    if r.status_code != 200:
        return
    soup = BeautifulSoup(r.text, "html.parser")
    for li in soup.select("li.s-item"):
        link_tag = li.select_one("a.s-item__link")
        title_tag = li.select_one(".s-item__title")
        price_tag = li.select_one(".s-item__price")
        if not link_tag or not title_tag:
            continue
        title = title_tag.get_text(strip=True)
        if "Shop on eBay" in title:
            continue
        link = link_tag["href"].split("?")[0]
        ad_id = f"ebay_{link}"
        if ad_id in seen:
            continue
        price_str = price_tag.get_text(strip=True) if price_tag else ""
        try:
            clean_p = price_str.replace("EUR", "").replace("€", "").replace(".", "").replace(",", ".").strip().split()[0]
            price = float(clean_p)
        except Exception:
            price = None
        if is_valid_listing(title, price):
            seen.add(ad_id)
            send_telegram(f"🔵 [EBAY EU] {title}\n💰 Prezzo: {price_str}\n🔗 {link}")


# 4. VINTED (Italia, Francia, Spagna, Germania, Paesi Bassi, Belgio, Austria)
def check_vinted(seen):
    session = requests.Session()
    session.headers.update(HEADERS)
    try:
        session.get("https://www.vinted.it", timeout=15)
        api_url = f"https://www.vinted.it/api/v2/catalog/items?search_text={QUERY.replace(' ', '+')}&price_from={MIN_PRICE}&price_to={MAX_PRICE}&currency=EUR&order=newest_first"
        r = session.get(api_url, timeout=15)
        if r.status_code != 200:
            return
        for item in r.json().get("items", []):
            ad_id = f"vinted_{item.get('id')}"
            if ad_id in seen:
                continue
            title = item.get("title", "")
            price = float(item.get("price", 0))
            link = item.get("url", "")
            if is_valid_listing(title, price):
                seen.add(ad_id)
                send_telegram(f"🟣 [VINTED EU] {title}\n💰 Prezzo: {price} €\n🔗 {link}")
    except Exception as e:
        print(f"Errore Vinted: {e}")


if __name__ == "__main__":
    seen_ads = load_seen()
    for checker in (check_subito, check_wallapop, check_ebay_eu, check_vinted):
        try:
            checker(seen_ads)
        except Exception as e:
            print(f"Errore in {checker.__name__}: {e}")
    save_seen(seen_ads)
