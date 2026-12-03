# Line 3 gateway upgrade runbook

Owner: Line 3 operations. Fictional plant runbook used for the upgrade assistant demo.

## Gateways in scope

| Gateway | Role | Current version |
| --- | --- | --- |
| `HIST-GW-01` | Central history gateway | 8.1.44 |
| `L3-GW-01` | Line 3 production gateway, sends tag history to `HIST-GW-01` | 8.1.44 |
| `PKG-GW-02` | Line 3 packaging gateway, sends tag history to `HIST-GW-01` | 7.9.21 |

## Maintenance window

- Upgrades run only during the Line 3 maintenance window: Sunday 02:00–06:00 plant local time.
- The go/no-go decision for rollback is at 05:00. If the upgraded gateways are not validated by then, roll back.

## HMI panels

- The six Line 3 HMI panels write setpoints to `L3-GW-01` through its OPC UA server.
- The panels connect as anonymous OPC UA clients. They have no user accounts on the gateway.

## Approvals

- The controls lead and the Line 3 production supervisor both sign off before the upgrade starts.
- Production does not restart until the staging validation checklist is complete and the controls lead signs off.

## Rollback

1. Stop the upgraded gateway.
2. Reinstall the previous Ignition version.
3. Restore the gateway backup (`.gwbk`) taken before the upgrade.
4. Confirm that the HMI panels can write setpoints, then notify the production supervisor.
