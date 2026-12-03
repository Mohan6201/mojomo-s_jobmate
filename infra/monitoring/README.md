# Jobmate monitoring

The optional Compose overlay runs a private metrics service, Prometheus and Grafana. Grafana's **Jobmate Operations** dashboard shows ingestion failures, active and scored postings, previews by state, confirmed receipts, preview pause status and scrape health. The metrics contain counts and fixed state labels.

## Local Windows stack

Add `JOBMATE_GRAFANA_PASSWORD` with a new random password to the project's `.env`. Then run in Command Prompt:

```bat
cd /d D:\Projects\Career-Ops
docker --context desktop-linux compose -f compose.yaml -f infra/monitoring/compose.yaml --profile ingestion --profile application-preview up -d --build --wait
```

Open [Grafana](http://127.0.0.1:13000), sign in as `admin` with that password, and open **Dashboards → Jobmate Operations**. Allow one scrape interval for metrics to appear. Grafana uses the configured admin password when its volume is first initialized. Change an existing password through Grafana.

## EC2

Add the password to `/etc/jobmate/production.env`, then run from the checkout:

```bash
sudo docker compose --env-file /etc/jobmate/production.env \
  -f compose.yaml -f infra/ec2/compose.yaml -f infra/monitoring/compose.yaml \
  --profile ingestion --profile application-preview up -d --build --wait
```

Leave the security group closed on port 13000. In Windows Command Prompt, start a Systems Manager session using your instance ID:

```bat
aws ssm start-session --target i-0123456789abcdef0 --region ap-south-1 --document-name AWS-StartPortForwardingSession --parameters portNumber=13000,localPortNumber=13000
```

Keep the session open while using [Grafana](http://127.0.0.1:13000). [AWS Session Manager port forwarding](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-sessions-start.html#sessions-start-port-forwarding).

**Metrics scrape status** shows 1 for reachable and 0 for failed. If it goes to 0, check the metrics service and PostgreSQL logs. The data is retained for up to seven days or about 512 MB, whichever limit is reached first. The dashboard measures stored preview and receipt state. A receipt count is not a measure of application submissions performed by Jobmate.
