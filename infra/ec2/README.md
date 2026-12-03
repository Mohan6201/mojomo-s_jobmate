# Deploy Jobmate to one EC2 instance

Use this runbook for a fresh production installation. The production Compose project is `jobmate-ec2`. Caddy terminates TLS and reaches the API over an internal Docker network. The API, PostgreSQL, Redis, and workers publish no host ports. PostgreSQL, Redis, and Caddy certificates use persistent Docker volumes.

## Prepare AWS and DNS

Once costs are approved, launch an x86-64 Amazon Linux 2023 EC2 instance in a public subnet with an encrypted gp3 EBS volume. A starting size for builds and both workers is 2 vCPU and 8 GiB RAM. Use an Elastic IP if the public address must survive instance stops. Point the domain's DNS A record at that address. Publish an AAAA record only if the instance is reachable over IPv6.

Attach an EC2 role with `AmazonSSMManagedInstanceCore` and require IMDSv2. For this stack, set the instance metadata hop limit to 1. Confirm the instance is an online Systems Manager managed node. Allow inbound TCP 80 and 443 for Caddy and outbound HTTPS for Systems Manager, container images and job-board requests. Leave SSH and the database ports closed. See [EC2 Session Manager](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/connect-with-systems-manager-session-manager.html) and [Caddy automatic HTTPS](https://caddyserver.com/docs/automatic-https).

On Windows, install the AWS CLI and Session Manager plugin. From Command Prompt, substitute your instance ID and region:

```bat
aws ssm start-session --target i-0123456789abcdef0 --region ap-south-1
```

## Set up the Linux host

Run these commands inside the Session Manager session:

```bash
sudo dnf install -y docker git openssl
sudo systemctl enable --now docker
sudo install -d -m 0755 /usr/local/lib/docker/cli-plugins
plugin_dir=$(mktemp -d)
curl -fSL https://github.com/docker/compose/releases/download/v5.6.0/docker-compose-linux-x86_64 -o "$plugin_dir/docker-compose" &&
  sudo install -m 0755 "$plugin_dir/docker-compose" /usr/local/lib/docker/cli-plugins/docker-compose
curl -fSL https://github.com/docker/buildx/releases/download/v0.38.2/buildx-v0.38.2.linux-amd64 -o "$plugin_dir/docker-buildx" &&
  sudo install -m 0755 "$plugin_dir/docker-buildx" /usr/local/lib/docker/cli-plugins/docker-buildx
sudo docker compose version
sudo docker buildx version
```

These pinned plugins install separately from the Docker engine. Track engine and plugin updates as part of host maintenance. See [Docker Compose installation](https://docs.docker.com/compose/install/linux/) and [Buildx releases](https://github.com/docker/buildx/releases).

Transfer a reviewed source revision to `/opt/jobmate` from your private source repository or a private release archive. Use a checkout containing `compose.yaml`, `apps/`, and `infra/`. Keep local `.env` values, résumés and application data out of the release archive.

```bash
cd /opt/jobmate
sudo install -d -m 0700 /etc/jobmate
sudo install -m 0600 infra/ec2/production.env.example /etc/jobmate/production.env
openssl rand -hex 32
sudoedit /etc/jobmate/production.env
```

Use the generated value for `JOBMATE_DB_PASSWORD` and enter your public DNS name in `JOBMATE_DOMAIN`, without a scheme, port or path. Keep the same password for the life of the PostgreSQL volume unless you rotate it in PostgreSQL and update the environment file together. For Google login, configure all three Google variables and register `https://<your-domain>/api/auth/google/callback`.

## Start and verify

Run these commands in the Linux shell from `/opt/jobmate`. Recreate the shell function in each new session:

```bash
jobmate_compose() {
  sudo docker compose --env-file /etc/jobmate/production.env \
    -f compose.yaml -f infra/ec2/compose.yaml \
    --profile ingestion --profile application-preview "$@"
}

jobmate_compose config --quiet
jobmate_compose run --rm --no-deps caddy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
jobmate_compose up -d --build --wait
jobmate_compose ps -a
```

Confirm `migrate` exited 0 and that PostgreSQL, Redis, API and Caddy report healthy. Check the ingestion and preview worker logs after startup:

```bash
jobmate_compose logs --tail 50 worker dry-run caddy
```

From Windows Command Prompt, check your deployed hostname:

```bat
curl.exe -fSs -o NUL -w "HTTPS health %{http_code}\n" https://jobmate.example.com/healthz
curl.exe -sSI http://jobmate.example.com/
curl.exe -sS -o NUL -w "Signed-out applications HTTP %{http_code}\n" https://jobmate.example.com/api/applications
```

Expect `200` for HTTPS health, a redirect from HTTP to HTTPS, and `401` for the signed-out applications request. For a fresh database, issue the owner enrollment code inside the Linux session, then complete enrollment in the site's browser UI:

```bash
jobmate_compose exec api python -m jobmate.cli setup-token owner@example.com
```

After signing in, open the dashboard and check the Summary, tracker and preview controls. The unpacked Chrome companion currently targets the local Jobmate origin on port 18080.

## Back up and rehearse restore

Use a private S3 bucket with Block Public Access, versioning and SSE-KMS. Grant the instance role upload permission only on the backup prefix and allow use of the designated key. Grant restore operators read and decrypt access separately. Back up the production environment file through your approved secret store. Schedule backups according to your recovery requirements. See [S3 SSE-KMS](https://docs.aws.amazon.com/AmazonS3/latest/userguide/specifying-kms-encryption.html).

Run the following on the Linux host. Replace the bucket and key placeholders. If any step fails, stop and resolve it before proceeding.

```bash
umask 077
mkdir -p "$HOME/jobmate-backups"
backup="$HOME/jobmate-backups/jobmate-$(date -u +%Y%m%dT%H%M%SZ).dump"
jobmate_compose exec -T postgres pg_dump -U jobmate -d jobmate -Fc > "$backup" &&
  test -s "$backup" &&
  aws s3 cp "$backup" "s3://YOUR-PRIVATE-BUCKET/jobmate/$(basename "$backup")" \
    --sse aws:kms --sse-kms-key-id YOUR-KMS-KEY-ARN --only-show-errors
```

PostgreSQL contains the tracker, profile, and migration history. Redis preserves ingestion scheduling on the host's EBS volume and the worker can rebuild its schedule after a new Redis volume is created. Keep encrypted EBS snapshots in addition to the database dump if you need to retain Docker volumes, Redis scheduling state or TLS material.

On an isolated restore instance, download the chosen S3 object, create a fresh test database, and restore with `--exit-on-error`. Use the same Postgres major version and pgvector image as production.

```bash
restore="$HOME/jobmate-backups/restore.dump"
mkdir -p "$(dirname "$restore")"
chmod 700 "$(dirname "$restore")"
umask 077
aws s3 cp s3://YOUR-PRIVATE-BUCKET/jobmate/YOUR-DUMP.dump "$restore" --only-show-errors &&
  jobmate_compose up -d --wait postgres &&
  jobmate_compose exec -T postgres createdb -U jobmate jobmate_restore_drill &&
  jobmate_compose exec -T postgres pg_restore -U jobmate -d jobmate_restore_drill --exit-on-error < "$restore"
jobmate_compose exec -T postgres psql -U jobmate -d jobmate_restore_drill -v ON_ERROR_STOP=1 \
  -c "SELECT (SELECT count(*) FROM schema_migrations) AS migrations, (SELECT count(*) FROM tracked_applications) AS applications;"
```

Record the recovery time and compare the restored counts with the source. A failed drill needs a fresh empty test database before retrying. For a real recovery, restore to an empty production database before starting the API and workers. Expire restored browser sessions before reopening public access. Validate HTTPS and sign-in before returning the instance to service.
