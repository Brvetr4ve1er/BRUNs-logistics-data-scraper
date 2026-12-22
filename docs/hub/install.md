# Install the field hub

For one Windows 11 PC in the office. Do the steps in order. You need about half a day, most of it for steps 2 and 4, and you type a few commands.

**Not proven yet:** the installer was tested on Linux with stand-ins for the parts only Windows has. This will be its first run on Windows. Use invented documents until [before-real-documents.md](before-real-documents.md) is complete.

You need:

- A Windows 11 PC with an Intel or AMD processor and 20 GB free. A network cable to the router is better than Wi-Fi.
- A domain name (step 4).
- Two USB drives for backups.
- Paper, a pen, and a place away from the PC that you can lock.

## 1. Check the Windows edition

Settings > System > About > Edition.

**Windows Home cannot ask for a PIN at start-up.** Upgrade to Pro in Settings > System > Activation. You can test on Home, but do not put real documents on it.

## 2. Turn on BitLocker with a PIN

BitLocker makes the disk unreadable to a thief. Without the PIN it can be bypassed on a stolen PC.

1. Start > type `gpedit.msc` > Enter. Open Computer Configuration > Administrative Templates > Windows Components > BitLocker Drive Encryption > Operating System Drives.
2. Open **Require additional authentication at startup**. Choose Enabled. Under "Configure TPM startup PIN" choose **Require startup PIN with TPM**. Set the other three TPM lists to "Do not allow". Click OK.
3. Start > type `BitLocker` > Manage BitLocker. If it is off for C:, turn it on, **print the recovery key**, choose "Encrypt entire drive", and wait until it has finished.
4. Start > type `PowerShell` > right-click > Run as administrator. Type this, then choose a PIN of at least 6 digits (8 or more is better). If Windows already asked you for a PIN in point 3, skip this:

   ```powershell
   manage-bde -protectors -add C: -TPMAndPIN
   ```

5. Restart. The PC must ask for the PIN before Windows starts.

If the number keys do nothing on that screen, use F1 to F9 for 1 to 9 and F10 for 0. This is normal on some keyboards.

Lock the printed recovery key away from the PC. If the PIN is forgotten or the PC is repaired, it is the only way in.

## 3. Give the PC a fixed address

Phones look for the hub at one address, so it must not change.

1. In PowerShell, type `ipconfig /all`. Note the "IPv4 Address" (for example `192.168.1.50`) and the "Physical Address" of the connection to the office network.
2. Open your router's page, usually the address shown as "Default Gateway". Find "DHCP reservation" (also "static lease", in French "bail statique" or "réservation DHCP"). Tie the physical address to the IPv4 address.
3. Settings > Network & internet > your connection > Network profile type: **Private network**. On a public network Windows blocks the phones.
4. Settings > System > Power: set sleep to **Never** when plugged in.

Do not open any port on the router. The hub must not be reachable from the internet.

## 4. Domain name and certificate

Phones only accept a hub with a real certificate, and a certificate needs a real name. The name points to your office address. Nobody outside the office can use it.

1. Buy a domain name from any seller that lets you change its name servers. The hub's name will be public in certificate lists, so choose one that says nothing about clients.
2. Make a free account at cloudflare.com and turn on two-step sign-in. Add the domain, then enter the two name servers Cloudflare shows at the place where you bought the domain. This can take a day.
3. In Cloudflare, open the domain > DNS > Records > Add record:

   | Type | Name | IPv4 address | Proxy status |
   |---|---|---|---|
   | A | `hub` | the address from step 3 | **DNS only** (grey cloud) |

   With the orange cloud, nothing works.
4. Create the token the installer needs: your profile > API tokens > Create token. Use the "Edit zone DNS" template, or start from scratch. It needs two permissions, for **this one domain only**: Zone > DNS > **Edit** and Zone > Zone > **Read**. Copy the token. Cloudflare shows it once.

Whoever has this token can redirect your domain. Do not send it to anyone or save it in a file. The installer keeps it where only administrators and the HTTPS service can read it.

## 5. Get the program

1. Install Git from git-scm.com with its normal settings.
2. Ask whoever maintains the program for its address and the **version tag** to install, such as `v1.0.0`.
3. In PowerShell as administrator, with your address and tag:

   ```powershell
   git clone --branch v1.0.0 PROGRAM-ADDRESS C:\FieldHub\app
   ```

The folder must be exactly `C:\FieldHub\app`. The hub runs under its own accounts, which cannot read your personal folders.

## 6. Run the installer

```powershell
powershell -ExecutionPolicy Bypass -File C:\FieldHub\app\hub\deploy\install.ps1
```

It stops at the first problem and says why. Correct that and run the same line again. It is safe to repeat: it keeps your data, your key and your answers.

