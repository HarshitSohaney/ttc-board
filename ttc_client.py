import json

class TTCClient:
    def __init__(self, requests):
        self.requests = requests

        self.east_url = "https://retro.umoiq.com/service/publicJSONFeed?command=predictions&a=ttc&r=501&s=8269"
        self.west_url = "https://retro.umoiq.com/service/publicJSONFeed?command=predictions&a=ttc&r=501&s=3624"

        self.east_bound_predictions = []
        self.west_bound_predictions = []

    def get_preds(self, direction):
        if direction == "W":
            try:
                resp = self.requests.get(self.west_url)
                data = json.loads(resp.text)
                resp.close()
            except Exception as e:
                print("TTC fetch failed:", e)

            self.west_bound_predictions = []
            for pred in data["predictions"]["direction"]["prediction"]:
                self.west_bound_predictions.append({
                    "minutes": pred["minutes"],
                    "seconds": pred["seconds"]
                })

        elif direction == "E":
            try:
                resp = self.requests.get(self.east_url)
                data = json.loads(resp.text)
                resp.close()
            except Exception as e:
                print("TTC fetch failed:", e)

            self.east_bound_predictions = []
            for pred in data["predictions"]["direction"]["prediction"]:
                self.east_bound_predictions.append({
                    "minutes": pred["minutes"],
                    "seconds": pred["seconds"]
                })
