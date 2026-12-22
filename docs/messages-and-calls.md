# Conversations and phone calls

`message_arrivals.py` brings new conversations to the ordinary account and saves how far they have
been read. `messages.py` shows every conversation that has arrived, opens the finished ones again
and answers their phone calls. The all-unlocked account has finished all 1,854 conversations and 549 calls.
The opening tutorial conversation stays in `tutorial_messages.py`, which asks `messages.py`
first. An account that has received nothing else is answered there, with the same reply bytes as
before. So is one that has not finished this conversation while the opening tutorial still runs.
One case differs: an imported official account can have finished the tutorial without a stored
reply. Its row now names the last line, as the official list did (capture 2026-09-13), so the
game no longer shows it as unread.

## What each account gets

| | All-unlocked account | Ordinary account |
| --- | --- | --- |
| Conversations | All, finished at startup by `unlock_media_messages` | Those that have arrived; new ones follow the rules below |
| Calls | All, already heard | 548 of 549, once their conversation is finished |
| Conversation in progress | None | One for each group; it goes on after the last line that was read |

A call in the ordinary account has one of two sources in the original masters, and nothing is guessed:

- 260 calls are inside a conversation. No choice of replies can leave them out, so they are
  Finished with it.
- 288 more unlock on exactly one `finishedMessage` condition. They become Received, which the
  game shows as an unheard call.
- `tel-hbd-mei-21-0707` has neither. The server refuses it unless an import brought it.

## How a new conversation arrives

986 of the 1,854 conversations have an unlock condition. One of them is the opening conversation, which
the tutorial brings; the other 985 can arrive. The 868 without a condition are started by systems that
are not restored (759 instant messages, 109 event talks), so they never arrive by themselves. 115 more
belong to a day or an event that is over, and their condition no longer holds.

| Unlocked by | Conversations |
| --- | ---: |
| Reliability of the idol | 504 |
| The last story of a card, once it has been read | 308 |
| A birthday or an event (all over) | 115 |
| Owning Mana Nagase | 30 |
| A cleared main area (function notices) | 17 |
| Another finished conversation | 6 |
| A love title | 5 |

What the official server did is known from two `User.Get` files of one account and the replies between them
(captures 2026-09-13 and 2026-09-14):

- It had a `UserMessage` row for exactly the conversations whose condition held.
- Each group had at most one of them in progress. The others waited as Unlocked, without a time.
- After a talk at Home had raised Sumire's reliability to 6, the next `Home.Enter` sent her first conversation as
  Scheduled with a time 105 minutes ahead. It was later Received with this time as its arrival.
- `Finish` marks the row Finished and deletes the schedule row.
- `Setting.messageExcludeTimeStart` and `messageExcludeTimeEnd` keep 00:00 to 08:00 JST free, as the help text says.

The local server judges the conditions at the end of every action, plans what is due, and sends the message
and schedule rows with the reply of that action. When the time comes the game sends `Message.Receive`. The game
keeps its own list of plans on the device and drops one whose time was already over when it heard of it
(`0x46262e4`), for example after a new installation. The server therefore receives a due conversation with its next
action by itself; `Receive` then only repeats the row. The number on the Home screen counts what the device has
received (`0x58ea8b8`), so such a conversation is counted once the message screen has been open.

### Local rules

The delay, the order and the pace are not in the masters. These rules are this server's own:

- **Delay.** 60 to 120 minutes, fixed for each conversation, counted from the action that opened it. A time
  between 00:00 and 08:00 JST moves to 08:00.
- **One after another.** The next one is counted from the one before it, so two never arrive within the same
  hour. Nothing is planned more than a day ahead; the rest follows as the first ones arrive.
- **Backlog.** What an account could already have received when it first meets this feature, or after a
  snapshot import, is its backlog. It comes one by one and only while no conversation is on its way or unread.
  Conversations that open later come first and do not wait for unread ones of other groups.
- **Order.** Who has been silent longest writes first. Within a group the order of the master table decides, and
  function notices follow their areas.
- **Function notices.** The VENUS office announces each new function, for example the union. Its notice comes only
  if a feature of this server names the tutorial of that function in `tutorials`, or in `announces` when the function
  works without it, as the daily lives do. So nobody is sent to a screen that cannot work. The notice about player
  groups never comes.
- **A clock that was set back.** A plan more than a day ahead gets a new time.
- **Reliability** is paid at `Finish`, as the masters state it for the lines that were read. Where the line is one of
  the player, the idol who wrote first gets it.

