
import os
import requests
from dotenv import load_dotenv

load_dotenv(override=True)

response = requests.post(
    "https://api.groq.com/openai/v1/chat/completions",
    headers={
        "Authorization": f"Bearer {os.getenv('GROQ_API_KEY')}"
    },
    json={
        "model": os.getenv("GROQ_MODEL"),
        "messages": [
            {"role": "user", "content": "Hello"}
        ]
    },
    timeout=30
)

print("Status Code:", response.status_code)
print("Response:", response.text)