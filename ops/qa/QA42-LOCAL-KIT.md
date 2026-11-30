# QA42 local kit (Linux host, isolated lab only)
Run from repository root in a dedicated disposable VM, never on production. Install Python dependencies from requirements-sms-render.txt plus flask. Start a NEW PostgreSQL 16 container bound to 127.0.0.1:5432 only, database private_drive_test and synthetic password isolated-test. Never attach a persistent volume or reuse a database. Stop if port occupied.
Set PD_QA42_LOCAL=YES, PD_AUTH_TEST_DATABASE_URL=postgresql://postgres:isolated-test@127.0.0.1:5432/private_drive_test, PD_NATIVE_SMS_ISOLATED=YES, PD_NATIVE_SMS_LIVE=NO, PD_PAYMENT_MODE=disabled. Use a clean environment. No provider keys.
Generate a trusted lab TLS certificate with SAN matching explicit RFC1918 address; configure trust on test phones via approved lab CA, never bypass verification. Restrict host firewall to test devices only; no public exposure, port forwarding or tunnels. Port 443 must be permitted to unprivileged process in dedicated VM. Run python -m ops.qa.qa42_local_kit --bind 127.0.0.1 --cert /private/cert.pem --key /private/key.pem --credentials /private/session.json (replace bind with approved private IP for devices). Credentials file is mode 0600; never commit or share logs. Stop process and remove disposable container after session. Tokens expire after one hour; signed dispatcher identity has its own shorter validity.
This kit exposes API and one-time synthetic phone login using the existing mobile request-code/verify-code contract. Read the randomly generated six-digit codes from the local mode-0600 credentials file; no SMS is sent. Codes expire after five minutes, five attempts maximum and one successful use. Browser dispatcher is available at /dispatch/login using the random dispatcher_password in the private credentials file. The current APK and iOS build point to qa.invalid. Before physical acceptance, rebuild against lab origin. iOS requires Apple signing. No installation or deployment performed here.

## QA43 Android booking build

Install `reportlab` and the DejaVu Sans fonts on the QA host for the test invoice PDF. The Android order, passenger history, browser dispatcher and invoice use the same PostgreSQL in this kit. The approved QA route Вильнюс → Алитус gives €100 with a card and €115 with crypto. Payment selection affects the quote only.

After the QA checks pass, build against the private IPv4 address the phone can reach on the lab network. The public CA file must match the certificate installed on the QA HTTPS server. Keep the test signing key outside this checkout and retain it for future builds of this package.

```bash
python -m ops.qa.build_qa43_android --address <LAB_IPV4> --ca <PUBLIC_LAB_CA_PEM> \
  --keystore <PRIVATE_QA_KEYSTORE> --output PRIVATE-DRIVE-QA43.apk
```

Verify the signed APK with Android `apksigner verify --verbose --print-certs` and check its manifest with `aapt dump badging`. The configured launcher label is PRIVATE DRIVE QA43, version 0.2.28, version code 2026112801. Package `lt.privatedrive.qa.booking.private_drive` installs separately from LOGIN 02.

## QA44 phone sign-in and network packages

Start the same isolated kit with `--qa44-phone-outbox /private/new-code-directory`. The directory must be new and outside the checkout. After the app requests a code, a QA operator reads the `passenger`, `pilot`, or `other_passenger` file for the corresponding fictional number listed in `ops/qa/qa42_mobile_login.py`. Request a new one-time code for each new sign-in. The server records sessions per account and accepts the existing pilot approval on return. The existing Mini App renders at `/miniapp`. The prelinked synthetic Telegram passenger (ID 101) and the phone passenger share order history and the dispatcher queue. The local kit accepts signed synthetic Telegram init data.

Optionally add `--qa44-web-build /private/web-build` with the QA44 browser artifact extracted to that directory. Serve it from `/app/` on the same origin. Test the exact HTTPS host that the devices will use and have the QA certificate trusted on each device.

The QA44 GitHub Actions workflow uses the repository variable `PD_QA44_HTTPS_ORIGIN` for Android, iOS and the website. Its build jobs require a verified QA44 `/health` with SMS and payments disabled and HTTP 401 from `/native-orders` without a session. Version 0.2.29 uses build number 2026113001. The Android package `lt.privatedrive.qa.qa44.private_drive` uses an ephemeral QA key. For updates over another build of this package, use the same QA key or use a separate test device. The iOS artifact is an unsigned arm64 device bundle. Apple QA signing is required for installation on an iPhone.
