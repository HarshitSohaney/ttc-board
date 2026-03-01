import json

class TTCClient:
    def __init__(self, requests):
        self.requests = requests

        self.url_map = {
            "E": "https://retro.umoiq.com/service/publicJSONFeed?command=predictions&a=ttc&r=501&s=8269",
            "W": "https://retro.umoiq.com/service/publicJSONFeed?command=predictions&a=ttc&r=501&s=3624",
            "N": "https://retro.umoiq.com/service/publicJSONFeed?command=predictions&a=ttc&r=510&s=7582",
            "S": "https://retro.umoiq.com/service/publicJSONFeed?command=predictions&a=ttc&r=510&s=9203",
        }

        self.preds = {"E": [], "W": [], "N": [], "S": []}

    def get_preds(self, direction):
        try:
            resp = self.requests.get(self.url_map[direction])
            data = json.loads(resp.text)
            resp.close()
        except Exception as e:
            print("TTC fetch failed:", e)
            return

        self.preds[direction] = []
        try:
            dir_data = data["predictions"]["direction"]
            if isinstance(dir_data, list):
                dir_data = dir_data[0]
            preds = dir_data["prediction"]
            if isinstance(preds, dict):
                preds = [preds]
            for pred in preds:
                print("[ttc]", direction, type(pred), pred)
                self.preds[direction].append({
                    "minutes": pred["minutes"],
                    "seconds": pred["seconds"]
                })
        except Exception as e:
            print("[ttc] parse failed for", direction, ":", type(e).__name__, e)
