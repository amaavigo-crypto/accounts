# Tally connector

Runs on the Windows machine where TallyPrime is open. Polls the Accounts API
(outbound HTTPS) and posts vouchers to Tally on `localhost:9000`.

1. In TallyPrime: F1 Help → Settings → Connectivity → set "TallyPrime acts as" = Server (or Both), port 9000.
2. Load the company named exactly as `tally_company_name` in the Accounts company settings.
3. Create a connector token (ADMIN): `POST /api/integrations/tally/connectors`.
4. Copy `connector.ini.example` to `connector.ini`, fill in the URL and token.
5. `python tally_connector.py --ping` must print the Tally version.
6. `python tally_connector.py` (install as a Windows service with NSSM or Task Scheduler "at startup").

Safety:
- Every voucher carries a unique REFERENCE. After a timeout the server sends the job back
  as `RECONCILE_THEN_POST`: the connector looks the voucher up first and never posts twice.
- After every import the connector reads the voucher back; the server compares ledgers,
  amounts and date and raises a CRITICAL exception on any mismatch.

Not yet tested against a live TallyPrime. Validate in the POC: ledger names, bill-wise
allocation behaviour, voucher type names, and the reference lookup TDL.