| It asks | You answer |
|---|---|
| Host name | `hub.your-domain`, without `https://` |
| Delete closed families after how many days | The number in your ANPDP declaration. While testing, `0` (never) |
| Cloudflare API token | Paste it with a right-click. It stays hidden |
| User name, email, password | The first administrator. At least 15 characters: four or five random words. The email may stay empty |
| The hub key, typed back from the paper | See below |

**The hub key.** The installer shows a line that starts with `AGE-SECRET-KEY-1`. It opens every photo. Write it on paper **twice** and type it back from the paper. Do not photograph it, print it or save it. Put the two papers in two different locked places, neither beside the PC. **Without this paper, no backup can ever be opened,** and the hub never shows the key again.

Lines marked `OK` are good. Lines marked `LOOK` need you, but do not stop the installation.

## 7. Accounts

On the PC, open `https://hub.your-domain` and sign in. Then System > **Accounts and passwords** > Add user. One account per person, never shared.

| Role | Can do |
|---|---|
| Field | Photograph with an enrolled phone. No office pages |
| Reviewer | Check and approve documents |
| Admin | Everything: also accounts, phones, exports and deletion. Give this role to very few people |

## 8. The first phone

Connect the phone to the office Wi-Fi. On the PC: **Phones > Add a phone**, choose the person, and follow the steps on both screens. The code works once, for ten minutes. Send one test photo and look for it in the Inbox.

## 9. The first backup

1. Plug in the first USB drive. Files already on it stay.
2. Double-click **Back up the field hub** on the desktop. Windows asks for administrator rights; the evening backup needs them too.
3. The first time, it shows a **backup password**. Write it on both papers, next to the hub key, and type it back.
4. When it says so, unplug the drive.
5. Do the same with the second drive. It uses the same password.

Keep one drive outside the office and swap them every week. Deleted families disappear from a drive after about two months, but only if you keep using that drive.

**What is on the drive:** a copy of the database and all photos, encrypted. The hub key is deliberately not there. A thief with the drive and the backup password could read names and numbers, but no photo.

## 10. Prove it

1. Restart the PC and enter the PIN. Without signing in to Windows, send a photo from the phone. It must arrive.
2. Double-click **Check the field hub**. Correct what it lists.
3. Rehearse a restore with a drive plugged in, using only the paper:

   ```powershell
   cd C:\FieldHub\app\hub\deploy
   powershell -ExecutionPolicy Bypass -File .\restore.ps1 -Target C:\HubRestoreTest
   ```

   It must say "The drill worked". Then delete the test folder with the line it shows.

## Phones cannot find the hub

First, on the PC, double-click **Check the field hub**. If it finds nothing wrong, the phone or the router is the cause.

**1. Is the phone on the office Wi-Fi?** Not on mobile data, and not on a "guest" Wi-Fi, which usually cannot reach PCs.

**2. Does the name lead to the PC?** In PowerShell:

```powershell
nslookup hub.your-domain
nslookup hub.your-domain 1.1.1.1
```

| First line | Second line | Meaning |
|---|---|---|
| The PC's address | The PC's address | The name is fine. Go to 3 |
| Nothing | Nothing | The record in step 4 is missing or not active yet |
| Nothing | The PC's address | The router hides it. See below |
| Another address | The same address | The PC's address changed. Repeat step 3 or correct the record |

**The router hides it.** Many routers refuse names that point to an address inside the office. They call it "DNS rebinding protection". Try in this order:

1. In the router, look for "DNS rebind protection" and add `hub.your-domain` as an exception.
2. Or look for "local DNS", "static DNS" or "hosts", and enter the name with the PC's address. This also keeps the hub working when the internet is down, so it is worth doing in any case.
3. Or, in the router's DHCP settings, give `1.1.1.1` as the DNS server.

Then switch the phone's Wi-Fi off and on. If the router can do none of these, use another router.

**3. Is the network private?** Look again at step 3, point 3.

**4. Does the phone warn about the certificate?** Look at the end of `C:\FieldHub\logs\HubCaddy.err.log`. The usual causes are a wrong token or no internet. For a new token, run install.ps1 with `-NewToken` at the end.

## Update

Update only when whoever maintains the program gives you a version tag:

```powershell
cd C:\FieldHub\app\hub\deploy
powershell -ExecutionPolicy Bypass -File .\update.ps1 -Tag v1.1.0
```

It makes a backup first, so plug in the drive. If the new version does not work, it brings back the old program and the old data by itself. Phones keep their photos meanwhile.

## Good to know

- **Port 80 stays closed.** Always type `https://` the first time. A closed port cannot be used to send people to a false page.
- **Printed Arabic is not read automatically.** That needs a separate program, which this installer does not install. People type those fields.
- Any other command: `C:\FieldHub\app\hub\deploy\hub.ps1 COMMAND`, for example `hub.ps1 changepassword NAME`.
- Service problems are in `C:\FieldHub\logs`.
- To see the backup password again: `Get-Content C:\FieldHub\secrets\backup-password.txt`, as administrator.
