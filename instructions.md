# Power BI AI Chatbot — Project Development Context

## 1. Project Objective

Develop an AI-powered chatbot that runs directly inside a Power BI report as a custom visual.

The chatbot should allow users to ask natural-language questions about their Power BI dashboard and receive accurate, data-driven responses based on the underlying semantic model.

Example questions:

- What are the total sales?
- Which brand has the highest sales?
- How many orders were placed using UPI?
- What are the top five products by revenue?
- Compare sales across different cities.
- What is the total revenue for the currently selected category?
- Summarize the performance of the selected product.

The chatbot should respect relevant active report filters and slicer selections.

The solution should be reusable across different Power BI reports rather than being permanently hardcoded to a single dataset.

## 2. Current Development Environment

Operating system: Windows

IDE: Visual Studio Code

Shell: PowerShell

Project root:

`C:\Users\YogeshChandra\PowerBI-Chatbot`

Technology stack:

### Frontend

- TypeScript 5.5.4
- Power BI Custom Visual SDK
- Power BI Visual Tools 7.2.2
- Power BI Visual API 5.11.1
- HTML and DOM APIs
- LESS/CSS
- Node.js 24.15.0
- npm 11.12.1
- D3 7.9.0, already installed but not mandatory for the chatbot

### Backend

- Python 3.12.10
- FastAPI
- Uvicorn
- Google Gemini API using the `google-genai` SDK
- MSAL for Microsoft Entra authentication
- Requests
- Pydantic
- Python-dotenv
- Pytest and HTTPX for testing, if available

### Power BI Environment

- Power BI Desktop
- Power BI Service
- Power BI Free account
- Published semantic models in My workspace
- Power BI REST API

Use `npm.cmd` and `npx.cmd` instead of `npm` and `npx` because Windows PowerShell execution policy restricts the corresponding PowerShell scripts.

## 3. Existing Project Structure

The frontend custom visual project has already been initialized using the official Power BI SDK.

Current structure:

```text
PowerBI-Chatbot/
├── frontend/
│   ├── package.json
│   ├── node_modules/
│   └── Chatbot/
│       ├── assets/
│       │   └── icon.png
│       ├── src/
│       │   ├── visual.ts
│       │   └── settings.ts
│       ├── style/
│       │   └── visual.less
│       ├── capabilities.json
│       ├── pbiviz.json
│       ├── package.json
│       ├── tsconfig.json
│       ├── node_modules/
│       └── dist/
├── backend/
│   └── .venv/
└── powerbi/
```

Inspect the existing files before making changes.

Do not create another Power BI custom visual project.

Modify the existing `frontend/Chatbot` project.

Preserve the existing visual GUID and SDK configuration unless a change is technically necessary.

## 4. Completed Feasibility Tests

The following functionalities have already been practically verified.

### Power BI custom visual

- Power BI Visual Tools installation.
- Custom visual project creation.
- Frontend dependency installation.
- Custom visual packaging.
- Importing a privately developed `.pbiviz` file into Power BI Desktop.
- Rendering the imported visual.
- Assigning Power BI data fields to the visual.
- Power BI calling the custom visual's `update()` method when slicer selections change.

The default custom visual currently displays an update counter. The counter increases when slicer selections change.

Actual extraction of selected slicer values inside TypeScript has not yet been implemented or verified.

### Power BI REST API

The following endpoints have been successfully tested using Microsoft's official REST API testing interface:

```http
GET https://api.powerbi.com/v1.0/myorg/datasets
```

```http
POST https://api.powerbi.com/v1.0/myorg/datasets/{datasetId}/executeQueries
```

All tests were performed successfully using the existing free Power BI account.

### Verified DAX queries

Connection test:

```dax
EVALUATE ROW("ConnectionTest", 1)
```

Result: 1

Total records:

```dax
EVALUATE ROW(
    "Total Records",
    COUNTROWS('Sales')
)
```

Result: 100

Filtered query:

```dax
EVALUATE ROW(
    "UPI Orders",
    CALCULATE(
        COUNTROWS('Sales'),
        'Sales'[Payment Method] = "UPI"
    )
)
```

Result: 24

This confirms that the REST API can execute DAX queries, retrieve actual data and apply filters.

