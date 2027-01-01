# Contributing to Bumble Q

Thank you for helping. Bumble Q was created by Fazly Rabby Bhuiyan and is open to everyone.

## Before you start

- For a bug, open an issue with what you did, what happened, your camera model and your system.
- For a larger change, open an issue first so we can agree on the direction.
- You do not need a camera, a microphone or an API key to run the tests.

## Set up and test

Follow "Run it" in the [README](README.md), then run the tests for the part you changed.

The pet and its eyes:

```bash
cd edge
pip install -r requirements-pet.txt
pytest
```

The API, with a PostgreSQL database that may be emptied (`TEST_DATABASE_URL`):

```bash
cd api
pip install -r requirements.txt
pytest
```

The dashboard:

```bash
cd web
npm ci
npm run lint
npx tsc --noEmit
```

## Pull requests

1. Fork the repository and make a branch from `main`.
2. Keep each pull request to one change, and add a test when behaviour changes.
3. Say what you tested, and on which camera if it touches one.

By contributing you agree that your work is licensed under the [Apache License 2.0](LICENSE).

## Keep private things private

Never put these in a commit, an issue or a screenshot: API keys, `edge/.env`, camera addresses (they contain the camera's
password), logs, and the files with memories, faces, voices and talks (`edge/pet-*`). Git ignores those files; please keep it so.

If you find a security problem, do not write the details in a public issue. Open one that only says you found a
problem, and the maintainer will arrange a private way to talk.
