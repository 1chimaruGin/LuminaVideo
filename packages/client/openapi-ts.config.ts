import { defineConfig } from '@hey-api/openapi-ts'

/**
 * The typed API client is GENERATED from FastAPI's OpenAPI schema. Do not hand-edit
 * src/generated — `make client` overwrites it, and CI fails if the committed output is
 * stale. This is what keeps Pydantic models and frontend types from drifting apart.
 */
export default defineConfig({
  input: 'http://127.0.0.1:8000/openapi.json',
  output: { path: 'src/generated', format: 'prettier' },
  plugins: [
    {
      name: '@hey-api/client-fetch',
      //: No address baked in. The generator took it from the schema's own URL — the API
      //: it happened to be generated against — so the output depended on where it ran, and
      //: the freshness check in CI failed on that one line. The Studio sets the real
      //: address at startup (`apps/web/src/api/client.ts`), so nothing used it anyway.
      baseUrl: false,
    },
  ],
})
