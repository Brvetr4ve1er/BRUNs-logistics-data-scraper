# Emergencies

Commands are typed in PowerShell **as administrator**. First go to the right folder:

```powershell
cd C:\FieldHub\app\hub\deploy
Set-ExecutionPolicy -Scope Process Bypass
```

Legal remarks here are a summary, **not legal advice**. Call your lawyer early.

## A phone is lost or stolen

1. On the PC: **Phones > Shut out**, next to that phone. It can no longer send or see anything.
2. Write down when it was lost, who had it, and what the hub shows under "Last seen".
3. Ask the person: was there a screen lock? Did they use the phone's own camera or a messaging app for documents?
4. Photograph again what had not been sent. Those photos are gone.

Photos in the app are locked and open only at the office, so a finder sees none of them. If the answer to a question in point 3 is bad, treat it as a **suspected breach**.

If the phone comes back, add it again with a new code. The waiting photos can then leave.

## The PC is stolen

1. Tell the police, and note the time you found out.
2. In Cloudflare, delete the API token (your profile > API tokens). It could be used to redirect your domain.
3. Find both papers and a backup drive. Make sure none of them was taken.
4. Decide what the thief can read:

| The PC was | Then |
|---|---|
| Off, with BitLocker and a PIN | The data is unreadable without the PIN or the recovery key. Note how you know this |
| On, asleep, without a PIN, or the PIN was with it | Assume everything can be read. **Suspected breach**, see below |

5. Rebuild on another PC: next section.

In the second case the thief may also have the hub key. **The program cannot change that key yet.** Do not let phones take new photos until whoever maintains the program has solved this. Give every account a new password on the new PC.

## The PC is broken or gone

You need a backup drive, the paper with the hub key and the backup password, and a Windows 11 PC.

1. On the new PC, do steps 1 to 3 and step 5 of [install.md](install.md). Give it the **same address** as the old PC.
2. If the old PC was stolen, create a new Cloudflare token (step 4, point 4). The old one was never in the backup, so you need a new one in any case.
3. Plug in the most recent drive and run `.\restore.ps1`. It asks for the backup password and the hub key, and then opens a sample of photos to prove that they work.
4. Run `.\install.ps1` with the same host name.
5. Look at the backup date that restore showed. **Photos sent after that moment are lost,** because the phones had already deleted them. Photograph those documents again.
6. Double-click **Check the field hub**, then make a new backup.

If the hub key is refused, compare the paper letter by letter and run `.\restore.ps1` again. It continues where it stopped.

## The database is damaged

"Check the field hub" says so. The PC itself works.

```powershell
Stop-Service HubCaddy, HubWorker, HubWeb
Rename-Item C:\FieldHub\data data-damaged
.\restore.ps1
.\install.ps1
```

Keep `data-damaged` until you are sure nothing is missing. It may hold photos that are newer than the backup. Then delete it: it is full of personal data.

## "Check the field hub" shows a problem

Each line says what to do. If a service does not start again, restart the PC once, then look in `C:\FieldHub\logs`.

If the check says **the hub key is missing**, take the paper and run `.\hub.ps1 restore_check --paper-key`. Never run a command that makes a new key: the old photos would not open with it.

## A forgotten password

| Who | What to do |
|---|---|
| Someone in the team | System > Accounts and passwords > the person > reset the password. Tell them in person |
| The only administrator | `.\hub.ps1 changepassword NAME` |
| BitLocker PIN | Press Esc on the PIN screen and type the printed recovery key. Then change the PIN with `manage-bde -changepin C:` |
| Backup password | `Get-Content C:\FieldHub\secrets\backup-password.txt` |

After eight wrong passwords the hub refuses that name for 15 minutes.

**Hub key paper lost?** The PC still works, but no backup can be opened any more. The hub has no command that shows the key again. Take the second paper and copy it by hand. If both are gone, stop taking photos and ask whoever maintains the program.

## Someone leaves

The same day, in this order:

1. Ask them to send all waiting photos, and look at the phone together: « Tout est arrivé au bureau ».
2. **Phones > Shut out** for each of their phones.
3. System > Accounts and passwords > the person > untick **Active**. This signs them out and stops their phones. Do not delete the account: the access log needs the name.
4. If they knew the PIN, the backup password or the hub key: change the PIN, and take back drives and papers. The backup password and the hub key cannot be changed yet, so give them to as few people as possible.

## A suspected breach

This means: someone may have seen, copied, changed or lost clients' data. Examples are a stolen PC that was on, an unknown sign-in, a changed audit log, a document sent to the wrong person.

**Do first**

1. **Write down the date and time you found out.** The notice to ANPDP is due **within 5 days** of that moment.
2. Unplug the network cable of the PC. Do not switch it off if you believe someone is inside it: a specialist may need its memory.
3. Do not delete or repair anything.
4. Shut out phones and accounts that may be involved.
5. Make a backup on a new drive, label it, and do not use it again.

**Look**

- System > Access log: who opened, changed, exported or deleted what, and when.
- `.\hub.ps1 verify_audit --expect HASH`, with the last hash from `field-hub-audit.txt` on a backup drive. If it fails, someone rewrote the log, unless you restored an older backup since. Every backup makes this comparison too.

**Tell**

| Whom | When | Source |
|---|---|---|
| Your lawyer | Today | |
| ANPDP, the data protection authority | Within 5 days | Law 25-11, Art. 45 bis 8 |
| The people concerned | When the risk for them is high | Law 25-11, Art. 45 bis 10 |
| Your own register of breaches | Always, even for a small one | Law 25-11, Art. 45 bis 9 |

These articles stand in a part of the law about crime prevention, so it is not certain that they bind a private firm. The advice of our research is to comply anyway. ANPDP's site could not be reached while this guide was written, so look there for its current form and address, or ask your lawyer.

**Write in the notice:** what happened and when; when you found out; which kinds of documents; how many people, and how many of them children; what the finder could read; what you did; what you will change; who answers questions.
