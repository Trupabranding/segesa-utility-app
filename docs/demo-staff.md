# Local/staging synthetic SEGESA staff

Use a disposable local or isolated staging database with the existing migrations applied. Never run against production. Run inside the API container or Python project after checking its database target. Keep the placeholder database name below literal only until you replace it with the isolated database name.

```sh
CONFIRM_STAGING_SEED=yes CONFIRM_DEMO_DB=your_staging_database python -m app.seed_demo_staff
```

The command also requires `APP_ENV=local` or `APP_ENV=staging`, and the staging JWT issuer and audience configured in the existing staging environment example. It prompts once, without echoing, for a shared password for any new demo accounts. Use a staging-only password of at least 12 characters. For automation, securely inject `DEMO_STAFF_PASSWORD`. The command never resets existing accounts. Do not place passwords in shell history or source control.

| Default role | Synthetic sign-in |
|---|---|
| Administrator | segesa-demo-admin@example.com |
| Manager | segesa-demo-manager@example.com |
| Inspector | segesa-demo-inspector@example.com |

No email is sent, no role is created, and no existing password or access is modified. The Inspector gets a linked field profile. To exercise **My Assignments**, assign the synthetic Inspector one synthetic meter in staging after seeding. This command doesn't create meter records or assignments.
