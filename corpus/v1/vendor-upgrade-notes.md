# Ignition 8.3 upgrade notes (summary for plant engineering)

Paraphrased from the vendor's 8.1 → 8.3 upgrade guide for internal use. Check the vendor guide for the full details.

## Supported upgrade path

- Ignition 8.3 supports direct upgrades from 8.1 only.
- Gateways on 7.9 must upgrade to 8.1 first, then to 8.3 (7.9 → 8.1 → 8.3). A direct 7.9 → 8.3 upgrade is not supported.
- Take a gateway backup (`.gwbk`) before each upgrade step.

## Upgrade order

- When gateways send tag history to a central history gateway over the Gateway Network, upgrade the central history gateway first, then the remote gateways that send history to it.
- Upgrade one gateway at a time and confirm it is healthy before you start the next.

## Gateway Network security

- In 8.3, Gateway Network connections use two-way authentication by default.
- After the upgrade, each connection must be approved on both gateways before it carries data, including remote history.

## OPC UA changes

- Anonymous OPC UA clients get read-only access to the built-in OPC UA server by default in 8.3. Any client that writes as an anonymous user loses write access after the upgrade until it is set up with a user account, or an administrator grants anonymous write access.
- The upgrade generates new OPC UA server certificates. Clients that connect to the gateway must trust the new certificate before they can reconnect.