Python-based authentication has not yet been verified.

### Existing packaging warnings

The previous packaging command reported:

- PowerShell 7 executable `pwsh` not found during certificate generation.
- Node.js deprecation warning.
- Optional custom visual feature warnings.

Despite these warnings, the `.pbiviz` package was successfully generated and imported.

Do not unnecessarily reinstall dependencies or PowerShell 7.

## 5. Proposed System Architecture

```text
User
  |
  v
Power BI Report
  |
  v
Custom Chatbot Visual
  |
  | Question
  | Semantic model identifier
  | Relevant filter context
  v
FastAPI Backend
  |
  +--> Semantic Model Metadata
  |
  +--> Gemini API
  |       |
  |       v
  |    Structured Analysis Plan
  |
  +--> Analysis Plan Validation
  |
  +--> DAX Query Builder
  |
  +--> Microsoft Entra Authentication
  |
  +--> Power BI Execute Queries REST API
  |       |
  |       v
  |    Semantic Model
  |
  +--> Result Formatter
  |
  v
Chatbot Response
```

The Power BI semantic model must be the source of truth for numerical calculations.

Gemini should understand the question and determine the required analytical operation.

Gemini must not invent numerical results or perform calculations based on assumed data.

## 6. Architecture Responsibilities

### Frontend responsibilities

- Render the chatbot interface.
- Accept natural-language questions.
- Maintain conversation messages.
- Capture relevant Power BI filter-context data.
- Maintain the configured semantic model identifier.
- Send requests to FastAPI.
- Display backend responses.
- Handle loading and error states.

### Backend responsibilities

- Receive and validate frontend requests.
- Identify the requested semantic model.
- Load semantic model metadata.
- Interpret the question using Gemini.
- Generate a structured analysis plan.
- Validate the analysis plan.
- Construct a safe DAX query.
- Apply relevant filter context.
- Authenticate with Power BI.
- Execute DAX through the REST API.
- Format and return the actual results.

### Power BI responsibilities

- Store the semantic model.
- Maintain table relationships.
- Maintain existing DAX measures.
- Execute analytical calculations.
- Apply explicit filters supplied in DAX.
- Return query results.

## 7. Frontend Development Requirements

Modify the existing custom visual project.

Recommended frontend structure:

```text
frontend/Chatbot/
├── src/
│   ├── visual.ts
│   ├── settings.ts
│   ├── api.ts
│   ├── types.ts
│   ├── filterContext.ts
│   └── components/
│       └── chatInterface.ts
├── style/
│   └── visual.less
├── assets/
│   └── icon.png
├── capabilities.json
├── pbiviz.json
├── package.json
└── tsconfig.json
```

Keep the implementation modular without introducing unnecessary complexity.

Use vanilla TypeScript and DOM APIs initially. Do not introduce React or other frontend frameworks unless there is a compelling technical requirement.

### 7.1 Chatbot interface

Build a professional chatbot interface suitable for embedding in a business intelligence dashboard.

Required components:

- Header containing chatbot title and icon.
- Connection status indicator.
- Scrollable conversation area.
- Initial welcome message.
- User message bubbles.
- Assistant message bubbles.
- Text input or textarea.
- Send button.
- Loading indicator.
- Error messages.
- Clear conversation button.
- Optional suggested questions.
- Active filter summary.

Example:

```text
+------------------------------------+
| Power BI Assistant        Connected|
+------------------------------------+
| Active Filters: UPI, Delhi         |
|                                    |
| Hello! Ask me about your data.     |
|                                    |
|     How many UPI orders are there? |
|                                    |
| Assistant:                         |
| There are 24 UPI orders.           |
|                                    |
+------------------------------------+
| Ask about your data...       Send  |
+------------------------------------+
```

The interface should:

- Adapt to different Power BI visual dimensions.
- Preserve conversation messages when Power BI invokes `update()`.
- Automatically scroll to the latest message.
- Support Enter to send and Shift+Enter for a new line.
- Disable duplicate submissions while a request is running.
- Handle long responses and text wrapping.
- Support keyboard accessibility.
- Display clean, readable error messages.

Avoid rebuilding the entire DOM during every Power BI update.

