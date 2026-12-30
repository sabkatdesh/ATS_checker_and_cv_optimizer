# CV Optimizer

![License](https://img.shields.io/badge/License-MIT-blue)

Your CV, rewritten for the job you want. Paste a job post, answer a few questions about what your
CV does not say, and download a PDF. Nothing is invented: statements the CV and your answers do
not support are shown to you to keep or remove.

Status: preparing a private beta.

## What it does

- Reads the job post and your profile, asks about real gaps, and rewrites the CV
- Scores keyword match before and after, and shows every change
- 12 templates, including photo CVs and Bangla text
- Cover letters, checked before download
- Credits, with a refund when a generation is stopped or fails
- Export and deletion of your account

## How it is built

| Part | Technology |
|---|---|
| Frontend | React 19, Vite, TanStack Query, on Cloudflare Pages |
| API | FastAPI |
| Jobs | Arq workers on Redis, progress as server-sent events |
| Pipeline | LangGraph |
| Model | Claude on AWS Bedrock (a fake provider for development and tests) |
| Data, sign-in, files | Supabase |
| PDF | WeasyPrint |
| Hosting | Railway |

The code follows ports and adapters: `app/domain` holds the rules, `app/ports` the interfaces,
`app/adapters` the services behind them, and `app/container.py` puts them together.

## Develop

Needs Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 24 and, for real runs, a Supabase
project and Redis.

```bash
uv sync
uv run uvicorn app.main:app --reload    # API on :8000
uv run python -m app.workers.worker     # in a second terminal

cd frontend && npm ci && npm run dev    # http://localhost:5180
```

Settings come from environment variables; `app/config/` lists them with their defaults.

## Test

```bash
uv run python scripts/test_lanes.py     # backend, offline
cd frontend && npm test && npm run lint
cd frontend && npx playwright test      # browser tests against a mock API
```

No test calls a paid model. `scripts/golden_eval.py` does, by hand only.

## Run it for real

- [Deployment](docs/deployment.md)
- [Operations](docs/operations.md)
- [Auth setup](docs/auth-setup.md)
- [Database recovery](docs/database-recovery.md)

## License

MIT, see [LICENSE](LICENSE).

## Author

Sabkat Desh: [GitHub](https://github.com/sabkatdesh),
[LinkedIn](https://www.linkedin.com/in/sabkat-desh-1b89692b0/),
[email](mailto:sabkatdesh@gmail.com)
