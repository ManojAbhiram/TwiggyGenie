# Twiggy Genie on Oracle Cloud

This [Resource Manager stack](../deploy/oci/main.tf) creates one `VM.Standard.E2.1.Micro` in Hyderabad with its own network and a 50 GB boot disk. Ubuntu runs Nginx in front of the Python and React monolith. PostgreSQL 17 keeps its data in a Docker volume on the same disk. The VM has 1 GB of RAM and uses a 4 GB swap file to accommodate the initial build.

This is a single-host demo. A host failure interrupts the site. Back up the database and its corresponding encryption key before replacing the instance or deleting the stack. Oracle can reclaim idle free instances.

## Prepare a stack

1. Confirm that Hyderabad is the tenancy home region. Check remaining Micro, VCN and combined boot and block storage allowances against [Oracle's Always Free limits](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm). The configuration fixes the region and shape. It cannot verify unused quotas or host availability.
2. Generate a dedicated Ed25519 key locally using `ssh-keygen -t ed25519 -f "$HOME/.ssh/twiggygenie_oci_hyd"`. Keep the private key on the administrator's device.
3. Set `ADMIN_IP` to the administrator's current public IPv4 address. From the repository root in PowerShell run

```powershell
python scripts/package_oci.py --public-key "$HOME/.ssh/twiggygenie_oci_hyd.pub" --admin-ip $env:ADMIN_IP
```

The ZIP at `.local/twiggygenie-oci.zip` contains the Terraform configuration, bootstrap script, public key and a single `/32` SSH source. Omitting `--admin-ip` closes SSH entirely. Treat the ZIP as private. Keep it, the key pair, service credentials and Terraform state out of source control.

## Provision in the console

1. In [Oracle Resource Manager](https://cloud.oracle.com/resourcemanager/stacks?region=ap-hyderabad-1) create a stack from the [local ZIP](https://docs.oracle.com/en-us/iaas/Content/ResourceManager/Tasks/create-stack-local.htm). Select Terraform 1.5.x and leave automatic apply off. For an existing Twiggy Genie stack, use **Edit** and upload the updated ZIP to that stack.
2. Run **Plan**. A new deployment adds a VCN, gateway, route table, security list, subnet and one Micro instance. Expect six additions and zero changes or removals on the first run.
3. Choose **Apply** and select the reviewed plan under **Apply job plan resolution**. If capacity is unavailable, check the stack's state and plan again later using the same stack. A partially completed apply can leave the network in place.

## Check the site

The `public_ip` output becomes available before application startup finishes. [Cloud-init](../deploy/oci/bootstrap.sh) checks the pinned GitHub archive's digest, generates the database password and Fernet key on the VM, builds the application, and seeds the supplied catalogue. The built-in assistant needs no credentials. [Email and Google sign-in](ACCOUNT_ACCESS.md) require separate provider configuration.

Use a browser to visit `https://<public_ip>/`. Check `/healthz` for `status: ok` and six cities, then open `/api/auth/options` to verify the ten-minute timeout. HTTP redirects to HTTPS. Nginx serves the public IP using a [short-lived Let's Encrypt certificate](https://letsencrypt.org/2026/03/11/shorter-certs-certbot). The systemd timer checks renewal every six hours. The app binds to host loopback on 8077. PostgreSQL has no published port.

To inspect a slow startup, connect as `ubuntu` with the dedicated SSH key. Run these commands on the new VM.

```bash
sudo cloud-init status --long
sudo tail -n 80 /var/log/cloud-init-output.log
sudo systemctl status twiggy-cert.timer twiggy-cert.service nginx
sudo journalctl -u twiggy-cert.service -n 40 --no-pager
sudo sh -c 'cd /opt/twiggygenie/src && docker compose -p twiggygenie ps'
```

## Connect a domain

The live storefront is [twiggygenie-abhiram.run.place](https://twiggygenie-abhiram.run.place/). The domain and the VM's IP address each have a certificate. HTTP and old IP links redirect to the domain. The IP's HTTPS health check remains available directly.

For a new deployment, point the DNS A record at the VM's public IPv4 address and check that no other A or AAAA records point elsewhere. Wait until the IP site works. Copy [domain.sh](../deploy/oci/domain.sh) to the VM and run it as root with the hostname and VM address.

```bash
read -r -p 'VM public IPv4 address? ' VM_PUBLIC_IP
sudo bash domain.sh twiggygenie-abhiram.run.place "$VM_PUBLIC_IP"
```

The script verifies DNS, obtains the certificate, backs up configuration under `/opt/twiggygenie/before-domain.*` and updates `PUBLIC_URL`. A temporary copy of the same image listens on loopback during the app restart. PostgreSQL stays online. Keep the backups private because they include `.env`.

The `twiggy-cert.timer` service schedule checks both certificates every six hours. [Certbot's deployment hook](https://eff-certbot.readthedocs.io/en/stable/using.html#renewing-certificates) reloads Nginx after renewal. Test domain validation with `sudo /opt/twiggygenie/acme/bin/certbot renew --dry-run --cert-name twiggygenie-abhiram.run.place`.

Sign in again after switching hosts. Configure external MCP clients with `https://twiggygenie-abhiram.run.place/mcp` directly. If enabling Google sign-in, register `https://twiggygenie-abhiram.run.place/api/auth/google/callback`.

## Continuous deployment from main

The [GitHub workflow](../.github/workflows/checks.yml) runs CI on pushes and pull requests. Only a push to `main` in `ManojAbhiram/TwiggyGenie` can start the `deploy` job. The full `checks` job, including browser checks, evaluation and the Docker build, must succeed first. A pull request, tag, branch deletion or push to any other branch cannot deploy.

The Micro makes outbound requests to GitHub. Every 90 seconds it compares the installed revision with `refs/heads/main`. When they differ, it checks the public Actions API for the latest push run at that exact commit. It requires successful checks and an active deployment job. The workflow has read-only repository access. It needs no SSH key, mail password or OAuth secret.

The [release service](../deploy/oci/release.py) builds from the verified commit, checks a temporary loopback container, then rechecks the main revision and run before switching Nginx. The database stays online. The permanent app reports its revision at [`/healthz`](https://twiggygenie-abhiram.run.place/healthz). GitHub waits up to 20 minutes for the exact revision, all six cities, the homepage and both account options. The temporary container cannot report a final revision.

### Install on a replacement host

1. Complete the initial Micro deployment and domain setup. Configure the production providers in `/opt/twiggygenie/.env` following the [account guide](ACCOUNT_ACCESS.md). Keep the production URL, database credentials and encryption key intact. `SMTP_FROM` must contain a single bare email address.
2. Transfer the reviewed [installer](../deploy/oci/install-cd.sh) and [release service](../deploy/oci/release.py) together into a root-controlled directory. From that directory run `sudo bash install-cd.sh`. The installer configures the timer and preserves the initial revision. The next qualifying push initiates rollout.
3. Monitor [Actions](https://github.com/ManojAbhiram/TwiggyGenie/actions/workflows/checks.yml) and the VM.

```bash
sudo systemctl list-timers twiggy-release.timer
sudo journalctl -u twiggy-release.service -n 50 --no-pager
sudo cat /opt/twiggygenie/active-sha
curl -fsS https://twiggygenie-abhiram.run.place/healthz
```

### Handle failed deployments

- If the build or candidate check fails, the previous container remains active. A failure during the switch triggers restoration of the previous Compose override and application image. Check the journal and live revision before retrying.
- If main moves or CI is cancelled, the VM drops the stale candidate. For a transient failure on the current main commit, rerun the failed GitHub job after diagnosing the cause. For an application regression, revert the change on main and let CI verify the revert.
- The VM requires fast-forward history and holds changes under `backend/migrations` for a planned database migration. Back up and verify a compatible restore before schema changes. Never assume switching application images will reverse a migration.
- The VM retains its trusted Compose configuration, service installer and credentials separately from the release image. Review host-level changes separately and reinstall the two CD files when updating the service. The timer requires the repository and its Actions metadata to remain publicly readable.

## Operate and recover

- **Access**. When the administrator's IP changes, rebuild the ZIP with the same key and the new address. Apply only a plan that updates the dedicated security list as expected. SSH key changes in metadata do not update an existing guest automatically.
- **Configuration**. Keep `/opt/twiggygenie/.env` readable only by root. Recreate the app after editing provider settings with `sudo sh -c 'cd /opt/twiggygenie/src && docker compose -p twiggygenie up -d app'`. Keep the project name to reuse the correct database volume.
- **Backups**. Export PostgreSQL with `pg_dump` to protected off-host storage and secure the encryption key separately. Verify recovery in an isolated database. Follow the [migration and recovery guide](OPERATIONS.md) before deploying schema changes.
- **Build errors**. If the release archive digest changes, verify the release contents against the pinned Git commit before updating the checksum. GitHub can [change archive compression](https://docs.github.com/en/repositories/working-with-files/using-files/downloading-source-code-archives). Keep checksum verification enabled.
- **Updates**. Cloud-init runs once on first boot. Use the main-branch pipeline for application updates. Rerunning the bootstrap script on a CD host can overwrite the installed Compose override.
