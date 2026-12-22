# Power BI AI Chatbot development instructions

## Goal

Maintain the existing Power BI custom visual and its FastAPI backend. For a report question, send the question and published model schema to Gemini. Check its DAX for a single read-only query, run it in Power BI, then ask Gemini to write the answer from the returned result rows. Show the answer and exact result values in the visual. Keep the flow generic across semantic models. [Application flow and file responsibilities](architechture.md)

## Implementation constraints

- Preserve the visual's GUID and SDK setup. Use the existing visual in `frontend/Chatbot`.
- Keep Gemini and Microsoft credentials on the backend. Take the Power BI dataset ID from `backend/.env`. The frontend sends the question, model alias, and session ID.
- Request only `Dataset.Read.All` and submit generated DAX only to Power BI Execute Queries after the read-only check. The semantic model supplies the real table names, column names, field types, measures, and relationship directions.
- The visual runs independently of report slicers. Ask users to include relevant conditions in their questions. Keep report answers grounded in Power BI and return a clear error when a query or a Gemini call fails.
- Send only the question and the displayed result rows, together with an indication of whether more rows exist, in the answer-writing request. Preserve the original rows in the API response. Keep credentials, access tokens, and raw result data out of logs.
- Use the existing delegated Microsoft sign-in for local development. Keep the backend bound to localhost and restrict CORS to configured origins and the existing paired visual. Keep pairing and chat history local to the development machine.
- Keep the configuration template free of credentials and preserve the user's existing `backend/.env`.

## Run and verify on Windows

Start the backend from the project root.

```powershell
.\start-backend.cmd
```

On a fresh checkout, fill in the Gemini and Power BI settings in `backend/.env`, then rerun the command. Complete Microsoft device-code sign-in if prompted. Check `http://localhost:8000/health` and use `http://localhost:8000/docs` to inspect the API.

Run the backend tests from `backend`.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Package the visual from `frontend/Chatbot`.

```powershell
npm.cmd run package
```

If the SDK API check crashes, confirm that the resolved Power BI Visuals API matches `pbiviz.json` and use `npm.cmd run package -- --skip-api --no-stats`. Import the `.pbiviz` file from `dist` in Power BI Desktop and point the visual at `http://localhost:8000`. Use `npm.cmd` and `npx.cmd` when PowerShell execution policy blocks the corresponding scripts.

Use controlled Gemini and Power BI responses for automated tests. Verify that the backend rejects write commands before execution, and that the second Gemini call receives only the displayed rows after successful execution. Treat live credentials, model permissions, and the imported visual as a separate integration check.

## Power BI references

- [Visual development setup](https://learn.microsoft.com/en-us/power-bi/developer/visuals/environment-setup)
- [Visual project structure](https://learn.microsoft.com/en-us/power-bi/developer/visuals/visual-project-structure)
- [Visual capabilities](https://learn.microsoft.com/en-us/power-bi/developer/visuals/capabilities)
- [Package a visual](https://learn.microsoft.com/en-us/power-bi/developer/visuals/package-visual)
- [Import a visual](https://learn.microsoft.com/en-us/power-bi/developer/visuals/import-visual)
- [Power BI Execute Queries](https://learn.microsoft.com/en-us/rest/api/power-bi/datasets/execute-queries)
- [DAX query syntax](https://learn.microsoft.com/en-us/dax/dax-queries)
- [Power BI semantic model project structure](https://learn.microsoft.com/en-us/power-bi/developer/projects/projects-dataset)
