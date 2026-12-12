Incident report (fictitious, for evaluation): software supply chain compromise through the CI pipeline

A developer of a software vendor installed a malicious IDE extension that stole the developer's personal
access token for the source code platform. With the token the attacker pushed a commit to a feature branch
that modified the build script. The CI runner, which executes build scripts of all branches with the same
service account, ran the modified script; the script read the package-signing key from the runner's
environment variables and sent it to the attacker. The attacker then built a backdoored release of the
vendor's agent software, signed it with the stolen key and uploaded it to the public update server, from
which customers' agents installed it automatically.

Observed weaknesses: personal access tokens without expiry, no branch protection for build scripts, CI
runners shared between branches, signing key stored as a plain environment variable, no review of
releases before publication.
