# Power BI Chatbot architecture

The chatbot lets someone ask a question inside a Power BI report. The **custom visual** collects the question and the filters it can see. The **FastAPI backend** turns that request into a validated query. The **published Power BI semantic model** runs the query and calculates the answer.

**Gemini helps interpret natural language.** It produces a structured plan, such as “count rows in Sales where the payment method is UPI.” A few clear patterns can be understood by the backend directly. Both paths use the same validation and DAX builder.

## 1. The overall flow

```mermaid
flowchart TD
    A["Report author adds filter-context measures"] --> B["Power BI visual receives its own filter context"]
    B --> C["User sends a question and the visual includes those filters"]
    C --> D["FastAPI checks the request and model alias"]
    D --> E{"Mock or live mode?"}
    E -->|Mock| F["Read the local fixture and return a demo answer"]
    E -->|Live| G["Get a Power BI token and load the model schema"]
    S[("Published Power BI semantic model")] -.->|Tables, columns, measures, relationships| G
    G --> H{"Does the question match a known pattern?"}
    H -->|Yes| I["Build a plan in Python"]
    H -->|No| J["Ask Gemini for a structured plan"]
    I --> K["Validate the plan and combine the filters"]
    J --> K
    K --> L["Build the DAX query"]
    L -->|DAX with filters| P[("Same published Power BI semantic model")]
    P -->|Result rows| M["Format the Power BI result"]
    F --> N["Show the answer in the visual"]
    M --> N
```

A greeting can be answered immediately. If Gemini asks for clarification, a field is invalid, or an active report filter conflicts with the question, the backend stops before running the final analysis query.

## 2. A request from start to finish

Suppose you select **Online** in a Sales Channel slicer and ask **“How many Sales records used UPI?”**

### Power BI gives the visual its filter context

The report author adds a measure such as **Chatbot Sales Channel Context** to the chatbot's **Filter Context** field. If the slicer is set to **Filter** the chatbot in Power BI's **Edit interactions** settings, Power BI evaluates that measure with the Online selection applied. If the interaction is **None**, that slicer selection is outside the chatbot's context. A slicer can still affect a different chart on the same page.

Power BI calls the visual's `update()` method when its data view changes. The visual reads the measure and updates the filter summary. It sends the latest values when you click **Send**.

### The visual sends the question and the slicer values

Here is the request the visual sends to `POST /chat`.

```json
{
  "question": "How many Sales records used UPI?",
  "model_id": "sales",
  "session_id": "pbi-chat-0123456789abcdef0123456789abcdef",
  "filters": {
    "sales_channel": ["Online"]
  }
}
```

`model_id` is the visual's friendly name for the model. The backend checks it against `MODEL_ALIAS` and uses the server's `POWERBI_DATASET_ID` to select the published semantic model.

### The backend gets a plan and combines the filters

For this wording, Gemini can propose the following plan. The slicer value is already available separately in the request.

```json
{
  "disposition": "query",
  "analysis": {
    "operation": "count",
    "table": "Sales",
    "filters": [
      { "key": "payment_method", "operator": "eq", "values": ["UPI"] }
    ]
  }
}
```

The backend checks that the table, operation and filter fields exist and are supported. It maps `sales_channel` to `'Sales'[Sales Channel]` and `payment_method` to `'Sales'[Payment Method]`. It can check a single typed value against the model to handle spelling differences involving spaces or hyphens. If the question and report both filter the same field, the backend uses the values they have in common. If they have none in common, it explains the conflict.

### The DAX builder writes the query

The builder uses `TREATAS` for the two exact selections in this example. Text patterns, exclusions, and numeric comparisons use fixed templates with `KEEPFILTERS` to intersect with the existing selections.

```dax
EVALUATE
CALCULATETABLE(
    ROW("Total Records", COUNTROWS('Sales')),
    TREATAS({"Online"}, 'Sales'[Sales Channel]),
    TREATAS({"UPI"}, 'Sales'[Payment Method])
)
```

The Power BI query endpoint receives the DAX explicitly. It has no access to the open report's slicer selections on its own. A missing context measure means the chatbot received no information about that selection.

### Power BI returns the answer

Power BI evaluates the query against the published model. The backend formats the rows and returns `answer`, `data`, `applied_filters`, `mode`, and a `request_id` for troubleshooting. The visual displays the `answer` text. Rows returned by Power BI go through the backend's formatter and stay outside the Gemini request.

## 3. What the semantic model does

The semantic model is the published Power BI dataset selected by `POWERBI_DATASET_ID` in the backend's `.env`. It defines the fields the chatbot can query and supplies the data Power BI uses to calculate the answer. The backend uses the same model at three points in a live request.

