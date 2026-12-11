# Runbook: AITY on CSC Pouta

Operating the production stack at `https://aity.tungo-dev.com`. What the four containers are is in [images and compose stack](deployment.md).

Commands run on the VM as `ubuntu`, from `/opt/aity/app`, unless marked otherwise. No secret value belongs in this file or anywhere else in the repository.

## Where things are

| What | Where |
|---|---|
| Code (branch `dev`) | `/opt/aity/app` |
| `master.key`, `jwt_secret`, `invite_code` | `/opt/aity/secrets/` on the VM's own disk |
| Database password, optional settings | `/opt/aity/app/.env` |
| Database, uploads, models, certificates | `/media/volume/{postgres,uploads,ollama,caddy}` on the attached volume (80 GB, XFS) |

## Rules

- **The volume must be mounted before the stack runs.** It is mounted with `nofail`, so the VM boots without it, Docker restarts the containers, and Postgres starts an empty database on the root disk. After every reboot: `mountpoint /media/volume`. If it is not mounted, `docker compose down`, mount it, then `docker compose up -d`.
- **Deploy at quiet times.** Queued and running jobs are kept in memory and are lost when the backend restarts; users get "job lost" and start again ([background jobs](jobs.md)).
- **Never** run `docker compose down -v` or delete anything under `/media/volume` to fix a problem.

## Capacity

The VM is flavor `standard.xxlarge` (8 vCPU, 31.2 GB RAM). Ollama uses 5 of the 8 vCPUs for the AITY Built-in model; the rest is left to the API, the database and the web container.

AITY Built-in runs one job at a time: one Ollama request, one backend slot. What the server can do is therefore set by how long one job takes, not by the number of users; more users only make the queue longer ([background jobs](jobs.md)). Comparisons and syntheses on Built-in use the same slot (86 to 134 s measured). Cloud providers are not limited by it: Gemini took 8.4 s for the paper below.

Measured on this VM with `qwen3.5:4b` and 5 threads: about 29 prompt tokens/s and 2.93 output tokens/s, so

```text
seconds per job = input tokens / 29 + output tokens / 2.93
```

| Document | Time per job | Jobs per hour |
|---|---|---|
| Short text | about 3 min | about 20 |
| Paper of 5,000 words (the input cap) | about 6.6 min by the formula (357 s measured for 4,972 words: 7,836 tokens in, 370 out) | about 10 |
| Slowest jobs | about 9 min | about 7 |

A queued job waits for every job before it. At full load the Built-in model serves roughly 7 to 20 analyses an hour, whatever the number of accounts.

## One-time setup

### VM, security group, SSH

- Flavor `standard.xxlarge` (8 vCPU, 31.2 GB RAM), cgroup v2, Docker Engine with the Compose plugin; `ubuntu` can run `docker`.
- Pouta security group, ingress only: 22/tcp (own address or university range if possible), 80/tcp and 443/tcp. Nothing else, in particular not 11434 or 8788.
- SSH by key only. `sudo sshd -T | grep -Ei '^(passwordauthentication|kbdinteractiveauthentication|permitrootlogin)'` shows `no` (root: `no` or `without-password`).

### Volume

Only for a **new, empty** volume, since `mkfs` erases it. Check the device name with `lsblk -f` first.

```bash
sudo mkfs.xfs /dev/vdb
sudo mkdir -p /media/volume
echo '/dev/vdb /media/volume xfs defaults,nofail 0 2' | sudo tee -a /etc/fstab
sudo mount /media/volume
sudo mkdir -p /media/volume/{postgres,uploads,ollama,caddy}
sudo chown 70:70       /media/volume/postgres && sudo chmod 0700 /media/volume/postgres
sudo chown 10001:10001 /media/volume/uploads
sudo chown root:root   /media/volume/ollama /media/volume/caddy
```

### DNS (Cloudflare, zone `tungo-dev.com`)

| Type | Name | Value |
|---|---|---|
| A | `aity` | the VM's floating IP, **DNS only** (grey cloud: a proxy would end TLS at Cloudflare) |
| CAA | `aity` | `0 issue "letsencrypt.org"` |
| CAA | `aity` | `0 issuewild ";"` |

Check with `dig +short aity.tungo-dev.com` and `dig +short CAA aity.tungo-dev.com`.

### Checkout and secrets

