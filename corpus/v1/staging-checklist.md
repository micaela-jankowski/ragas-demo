# Staging validation checklist

Run in the staging environment before any production gateway is upgraded. The controls team owns this checklist.

## Before the upgrade

- [ ] Restore the latest production gateway backup (`.gwbk`) into staging.
- [ ] Record the current version of each gateway.
- [ ] Confirm that the staging HMI panel can write a test setpoint.

## After the upgrade

- [ ] The gateway starts and all modules are licensed and running.
- [ ] Gateway Network connections are approved on both sides and show as connected.
- [ ] Tag history from remote gateways arrives at the central history gateway with no gaps.
- [ ] OPC UA clients trust the new server certificate and reconnect.
- [ ] The staging HMI panel can write a test setpoint. If the write fails, check whether the panel connects as an anonymous OPC UA client.
- [ ] Alarm pipelines send a test notification.

## Sign-off

- [ ] Attach the checklist results to the change request.
- [ ] The controls lead signs off on the staging results before the production upgrade is scheduled.
