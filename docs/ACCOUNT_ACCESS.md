# Account access and email

Password registration and sign-in work on their own. Google sign-in and outgoing mail are independent options. Enable SMTP for email verification, password recovery and simulated order updates.

## Prepare the server

1. Follow the [installation guide](../README.md#installation-from-source). For an existing database, [back it up](OPERATIONS.md#preserve-data-before-maintenance) and run `python -m alembic upgrade head` from `backend/`. Migration `0003` ends legacy long-lived web sessions. Migration `0004` adds the order email queue.
2. Set `PUBLIC_URL` to the browser origin, without a path, query or fragment. The local default is `http://127.0.0.1:8077`. For production, set `APP_ENV=production`, use HTTPS, PostgreSQL and a persistent `AI_ENCRYPTION_KEY`.
3. Use the [environment template](../.env.example) for local settings. Keep secrets in a private root `.env` or the host's secret store. Exclude credentials, callback query strings and email links from logs, screenshots and frontend builds.
4. Restart after each configuration change. Open `/api/auth/options` on the same origin. The `google` and `mail` flags report configuration only. Validate each integration separately.

## Set up Google sign-in

1. In a Google Cloud project, [configure the consent screen](https://developers.google.com/workspace/guides/configure-oauth-consent) under **Google Auth platform**. Set branding, support contact and audience. Add authorized testers for external testing. Twiggy Genie requests only `openid email`.
2. Under **Clients → Create client**, select [Web application](https://developers.google.com/workspace/guides/create-credentials). Use separate clients for development and production.
3. Under **Authorized redirect URIs**, enter the exact callback for this installation. Replace the example production hostname with your own.

   | Browser origin (`PUBLIC_URL`) | Authorized redirect URI |
   | --- | --- |
   | `http://127.0.0.1:8077` | `http://127.0.0.1:8077/api/auth/google/callback` |
   | `https://orders.example.com` | `https://orders.example.com/api/auth/google/callback` |
   | `https://twiggygenie-abhiram.run.place` | `https://twiggygenie-abhiram.run.place/api/auth/google/callback` |

4. Set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` on the Python server. Restart and confirm `google` is `true`.
5. From the configured origin choose **Sign in → Continue with Google**. Use a test identity and finish within five minutes in the same browser. Check **Email verified** and **Google connected** in your profile. Review delivery details, then sign out and repeat to confirm your profile persists.
6. **If that email already has a password account**, sign in with its password, save any profile edits, then choose **Your profile → Connect Google**. Select the matching Google address. A different address or expired session stops the connection. Both sign-in methods remain available after linking.

For `redirect_uri_mismatch`, compare scheme, hostname, port, path and trailing slash with the registered URI. Mixing `localhost` and `127.0.0.1` also breaks the browser cookie binding. Start a fresh attempt after correcting the origin.

The [Google integration](../backend/app/google.py) uses the [OpenID Connect code flow](https://developers.google.com/identity/openid-connect/openid-connect), PKCE, one-use state and a nonce. The server validates the signed identity, uses Google's subject ID for returning users and discards Google tokens. Linking requires the original signed-in session and a CSRF-protected request.

## Configure and check SMTP

1. Set `SMTP_HOST` to your relay hostname and `SMTP_FROM` to one approved bare mailbox, such as `orders@example.com`. Supply both `SMTP_USERNAME` and `SMTP_PASSWORD` for authenticated delivery. Leave both empty only if the relay permits it. Follow your provider's domain authentication instructions for SPF, DKIM and DMARC. See [Gmail sender guidance](https://support.google.com/mail/answer/81126).
2. Set `SMTP_SECURITY` and `SMTP_PORT` together. Both TLS modes [verify the server certificate](../backend/app/mail.py) using Python's [SMTP client](https://docs.python.org/3/library/smtplib.html).

   | Security | Typical port | Use |
   | --- | --- | --- |
   | `starttls` | `587` | Default. Requires a TLS upgrade before authentication or delivery. |
   | `ssl` | `465` | TLS from the initial connection. |
   | `plain` | `1025` | Example for a local mail catcher. Loopback only, disabled in production. |

3. Restart, check `mail` is `true` and register a disposable account with a mailbox you control. Check the sender and link origin before opening the message. If mail is missing, check spam, relay activity, credentials and TLS settings. Leave `SMTP_HOST` empty to disable delivery.

## Verify account behavior

| Check | Expected result |
| --- | --- |
| Create a password account | Use 8–256 characters. The server checks passwords with Argon2. Registration signs you in immediately. Open the email and choose **Verify email** within 24 hours. To retry, choose **Your profile → Send verification email**. |
| Choose **Forgot password?** | The response hides whether the account exists. Only accounts with passwords receive a 30-minute reset link. Choose **Reset password**, then sign in again. A successful reset verifies the email and triggers a change notice. Google-only users should use [Google account recovery](https://support.google.com/accounts/answer/7682439). |
| Leave a session idle | A warning appears with one minute left. Choose **Stay signed in** or let the server end the session after ten idle minutes. Passive tracking and polling do not extend it. Every session ends within seven days. |
| Revoke access | **Sign out** ends the current session, active group invite and pending checkout approval. **Sign out all devices** and password resets also revoke other web sessions, linked MCP tokens and outstanding email links. The Google connection remains. |
| Check **Order emails** | Verified accounts receive updates by default. Expect confirmation after placing an order and a delivery email at the simulated arrival time. Cancel another before preparation and check for cancellation instead of delivery. Turn off updates in **Your profile**. |

Verification and reset links are single-use. Wait at least 60 seconds before requesting another. A new link replaces the previous one for the same purpose. Account emails use a single background send.

The [order email worker](../backend/app/notifications.py) resumes queued events after restart, rechecks preferences and skips obsolete updates. Failed sends retry after 30 seconds, 2 minutes, 10 minutes and 30 minutes. Delays, duplicates and missed emails are possible. Check **Orders** for current status. Orders are simulated and no payment is taken.

## Isolated checks

From the repository root, activate the development environment and run

```sh
python -m pytest -q backend/tests/test_google.py backend/tests/test_recovery.py backend/tests/test_sessions.py backend/tests/test_notifications.py
```

These tests use temporary databases, locally signed Google responses and simulated SMTP. After building React and installing Playwright Chromium, run `python frontend/tests/accounts.py` for the [browser check](../frontend/tests/accounts.py) with a loopback SMTP inbox and simulated Google cancellation. Neither check establishes live provider connectivity.

For manual testing, use a separate database, `APP_ENV=test` and a loopback mail catcher with no forwarding. Test mode blocks remote SMTP. Leave Google credentials blank unless deliberately exercising a separate Google test client.
