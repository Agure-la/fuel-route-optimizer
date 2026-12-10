import requests

url = "http://localhost:8000/api/v1/routes/health/"
response = requests.get(url)
print(f"Status: {response.status_code}")
print(f"Response: {response.text}")