1. **Find the fields.** The backend reads the model's schema through `executeDaxQueries`. The schema describes the visible tables, columns, data types, measures, and relationships. The backend caches it for five minutes and uses it to validate the requested fields and build allowed filter keys. When Gemini helps interpret a question, it receives this schema along with the question and listing rules. [Model discovery code](backend/app/services/metadata_service.py)
2. **Check the filter value.** For an exact text match like `north`, the backend can look up the value in Power BI and use the model's spelling, `North`. It validates text patterns and parses numeric or date literals in the backend. It combines the question's filters with the filters received from the visual. [Request flow code](backend/app/services/chatbot_service.py)
3. **Run the query.** The backend builds DAX from the validated plan and submits it through `executeQueries`. Power BI applies the filters, follows the model's active relationships where they apply, and evaluates any requested measures. It sends the result rows to the backend, which formats them for the visual. [Power BI query code](backend/app/services/powerbi_service.py)

For **“Give me the names of the customer who are from north region,”** the schema tells the backend that `Sales` has a `Customer Name` column to return and a `Region` column to filter. The backend builds a query for distinct customer names where `Region = North`. Power BI returned **13 names** in the live test. Adding `Sales Channel = Online` reduced the result to **4 names** because the query applied both conditions.

For a model change made in Power BI Desktop, such as changing the type of a column, publish the updated model. The backend sees the updated schema on its next cache refresh. In mock mode, the backend reads the local fixture and serves fixed demo answers. [Mock fixture](backend/metadata/sales.json)

## 4. What each important file does

### Power BI visual

These files live under [`frontend/chatbot`](frontend/chatbot).

| File | What it does |
| --- | --- |
| [`src/visual.ts`](frontend/chatbot/src/visual.ts) | Creates the chat UI, receives Power BI updates, tracks the latest filters, and shows selectable chat messages and errors. It also handles **Send**, history restoration, and **Clear**. |
| [`src/filterContext.ts`](frontend/chatbot/src/filterContext.ts) | Reads the context measures from the Power BI data view. It maps names such as `Chatbot Sales Channel Context` to `sales_channel`, splits multiple values on `\|`, and leaves out blanks and `__ALL__`. |
| [`src/api.ts`](frontend/chatbot/src/api.ts) | Calls the backend for health, chat, and history. It sets timeouts and pairs automatically with the localhost backend. |
| [`src/types.ts`](frontend/chatbot/src/types.ts) | Defines the TypeScript shapes for messages and API requests and responses. |
| [`src/settings.ts`](frontend/chatbot/src/settings.ts) | Defines what the report author can configure in the Format pane, including the API URL, model alias, title, welcome message, and filter summary. |
| [`capabilities.json`](frontend/chatbot/capabilities.json) | Declares the **Filter Context** measure field, how Power BI passes its values, and permission to reach the localhost API. |
| [`style/visual.less`](frontend/chatbot/style/visual.less) | Controls how the chat, status, filters, and input look inside the report. |
| [`pbiviz.json`](frontend/chatbot/pbiviz.json) and [`package.json`](frontend/chatbot/package.json) | Define the visual's identity and version, its dependencies, and how it is packaged as an importable `.pbiviz` file. |

### Backend entry points and services

| File | What it does |
| --- | --- |
| [`app/main.py`](backend/app/main.py) | Creates the FastAPI app, registers the routes, and controls which browser origins and local hosts can reach it. |
| [`app/routes/health.py`](backend/app/routes/health.py) | Answers `GET /health` so the visual can detect the backend, its mode, and whether an unlock code is required. This is a check of the local API. |
| [`app/routes/chat.py`](backend/app/routes/chat.py) | Receives chat requests, checks local pairing when enabled, calls the chatbot service, and returns the answer or an error. It also exposes the history and clear endpoints. |
| [`app/config.py`](backend/app/config.py) and [`.env.example`](backend/.env.example) | Define server settings and provide a template for the local `.env`, including the mode, model ID, API credentials, limits, and listing permissions. |
| [`app/schemas.py`](backend/app/schemas.py) | Defines the request and response, the allowed kinds of analysis plans, and the shape of a filter. |
| [`app/services/chatbot_service.py`](backend/app/services/chatbot_service.py) | Coordinates the full request. It chooses mock or live mode, loads metadata, recognizes simple questions, calls Gemini when needed, and passes the validated plan to the builder. |
| [`app/services/gemini_service.py`](backend/app/services/gemini_service.py) | Sends Gemini the question, model schema, and relevant listing policy. It expects a structured plan, greeting, or clarification, and sets a request timeout. |
| [`app/services/metadata_service.py`](backend/app/services/metadata_service.py) | Loads mock metadata or caches the live schema. It preserves existing slicer keys and makes other visible fields available to the question planner through qualified names. |
| [`app/services/auth_service.py`](backend/app/services/auth_service.py) and [`scripts/bootstrap_powerbi_auth.py`](backend/scripts/bootstrap_powerbi_auth.py) | Run the local Microsoft device-code sign-in when requested and reuse the resulting token cache for live Power BI queries. |
| [`app/services/powerbi_service.py`](backend/app/services/powerbi_service.py) | Calls the two Power BI endpoints for schema and analysis, decodes the schema response, and handles query errors. |
| [`app/services/mock_service.py`](backend/app/services/mock_service.py) | Returns the built-in demo answers for mock mode. |
| [`app/services/chat_history.py`](backend/app/services/chat_history.py) | Keeps the visual transcript and last successful validated plan in memory for the local test session. It can restore them after a report-page change. |

