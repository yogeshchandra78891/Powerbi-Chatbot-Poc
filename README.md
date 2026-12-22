# Power BI AI Chatbot

This project contains a Power BI custom visual and a FastAPI backend. Gemini writes DAX and explains the results. Power BI runs the calculations against the published semantic model.

## Local setup

Run this command in PowerShell from the project root.

```powershell
.\start-backend.cmd
```

The command creates the Python 3.12 virtual environment if needed and installs any missing or updated requirements. It shows progress while checking dependencies and Power BI sign-in, then starts Uvicorn on `127.0.0.1:8000`. Keep the terminal open while using the chatbot. Check the backend at `http://localhost:8000/health` or browse the API at `http://localhost:8000/docs`.

On a fresh checkout, the command creates `backend/.env` from the template. Configure the Gemini API key and model, Entra tenant and client IDs, and Power BI dataset ID in that file. Then run the same command again.

The backend reuses your saved Microsoft sign-in when available. If Power BI needs a new sign-in, complete the device-code prompt shown in the terminal. The server starts after sign-in succeeds.

## Power BI setup

Set the visual's Backend API URL to http://localhost:8000 and semantic model alias to the value of MODEL_ALIAS in backend/.env. State any filters in the question. The visual runs independently of report slicers.

### Test the visual from Power BI Desktop

Package the visual on the same computer where you run the backend. The build creates a local pairing key for this installation and includes it in the package. Keep that package local. The live development backend reads the matching key when you run `start-backend.cmd`. If you previously set `LOCAL_VISUAL_TOKEN` manually, open a fresh PowerShell session before starting the backend.

Import visual version 1.0.10.0 or later and keep its Backend API URL set to `http://localhost:8000`. The visual connects and restores the conversation automatically. Click a message and use **Ctrl+A** then **Ctrl+C** to copy it, or drag to select part of the message. Use **Ctrl+V** in the question box to paste. The local backend holds up to 40 messages in memory for one hour after the last answer. **Clear** removes the chat from memory, and restarting the backend clears all local chats.

## Package the visual

```powershell
cd frontend\Chatbot
npm.cmd run package
```

If the API version check crashes in `WebPackWrap.configureAPIVersion`, run `npm.cmd list powerbi-visuals-api` and confirm the installed version matches `apiVersion` in `pbiviz.json`. Then run `npm.cmd run package -- --skip-api --no-stats`. This command verified the build on Windows with the existing Power BI Visuals API 5.11.1.

## How a report question is answered

1. FastAPI sends Gemini the question and any cached model schema. Gemini answers introductions directly. If it needs the published model for a report question, FastAPI loads the tables, columns, measures, and relationships and sends them to Gemini.
2. Gemini writes one DAX query. FastAPI checks that it is a single read-only query, then sends it to Power BI Execute Queries with the Dataset.Read.All scope.
3. Power BI returns the result. FastAPI sends the question and up to MAX_RESULT_ROWS returned rows to Gemini to write a short answer. Tables in the chat and the API's data field show the original Power BI values.

The backend caches the published schema for five minutes. Data access follows the signed-in Power BI account's permissions. The formatting call sends real query-result values to the configured Gemini service.

### Conversation history

Gemini can answer introductions and remember a name the user explicitly shared. For a report follow-up like ?And for Mumbai??, Gemini receives recent report questions and the last successful DAX. Earlier result rows are kept in local display history and stay out of subsequent DAX-generation requests. Clear or a backend restart removes the saved conversation.

See [the application flow](architechture.md) for the files responsible for each step.