Use `textContent` or other safe DOM methods for displaying user-generated and AI-generated text. Do not inject untrusted HTML.

### 7.2 Power BI visual lifecycle

Implement the official Power BI `IVisual` interface.

```typescript
export class Visual implements IVisual {

    constructor(options: VisualConstructorOptions) {
        // Initialize the interface.
    }

    public update(options: VisualUpdateOptions): void {
        // Read updated DataView and dimensions.
        // Update filter context.
        // Preserve existing conversation.
    }

    private async sendMessage(): Promise<void> {
        // Send the question to FastAPI.
        // Render the response.
    }

    public destroy(): void {
        // Clean up listeners and outstanding requests.
    }
}
```

The constructor should create the chatbot interface.

The `update()` method should handle:

- Updated DataView.
- Updated visual dimensions.
- Filter-context changes.
- Visual configuration changes.

Do not send an API request automatically on every slicer change.

Send the latest filter context when the user submits a question.

### 7.3 Configuration

Provide configurable visual properties for:

- Backend API URL, subject to declared WebAccess permissions.
- Semantic model alias.
- Chatbot title.
- Welcome message.
- Display active filters.

The semantic model identifier should initially default to `sales`.

Use the existing Power BI formatting model utilities where appropriate.

Do not hardcode production credentials or authentication secrets into the frontend.

### 7.4 Filter-context extraction

Power BI does not automatically expose every slicer selection from the report to a custom visual.

Use explicitly configured context measures for the initial implementation.

Example DAX measure:

```dax
Chatbot Payment Context =
IF(
    ISFILTERED('Sales'[Payment Method]),
    CONCATENATEX(
        FILTERS('Sales'[Payment Method]),
        'Sales'[Payment Method],
        " | "
    ),
    "__ALL__"
)
```

Create a `Filter Context` measure data role in `capabilities.json`.

Configure the appropriate DataView mapping for reading multiple context measures.

The visual should read context measures from:

```typescript
options.dataViews
```

For example, use `dataViews[0].table` if a table mapping is implemented.

Read the metadata associated with each context measure so values can be correctly identified.

Expected frontend context:

```json
{
    "payment_method": ["UPI", "Cash"],
    "brand": ["Brand A"],
    "city": ["Delhi"]
}
```

For the initial POC, support a documented mapping between context measure names and backend filter identifiers.

Support:

- Single selection.
- Multiple selections.
- No direct filter.
- Missing context measures.
- Empty values.

Do not interpret missing context as a verified unfiltered report.

The delimiter-based context measure is acceptable for the synthetic POC. Document its limitations and provide a clear extension path for robust structured encoding.

Support rendering without assigned data fields using the appropriate Power BI SDK capabilities, so the chatbot can also operate in an unfiltered or manually configured mode.

### 7.5 Backend communication

The frontend should communicate with FastAPI using HTTP requests.

Proposed local backend:

```text
http://localhost:8000
```

Endpoints:

```http
GET /health
POST /chat
```

Declare the appropriate `WebAccess` privilege in `capabilities.json`.

Example proposed configuration:

```json
{
    "privileges": [
        {
            "name": "WebAccess",
            "essential": true,
            "parameters": [
                "http://localhost:8000"
            ]
        }
    ]
}
```

Validate the syntax against the installed SDK.

External network access from the visual has not yet been tested. Do not assume localhost access will automatically work.

Implement:

- Configurable endpoint.
- Request timeout.
- Loading state.
- Network error handling.
- Non-success HTTP response handling.
- Response validation.
- Request cancellation when appropriate.

Avoid automatically retrying expensive AI requests.

## 8. API Contract

### Health endpoint

```http
GET /health
```

Response:

```json
{
    "status": "ok",
    "mode": "mock"
}
```

### Chat endpoint

```http
POST /chat
```

Request:

```json
{
    "question": "How many orders were placed using UPI?",
    "model_id": "sales",
    "session_id": "unique-session-id",
    "filters": {
        "payment_method": ["UPI"]
    }
}
```

Support optional bounded conversation history for follow-up questions.

Response:

