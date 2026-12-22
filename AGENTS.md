# Project constraints

- Modify the existing `frontend/Chatbot` custom visual; preserve its GUID and SDK setup.
- The frontend sends the question, configured model alias, and session ID. It must never hold Gemini, Entra, or Power BI credentials.
- Give Gemini the published semantic model schema to write one read-only DAX query. Check the DAX before sending it to Power BI Execute Queries with the `Dataset.Read.All` scope. Gemini can also return a conversational reply for an introduction.
- Apply filters stated in the question. The visual runs independently of report slicers.
- After Power BI runs the query, send the displayed rows to Gemini to write the answer. Keep the Power BI values intact in the response data and result table.
- Report answers come from the configured live Power BI model. Report failures return errors.
- Keep the backend bound to localhost for local development and restrict CORS to configured origins.
