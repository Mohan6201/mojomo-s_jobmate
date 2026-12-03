# Employer job ingestion

The ingestion profile adds a Redis worker to the local API and PostgreSQL stack. The catalog in `infra/job-boards.json` seeds Greenhouse, Lever, and Ashby. It includes ValGenesis as an India coverage candidate. Review those boards and the access conditions before enabling the profile. A missing provider timestamp stays null. Lever's optional `createdAt` is provider creation time and is reported separately from publication timestamps.

The queue is a persisted Redis sorted set of due boards. An advisory lock limits polling to one worker per PostgreSQL deployment. The worker identifies itself, evaluates robots rules, spaces requests, honors Retry-After, and keeps failed boards in the schedule. Job updates and source health are committed together. Exact provider IDs and canonical application URLs deduplicate records. The company/title hash groups possible duplicates while keeping distinct requisitions separate. An observation expires after two consecutive complete snapshots omit it. A job remains open while it has any active observation.

Enable the ingestion profile from Windows Command Prompt. Set `JOBMATE_INGESTION_CONTACT` in `.env` only if you want to include a public operations email in requests. An optional `JOBMATE_HTTPS_PROXY` is for approved fixed egress.

```cmd
docker compose --profile ingestion config --quiet
docker compose --profile ingestion up -d --build --wait
docker compose --profile ingestion logs worker
docker compose exec postgres psql -U jobmate -d jobmate -c "SELECT source, board, observed_count, last_success_at, failures, error_category FROM ingestion_status ORDER BY source, board;"
docker compose exec postgres psql -U jobmate -d jobmate -c "SELECT source, source_timestamp_kind, count(*) FROM job_observations WHERE expired_at IS NULL GROUP BY source, source_timestamp_kind ORDER BY source, source_timestamp_kind;"
docker compose exec postgres psql -U jobmate -d jobmate -c "SELECT count(*) AS open_jobs FROM jobs WHERE EXISTS (SELECT 1 FROM job_observations WHERE job_id = jobs.id AND expired_at IS NULL);"
```

Ashby’s documented public job-board endpoint is still requested when that host returns 401 for robots.txt. The worker honors any robots rules it successfully retrieves and stops if the job feed itself returns an authorization error.

The safe default is the employer feeds above. JobSpy and portal collectors remain disabled pending source authorization. The seed catalog is a starting point for verification. Real ingestion receipts and the publication-time criterion require running the worker against permitted employer boards. If Lever exposes only creation dates, validate a usable SmartRecruiters board for the third publication-time source as described in the architecture.

For the no-network adapter tests:

```cmd
set PYTHONPATH=apps\worker
python -B -m unittest discover -s apps\worker\tests -v
set PYTHONPATH=
```