```json
{
    "success": true,
    "answer": "There are 24 sales records with UPI as the payment method.",
    "data": [
        {
            "UPI Orders": 24
        }
    ],
    "applied_filters": {
        "payment_method": ["UPI"]
    },
    "mode": "live",
    "request_id": "unique-request-id"
}
```

Optionally include generated DAX in development mode only.

Use consistent Pydantic request and response schemas.

Error response:

```json
{
    "success": false,
    "error": {
        "code": "POWERBI_AUTH_ERROR",
        "message": "Unable to authenticate with Power BI."
    }
}
```

Do not expose stack traces, credentials or internal secrets to frontend users.

## 9. Backend Development Requirements

Develop a modular FastAPI backend.

Recommended structure:

```text
backend/
├── app/
│   ├── __init__.py
│   ├── main.py
│   ├── config.py
│   ├── schemas.py
│   ├── routes/
│   │   ├── health.py
│   │   └── chat.py
│   ├── services/
│   │   ├── chatbot_service.py
│   │   ├── gemini_service.py
│   │   ├── metadata_service.py
│   │   ├── powerbi_service.py
│   │   ├── auth_service.py
│   │   └── mock_service.py
│   └── core/
│       ├── dax_builder.py
│       ├── query_validator.py
│       ├── filter_mapper.py
│       └── result_formatter.py
├── metadata/
│   └── sales.json
├── tests/
├── scripts/
│   ├── test_powerbi_connection.py
│   └── test_gemini_connection.py
├── .env.example
├── requirements.txt
└── README.md
```

Use the existing backend virtual environment.

Do not recreate it unnecessarily.

## 10. Mock and Live Execution Modes

The backend must support independent development without requiring immediate access to Microsoft Entra or Gemini.

Implement the following configurable modes:

### Mock mode

- No external API credentials required.
- FastAPI starts immediately.
- Use deterministic synthetic sample results.
- Clearly label all responses as mock data.
- Allow testing the complete frontend-to-backend communication flow.

Example known fixture questions:

- Total Sales records: 100.
- Sales records using UPI: 24.

Do not invent mock answers for arbitrary unsupported questions. Return a clear message indicating the mock scenario is unsupported.

### Live mode

- Load configured semantic model metadata.
- Use Gemini for question interpretation.
- Validate the generated analysis plan.
- Construct DAX.
- Authenticate with Power BI.
- Execute the REST API request.
- Format real query results.

Never silently fall back to mock answers when a live query fails.

## 11. Semantic Model Metadata

The chatbot must understand the semantic model structure before generating analytical queries.

Use Power BI Project (`.pbip`) files as the primary metadata source.

Expected Power BI project structure:

```text
powerbi/
├── Sales.pbip
├── Sales.SemanticModel/
│   └── definition/
│       ├── model.tmdl
│       ├── relationships.tmdl
│       └── tables/
│           ├── Sales.tmdl
│           └── ...
└── Sales.Report/
```

Support the relevant metadata representation if the project uses TMSL `model.bim` instead of TMDL.

Extract metadata such as:

- Table names.
- Column names.
- Data types.
- Existing DAX measures.
- Measure expressions.
- Relationships.
- Business descriptions, when available.

Normalize metadata into a consistent internal JSON representation.

Example:

```json
{
    "model_id": "sales",
    "tables": [
        {
            "name": "Sales",
            "columns": [
                {
                    "name": "Payment Method",
                    "data_type": "string"
                },
                {
                    "name": "Brand",
                    "data_type": "string"
                },
                {
                    "name": "Category",
                    "data_type": "string"
                },
                {
                    "name": "City",
                    "data_type": "string"
                }
            ],
            "measures": []
        }
    ],
    "relationships": [],
    "filter_mappings": {
        "payment_method": {
            "table": "Sales",
            "column": "Payment Method"
        },
        "brand": {
            "table": "Sales",
            "column": "Brand"
        },
        "category": {
            "table": "Sales",
            "column": "Category"
        },
        "city": {
            "table": "Sales",
            "column": "City"
        }
    }
}
```

The initial Sales model contains a table called `Sales` and visible columns including:

- Brand
- Category
- City
- Customer Name
- Discount (%)
- Order Date
- Order ID
- Payment Method
- Sales Channel
- Sales Representative
- Total Cost (USD)
- Unit Cost (USD)

