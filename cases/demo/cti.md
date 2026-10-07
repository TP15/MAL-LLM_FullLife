Incident report (fictitious, for demonstration): credential phishing at an online shop

An attacker sent a phishing e-mail to an employee of a small online shop. The e-mail linked to a
fake single-sign-on page; the employee entered their username and password. With the stolen
password the attacker logged in to the employee's workstation over the office network. From the
memory of the workstation the attacker extracted cached administrator credentials, logged in to the
database server with them, and read the customer database. The customer records were then copied
to an external server.

Observed weaknesses: no multi-factor authentication, administrator credentials cached on
workstations, customer data stored unencrypted. The database server also ran software with a
known remote vulnerability for several weeks. Security awareness training had not taken place.