```bash
sudo install -d -o ubuntu -g ubuntu /opt/aity/app
git clone --branch dev https://github.com/becacabe2002/AITY-AI-Agent-for-Text-Analysis.git /opt/aity/app

sudo install -d -m 0700 -o root -g root /opt/aity/secrets
cd /opt/aity/secrets
python3 -c "import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())" | sudo tee master.key >/dev/null
python3 -c "import secrets;print(secrets.token_urlsafe(48))" | sudo tee jwt_secret  >/dev/null
python3 -c "import secrets;print(secrets.token_urlsafe(24))" | sudo tee invite_code >/dev/null
sudo chown 10001:10001 master.key jwt_secret invite_code   # the backend runs as uid 10001
sudo chmod 0600 master.key jwt_secret invite_code
```

**Copy `master.key` to a password manager now** (`sudo cat master.key`, paste, `clear`). It is not in volume snapshots. Losing the file and the copy makes every stored API key unreadable. The other two need no copy.

### `.env`

```bash
cd /opt/aity/app
umask 077
cat > .env <<END
POSTGRES_PASSWORD=$(python3 -c "import secrets;print(secrets.token_urlsafe(32))")
AITY_ACME_CA=https://acme-staging-v02.api.letsencrypt.org/directory
END
chmod 600 .env
```

The password must stay URL-safe (letters, digits, `-`, `_`). The second line makes the first start use Let's Encrypt staging.

### First start

```bash
docker compose build                                    # several minutes
docker compose run --rm backend alembic upgrade head    # starts postgres and ollama first
docker compose exec ollama ollama pull qwen3.5:4b       # the pinned model only
docker compose exec ollama cat /sys/fs/cgroup/cpu.stat  # readable: the energy estimate needs it
docker compose up -d
docker compose ps                                       # four up; backend, postgres, ollama healthy
curl -sk https://aity.tungo-dev.com/api/v1/health/ready ; echo
```

With a staging certificate working, switch to production:

```bash
sed -i '/^AITY_ACME_CA=/d' .env                         # the compose default is production
sudo rm -rf /media/volume/caddy/caddy/certificates/acme-staging-v02.api.letsencrypt.org-directory
docker compose up -d web
docker compose logs -f web                              # wait for "certificate obtained successfully"
```

Production allows only a few failed attempts per hour, so fix the cause (or go back to staging) before retrying. On the first deploy Let's Encrypt answered some requests with 404; one `docker compose restart web` solved it.

Then create an account with the invite code (`sudo cat /opt/aity/secrets/invite_code`), run one Built-in and one cloud analysis, and take a snapshot before inviting anyone.

Password hashing (bcrypt cost 12) takes about 0.34 s per login on this flavor; time it again after a flavor change.

## Update