Do not assume unverified column names, data types, revenue measures or business definitions.

Inspect the actual PBIP metadata if available.

If PBIP files are not yet present, create a minimal development metadata fixture using the verified table and column names.

The metadata parser should report unsupported syntax explicitly. Do not claim to implement a complete TMDL parser if only a limited subset is supported.

Cache parsed metadata to avoid reading all files for every request.

Design the metadata service to support multiple semantic models in the future.

## 12. Gemini Integration

Use the official `google-genai` Python SDK.

The Gemini service should receive only the minimum authorized information needed to interpret a question:

- User question.
- Relevant semantic model metadata.
- Available analytical operations.
- Relevant business definitions.
- Authorized filter information, if necessary.
- Structured output schema.

Gemini should return a structured analysis plan, not an unrestricted DAX query.

Example:

User question:

`Which five brands have the highest revenue?`

Example structured plan:

```json
{
    "operation": "top_n",
    "dimension": {
        "table": "Sales",
        "column": "Brand"
    },
    "metric": {
        "type": "measure",
        "name": "Total Revenue"
    },
    "limit": 5,
    "sort_direction": "desc",
    "filters": []
}
```

This example assumes that a verified measure called `Total Revenue` exists. Otherwise, the backend must reject the plan or resolve the correct metric using actual metadata.

Initially support these analytical operations:

- Count.
- Sum.
- Average.
- Minimum.
- Maximum.
- Distinct count.
- Existing measure evaluation.
- Group-by aggregation.
- Top N.
- Bottom N.
- Simple comparisons.

Use structured output with Pydantic validation where supported.

If a question is ambiguous or references unavailable metrics, return a clarification rather than guessing.

Keep the Gemini model name configurable through environment variables.

Do not hardcode a model name without checking availability.

### Gemini data security

For initial development, use only synthetic or explicitly approved test data.

Do not send corporate semantic model metadata, customer information, patient information, confidential filter values or actual query results to an external Gemini service without organizational authorization.

The free Gemini API must not be assumed to satisfy enterprise data governance requirements.

Prefer deterministic backend response formatting to avoid sending actual query results back to Gemini.

## 13. DAX Query Builder

Build a deterministic Python DAX query builder.

The builder should convert validated structured analysis plans into DAX.

Example:

```json
{
    "operation": "count",
    "table": "Sales"
}
```

Generated DAX:

```dax
EVALUATE
ROW(
    "Total Records",
    COUNTROWS('Sales')
)
```

Example with filter context:

```json
{
    "operation": "count",
    "table": "Sales",
    "filters": {
        "payment_method": ["UPI"]
    }
}
```

Generated DAX:

```dax
EVALUATE
CALCULATETABLE(
    ROW(
        "Total Records",
        COUNTROWS('Sales')
    ),
    TREATAS(
        {"UPI"},
        'Sales'[Payment Method]
    )
)
```

Expected result: 24.

Support multiple filter dimensions using validated `TREATAS` expressions or other appropriate DAX constructs.

Prefer existing semantic model measures over recreating business calculations when the relevant measure exists.

### Query validation

Validate every analysis plan before building DAX.

Requirements:

- Only permit configured semantic models.
- Only permit tables present in metadata.
- Only permit known columns and measures.
- Only permit supported operations.
- Enforce maximum Top N limits.
- Enforce query result limits.
- Validate filter types.
- Escape identifiers and string values correctly.
- Reject unsupported instructions.
- Reject raw user-supplied DAX.
- Never execute arbitrary Gemini-generated DAX.

Active report filters must not be silently removed by an AI-generated plan.

If a user question conflicts with an active report filter, return a clarification or a clearly explained empty result.

Document that the REST API does not automatically inherit the report's current filter context.

## 14. Power BI REST API Integration

The backend should call:

```http
POST https://api.powerbi.com/v1.0/myorg/datasets/{datasetId}/executeQueries
```

Headers:

```http
Authorization: Bearer ACCESS_TOKEN
Content-Type: application/json
```

Request body:

```json
{
    "queries": [
        {
            "query": "EVALUATE ROW(\"ConnectionTest\", 1)"
        }
    ],
    "serializerSettings": {
        "includeNulls": true
    }
}
```

