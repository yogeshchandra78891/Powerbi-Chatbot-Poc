# Power BI AI Chatbot

This project contains a Power BI custom visual and a FastAPI backend. The visual sends questions and explicitly assigned filter-context measures to the backend. Gemini and Power BI credentials stay on the backend.

## Local setup

1. Copy `backend/.env.example` to `backend/.env` and set `APP_MODE=live`.
2. Put your Gemini API key in `GEMINI_API_KEY`. Also configure the Gemini model, Entra tenant/client IDs, and the permitted Power BI dataset ID.
3. Run the approved device-code bootstrap once to populate the local, gitignored MSAL cache:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python scripts\bootstrap_powerbi_auth.py
```

4. Start the backend:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Check `http://localhost:8000/health` and open `http://localhost:8000/docs` for the local API contract.

## Power BI setup

Set the visual's Backend API URL to `http://localhost:8000` and Semantic model alias to `sales`. Add explicit filter-context measures to **Filter Context**, for example:

```dax
Chatbot Payment Context =
IF(ISFILTERED('Sales'[Payment Method]),
   CONCATENATEX(FILTERS('Sales'[Payment Method]), 'Sales'[Payment Method], " | "),
   "__ALL__")
```

Use `Chatbot Context: <filter_key>` as the measure name, or use a name such as `Chatbot Category Context` for the `category` key. Filter keys are derived from visible text column names in the published model. When two tables share a column name, use the table-qualified key, such as `warehouse__city`. The original `Chatbot Payment Context` measure still maps to `payment_method`. An absent context measure leaves that report selection unknown.

### Test the visual from Power BI Desktop

Package the visual on the same computer where you run the backend. The build creates a local pairing key for this installation and includes it in the package. Keep that package local. The live development backend reads the matching key at startup. If you previously set `LOCAL_VISUAL_TOKEN` manually, open a fresh PowerShell session before starting the backend.

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Import visual version 1.0.7.0 or later and keep its Backend API URL set to `http://localhost:8000`. The visual connects and restores the conversation automatically. Click a message and use **Ctrl+A** then **Ctrl+C** to copy it, or drag to select part of the message. Use **Ctrl+V** in the question box to paste. The local backend holds up to 40 messages in memory for one hour after the last answer. **Clear** removes the chat from memory, and restarting the backend clears all local chats.

## Package the visual

```powershell
cd frontend\Chatbot
npm.cmd run package
```

If the API version check crashes in `WebPackWrap.configureAPIVersion`, run `npm.cmd list powerbi-visuals-api` and confirm the installed version matches `apiVersion` in `pbiviz.json`. Then run `npm.cmd run package -- --skip-api --no-stats`. This command verified the build on Windows with the existing Power BI Visuals API 5.11.1.

## Modes and limitations

`APP_MODE=mock` works without external credentials and supports the documented total-record and UPI scenarios. `APP_MODE=live` asks Gemini only for a structured analysis plan, validates it against server-side metadata, builds DAX deterministically, and executes it through Power BI REST API. It never executes raw Gemini DAX or silently falls back to mock data.

In live mode the backend reads visible tables, columns and their types, measures, and relationships from the published model selected by `POWERBI_DATASET_ID`. The metadata uses the Power BI `executeDaxQueries` endpoint and is cached for five minutes. Live requests need permission to read model metadata, and schema discovery errors stop the query. The checked-in `sales.json` fixture is used in mock mode.

Live questions support exact matches, lists of alternatives, exclusions, case-insensitive text filters, and numeric comparisons and inclusive ranges. Date questions support explicit days and ranges, relative periods, and trends by day, week, month, quarter, or year. `APP_TIMEZONE` defaults to `Asia/Kolkata`. Weeks start on Monday, quarters follow the calendar, “last N days” includes today, and “last N months” uses completed months. A recurring day-of-month filter across multiple months is outside the supported date operations.

The backend validates each question condition against the published column type and the model relationships that reach the query table. Power BI applies the question conditions together with the report filters sent by the visual. The `applied_filters` response field reports exact text selections. Other conditions are applied in the DAX.

The chatbot can group by up to three fields, rank by record or distinct counts, compare dimension values or two date ranges, and calculate shares and ratios. Comparisons report changes from the first value or period. A share uses the active report filters on both sides, with the question conditions applied to the numerator. A ratio applies the combined filters to both metrics. Grouped results and trends are capped by `MAX_RESULT_ROWS`.

Individual record listing is opt-in for local demo data and bound to the dataset in `RECORD_LIST_DATASET_ID`. Set `RECORD_LIST_TABLE=*` and `RECORD_LIST_COLUMNS=*` to list any visible column in that model. You can also specify a table and a comma-separated list of column names. Record listings require local pairing and at least one supported filter from the question or report. They return at most 25 distinct results. The result rows stay out of Gemini.

Set `DISTINCT_VALUES_DATASET_ID` and `DISTINCT_VALUES_COLUMNS={"*":["*"]}` to list unique values from any visible column, including requests such as “What products did customers with Verma in their names purchase?” Named tables can specify their own columns, for example `{"Sales":["Product","Sales Representative"]}`. The operation honors supplied report filters and returns at most 25 values. Configure `POWERBI_DATASET_ID`, `MODEL_ALIAS`, and the listing permissions when pointing a backend instance at another semantic model.

The paired local visual supports follow-ups like “And for Mumbai?” within its restored conversation. The planner gets the latest validated plan and up to six recent messages with assistant answers reduced to status text. The transcript displayed by the visual is kept locally in memory. Clearing the chat or restarting the backend clears the follow-up context.

The MSAL token cache is local and gitignored. Keep it within your local user profile.
