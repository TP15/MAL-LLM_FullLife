Incident report (fictitious, for evaluation): ransomware at a regional hospital via the remote-access VPN

An attacker bought the VPN credentials of a radiology contractor on a criminal marketplace. The VPN gateway
accepted password-only logins. After connecting, the attacker scanned the internal clinical network,
found a file server with an unpatched SMB vulnerability and exploited it to gain SYSTEM rights. On the file
server the attacker found a script with the password of a domain administrator account. With this account
the attacker logged in to the domain controller, created a group policy that disabled the endpoint
protection on all Windows hosts, and deployed ransomware that encrypted the file server and the server of
the hospital information system (HIS). Before encrypting, the attacker copied patient records from the HIS
database to a cloud storage account.

Observed weaknesses: VPN without multi-factor authentication, file server patched only quarterly,
administrator passwords in scripts, no network segmentation between the VPN pool and the server network,
offline backups older than four weeks.
