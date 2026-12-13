# Bug: Dockerfile runs as root

Update `Dockerfile` so the app runs as non-root user `app` (uid 10001) with home
`/home/app`, and `WORKDIR` is `/app`. Keep the python base image line.

Do not modify tests.
When done, respond without tool calls.