Initial semantic model:

```text
Model alias: sales
Dataset name: Sales
Dataset ID: 6c159bc1-4693-4401-bf50-b6a39d361fa1
```

Configure this dataset ID through environment variables or a server-side model registry.

Do not allow the frontend to select arbitrary dataset IDs.

Handle:

- HTTP 400.
- HTTP 401.
- HTTP 403.
- HTTP 404.
- HTTP 429.
- HTTP 500-series errors.
- Connection timeouts.
- Invalid JSON responses.
- Query-level errors inside successful HTTP responses.
- Empty result sets.
- Null values.

Respect documented Power BI Execute Queries API limits.

Do not request the entire semantic model data.

Retrieve only the aggregated information necessary to answer the question.

## 15. Microsoft Entra Authentication

Use MSAL for Python.

Initial authentication approach:

- Delegated user authentication.
- Microsoft Entra public client application.
- Device code flow, if approved and enabled.
- Delegated Power BI permission `Dataset.Read.All`.

Configuration:

```env
POWERBI_TENANT_ID=
POWERBI_CLIENT_ID=
POWERBI_DATASET_ID=6c159bc1-4693-4401-bf50-b6a39d361fa1
POWERBI_SCOPE=https://analysis.windows.net/powerbi/api/Dataset.Read.All
```

Application registration and Python authentication have not yet been verified.

Do not invent tenant IDs, client IDs or access tokens.

Implement an independent authentication test script that can be executed once approved credentials are available.

Implement:

- Access token acquisition.
- Token expiry handling.
- Silent token acquisition where possible.
- Secure token cache handling.
- Authentication error reporting.

Do not start an interactive device-code login during FastAPI startup or on every chat request.

For the development POC, document an explicit local authentication/bootstrap procedure.

The production version must not expose data using a single developer identity for arbitrary report viewers.

Production authentication and per-user authorization require a separate approved design.

## 16. Environment Configuration

Create `.env.example` containing:

```env
APP_ENV=development
APP_MODE=mock
APP_HOST=127.0.0.1
APP_PORT=8000

GEMINI_API_KEY=
GEMINI_MODEL=

POWERBI_TENANT_ID=
POWERBI_CLIENT_ID=
POWERBI_DATASET_ID=6c159bc1-4693-4401-bf50-b6a39d361fa1
POWERBI_SCOPE=https://analysis.windows.net/powerbi/api/Dataset.Read.All

MODEL_ALIAS=sales
METADATA_PATH=./metadata
POWERBI_PROJECT_PATH=../powerbi

REQUEST_TIMEOUT_SECONDS=30
MAX_RESULT_ROWS=100
MAX_TOP_N=20

ENABLE_DEBUG_DAX=false
```

Load environment settings consistently regardless of the working directory where practical.

Mock mode must not require Gemini or Power BI credentials.

Live mode should validate all required configuration values.

Never overwrite an existing `.env` file or commit actual credentials.

Update `.gitignore` to exclude:

- `.env`
- `.venv`
- `node_modules`
- Token caches
- Private certificates
- Python cache files
- Generated build files where appropriate
- Confidential metadata and local Power BI project artifacts

## 17. CORS and External Connectivity

The custom visual runs within Power BI's sandboxed environment.

FastAPI must support the approved local development communication requirements.

Implement configurable CORS settings.

Do not assume the custom visual will have the same origin as a normal localhost web application.

Test and document the actual origin and browser/WebView restrictions when the visual is connected.

If the sandbox uses an opaque or null origin, do not broadly authorize it for sensitive live endpoints without an appropriate security design.

For the initial local mock-mode test:

- Bind FastAPI to localhost.
- Do not expose the backend to external networks.
- Permit only the minimum CORS behavior needed for testing.
- Keep production CORS restrictions configurable.

Do not disable TLS verification, browser security or Power BI security controls.

The local HTTP endpoint may not work inside Power BI because of WebAccess restrictions, mixed-content rules, private-network restrictions or organizational settings.

If this occurs, document the exact issue and propose an approved HTTPS-based solution.

## 18. Testing Requirements

