System description of the vendor "Example Software Ltd."

Developers work on company laptops and push code to the hosted source code platform using personal access
tokens. The repository of the agent software has a main branch (protected, two reviewers) and feature
branches (unprotected). A self-hosted CI runner builds every branch with one service account; the runner
holds the package-signing key as an environment variable. Release builds are uploaded by the runner to the
public update server, from which customer agents fetch and install updates automatically after checking the
signature.

The company's single sign-on is provided by an external identity provider. Customer support uses a hosted
ticketing service, and the update server sits behind a commercial content delivery network. The office
building's badge access system is managed by the landlord.
