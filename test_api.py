import requests
import json

url = "http://localhost:8000/api/v1/routes/optimize/"
data = {
    "start_location": "Big Cabin, OK",
    "finish_location": "Dallas, TX"
}
headers = {"Content-Type": "application/json"}

response = requests.post(url, json=data, headers=headers)
print(f"Status: {response.status_code}")
print(f"Response text: {response.text}")
if response.text:
    try:
        print(f"Response JSON: {json.dumps(response.json(), indent=2)}")
    except:
        pass
