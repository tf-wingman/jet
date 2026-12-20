# Adding a coding tool

Jet resolves a saved connection's `provider` ID through `CONNECTORS` in
`__init__.py`. Each adapter is a stateless singleton. Keep protocol clients,
credentials and active turns scoped to the selected connection.

## Implement an adapter

1. Add a package under `service/src/jet/connectors/`. Put protocol calls in
   `client.py` and translate between that API and Jet in `adapter.py`.
2. Implement `Connector[Remote]` from `base.py`. For tools running on a local
   or SSH account, extend `SshConnector[Remote]` and set `start_command` to a
   tuple of executable and arguments. The base supplies account verification,
   workspace resolution and file staging. Use `settings.ssh_alias` for
   `ssh.tool_command` and protocol setup. A value of `None` means to connect
   directly to a local socket or loopback port. An explicit SSH alias, even
   `localhost`, goes through OpenSSH. The connection forms also collect a label,
   optional port and optional password file.
3. Give the adapter a unique, stable `id` and a display `name`. Register an
   instance in `__init__.py` and update the installed-tool assertion in
   `service/tests/test_connectors.py`. The web and native APIs both use
   `descriptions()`. Tool names and protocol checks belong in the adapter.
4. Add protocol tests and an integration test for each supported capability.
   `FixtureTool` in `service/tests/test_connectors.py` shows how to exercise
   the contract without a live host or a production registration.

## What the adapter owns

| Operation | Adapter responsibility |
| --- | --- |
| Connect | Verify account and host with `identity`. Open and close the protocol client in `connect`. Check authentication and report the version in `probe`. |
| Browse | Return normalized threads using `summary()` from `directory`, `read`, `create` and `manage`. Return history entries with stable IDs, a user or assistant role and text. Supply a cursor when more rows are available. |
| Observe | Optionally implement `observe(remote, thread)` to report an `ObservedTurn` for external work, or `None` when idle. Change its revision when history changes. Observation must leave approvals and turn ownership with the original client. |
| Models | Return an ID, display label and list of reasoning efforts per model. Return an empty list of efforts if the tool has no such setting. |
| Send | Validate the thread before calling `stage()`. Call `record("running", turn_id=id)` when the tool acknowledges a turn. Update live reply text and decisions on the turn. Report the final state through `record()`. |
| Follow up | Implement `steer(remote, thread, turn, key, text, attachments)` if the tool accepts input while working. Submit to its native input queue and return the acknowledged turn or message ID. Call `input_delivered(turn, key)` when the provider shows that message in context. |
| Recover | Use the original request key to look up the submission in `find_turn`. Return the observed status and references, or `None` when ownership is uncertain. |
| Control | Only advertise actions that can be scoped to the active turn. Verify that a decision still belongs to that turn before sending an answer. |

Jet's runtime owns the command journal, target and thread isolation, preference
revisions, file cleanup and active jobs. It calls `find_turn` to reconcile
unconfirmed sends. Leave `retry_create` disabled unless the tool deduplicates
creation using the original key. Raise `Disconnected` on loss of confirmation
and `ConnectorError` on explicit tool errors.

The adapter sets `default_port` and `password_required` to control connection
fields. Set `native_archive` only when the tool can archive, restore and list
archived threads. Otherwise Jet keeps visibility in its local settings.

Jet serializes submissions per connection and thread. A follow-up gets its
own request key and shares the active turn's connection and lifetime. Return
`None` from `steer` only when the provider confirms that the turn ended and
the message was never accepted. Jet can then start a new turn with the same
key and staged files. Raise `Disconnected` if delivery is uncertain.

For work started outside Jet, set `ObservedTurn.steerable_id` only if the
connected runtime can accept input for that exact turn. Recheck ownership in
`run` before writing. Leave it unset for history-only sessions. The optional
`actions` list describes the older control API. Clients use the `send`
capability in the current thread snapshot for all messages.
