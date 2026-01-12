import requests
import json

def get_id():
    url = "https://gamma-api.polymarket.com/events?limit=50&active=true&closed=false"
    try:
        r = requests.get(url)
        data = r.json()
        for event in data:
            for market in event.get('markets', []):
                if market.get('acceptingOrders') and market.get('clobTokenIds'):
                    print(market['clobTokenIds']) # Print raw string, we parse it
                    return
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    get_id()
