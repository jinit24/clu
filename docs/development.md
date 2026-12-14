# Development and pull requests

1. Create a focused branch from `main` (`git switch -c feat/<short-topic>`).
2. Make scoped changes and add regression tests. Do not commit credentials, generated evaluation artifacts, or unrelated worktree changes.
3. Run `python -m unittest discover -s tests` and `git diff --check`; record any environment-dependent limitations.
4. Push your topic branch and open a pull request: `git push -u origin feat/<short-topic>` then `gh pr create --fill`. Never push feature work directly to `main`; require review and CI before merge.
5. Review the complete PR diff, ensure required checks pass, and merge only with explicit authorization/policy compliance. Clu does not push or open PRs automatically.

The repository's GitHub Actions workflow runs unit tests on PRs and builds a Docker image. Keep CI failures visible; do not bypass required checks.
