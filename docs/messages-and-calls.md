# Conversations and phone calls

`messages.py` lets an account open every conversation it has finished and hear its phone
calls again. The all-unlocked account has finished all 1,854 conversations and 549 calls.
The opening tutorial conversation stays in `tutorial_messages.py`, which asks `messages.py`
first. An account that has finished nothing else is answered there, with the same reply bytes as
before. So is one that has not finished this conversation while the opening tutorial still runs.
One case differs: an imported official account can have finished the tutorial without a stored
reply. Its row now names the last line, as the official list did (capture 2026-09-13), so the
game no longer shows it as unread.

## What each account gets

| | All-unlocked account | Ordinary account |
| --- | --- | --- |
| Conversations | All, finished at startup by `unlock_media_messages` | Those already finished; new ones still do not arrive |
| Calls | All, already heard | 548 of 549, once their conversation is finished |
| Conversation in progress | None | Not listed; only the opening one can be played, as described above |

Both use the same handler, which reads only the rows of the snapshot. A call in the ordinary
account has one of two sources in the original masters, and nothing is guessed:

- 260 calls are inside a conversation. No choice of replies can leave them out, so they are
  Finished with it.
- 288 more unlock on exactly one `finishedMessage` condition. They become Received, which the
  game shows as an unheard call.
- `tel-hbd-mei-21-0707` has neither. The server refuses it unless an import brought it.

## What the 6.1.1 client does

Traced in the Android library; the addresses are relative virtual addresses.

| Call | Used by the client |
| --- | --- |
| `Message.ListGroup` | Rows of the message screen (`0x58ef138`) and entry of a group (`0x58dae84`). `latestTimelineInfo` must exist. An empty `lastMessageDetailId` means unread. Unread groups come first, then the newest `arrivedTime`. |
| `Message.Timeline` | Always sent with `timelineId` 0 (`0x58dfda8`). `hasNext` is never read, so there is no second page. Rows are drawn from last to first; the first row must carry the `timelineId` of ListGroup. |
| `Message.Save` | A new line was shown that is neither `lastMessageDetailId` nor an end (`0x58de960`). |
| `Message.Finish` | The end was reached and `finished` is false (`0x58dbf7c`). |
| `Message.Receive` | A scheduled conversation is due (`0x4628e68`). |
| `Message.SaveHistory` | A replayed conversation closes, with every reply chosen in it (`0x58e9828`). |
| `Telephone.CallHistory` | A call chosen in the history sheet, before it plays (`0x58de04c`). The body of the reply is not read. |
| `Telephone.Receive` | A scheduled call rings or was missed (`0x464dfcc`, `0x464c270`). |
| `Telephone.Finishes` | A call that rang by itself has ended (`0x464d190`). A replay sends nothing. |

The two history sheets and the card screen do not use these replies. They read
`User.Get.messages` with status 4 and `User.Get.telephones` with status 3 or 4 (`0x58d0fa8`,
`0x464bbb4`, `0x5162f14`). Every finished conversation and call must therefore be a snapshot row.

`selectMessageDetailIds` has two meanings. In a timeline row it selects one branch, and only
where several replies exist. In `UserMessage` it marks replies in the replay screen (`0x58ea1a8`).

## Local policies

- Gallery rows arrive one millisecond apart in master order, ending at the first start.
- A conversation without stored replies is shown with the first reply of each branch. The account
  itself stores no reply that the player did not choose.
- `SaveHistory` adds replies and never removes one. The conversation screen stays on the branch
  chosen first.
- A call arrives with its conversation and does not ring, because the original delay is not in
  the masters. A call that is already scheduled keeps its time.
- Calls give no reliability: the `Telephone` table has no value for it.
- A repeated request gets its rows again, because the game may ask again after a lost reply.
  `ListGroup` therefore sends every call of the account. For the all-unlocked one this is 24 KB
  and about 5 % of the time of that reply.

## With the other features

Messages save the snapshot by themselves instead of through `FeatureContext.mutate`, so nothing
settles after them. Nothing has to: no mission, title or condition reads calls or stored replies,
and this module never finishes a conversation. 42 titles wait for a finished conversation. An
account that has finished one gets the title as a gift with its next action, usually the login.
A later feature that delivers new conversations must finish them through `FeatureContext.mutate`,
so that their titles arrive with the same reply.

## Cost

Measured on a desktop with the pure-Python protobuf of the phone apps, before and after the 2,403
new rows of the media account:

| | Before | After |
| --- | ---: | ---: |
| `User.Get` of the media account | 362 KB | 457 KB |
| Repeated start of its preparation | 1.1 s | 1.4 s |
| `Home.Enter` / `Home.Login` | 0.12 / 0.14 s | 0.13 / 0.18 s |
| Highest memory during a repeated start | 141 MB | 160 MB |

`Message.json` holds 12 MB, and its parsed rows would take over 80. `Library` therefore reduces every
line as it is read and keeps 5 MB. The tutorial handler reads the table once and drops it.

## Voice files

A call plays the bundle `sud_vo_phone_` + `Telephone.assetId` (`0x5019e70`). All 549 names are
distinct and present in the shipped Android and iOS catalogues: 192.9 MB per platform, without
dependencies. The files are not in the server data. The local server fetches each one from the
official CDN when the game asks for it, checks its MD5 and keeps it, so a call that was never
played needs the CDN. One clip per platform was downloaded and verified on 2026-12-22.

## Checks

`tests/test_messages.py` contains the client's own rule for building the screen and applies it to
every reply. With `IDOLY_TEST_MASTER_DIR` it opens all 1,854 original conversations through the
whole media server, and with `IDOLY_LATEST_SERVER_DATA` it checks the 549 clips in both catalogues.
No device has shown these screens yet.
