System description of the hospital "St. Example Clinic"

Remote users connect through a VPN gateway that places them in the VPN address pool; this pool is routed
to the clinical server network without filtering. Two accounts are relevant for remote access: the account
of the radiology contractor and the account of an internal IT administrator. The clinical server network
contains the file server (Windows Server, SMB shares for all departments, updated quarterly), the domain
controller (Active Directory, holds the domain administrator account) and the HIS server, which runs the
hospital information system and its patient database. A deployment script on the file server contains the
domain administrator password in plain text. The workstations of the ward nurses are domain members and run
endpoint protection.

Medical devices (infusion pumps on the wards, connected over a separate wireless network) and the
building's heating and ventilation control are operated by external vendors. Patient data is also
exchanged with the regional health insurance via a national e-health connector appliance. Backups are
written weekly to tapes that are stored off-site.
