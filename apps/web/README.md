# Clockwork web app

The Next.js 16 front end for Clockwork. What it is: the [root README](../../README.md). Setup and deployment: [docs/DEVELOPMENT.md](../../docs/DEVELOPMENT.md).

```bash
cp .env.example .env.local   # API url, SUPABASE_URL, SUPABASE_ANON_KEY
npm install
npm run dev
```

Every page renders on the server and calls the agent API with the Supabase access token from the session cookie (httpOnly; client components get the token from `/auth/token`). `src/lib/api.ts` is the only place that calls the API.
