FOR EXISTING HOSTED INSTALLATIONS: FOLLOW UPDATE-1.5.txt, NOT THE NEW-SERVICE SETUP BELOW.

CURIOSITY DASHBOARD 1.5 — HOSTED EDITION
This is a deployment package, not an already deployed website. Keep 1.4 as a local backup.

1. EXPORT YOUR EXISTING READING DATA
Stop your 1.4 server with Control+C. Double-click EXPORT-LOCAL.command from this package (or run python3 export_local.py from this folder). Open http://127.0.0.1:8765 in the SAME browser/profile you used before. Click Download backup. Stop the exporter with Control+C. It exports browser reading data, not credentials. Keep the JSON private; do not upload it to GitHub or share it in chat.

2. CREATE A PRIVATE GITHUB REPOSITORY
Go to https://github.com/new and create a PRIVATE repository named curiosity-dashboard. Upload the contents of this unzipped folder (Dockerfile, render.yaml, host.py, index.html, dashboard.py, planning.py, notion_local.py, intelligence.py, select-five.js, README.txt, export_local.py, EXPORT-LOCAL.command, .gitignore, .dockerignore). Never upload tokens, exported backups, client credentials, or local configuration. The repository root must contain Dockerfile and render.yaml.

3. DEPLOY ON RENDER
Go to https://dashboard.render.com/ and connect your GitHub account. Choose New > Blueprint, select the private repository, review the proposed paid Starter web service and 1 GB disk and pricing, then deploy. One service instance only. The blueprint generates a unique password as CURIOSITY_PASSWORD; find it under the deployed service's Environment settings. Username: curiosity. Store the password in your password manager. The HTTPS address is assigned by Render. RENDER_EXTERNAL_URL normally supplies the origin automatically; if it is absent or you later use a custom domain, set CURIOSITY_ORIGIN to the exact HTTPS site address WITHOUT trailing slash. Redeploy. Never expose the underlying server directly over unencrypted HTTP; Render terminates TLS. Only /healthz is unauthenticated, and it returns no private data.

4. OPEN AND MIGRATE
Open the assigned HTTPS URL, authenticate using the username and generated password. Go immediately to Settings > Private cloud storage > Import local backup, choose the local JSON export and click Import local backup. Import is one-time and refuses to overwrite existing preferences or reading history. Daily Five may be rebuilt if you imported an old snapshot. Keep the backup private. Use Settings > Export backup periodically. Browser data in the local app is unchanged. The hosted state lives on the persistent disk, not in GitHub or browser storage. If simultaneous editing of the same setting from different devices is detected, the app warns rather than silently overwrites. Export an unsynced backup if prompted; reload before editing on another device. Live push synchronization is not implemented.

5. RECONNECT SERVICES FROM THE PRIVATE HTTPS SITE
Notion: use your existing integration token in Settings. Todoist: use your existing API token. AI: optional existing API key. These credentials are saved only on the persistent server disk (file permissions 0600), not in code or the browser state export. They are not application-level encrypted at rest; trust the hosting provider and account security. Do not enter patient information, or use the service for protected clinical data. Enable MFA on your hosting and GitHub accounts. The site uses single-user HTTP Basic authentication over TLS, not a multi-user identity system. Do not share the password; rotate it in Render if needed.

Google Calendar: the old Desktop OAuth client has a loopback redirect and cannot authorize the hosted URL. In Google Cloud, create a Web application OAuth client, enable Calendar API, and register the exact redirect URI https://YOUR-RENDER-HOST/oauth/google. Follow Google's audience/verification requirements for your project (testing-mode tokens can expire after 7 days). Download the Web application JSON and upload only in private dashboard Settings > Connect Google Calendar. Authorize read-only access. Keep the local client for rollback; do not commit either client JSON. If Personal mode does not allow a web client, use an appropriately configured web OAuth project. Google configuration cannot be tested from this package.

6. DAILY FIVE AND UPDATES
See UPDATE-1.5.txt for the new opt-in AI recommendation engine, migration-free update, and validation steps. The former rule-based Daily Five is no longer generated.

7. VALIDATION / ROLLBACK
Check that an unauthenticated visit prompts for password. Verify saved/read counts after import; connect and check Notion, Calendar and Todoist, and only create a task if you intend to. Verify the Daily Five rotation and next morning's automated timestamp. Keep the local 1.4 folder and backup until validated. The package is tested locally with simulated requests; real Render deployment, Google OAuth, provider credentials, live feeds and rendering on your devices still require validation. The persistent disk and credentials are NOT backed up by GitHub. Review Render's backups and keep your own private reading-data exports. To remove the hosted service, export reading data first, revoke tokens if appropriate, then delete the service/disk in Render.