Develop both frontend and backend before full integration testing.

However, include automated backend tests during implementation.

### Backend unit tests

Test:

- Metadata loading.
- Model alias resolution.
- Analysis plan validation.
- DAX query generation.
- Filter mapping.
- String escaping.
- Invalid table rejection.
- Invalid measure rejection.
- Unsupported operation rejection.
- Result formatting.
- Mock-mode responses.

### Backend API tests

Test:

- Health endpoint.
- Chat endpoint.
- Empty question rejection.
- Invalid model rejection.
- Invalid filter rejection.
- Mock success response.
- Live configuration validation.
- Mocked Power BI authentication failure.
- Mocked Power BI query failure.
- Query-level error handling.

### Frontend checks

Ensure:

- TypeScript compiles.
- Lint check succeeds.
- Visual package is generated.
- No unnecessary dependencies are introduced.
- Visual initialization works without assigned fields.
- State is preserved during Power BI updates.

### Manual tests to perform after development

1. Import the newly generated chatbot `.pbiviz`.
2. Verify chatbot UI rendering.
3. Verify input and Send button.
4. Start FastAPI in mock mode.
5. Verify frontend-to-backend connectivity.
6. Ask supported mock questions.
7. Verify loading and error states.
8. Test actual context measures.
9. Verify filter values received by FastAPI.
10. Test Gemini independently.
11. Test Microsoft Entra authentication independently.
12. Execute actual DAX from Python.
13. Enable live mode.
14. Test complete question-to-answer flow.

Do not mark unperformed manual tests as passed.

## 19. Logging and Error Handling

Implement useful development logs containing:

- Request ID.
- API endpoint.
- Model alias.
- Execution mode.
- Analysis operation.
- Query execution duration.
- Request status.
- Error category.

Avoid logging:

- API keys.
- Access tokens.
- Authentication credentials.
- Confidential semantic model contents.
- Raw customer or patient records.
- Sensitive user questions or filter values.

Provide clear frontend error messages for:

- Backend unavailable.
- Invalid question.
- Unsupported analytical request.
- Model not configured.
- Authentication required.
- Power BI query failure.
- Gemini service failure.
- Missing filter context.

## 20. Development Implementation Order

### Phase 1 — Inspect existing files

Review the current project structure, package dependencies and SDK-generated files.

Preserve the working custom visual configuration.

### Phase 2 — Build frontend

Implement:

- Chatbot UI.
- Visual lifecycle handling.
- Chat state.
- API client.
- Filter-context reader.
- Configurable visual settings.
- WebAccess configuration.
- Loading and error states.

### Phase 3 — Build backend foundation

Implement:

- FastAPI application.
- Configuration.
- Pydantic schemas.
- Health endpoint.
- Chat endpoint.
- Mock service.
- Logging and exception handling.

### Phase 4 — Build analytical services

Implement:

- Metadata service.
- Gemini service.
- Structured analysis plans.
- Plan validation.
- DAX builder.
- Filter mapping.
- Result formatter.

### Phase 5 — Build Power BI integration

Implement:

- MSAL authentication service.
- Power BI REST API client.
- Independent authentication test script.
- Independent API connection test script.

Do not attempt unauthorized application registration.

### Phase 6 — Build and validate

Run automated tests and package the custom visual.

Generate documentation containing exact commands for starting and testing the solution.

Leave the application in mock mode until live credentials and access have been verified.

## 21. Expected Execution Commands

### Start backend

From the project root:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

FastAPI documentation:

```text
http://localhost:8000/docs
```

Health endpoint:

```text
http://localhost:8000/health
```

### Package frontend

```powershell
cd frontend\Chatbot
npx.cmd pbiviz package
```

Locate the generated package:

```powershell
Get-ChildItem .\dist\*.pbiviz
```

Increment the visual version when appropriate while preserving its existing GUID.

### Import visual

Power BI Desktop:

```text
Visualizations
    → ...
    → Import a visual from a file
    → Select generated .pbiviz
```

## 22. Official Microsoft Documentation

Use the official Microsoft documentation as the primary reference for Power BI functionality.

Development environment:

https://learn.microsoft.com/en-us/power-bi/developer/visuals/environment-setup

