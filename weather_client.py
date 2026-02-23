from os import getenv
import json 

class WeatherClient:    
    def __init__(self, requests):
        self.url = f"https://api.openweathermap.org/data/2.5/weather?lat={getenv('OPENWEATHER_LAT')}&lon={getenv('OPENWEATHER_LON')}&appid={getenv('OPENWEATHER_API_KEY')}&units=metric"
        self.requests = requests
        self.icon = "sun.bmp"
        self.temp_in_deg = None

        self.update_weather()
        
    def update_weather(self):
        try:
            resp = self.requests.get(self.url)
            data = json.loads(resp.text)
            resp.close()
        except Exception as e:
            print("Weather fetch failed:", e)
            return

        self.temp_in_deg = data["main"]["feels_like"]
        self.icon = "sun.bmp"
        json_formatted_str = json.dumps(data)

        print(json_formatted_str)

        for item in data["weather"]:
            print("seeing item", item)

            condition = item["main"]
            if condition == "Clear":
                self.icon = "sun.bmp"

                if data["dt"] > data["sys"]["sunset"]:
                    self.icon = "night.bmp"
            
            arethereclouds = data.get("clouds", {})
            if condition == "Clouds" or arethereclouds != {}:
                clouds = data["clouds"]["all"]

                if clouds > 70:
                    self.icon = "cloudy.bmp"
                elif clouds > 40:
                    self.icon = "partly_cloudy.bmp"
            if condition in ("Rain", "Thunderstorm", "Drizzle"):
                rain = data.get("rain", {}).get("1h", 0)

                if rain >= 0.1:
                    self.icon = "rain_sprite.bmp"
                elif data["clouds"]["all"] > 50:
                    self.icon = "cloudy.bmp"
            if condition == "Snow":
                snow = data.get("snow", {}).get("1h", 0)

                self.icon = "snow_sprite.bmp"