### How the backend builds and checks a query

| File | What it does |
| --- | --- |
| [`core/record_intent.py`](backend/app/core/record_intent.py) | Recognizes clear list requests with equality filters. It separates fields to show from fields to filter by. |
| [`core/rank_intent.py`](backend/app/core/rank_intent.py) | Recognizes clear top and bottom ranking requests and finds the grouping and metric columns in the model. |
| [`core/filter_mapper.py`](backend/app/core/filter_mapper.py) | Checks filter keys and values, resolves a model value when there is a single clear match, and merges question filters with report filters. |
| [`core/date_resolver.py`](backend/app/core/date_resolver.py) | Chooses a date column when the meaning is clear and resolves dates in the configured time zone. It converts inclusive end dates to exclusive bounds so the query includes the whole final day. |
| [`core/query_validator.py`](backend/app/core/query_validator.py) | Checks tables, fields, data types, and row limits. It also enforces which fields may be listed in the local demo. |
| [`core/dax_builder.py`](backend/app/core/dax_builder.py) | Turns the validated plan into DAX for the requested operation and adds the final filters. It also builds the lookup query for typed filter values. |
| [`core/result_formatter.py`](backend/app/core/result_formatter.py) | Extracts rows from Power BI and creates the text the visual shows for totals, lists, and rankings. |

The [`backend/tests`](backend/tests) folder covers the API, model discovery, query generation, filters, ranking, local history, and timeout handling. The [README](README.md) has commands for running the backend, adding context measures, and packaging the visual.

## 5. Local access and chat history

The local package build generates a pairing key for this installation. The live development backend reads the same key, and the visual uses it automatically for authenticated requests to localhost. The **Gemini API key** and **Microsoft Entra access token** are used only by the backend for their respective services.

Paired visuals using the same configured model automatically share one in-memory conversation. The history holds up to 40 messages and expires one hour after the last stored answer. **Clear** or a backend restart removes it. For a follow-up like “And for Mumbai?”, Gemini receives the previous validated plan and up to six recent messages. Assistant messages in this context contain query status only. The backend checks the revised plan and applies the visual's current filters. The full answers are kept in the local transcript for display.

This setup is for local development. The backend queries Power BI with the configured developer sign-in. Per-viewer access needs a separate authentication and authorization design before production use.

## 6. What works today and where to extend it

- **Dates and trends** use one validated model date column for each filter or trend. The backend resolves relative periods with `APP_TIMEZONE` and reports the resolved dates. Trends group a count, calculation, or measure by a calendar period. Date filtering uses the date field in the question or detected model field. Date slicers require separate report integration.
- **Question filters** support exact matches, alternatives and exclusions, case-insensitive text patterns, and numeric comparisons and inclusive ranges. Power BI combines the conditions with the report filters. “List sales representatives who have Singh in their names” uses the generic `contains` operator.
- **Grouping and rankings** support counts, distinct counts, and aggregations like sum, average, minimum, and maximum. Groups can use up to three columns. Rankings use one column. The chatbot lists the results and indicates when the configured row limit was reached.
- **Comparisons, shares, and ratios** use validated metrics and fixed DAX templates. Comparisons show changes from the first value or date range. Shares keep the same report context on both sides and add the question filters to the numerator. Ratios apply the combined filters to both metrics.
- **Current demo policy** enables listings for every visible column in the configured model. A record list needs at least one supported filter from the question or report. A distinct-value list returns unique values from one field and applies any supplied filters. Both return at most 25 results. For example, the chatbot can show `Product` values filtered by a contains match on `Customer Name`.
- **Reuse across reports** comes from the published schema and the configurable visual. A backend instance serves one configured model. To use another model, set its dataset ID, model alias, approved listing fields, and the relevant report context measures.

To add another operator, extend the plan in `schemas.py`, update the planner instructions, validate the field and operands in `filter_mapper.py`, and add a fixed DAX template in `dax_builder.py`. Test the operator alongside report filters so it can be reused across compatible fields and dashboards.
