System description of the online shop "Example Shop"

The shop's office network (office LAN) connects the employee laptop of Alice and the database
server. Alice uses her laptop daily and logs in with her personal account "alice". An administrator
account "admin" is valid on both the laptop and the database server; its password is cached in the
memory of Alice's laptop because the administrator used it for maintenance. The database server
stores the customer database with names, addresses and order histories. Payments are processed by
an external payment provider that the shop integrates via a hosted payment page. Security updates
are installed on the laptop automatically; the database server is patched manually. There is no
multi-factor authentication and data at rest is not encrypted.
