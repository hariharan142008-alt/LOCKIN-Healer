# Healer Cloud

**Status: Under active development.** Cloud hosting is not yet deployed.

This is the shared HTTPS service for Healer in DEVIL 1.8.0 and the web chat. It uses Cloudflare Workers AI with the Qwen3.8 27B model binding, leaving model credentials and inference on the cloud host. The Android app retains the offline phone and private USB modes.

## Deployment prerequisite

An authorized account owner must have an eligible Cloudflare Workers account with Workers AI enabled. No hosting account or provider credential was available when this source was prepared.

This deployment is designed for the Workers Free plan. Its daily inference quota is described in the [Workers AI pricing guide](https://developers.cloudflare.com/workers-ai/platform/pricing/). Keep the account on the free plan if the intended budget is zero. The service returns an error if inference is unavailable or the quota is exhausted.

## Deployment by the authorized account owner

From this directory, the account owner can use Cloudflare's [Wrangler CLI](https://developers.cloudflare.com/workers/wrangler/) to authenticate, create the Worker and configure the secret named HEALER_ACCESS_CODE.

The access code must be an unpredictable 32–128 character URL-safe string, generated securely by the account owner. Use the platform's secret configuration, never paste it into source or a chat. This is the personal sign-in code for the app, separate from a model provider API credential.

The Worker configuration includes the AI model binding and browser UI assets.

~~~
npx wrangler login
npx wrangler deploy
npx wrangler secret put HEALER_ACCESS_CODE
~~~

The deployed service remains unavailable for chat until the secret is set. The account owner should verify the actual sign-in, unauthenticated rejection, and generated responses using synthetic prompts before providing access.

## Clients

- **Browser:** open the deployed HTTPS address and sign in with the private access code.
- **Android:** open Healer → Sign in to cloud, enter the deployed HTTPS address and the same access code. The app starts a new chat on successful sign-in and can fall back to a local model if the cloud is unavailable.

The account owner controls the private access code. This single-user preview uses a 12-hour session. Rotate the access code on the server to invalidate existing sessions. Each chat lives in client memory, and no conversation database is created. The browser uses a secure HTTP-only cookie; Android retains its session credential in memory. Multi-user registration, Google OAuth and persistent cross-device history require separate identity and storage configuration.

Cloud requests contain the latest text and at most six recent conversation turns. DEVIL does not upload usage statistics, browser hosts or journal entries. The [Workers AI data usage policy](https://developers.cloudflare.com/workers-ai/platform/data-usage/) describes provider processing. The [Qwen model page](https://developers.cloudflare.com/workers-ai/models/qwen3.8-27b/) describes its supported inference features.

## Local checks

~~~
node tests/worker.test.mjs
node --check src/worker.mjs
node --check public/chat.js
~~~

The tests stub the provider binding to verify access checks, request bounds, conversation context, safety routing and streamed response formatting. A successful local test does not prove a cloud model deployment or its reply quality.