An imported or long-played account therefore gets at most one conversation at its first login. On both official
captures it gets none: two and three conversations are still unread, their groups are busy, and the rest is
backlog. A test account with every idol at reliability 600 and every story read has a backlog of 851 conversations.
Its login sends one of them, and a player who reads each one at once gets about ten a day.

### The saved state

The rows of the account hold the state, the arrival and the chosen replies. The feature document `messages` adds
what no row can hold: `backlog`, and in `lines` the last line read of each conversation in progress. The official
server keeps this line outside of `User.Get` as well. After an import without the document a conversation goes on
after its last chosen reply.

## What the 6.1.1 client does

Traced in the Android library; the addresses are relative virtual addresses.

| Call | Used by the client |
| --- | --- |
| `Message.ListGroup` | Rows of the message screen (`0x58ef138`) and entry of a group (`0x58dae84`). `latestTimelineInfo` must exist. An empty `lastMessageDetailId` means unread. Unread groups come first, then the newest `arrivedTime`. |
| `Message.Timeline` | Always sent with `timelineId` 0 (`0x58dfda8`). `hasNext` is never read, so there is no second page. Rows are drawn from last to first; the first row must carry the `timelineId` of ListGroup. |
| `Message.Save` | A new line was shown that is neither `lastMessageDetailId` nor an end (`0x58de960`). |
| `Message.Finish` | The end was reached and `finished` is false (`0x58dbf7c`). `isReliabilityUp` starts the animation. |
| `Message.Receive` | A scheduled conversation is due (`0x4628e68`), also at the next start (`0x4629a40`). An error shows no dialog. |
| `Message.SaveHistory` | A replayed conversation closes, with every reply chosen in it (`0x58e9828`). |
| `Telephone.CallHistory` | A call chosen in the history sheet, before it plays (`0x58de04c`). The body of the reply is not read. |
| `Telephone.Receive` | A scheduled call rings or was missed (`0x464dfcc`, `0x464c270`). |
| `Telephone.Finishes` | A call that rang by itself has ended (`0x464d190`). A replay and a call inside a conversation send nothing. |

The two history sheets and the card screen do not use these replies. They read
`User.Get.messages` with status 4 and `User.Get.telephones` with status 3 or 4 (`0x58d0fa8`,
`0x464bbb4`, `0x5162f14`). Every finished conversation and call must therefore be a snapshot row.

Only the first row of a timeline can go on. The conversation in progress is therefore always the first one, and a
second one in the same group stays away until it is finished.

`selectMessageDetailIds` has two meanings. In a timeline row it selects one branch, and only
where several replies exist. In `UserMessage` it marks replies in the replay screen (`0x58ea1a8`).

## Local policies for reading again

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

`Receive`, `Save` and `Finish` of a conversation in progress run through `FeatureContext.mutate`. Reliability missions,
titles for a finished conversation and the next conversations therefore come with the reply of `Finish`. Every action of
another feature can carry new message and schedule rows, because `MessageArrivals.settle` runs last.

Lists, replays and calls still save the snapshot by themselves, so nothing settles after them. Nothing has to: no
mission, title or condition reads calls or stored replies, and this module never finishes a conversation.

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

Arrivals need that library at the first action after a start, usually the login: about 0.35 s on a desktop. After that
they take 3 to 9 ms for each action, also for an account that has read every story, with either protobuf library.

## Voice files

A call plays the bundle `sud_vo_phone_` + `Telephone.assetId` (`0x5019e70`). All 549 names are
distinct and present in the shipped Android and iOS catalogues: 192.9 MB per platform, without
dependencies. The files are not in the server data. The local server fetches each one from the
official CDN when the game asks for it, checks its MD5 and keeps it, so a call that was never
played needs the CDN. One clip per platform was downloaded and verified on 2026-12-22.

## Checks

`tests/test_messages.py` contains the client's own rule for building the screen and applies it to
every reply. `tests/test_message_arrivals.py` plays the rules above through the whole server. With `IDOLY_TEST_MASTER_DIR`
they open all 1,854 original conversations in the media server and play a new and a long-played account for several
days. With `IDOLY_OFFICIAL_USER_GET_DIR` they repeat the official state before and after the captured arrival, and
with `IDOLY_LATEST_SERVER_DATA` they check the 549 clips in both catalogues. The smoke check of the macOS app was run on
Linux with the real data, with and without the live engine: a new account gets no conversation during its
checks, so none of them needs an exception. No device has shown these screens yet.