Custom visual tutorial:

https://learn.microsoft.com/en-us/power-bi/developer/custom-visual-develop-tutorial

Visual project structure:

https://learn.microsoft.com/en-us/power-bi/developer/visuals/visual-project-structure

Capabilities and properties:

https://learn.microsoft.com/en-us/power-bi/developer/visuals/capabilities

DataView mappings:

https://learn.microsoft.com/en-us/power-bi/developer/visuals/dataview-mappings

Packaging:

https://learn.microsoft.com/en-us/power-bi/developer/visuals/package-visual

Visual imports:

https://learn.microsoft.com/en-us/power-bi/developer/visuals/import-visual

Power BI REST API:

https://learn.microsoft.com/en-us/rest/api/power-bi/datasets/execute-queries

Power BI Projects:

https://learn.microsoft.com/en-us/power-bi/developer/projects/projects-overview

Semantic model project structure:

https://learn.microsoft.com/en-us/power-bi/developer/projects/projects-dataset

## 23. Important Constraints

- Do not recreate the existing frontend project.
- Do not replace working dependencies unnecessarily.
- Do not directly connect Gemini to the database.
- Do not load the entire semantic model into the frontend.
- Do not assign all report data columns to the chatbot.
- Do not introduce a vector database or RAG framework for the initial POC.
- Do not introduce Redis, Docker or unnecessary infrastructure initially.
- Do not expose credentials in frontend code.
- Do not hardcode confidential business information.
- Do not bypass corporate security policies.
- Do not execute arbitrary AI-generated DAX.
- Do not silently ignore active filters.
- Do not fabricate data-driven answers.
- Do not silently switch live requests to mock mode.
- Do not assume access to every slicer or visual in a report.
- Do not claim free-license support beyond capabilities already tested.
- Keep the implementation extensible to multiple reports and semantic models.

## 24. Expected Deliverables

Complete the implementation of:

1. Functional Power BI chatbot frontend.
2. Importable `.pbiviz` package.
3. FastAPI backend.
4. Mock execution mode.
5. Live execution mode implementation.
6. Gemini integration service.
7. Semantic model metadata service.
8. Structured analysis plan schemas.
9. DAX query builder and validator.
10. Power BI REST API client.
11. Microsoft Entra authentication service.
12. Filter-context extraction logic.
13. Automated backend tests.
14. Environment configuration template.
15. Project README.
16. Frontend and backend execution instructions.
17. Known limitations and pending integration tests.
18. `AGENTS.md` containing architectural decisions and development constraints.

## 25. Acceptance Criteria

The implementation is ready for initial integration testing when:

- The frontend builds successfully.
- A new `.pbiviz` package is generated.
- The backend starts without external credentials in mock mode.
- The health endpoint returns a successful response.
- The chat endpoint returns deterministic mock responses.
- Automated tests verify the supported analytical operations.
- Gemini and Power BI services are independently configurable.
- The frontend handles API responses and errors.
- Filter-context extraction is implemented and documented.
- No credentials are exposed.
- All unverified external integrations are clearly identified.

## 26. Instructions to Codex

Act as a senior full-stack engineer experienced in Power BI custom visual development, Python, FastAPI, TypeScript and enterprise AI integrations.

Inspect the current repository first.

Then implement the frontend and backend according to the requirements above.

Do not merely provide sample code or an architectural explanation. Create and modify the actual project files.

Make reasonable technical decisions where necessary, but document deviations from the proposed architecture.

Prioritize a clean, functional, modular MVP over unnecessary complexity.

Implement mock mode first so the complete application can be tested without external credentials.

Implement live integration services without requiring unavailable credentials during development.

Run available automated tests and frontend build checks.

At the end, provide:

- Summary of implemented functionality.
- Files created and modified.
- Architecture decisions.
- Build and test results.
- Exact commands to start the backend.
- Exact commands to package the frontend.
- Required manual Power BI configuration.
- Remaining blockers.
- Pending integration tests.
- Any requirements that could not be implemented or verified.

Do not wait for Microsoft Entra credentials, Gemini credentials or manual Power BI tests before implementing the remaining components.

Proceed with development using clearly documented mock services and configuration placeholders.