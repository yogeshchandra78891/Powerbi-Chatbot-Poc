# Project constraints

- Modify the existing `frontend/Chatbot` custom visual; preserve its GUID and SDK setup.
- The frontend may send questions, configured model aliases, and explicit context-measure filters only. It must never hold Gemini, Entra, or Power BI credentials.
- In live mode Gemini returns only an `AnalysisPlan`. Validate all identifiers and operations against server-side metadata, then construct DAX deterministically. Never execute arbitrary model output.
- Power BI Execute Queries does not inherit report slicers. Missing context measures are unknown context, not unfiltered context.
- `mock` and `live` are explicit modes. Live failures never return synthetic results.
- Keep the backend bound to localhost for local development and restrict CORS to configured origins.
