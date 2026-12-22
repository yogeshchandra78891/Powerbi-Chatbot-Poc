# Power BI chatbot architecture

## From the question to the answer

1. **The visual sends the question.** [visual.ts](frontend/Chatbot/src/visual.ts) reads the question. [api.ts](frontend/Chatbot/src/api.ts) sends it to FastAPI at `POST /chat` with the configured model alias and the local visual's session ID. Include filters such as ?in the North region? in the question.
2. **FastAPI checks the model and conversation.** [chat.py](backend/app/routes/chat.py) checks the local visual pairing when enabled and loads recent conversation context. [chatbot_service.py](backend/app/services/chatbot_service.py) checks the model alias and uses the dataset ID from `backend/.env`.
3. **Gemini replies or writes the DAX.** [gemini_service.py](backend/app/services/gemini_service.py) sends Gemini the question, date, conversation context, and any cached schema. A greeting can get a reply immediately from Gemini without waiting for Power BI. If Gemini needs a schema, [auth_service.py](backend/app/services/auth_service.py) gets a Power BI token and [metadata_service.py](backend/app/services/metadata_service.py) reads the published tables, columns, types, measures, and relationships. It caches them for five minutes. Gemini uses those exact names and relationship directions when it writes DAX.
4. **FastAPI checks the query and Power BI runs it.** [powerbi_service.py](backend/app/services/powerbi_service.py) provides the read-only check. The backend accepts a single `EVALUATE` query, optionally preceded by a query-scoped `DEFINE` block. It rejects additional statements and write commands. The backend requests the `Dataset.Read.All` scope and submits the DAX to the published model through Power BI Execute Queries. Power BI performs the calculations and enforces the signed-in user's model access. [Power BI Execute Queries](https://learn.microsoft.com/en-us/rest/api/power-bi/datasets/execute-queries), [DAX query syntax](https://learn.microsoft.com/en-us/dax/dax-queries)
5. **Gemini writes the reply.** FastAPI takes up to `MAX_RESULT_ROWS` rows and sends those actual values with the question to Gemini. Gemini writes a concise answer. [result_formatter.py](backend/app/core/result_formatter.py) prints the original values for multi-field or multi-row results, and FastAPI returns those same rows in the response's `data` field. If the backend capped the results, it adds a line saying how many rows are shown. The visual displays the answer as selectable text.

There is one analytical path. Gemini can also answer an introduction, ask for clarification, or identify the table for a column-listing question. The backend lists the visible columns directly from the published schema. Report slicers and visual cross-filters are outside this flow.

For example, if you ask “How many orders used UPI?”, Gemini uses the model's payment method column to write a filtered count query. If Power BI returns 24, the second Gemini call can turn that value into “24 orders used UPI.” Power BI supplies the number.

## Where to look

| File | Responsibility |
| --- | --- |
| [start-backend.cmd](start-backend.cmd) | Sets up the Python environment and runs the backend startup script. |
| [start_backend.py](backend/scripts/start_backend.py) | Loads configuration, checks Microsoft sign-in, and starts FastAPI on localhost. |
| [config.py](backend/app/config.py) | Reads the server-side settings, including the dataset ID, Gemini model, and result limit. |
| [main.py](backend/app/main.py) | Creates FastAPI and configures the routes and allowed origins. |
| [schemas.py](backend/app/schemas.py) | Defines the chat request and response and the two structured Gemini responses. |
| [chatbot_service.py](backend/app/services/chatbot_service.py) | Runs the question, DAX check, Power BI query, and reply steps in order. |
| [gemini_service.py](backend/app/services/gemini_service.py) | Makes both Gemini calls and checks their response format. |
| [powerbi_service.py](backend/app/services/powerbi_service.py) | Reads the schema, checks read-only DAX, and calls the query API. |
| [chat_history.py](backend/app/services/chat_history.py) | Keeps the local chat and context for follow-up questions. |

## What the chatbot remembers

The local visual's pairing lets FastAPI restore up to 40 messages when Power BI recreates the visual. The local chat expires after one hour of inactivity. **Clear** or a backend restart removes that history. For a follow-up such as ?And for customers in Pune??, Gemini gets recent report questions and the last successful DAX to resolve references to the previous request. Past result rows stay out of the DAX-generation prompt. The separate answer-writing call receives only the current question and its displayed rows.

## Run and check

Run `.\start-backend.cmd` in PowerShell from the project root. Open `http://localhost:8000/health` to check the running server and `http://localhost:8000/docs` to see the API. See [README.md](README.md) to configure a published model and package the visual. The health endpoint reports that FastAPI is running. Sending a report question exercises Gemini and Power BI.
