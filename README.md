# Outline Builder Studio (Streamlit)

Interactive UI for your V6.1 two-stage outline pipeline.

## What this adds
- Stage-by-stage flow with visible status
- Stage 1 distillation review/edit/approve/regenerate
- Stage 2 generation + validation + save
- Feedback loop with targeted revision controls
- Download buttons for `.md`, clean `.txt`, and `.docx`
- Session run history with restore + version downloads
- Sidebar fields where each writer can paste their own API keys (never saved) when they open the app

## Local run
1. Put keys in `.env`:

```bash
GEMINI_API_KEY=your_key
SERPAPI_KEY=your_key
GEMINI_MODEL=gemini-2.5-flash
```

2. Install and run:

```bash
pip install -r requirements.txt
streamlit run streamlit_app.py
```

## Deploy on GitHub + Streamlit Community Cloud
1. Create a GitHub repo and push this folder.
2. Go to Streamlit Community Cloud and connect the repo.
3. App file: `streamlit_app.py`.
4. In Streamlit app settings, add secrets:

```toml
GEMINI_API_KEY = "your_key"
SERPAPI_KEY = "your_key"
GEMINI_MODEL = "gemini-2.5-flash"
```

5. Redeploy and share the app URL with your clinic team.

## Push this project to GitHub
From `/Users/mac/outline_builder`:

```bash
git init
git add .
git commit -m "Add Streamlit UI for outline builder"
git branch -M main
git remote add origin https://github.com/<your-username>/<repo-name>.git
git push -u origin main
```

If the remote already exists, use:

```bash
git remote set-url origin https://github.com/<your-username>/<repo-name>.git
git push -u origin main
```

## Notes
- Saved outputs are written to `outlines/`.
- The app reuses your existing core logic from `outline_builder.py`.
- `.docx` files open directly in Microsoft Word and Google Docs.
- Every writer can paste their own Gemini/SerpAPI keys and optional model in the sidebar overrides; these values exist only for that browser session and let you avoid sharing secrets.
