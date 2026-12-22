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

## Operate and recover

- **Access**. When the administrator's IP changes, rebuild the ZIP with the same key and the new address. Apply only a plan that updates the dedicated security list as expected. SSH key changes in metadata do not update an existing guest automatically.
- **Configuration**. Keep `/opt/twiggygenie/.env` readable only by root. Recreate the app after editing provider settings with `sudo sh -c 'cd /opt/twiggygenie/src && docker compose -p twiggygenie up -d app'`. Keep the project name to reuse the correct database volume.
- **Backups**. Export PostgreSQL with `pg_dump` to protected off-host storage and secure the encryption key separately. Verify recovery in an isolated database. Follow the [migration and recovery guide](OPERATIONS.md) before deploying schema changes.
- **Build errors**. If the release archive digest changes, verify the release contents against the pinned Git commit before updating the checksum. GitHub can [change archive compression](https://docs.github.com/en/repositories/working-with-files/using-files/downloading-source-code-archives). Keep checksum verification enabled.
- **Updates**. Cloud-init executes the bootstrap script on first boot. Updating the ZIP alone does not roll out new code. For an application update, transfer a reviewed bootstrap script with an updated release and digest to the host, take a backup, then run it as root. Confirm the public URL and recheck readiness. Preserve the database volume and secrets during rollback.
