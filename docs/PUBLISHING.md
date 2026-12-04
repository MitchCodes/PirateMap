# Publish PirateMap on GitHub

This guide publishes the **PirateMap directory only**, not a parent workspace or a
private live installation. Repository creation and pushing are actions you perform;
preparing the project locally does not publish it.

## 1. Check the release contents

Open a terminal in `PirateMap` and run:

```bash
git status --short
python scripts/check_release.py
```

If Git says this is not a repository, initialize it with `git init -b main` first.
Review the files before committing. `.gitignore` excludes real `.env`, `config.yaml`,
credentials, databases, logs, local virtual environments, and build products. The
example configuration and example environment file are intentionally public.
The release checker is a useful guard, not a guarantee against every possible secret.

## 2. Create an empty public repository

1. Sign in to [GitHub](https://github.com/).
2. Choose **New repository**, name it **PirateMap**, and select **Public**.
3. Suggested description: **A self-hosted model router with custom task rules, subscription priorities, and spending guards.**
4. Leave **Add a README**, **Add .gitignore**, and **Choose a license** unchecked.
   Those files are already included locally.
5. Create the repository and copy its HTTPS URL.

## 3. Commit and push

From your local PirateMap directory:

```bash
git add .
git diff --cached --stat
git diff --cached --check
git commit -m "Prepare PirateMap v0.1.0 public preview"
git branch -M main
git remote add origin https://github.com/YOUR-USERNAME/PirateMap.git
git push -u origin main
```

Replace `YOUR-USERNAME` with your actual GitHub username. If Git asks for commit
identity, set it locally in this repository with `git config user.name "Your Name"`
and `git config user.email "your GitHub no-reply email"`, then repeat the commit.
Use the no-reply address shown in GitHub's email settings if you want to keep your
personal email private. Do not put a token in the remote URL. Git for Windows can
authenticate through Git Credential Manager/browser sign-in when configured.

If `origin` already exists, inspect it with `git remote -v`; only change it with
`git remote set-url origin ...` if it points to the wrong repository.

With [GitHub CLI](https://cli.github.com/) installed, an alternative after committing is:

```bash
gh auth login
gh repo create PirateMap --public --source=. --remote=origin --push
```

Use one creation method, not both.

## 4. Review GitHub checks and settings

- Open **Actions** and wait for CI to pass. It tests supported Python versions and
  builds packages with no account credentials or paid model calls.
- Open the README and confirm the SVG banner, diagrams, and internal links render.
- Enable private vulnerability reporting under the repository's security settings.
- Suggested topics: `llm`, `model-routing`, `hermes-agent`, `openrouter`, `self-hosted`.
- The included license is MIT; review it before publication if you want a different license.

## 5. Create the first release

Build locally if you do not already have the tested artifacts in `dist/`:

```bash
python -m pip install -e '.[dev]'
python -m pytest -q
python scripts/check_release.py
python -m build
python -m twine check dist/*
python scripts/check_dist.py
```

Tag the reviewed commit and push the tag:

```bash
git tag -a v0.1.0 -m "PirateMap v0.1.0 public preview"
git push origin v0.1.0
```

On GitHub, choose **Releases → Draft a new release**, select `v0.1.0`, title it
**PirateMap v0.1.0 — Public preview**, and use [release-notes.md](release-notes.md)
as the body. Mark it **pre-release**. Attach the wheel and source tarball from
`dist/` (and SHA256SUMS if generated), review, and publish when ready.

The CI workflow does not automatically publish releases or upload to PyPI. There
is no need to configure PyPI credentials for a GitHub source release.

## Later updates

Update code, tests, docs, and CHANGELOG. Keep the version in `pyproject.toml` and
`piratemap/__init__.py` consistent. Rebuild and verify packages before tagging a new
version. Do not move an already published release tag to another commit.

Official references: [adding local code to GitHub](https://docs.github.com/en/migrations/importing-source-code/using-the-command-line-to-import-source-code/adding-locally-hosted-code-to-github)
and [managing releases](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository).
