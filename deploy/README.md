# Temporary AWS demo

One Python service serves both workspaces on loopback. Nginx terminates HTTPS, requires HTTP Basic authentication and replaces the caller's identity headers. There is no public application port. The host uses a dedicated encrypted volume and a shutdown timer. Keep the EC2 instance shutdown action set to terminate and the root volume set to delete on termination. Verify the timer separately after provisioning. The installer does not create cloud resources or a timer.

## Host setup

- Use a dedicated Ubuntu machine with Nginx, uv at `/opt/acme/bin/uv` and a trusted TLS certificate covering the exact host. Permit web traffic on 443. Port 80 is used for ACME and the HTTPS redirect. Limit administrative access to the operator.
- Install only the application source, lockfile, examples and deployment files under `/opt/dayzero`. Keep the sales ZIP, private keys, passwords, credentials and runtime databases outside the source tree.
- Generate a private random proxy token. In a root-only `/etc/dayzero.env`, set `DAYZERO_ORIGIN` to the HTTPS origin without a trailing slash and `DAYZERO_PROXY_TOKEN` to that token. Substitute the host and token in [nginx.conf](nginx.conf) on the server. Remove the default server and restrict the rendered configuration to root. Create `/etc/nginx/dayzero-users` with separate password hashes for `reviewer` and `controller`, readable by the Nginx worker.
- Run `sudo bash /opt/dayzero/deploy/install.sh`. The installer creates the 35-company seed 42 simulation once. Later starts check the payment ledger and reopen saved work. Check `systemctl is-active dayzero`, confirm an unauthenticated request returns 401 and check both user roles after deployment.

## State and scope

The reviewer imports a complete synthetic pack, records findings and escalates exceptions. The controller can review the evidence and lock a fully dispositioned list. These are role logins for a workshop. Individual user identity, ERP permissions and real payment execution are outside the demo.

The app stores the verified procurement ledger, archive-specific close views, review lists and active archive marker under `/var/lib/dayzero`. A ZIP can be up to 256 MiB compressed with 6,000 entries, 2,500 MiB total expanded size and 32 MiB per file. The importer expects the supplied Lenskart feed structure. On HTTPS, larger files travel in 2 MiB parts with bounded retries. Reselect the same file to resume a partial upload within one hour. The service verifies the full digest and discards uploaded ZIP bytes after processing. It keeps the previous verified close available if a new import fails.

For a demonstration, follow the [finance walkthrough](../docs/close-review.md). The journal download is an unposted draft for review. Save any needed demo artefacts before the instance expires. There are no off-host backups.