At a quiet time (see [rules](#rules)). First look at what is coming:

```bash
cd /opt/aity/app
git fetch && git log --oneline HEAD..origin/dev
git diff --stat HEAD origin/dev -- src/aity_web/db/migrations/versions
```

If the last command lists a new migration, take a [snapshot](#snapshots) first. Then:

```bash
./scripts/deploy.sh
```

The script stops before changing anything if the volume is not mounted. Otherwise it pulls, builds, migrates, restarts and waits for the ready check; if that does not pass, it prints the last answer and the end of the backend log. `bash scripts/deploy.sh --help` lists its settings and exit codes.

### After an update

The ready check covers the database, Ollama, the model and uploads only. Then check by hand, with an account of your own:

1. Log in and open an existing session: its documents and results are there.
2. Upload a short document and run one AITY Built-in analysis (a few minutes); it ends `ok` with an energy figure.
3. Download the session's CSV export: a zip with five files.
4. Browser headers are set:

   ```bash
   curl -sI https://aity.tungo-dev.com/ | grep -iE 'strict-transport|content-security|x-frame|x-content-type|referrer-policy|permissions-policy'
   ```

   Six lines.
5. Delete the test document.

## Routine checks

| Check | Command |
|---|---|
| Services | `docker compose ps` |
| Ready (database, Ollama, model, uploads) | `curl -s https://aity.tungo-dev.com/api/v1/health/ready` ([readiness](readiness.md)) |
| Backend log | `docker compose logs --since 1h backend` ([logging](logging.md)) |
| Certificate expiry | `curl -sv https://aity.tungo-dev.com/ -o /dev/null 2>&1 \| grep -iE 'issuer\|expire'` |
| Certificate renewal errors | `docker compose logs web \| grep -iE 'renew\|certificate\|error' \| tail -20` |
| Disk | `df -h / /media/volume`, `docker system df` |

Caddy renews the certificate by itself when about a third of its life is left. Nothing warns if that fails (no email, no scheduled job), so look at the expiry date now and then: less than about three weeks left means renewal is failing. Check DNS, ports 80 and 443 and the `web` log.

Old images and build cache fill the root disk over time: `docker image prune` and `docker builder prune` remove them without touching data. Container logs are not rotated.

## Snapshots

By hand, before inviting users and before any update with a new migration. A stopped stack gives consistent database files:

```bash
docker compose stop && sync
```

Pouta UI → Volumes → the 80 GB volume → Create Snapshot (confirm "force", as it is attached); name it `aity-<date>-<reason>`; wait for "Available".

```bash
docker compose start
```

Delete old snapshots by hand. A snapshot holds the volume only: not `master.key`, `.env` or the other secrets.

## Restore a snapshot

Tried successfully on this VM (December 2026). Everything written after the snapshot is lost.

1. Pouta UI → Volumes → Snapshots → create a **new volume** from the snapshot. Keep the old volume until the result is checked.
2. `docker compose down && sudo umount /media/volume`
3. Pouta UI: detach the old volume, attach the new one.
4. `lsblk -f`; if the device is no longer `/dev/vdb`, change `/etc/fstab`. Then `sudo mount /media/volume && mountpoint /media/volume`.
5. `docker compose run --rm backend alembic upgrade head` (no change if the schema already matches the code).
6. `docker compose up -d`, then the ready check, a login and an existing session.

The restored database keeps the password it had at the snapshot. If `.env` differs, set it again as under [database password](#database-password).

## Roll back the code

Tried successfully on this VM (December 2026). Commits before the W8 compose stack (`0b7a3cc`) cannot be run this way.

```bash
git log --oneline -10
git diff --stat <old-commit> HEAD -- src/aity_web/db/migrations/versions
```

If migrations are listed, the older code needs the older schema. Either restore the snapshot taken before the update, or downgrade **before** checking out, while the image still has the newer migrations: `docker compose run --rm backend alembic downgrade <revision>` (for example `0004`). A downgrade drops what the newer columns held. Then:

```bash
git checkout <old-commit>
docker compose up -d --build
# later, back to normal: git checkout dev
```

## Rebuild the VM

The volume survives; the secrets and `.env` do not.

1. New VM: security group, SSH, Docker as above. Attach the volume, add the `fstab` line and mount it. **No `mkfs`.**
2. Checkout; write `master.key` from the password manager (same owner and mode); generate a new `jwt_secret` and `invite_code`; write a new `.env`.
3. Point the A record at the new floating IP.
4. `docker compose build && docker compose up -d postgres`, set the [database password](#database-password), then migrate and `docker compose up -d`.

Certificates and the model are already on the volume.

## Changes

### Invite code

```bash
python3 -c "import secrets;print(secrets.token_urlsafe(24))" | sudo tee /opt/aity/secrets/invite_code >/dev/null
docker compose restart backend
```

`tee` keeps the file's owner and mode. Existing accounts are not affected.

### JWT secret

Same, with `token_urlsafe(48)` into `jwt_secret`. Everyone is logged out; use it if the secret may have leaked.

### Database password

Postgres reads `POSTGRES_PASSWORD` only when the data folder is first created, so change both:

```bash
docker compose exec postgres psql -U aity -d aity -c '\password aity'    # type the new one
nano .env                                                                # the same value
docker compose up -d postgres backend
```

### Built-in model

The new model needs its entry in `models.json` in the repository first ([model catalogue](model-catalog.md), [cache key](cache-key.md)). Then update the VM, `docker compose exec ollama ollama pull <model>`, set `AITY_OLLAMA_MODEL=<model>` in `.env` and `docker compose up -d backend`.

## If something goes wrong

| Symptom | Likely cause |
|---|---|
| backend exits, secret file `Permission denied` | secret files not owned by uid 10001 |
| uploads fail with `Permission denied` | `/media/volume/uploads` not owned by uid 10001 |
| postgres restarts, `wrong ownership` | `/media/volume/postgres` not `70:70`, mode 0700 |
| all accounts are gone | the volume was not mounted at start (see Rules) |
| `required variable POSTGRES_PASSWORD is missing` | no `.env`, or `docker compose` run from another folder |
| ready check 503, `pinned_model: fail` | model not pulled |
| `web`: ACME timeout or `NXDOMAIN` | DNS, orange cloud, or port 80 closed |
| `network ... overlaps` | 172.30.250.0/24 already used; change the subnet and `FORWARDED_ALLOW_IPS` together in `docker-compose.yml` |
