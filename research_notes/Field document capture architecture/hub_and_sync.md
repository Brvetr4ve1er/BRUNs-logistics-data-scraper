# Office hub server and sync architecture (checked 22 December 2026)

**[tested]** = run today in a Linux sandbox, not on Windows. **[inspected]** = read in the package or binary. Table cells without a link, and all Inferences, are my judgement. These sources were read only as search summaries, not opened: PowerSync licence, ElectricSQL blog, Zero self-hosting, CA/Browser Forum, Tailscale privacy blog, Cloudflare limits, nodetonet, Microsoft signing, Windows 10 updates.

## 1. Which backend framework gives the most security for the least custom code?

### Takeaway
Django 6.1 plus Django Ninja. It is the only candidate that ships login, CSRF, admin and migrations together, and Ninja adds typed API contracts. Plan one upgrade to 6.2 LTS in 2027.

### Cited Findings

| Framework | Latest release | Login / CSRF / admin / migrations | Notes |
|---|---|---|---|
| Django | [6.1.4, 2 Dec 2026](https://pypi.org/project/Django/) | All four included | 6.1 supported to Dec 2027; 6.2 LTS due Apr 2027, supported to Apr 2030; 5.2 LTS to Apr 2028 ([support table](https://www.djangoproject.com/download/)) |
| + Django Ninja | [1.8.0, 8 Nov 2026](https://pypi.org/project/django-ninja/) | Reuses Django sessions; cookie auth enforces CSRF by default [inspected] | Typed schemas and OpenAPI; declares Django 6.1 and Python 3.15 support |
| + DRF | [3.18.3, 6 Oct 2026](https://pypi.org/project/djangorestframework/) | Reuses Django | Workable alternative |
| Litestar | [2.25.0, 18 Oct 2026](https://pypi.org/project/litestar/) | [Sessions, JWT and CSRF](https://litestar.dev/); no admin found | Status of v3 not verified |
| FastAPI | [0.168.4, 21 Dec 2026](https://pypi.org/project/fastapi/) | No CSRF middleware in the package [inspected] | Still 0.x |
| Flask | [3.1.3, 19 Feb 2026](https://pypi.org/project/Flask/) | Add-ons needed | Current framework |

- Django 6.0 added built-in [Content Security Policy and template partials](https://docs.djangoproject.com/en/6.1/releases/6.0/). Partials suit the existing HTMX pages.
- The admin is [meant for internal management by trusted users](https://docs.djangoproject.com/en/6.1/ref/contrib/admin/), not as the whole front end.
- Django 6.1 supports [Python 3.12 to 3.15](https://docs.djangoproject.com/en/6.1/faq/install/) (3.15 from 6.1.3).

### Inferences
- Use the admin for users, devices and audit records. Keep HTMX for the review screens.
- With FastAPI, one developer would have to assemble login, CSRF, user management and migrations: exactly the pieces missing today.
- Existing Pydantic models carry over to Ninja.

### Gaps
- I found no measurement of developer effort. This ranking rests on included features.

## 2. SQLite or PostgreSQL, and is a vector database justified?

### Takeaway
One SQLite file in WAL mode is enough for one hub and 50 users. Drop ChromaDB. Use FTS5 for search and add sqlite-vec only if semantic search proves useful. Ship a Python build with a patched SQLite.

### Cited Findings
- SQLite says sites under [100,000 hits a day "should work fine"](https://www.sqlite.org/whentouse.html). It allows one writer at a time per file, and most writes take milliseconds.
- In WAL mode [readers and the writer do not block each other](https://www.sqlite.org/wal.html). WAL does not work over a network filesystem.
- **Power cuts:** with `synchronous=NORMAL`, committed transactions [may roll back after a power failure](https://www.sqlite.org/wal.html). `FULL` syncs on every commit.
- **Rare corruption bug:** the ["WAL-reset" bug](https://www.sqlite.org/wal.html) affects SQLite 3.7.0 to 3.51.2 when two connections write or checkpoint at the same instant, as a web process plus a worker could. SQLite calls it very unlikely, but advises upgrading. Fixed in 3.51.3 (13 Mar 2026), 3.50.7 and 3.44.6.
- **The Python installer matters** [inspected today, Windows x64 builds]:
  - [python.org 3.14.11](https://www.python.org/ftp/python/3.14.11/) bundles SQLite **3.50.4, which is affected**.
  - [python.org 3.15.3](https://www.python.org/ftp/python/3.15.3/) bundles 3.53.4, which is fixed.
  - Python 3.14.11 installed by [uv](https://pypi.org/project/uv/) bundles a build dated 7 Dec 2026, which is fixed.
- To reduce "database is locked" errors, Django recommends [`transaction_mode: IMMEDIATE`, a longer `timeout` and short transactions](https://docs.djangoproject.com/en/6.1/ref/databases/).
- PostgreSQL 19 is [supported to Nov 2031](https://endoflife.date/postgresql).
- sqlite-vec: [0.1.9, 31 Mar 2026](https://pypi.org/project/sqlite-vec/), still pre-1.0, with a Windows wheel. Searching 100,000 vectors of 384 dimensions took about 49 ms per query on 4 CPU cores [tested].
- ChromaDB's required dependencies include [onnxruntime, grpcio, kubernetes and OpenTelemetry](https://pypi.org/project/chromadb/) (1.5.9, 5 May 2026).
- [pgvector](https://pypi.org/project/pgvector/) requires PostgreSQL.

### Inferences
- PostgreSQL adds a second service to patch, secure and back up. Its benefit here, many concurrent writers, is not needed.
- Move to it if there is more than one hub machine, or if lock errors persist once OCR runs outside transactions.
- Refuse to start if `sqlite3.sqlite_version_info < (3, 51, 3)`.
- Merge the two SQLite files, so a document and its job commit together.

### Gaps
- No load test with 50 users was done.

## 3. Which durable job queue works without Redis on Windows?

### Takeaway
Use a `job` table with a lease in the same SQLite file, and one worker process. No SQLite-backed library I checked recovers a job by itself after a hard kill.

### Cited Findings

| Option | After a crash mid-job | Windows |
|---|---|---|
| Django 6.1 built-in Tasks | Defines and queues tasks only. Built-in backends are [for development and testing](https://docs.djangoproject.com/en/6.1/topics/tasks/) | n/a |
| [django-tasks-db 0.13.0](https://pypi.org/project/django-tasks-db/) (28 Aug 2026) | **Stuck as RUNNING.** No heartbeat or reclaim code [inspected]; a killed job was never picked up again [tested] | Not documented |
| [Huey 3.5.5](https://pypi.org/project/huey/) with SQLite (11 Dec 2026) | **Lost.** Docs: mid-execution tasks ["are lost and will not be retried automatically"](https://huey.readthedocs.io/en/latest/guide.html). Confirmed with `retries=3` and `fsync` on [tested] | [No multi-process workers](https://huey.readthedocs.io/en/latest/consumer.html) |
| [Procrastinate 3.12.0](https://pypi.org/project/procrastinate/) (19 Nov 2026) | Recoverable: [heartbeats plus a periodic retry task you add](https://procrastinate.readthedocs.io/en/stable/howto/production/retry_stalled_jobs.html) | ["should primarily be used for development purposes only"](https://procrastinate.readthedocs.io/en/stable/howto/basics/windows.html); no automated Windows tests; needs PostgreSQL |
| Own SQLite table with a lease | **Recovered.** The job restarted on attempt 2 once its lease expired [tested] | Standard Python only |

- Huey 3.5.5 adds [leases](https://github.com/coleifer/huey/blob/master/CHANGELOG.md) only through a separate Go storage server.

### Inferences
- The table needs: unique job key, state, attempts, `lease_until`, `run_after`, last error. One atomic `UPDATE … RETURNING` claims a job. My test version took about 30 lines.
- Renew the lease while a job runs. After three attempts, show "needs attention", so one bad file cannot crash the worker forever.
- Jobs must be safe to run twice: key results by document and pipeline version.
- Keep the worker in its own process, so an OCR crash leaves the web UI running.
- Shortcut: django-tasks-db with one worker that resets RUNNING rows at startup. You would still add retries and a cap.

### Gaps
- My tests killed the process; they did not simulate power loss.

## 4. Does phone-to-hub capture need a sync engine or CRDT?

### Takeaway
No. Captures are created once on one phone and corrected only on the hub, so there are no conflicts to merge. A plain outbox with retry-safe uploads is enough.

### Cited Findings

| Engine | Licence and status | Why not here |
|---|---|---|
| PowerSync | Service [FSL (source-available), client SDKs Apache-2.0](https://powersync.com/legal/licensing-terms); [self-hosted Open Edition is GA](https://docs.powersync.com/resources/feature-status.md) | Source must be Postgres, MongoDB, MySQL or SQL Server. SQLite is not listed |
| ElectricSQL | [Apache-2.0 client, 1.5.28](https://www.npmjs.com/package/@electric-sql/client); self-hostable | [Does not sync writes](https://electric-sql.com/blog/2024/11/21/local-first-with-your-existing-api); needs Postgres |
| Zero | [Apache-2.0, 1.13.0, Dec 2026](https://www.npmjs.com/package/@rocicorp/zero); [self-hostable, Postgres 15+](https://zero.rocicorp.dev/docs/self-host) | ["does not support offline writes"](https://zero.rocicorp.dev/docs/connection) |
| Replicache | [Maintenance mode](https://replicache.dev/); users pointed to Zero | No future |
| RxDB | [Apache-2.0 core, 17.7.2, Dec 2026](https://www.npmjs.com/package/rxdb) | Client database; two-way replication not needed |
| CouchDB / PouchDB | [CouchDB 3.5.4](https://couchdb.apache.org/); [PouchDB 9.0.0, June 2024](https://www.npmjs.com/package/pouchdb), Apache-2.0 | Works offline both ways, but adds a second database and permission model |

- UUIDv7 is in Python's standard library [from 3.14](https://docs.python.org/3/library/uuid.html).
- tus is [stable at 1.0.0](https://tus.io/protocols/resumable-upload), with optional per-chunk checksums. The JS client is [4.3.1, Jan 2025](https://www.npmjs.com/package/tus-js-client). The maintained Python server I found, [tuspyserver](https://pypi.org/project/tuspyserver/), is for FastAPI only.
- The IETF resumable upload specification is [still a draft (-15, Nov 2026)](https://datatracker.ietf.org/doc/html/draft-ietf-httpbis-resumable-upload-15), not an RFC.

### Inferences
Recommended protocol:
1. The phone saves the capture with a UUIDv7, SHA-256, time and device ID, marked `pending`.
2. It sends `PUT /api/v1/captures/{uuid}` with the hash and a per-device token.
3. The hub writes a temporary file, verifies the hash, flushes to disk and renames it. It then inserts the capture and its job in **one** transaction, and only then replies with success.
4. Same ID and hash returns success again. Same ID with a different hash returns 409.
5. The phone deletes its copy only after a success reply containing the matching hash.
6. Status flows back read-only: `GET /captures?since=cursor`.

- Photos of a few MB can be resent whole. Add tus only if field tests show repeated failures.
- If photos are encrypted on the phone to the hub's public key, hash the encrypted bytes for transport.

### Gaps
- Real upload failure rates on the users' mobile networks are unknown.

## 5. How should phones reach the hub from outside?

### Takeaway
Start with office Wi-Fi only. Add Tailscale Standard for people who must sync from outside. Avoid Cloudflare Tunnel: Cloudflare sits in the middle of the TLS connection.

### Cited Findings

| Option | Who can see plaintext | Behind carrier-grade NAT, dynamic IP | Cost and burden |
|---|---|---|---|
| Office Wi-Fi only | Nobody outside | Not affected | None. Photos wait on phones |
| **Tailscale** (client [1.106.7, 16 Dec 2026](https://pkg.go.dev/tailscale.com)) | Phone and hub only. [Relays carry encrypted data](https://tailscale.com/blog/how-nat-traversal-works). The company sees [device names, IPs and which nodes connect](https://tailscale.com/blog/tailscale-privacy-anonymity) | Works; falls back to relays | [$8 per user per month; the free plan is non-commercial only](https://tailscale.com/pricing) |
| Tailscale Funnel | [Relays do not decrypt; TLS ends on your device](https://tailscale.com/kb/1223/funnel) | Works (inferred: relayed) | All plans; bandwidth capped; endpoint is public |
| Headscale [0.29.9, 22 Dec 2026](https://pkg.go.dev/github.com/juanfont/headscale) | Endpoints only | Works | Needs a [Linux/BSD server with a public IP and port 443](https://headscale.net/stable/setup/requirements/) |
| NetBird self-hosted [0.85.2, 17 Dec 2026](https://pkg.go.dev/github.com/netbirdio/netbird) | Endpoints only (relay detail not verified) | Works | Needs a [public Linux VM, 2 GB RAM, domain, Docker](https://docs.netbird.io/selfhosted/selfhosted-quickstart) |
| Plain WireGuard, or port forwarding + Caddy | Endpoints only | **Fails** behind carrier NAT without a public address; needs dynamic DNS | Free; open router port |
| Cloudflare Tunnel | **Cloudflare** | Works | [100 MB request limit on Free](https://developers.cloudflare.com/workers/platform/limits/) |

- Cloudflare: the visitor-to-Cloudflare and Cloudflare-to-origin links are [two separate connections](https://developers.cloudflare.com/ssl/origin-configuration/ssl-modes/), and [Cloudflare presents the edge certificate](https://developers.cloudflare.com/ssl/concepts/). A competitor comparison says its [edge decrypts tunnelled HTTP](https://nodetonet.com/vs/cloudflare-tunnel). I found no Cloudflare page saying so in those words.
- Tailnet Lock, which stops a compromised coordination server adding devices, is [only on the Personal and Enterprise plans](https://tailscale.com/kb/1226/tailnet-lock), not Standard.
- On Windows, [`--unattended`](https://tailscale.com/kb/1080/cli) keeps Tailscale running after the user logs out.

### Inferences
- 2 to 50 Tailscale users cost $16 to $400 a month. Only people who sync from outside need a seat.
- Because Standard lacks Tailnet Lock, never treat "on the VPN" as "logged in". Keep HTTPS, user login and device tokens on top, and use access rules to allow phones to reach only port 443 on the hub.
- Headscale or NetBird means renting and maintaining a public server, for a small privacy gain.
- Funnel is the fallback if a VPN app on phones proves impractical. Expose only the upload API.
- Wi-Fi only has the smallest attack surface. Its cost is unsynced photos on a lost phone.

### Gaps
- Whether the office connection is behind carrier-grade NAT is unknown. Compare the router's WAN address with the public address.

## 6. How do we get trusted HTTPS on an office PC?

### Takeaway
Buy one cheap domain, point a hostname at the hub's private address, and let Caddy obtain certificates by DNS-01. Phones then trust the hub with nothing installed and no open ports.

### Cited Findings
- The DNS challenge ["does not require any open ports"](https://caddyserver.com/docs/automatic-https), but needs DNS provider access. Caddy is at [2.11.9, 4 Nov 2026](https://pkg.go.dev/github.com/caddyserver/caddy/v2); provider support comes as [add-on modules](https://pkg.go.dev/github.com/caddy-dns/cloudflare).
- **Shorter lifetimes:**
  - Industry maximum: [200 days since 15 Mar 2026, 100 days from 15 Mar 2027, 47 days from 15 Mar 2029](https://cabforum.org/2025/04/11/ballot-sc081v3-introduce-schedule-of-reducing-validity-and-data-reuse-periods/).
  - Let's Encrypt default: [64 days from 10 Feb 2027, 45 days from 16 Feb 2028](https://letsencrypt.org/2025/12/02/from-90-to-45.html).
- Let's Encrypt **IP address certificates** are [generally available but last 160 hours](https://letsencrypt.org/2026/01/15/6day-and-ip-general-availability). They need [HTTP or TLS-ALPN validation, not DNS](https://letsencrypt.org/2025/07/01/issuing-our-first-ip-address-certificate).
- DNS-PERSIST-01, a set-once DNS record, is **not live** at Let's Encrypt. Staff said on 11 Dec 2026 that [work is paused](https://community.letsencrypt.org/t/is-there-a-current-timeline-for-dns-persist-01-in-production/254629).
- **Tailscale certificates:** the [private key stays on your machine; machine names appear in public logs](https://tailscale.com/kb/1153/enabling-https). Caddy [fetches them automatically](https://caddyserver.com/docs/automatic-https).
- **Private CA:** tools are step-ca ([0.31.0, 16 Dec 2026](https://pkg.go.dev/github.com/smallstep/certificates)) and mkcert ([1.4.4, April 2022](https://pkg.go.dev/filippo.io/mkcert)).
  - iPhone: install a profile, then [enable full trust by hand](https://support.apple.com/en-us/102390), unless managed by MDM.
  - Android: apps targeting Android 7 or later [ignore user-installed CAs by default](https://developer.android.com/privacy-and-security/security-config). A native app can bundle its own CA.
- **Pinning:** Android advises [a backup key](https://developer.android.com/privacy-and-security/security-config), or a key change forces an app update.
- Android 17: apps targeting API 37 must request [local network permission](https://developer.android.com/privacy-and-security/local-network-permission). Without it, connections typically time out.

### Inferences
- IP certificates do not help: a private LAN address cannot be validated from the internet.
- A web app's stored data belongs to one hostname, so use **one** hostname everywhere. Suggested: the public DNS record points to the hub's reserved LAN address, and the hub shares that single address as a Tailscale route. The same URL then works in the office without VPN, and outside with it. Tailscale documents [Windows as a subnet router](https://tailscale.com/kb/1019/subnets), but pilot this first.
- Use a neutral hostname, because certificate logs are public. Restrict the DNS token to one zone.
- Some routers block public names that resolve to private addresses. Test this.
- Skip pinning in version one: the outage risk outweighs the gain. Alert when a certificate has under 14 days left.

### Gaps
- The one-hostname routing design is untested on Windows, iPhone and Android.

## 7. How should it be packaged, updated and backed up on Windows?

### Takeaway
Run three native Windows services (Caddy, web, worker) from a uv-locked environment, with a scripted update and rollback. Back up with SQLite's online backup, then encrypted restic to office-owned disks.

### Cited Findings
- **Docker Desktop:** free below [250 employees and $10M revenue; requires 8 GB RAM; does not start automatically after installation](https://docs.docker.com/desktop/setup/install/windows-install/).
- **uv** is at [0.14.0, 17 Dec 2026](https://pypi.org/project/uv/).
- **WinSW** [2.15.0, 12 Dec 2026](https://www.nuget.org/packages/WinSW) (MIT) is maintained. **NSSM's** [last stable release is from 2014](https://nssm.cc/download), with a 2017 pre-release.
- **Signing:** Microsoft's service costs [$9.99 a month](https://azure.microsoft.com/en-us/products/artifact-signing). An unofficial, AI-generated Q&A answer says [new sign-ups are restricted](https://learn.microsoft.com/en-us/answers/questions/5810735/cant-create-a-new-trusted-signing-individual-ident). Not verified.
- **Waitress** [3.0.2, Nov 2024](https://pypi.org/project/waitress/) is a pure-Python web server that supports Windows.
- **Windows 10** is past normal support. Business security updates reportedly cost [$61 per device in year one and $122 in year two](https://www.techrepublic.com/article/news-windows-10-esu-cheat-sheet/).
- **Litestream** [0.5.21, 14 Dec 2026](https://pkg.go.dev/github.com/benbjohnson/litestream): release notes say Windows is ["NOT an officially supported platform"](https://newreleases.io/project/github/benbjohnson/litestream/release/v0.5.14).
- Python's `Connection.backup` works [while other clients use the database](https://docs.python.org/3/library/sqlite3.html).
- **restic** [0.20.0, 19 Nov 2026](https://pkg.go.dev/github.com/restic/restic) supports local, SFTP and own-server targets. [A lost password means the data is unrecoverable](https://restic.readthedocs.io/en/stable/030_preparing_a_new_repo.html).

### Inferences
- Docker's memory would compete with OCR and AI models on a 16 GB PC.
- Update script: back up, install into a new versioned folder, migrate, health-check, switch, keep the old folder. Rollback after a migration also restores the database backup.
- Bind Django to 127.0.0.1. Only Caddy listens on the network, on port 443. Run services under a low-privilege account.
- Skip [PyInstaller](https://pypi.org/project/pyinstaller/) (6.22.3) and a signed installer while there is one hub. Reconsider when selling to many sites.
- Back up the database first, then the photo folder. Photos never change and are saved before their rows, so every row in the backup has its file.
- Snapshot hourly; run restic nightly to two rotated drives or an office NAS, one kept off site. Monthly, restore automatically to a scratch folder, run `PRAGMA integrity_check` and compare file hashes. Keep the restic password on paper in a safe.
- Use Windows 11, disk encryption and a small UPS.

### Gaps
- WinSW and RAM use were not tested on the target PC.

## 8. What is the recommended hub stack?

### Takeaway
One Django app, one SQLite file, one worker and one reverse proxy. No Redis, PostgreSQL, vector database, Docker, sync engine or cloud tunnel.

### Cited Findings
Evidence is in sections 1 to 7.

| Layer | Choose | Rejected, and why |
|---|---|---|
| Python | uv-managed 3.14 | python.org 3.14.11: bundles an unpatched SQLite |
| Backend | Django 6.1 → 6.2 LTS, Ninja, HTMX | FastAPI, Flask: assemble security yourself. Litestar: no admin |
| Data | SQLite: WAL, `synchronous=FULL`, `IMMEDIATE` | PostgreSQL: extra service with no current benefit |
| Search | FTS5; sqlite-vec only if needed | ChromaDB: heavy dependencies and a second store |
| Jobs | SQLite lease table, one worker | Huey: loses jobs. django-tasks-db: jobs stick. Procrastinate: Windows for development only |
| Sync | Outbox, UUIDv7 + SHA-256, whole-file `PUT` | Sync engines: solve conflicts that do not exist here |
| HTTPS | Caddy, own domain, DNS-01 | Private CA: manual trust on each phone. IP certificates: cannot cover LAN addresses |
| Remote | Wi-Fi first, then Tailscale Standard | Cloudflare: can read traffic. WireGuard: fails behind carrier NAT. Headscale, NetBird: need a public server |
| Packaging | WinSW services + update script | Docker Desktop: RAM and complexity. NSSM: stale |
| Backup | SQLite backup + restic to own disks | Litestream: Windows unsupported |

### Inferences
Suggested order: (1) now, stop listening on 0.0.0.0 and require login; (2) Django, one database, lease queue, tested backups; (3) domain, HTTPS, device enrolment, upload API, Wi-Fi sync; (4) Tailscale pilot with two or three phones.

What would change this advice: several hubs, well over 50 active users, editing on phones, or a Linux hub (which makes Litestream and Procrastinate reasonable).

### Gaps
- Check in the real office: carrier NAT, router DNS behaviour and OCR memory use.
