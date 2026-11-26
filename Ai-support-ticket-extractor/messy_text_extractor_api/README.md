# Messy Text to JSON Extractor API

A small FastAPI service that turns unstructured support messages into validated JSON using Google's Gemini API.

## Features

- `POST /extract` accepts raw text.
- Uses a system instruction and low temperature (`0.1`).
- Requests JSON matching a Pydantic schema.
- Validates the response locally with Pydantic.
- Retries once when the response fails validation.
- Logs latency and token usage (when returned by the provider).
- Returns a clear HTTP error if configuration, API calls, or validation fail.

## Requirements

- Python 3.10+
- A Gemini API key from [Google AI Studio](https://aistudio.google.com/api-keys)
- API access and quota for the configured model

## Setup (Windows PowerShell)

```powershell
# Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Install dependencies
pip install -r requirements.txt

# Create your local environment file
Copy-Item .env.example .env
```

Open `.env` and replace the placeholder with your key. Do not commit `.env`.

## Run

```powershell
uvicorn app.main:app --reload
```

Open the interactive API docs at `http://127.0.0.1:8000/docs`.

## Example request

```powershell
$body = @{
  raw_text = "Hi support, I'm Hari. I cannot log in to the Premium Portal. It says invalid credentials and I need this fixed urgently."
} | ConvertTo-Json

Invoke-RestMethod `
  -Uri "http://127.0.0.1:8000/extract" `
  -Method Post `
  -ContentType "application/json" `
  -Body $body
```

## Example response

```json
{
  "customer": "Hari",
  "issue": "Unable to log in because the portal reports invalid credentials",
  "priority": "High",
  "product": "Premium Portal"
}
```

The exact wording can vary. The API guarantees the response shape and allowed priority values, not that every extracted fact is correct.

## Other useful endpoints

- `GET /health` checks whether the service is running and whether an API key was loaded.
- `GET /docs` provides Swagger UI for trying the endpoint.

## Logging

The application logs request latency and Gemini token usage when available:
- input tokens (`prompt_token_count`)
- output tokens (`candidates_token_count`)

Counts include both attempts if a validation retry is needed. Avoid logging raw customer text or API keys.

## GitHub safety checklist

```powershell
git status
git check-ignore .env
```

`git check-ignore .env` should print `.env`. Before pushing, inspect staged files:

```powershell
git add .
git status
git diff --cached
```

If an API key was ever committed, remove it from the repository history where appropriate and revoke/rotate the key. Adding `.env` to `.gitignore` does not remove a key already committed.

## Known limitations

- Extraction can still be factually wrong; schema validation checks structure and types, not truth.
- Priority classification is a heuristic defined in the system prompt.
- The service depends on Gemini availability, model access, quota, and network connectivity.
- A 429 may mean rate limiting or exhausted quota; retrying does not fix exhausted quota.
- Token usage metadata may be absent on some failed or blocked responses.
- This is a learning project, not a production-hardened service. Add authentication, request limits, monitoring, tests, and privacy controls before exposing it publicly.
