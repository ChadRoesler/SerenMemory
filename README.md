# SerenMemory

**Three-tier LLM memory with consolidation.** The Halls of Memory for your
local AI.

You bring an LLM (any OpenAI-compatible endpoint - llama.cpp, ollama, a
remote API). SerenMemory brings the memory: a working-memory tier, an
open-loops tier and a durable long-term tier. Its companion,
**SerenHippocampus**, is the small model that does the dream-work of deciding
what's worth keeping while you're not looking.

Configure a couple of values, point it at your model, and you've got a
memory system that *matters* - not a flat pile of vectors that drowns the
important stuff in noise.

---

## The shape (or: why three tiers?)

Think of it like the memory workers in *Inside Out*. Memories don't all
live in one place, and something has to decide what gets filed away versus
what rolls off into forgetting.

**ShortTerm** - working memory. ~8-day lifetime. Free read/write. This is
your context offloader: stash a thing mid-conversation, pull it back when
relevant, drop it when done. The oldest entries age out unless they earn
promotion.

**NearTerm** - open loops. Future-tense intents with trigger conditions.
"Let's do that tomorrow." "Bring this up next time." Lives until fulfilled
or expired. Free to write (it's the most time-sensitive tier - gating it
would defeat the point).

**LongTerm** - consolidated knowledge. Durable. The *only* gated tier:
reads are open, but writes happen only when the main model approves what the
hippocampus drafted during a sleep. **No surgical edits.** If a fact changes, the
old one is superseded (kept for history), not overwritten. If you want
something gone, you *flag* it and the next sleep purges it - a flag, not a
scalpel. (More on that philosophy below.)

**The hippocampus** - a separate service, SerenHippocampus, with a small
model (2B-4B is plenty). A brief from the main model opens each sleep; it
reads the short-terms, drafts what should become long-term, and the main model
approves or denies each proposal. It also ages out the rest, maintains the
open loops and executes forget-flags. It's the part that sleeps so the memory
stays clean. Memory holds the data and applies what is approved; it runs no
model of its own.

---

## Quick start

```bash
# Install
pip install seren-memory          # or: pip install -e . from a clone

# Run with built-in defaults (zero config)
python -m seren_memory

# Or with a config file
cp seren-memory.yaml.sample seren-memory.yaml
python -m seren_memory --config seren-memory.yaml
```

First run downloads the default embedding model (`all-MiniLM-L6-v2` as ONNX,
~80MB, CPU-friendly, no torch). After that it's fully offline. Naming a different `storage.embedding_model`
needs `pip install seren-memory[st]` (sentence-transformers, and torch with
it); the installer's `--st` flag does that.

---

## Using it (the HTTP API)

```bash
# Stash a working-memory item
curl -X POST localhost:7420/short \
  -H 'content-type: application/json' \
  -d '{"content": "The user prefers absolute paths over tildes", "topic": "config"}'

# Note an open loop for later
curl -X POST localhost:7420/near \
  -H 'content-type: application/json' \
  -d '{"intent": "ask how the cluster bring-up went", "topic": "follow_up",
       "trigger_type": "time", "trigger_value": "1750000000"}'

# Recall - unified search across all three tiers, ranked
curl -X POST localhost:7420/search \
  -H 'content-type: application/json' \
  -d '{"query": "what does the user prefer for paths", "n_results": 5}'

# Submit a daily brief (it opens the hippocampus's next sleep)
curl -X POST localhost:7420/brief \
  -H 'content-type: application/json' \
  -d '{"summary": "Worked on the wipe script. Late night, short session.",
       "promote_hints": ["wipe script"], "completed_intents": []}'
```

Full endpoint list is in `seren_memory/app.py`'s module docstring.

---

## How recall ranking works

`/search` hits all three tiers in parallel, then merges by a weighted
score:

- ShortTerm × 1.0 (working memory, most immediately relevant)
- NearTerm × 0.9 (active intents)
- LongTerm × 0.8 *but* with an evidence multiplier - a fact confirmed 10
  times outranks a one-off mention.

So recency wins by default, but a well-established truth still surfaces
above passing chatter. The weights live in `routes/search.py` if you want
to tune them.

---

## The "no scalpel" philosophy

You'll notice there's no `POST /long` to create a long-term memory directly,
and no `DELETE /long/{id}` to remove one. That's deliberate.

Long-term memory is *earned* through a sleep, not injected. And it's
not casually deletable, because casual deletion of an entity's memory is
exactly the thing this design refuses to make easy. (If you've seen *Eternal
Sunshine*, you know why "just let me erase that one memory" is a trap.)

What you *can* do is **flag** a long-term memory with a reason:

```bash
curl -X POST localhost:7420/long/<id>/forget \
  -d '{"reason": "that fact is wrong, I changed my mind"}'
```

The flag means *purge this*: the hippocampus purges the entry on its next
tick and leaves a tombstone (id, reason, time - never the content), cascading
to its satellites, its source short-terms in the pruned tier, any draft that
named it, and migration backups. It exists for the emergency - "I pasted you
my SSH key and it got committed to memory" - and it is deliberate: a flag is a
decision, not a hint.

**Demotion is a different thing and it is not deletion.** When a newer memory
overrides an older one ("I like blue", then a month later "I like yellow"),
the old one is kept and demoted: it ranks below, carries `superseded_by`, and
recall can still say "last week you said blue, now it's yellow". Both are
valid; one supersedes the other. That is a `supersede` operation in a draft,
triggered by the newer memory, never by the forget route.

The flag is your voice. The purge is the hippocampus's.

**A core that was reworded wrongly can go back, and that is gated too.** An
approved `attach` may restate its core (below), and the wording it replaced
is kept on the core as `restated_from`. If the rewording was a mistake, the
model flags the core with the `undo_restate` MCP tool and a reason; the
hippocampus puts the earlier wording back on its next tick, and the replaced
text, the reason and the time stay on the core (`restate_undone`,
`restate_undone_reason`, `restate_undone_at`). It can only return a core to
words a review already approved. There is **no HTTP route** for it, on
purpose: like delete, it is not something a person holding the token gets to
do to someone's memory. The model asks; the hippocampus acts; the record
stays.

### Emergency purge

For a true "this must be gone immediately" case, `POST /long/{id}/purge`
(or the `purge_memory_now` MCP tool) executes the flag now instead of at the
next tick - same cascade, same tombstone. It is still not a delete button:
there is no route that removes a memory without leaving the tombstone.

---

## The hippocampus: drafts and the review

The sleep cycle lives in its own service, **SerenHippocampus** (port 7424).
It holds no store: it reads short-terms from here, writes **drafts** here,
resubmits what the reviewer denied, and purges what was flagged. Memory
keeps the data and applies what is approved.

A draft is a list of operations on long-term - `new_core`, `attach` (a
satellite on an existing core; the core's evidence grows, its wording may be
restated), `supersede` (the old core stays, demoted, still recallable through
history), `verbatim` - each reviewed on its own:

| route                          | who        | what                                          |
|--------------------------------|------------|-----------------------------------------------|
| `POST /drafts`                 | hippocampus| submit a draft                                |
| `GET /drafts?status=pending`   | reviewer   | the queue (also the `list_drafts` MCP tool)   |
| `GET /drafts/{id}`, `/chain`   | reviewer   | one draft with every verdict; every attempt in its chain. `?review=true` (what the `get_draft` tool returns) is the reviewer's view, below |
| `POST /drafts/{id}/review`     | reviewer   | `{"decisions": [{"op": 0, "verdict": "approve"}, {"op": 1, "verdict": "deny", "critique": "..."}]}` (`review_draft`) |
| `POST /drafts/{id}/close`      | hippocampus | the cull: a reviewed draft whose chain has landed is closed; it leaves the reviewed queue (409 while pending) |
| `POST /brief/{id}/consume`     | hippocampus | the brief that opened the sleep is retired once the chain lands; `GET /brief` shows open briefs only unless `include_consumed=true` |
| `GET /long/{id}/satellites`    | anyone     | a core's surroundings                         |
| `POST /tidy`                   | hippocampus| age out, maintain near-term, sweep, and execute the flags: purge what was flagged, put back the wording of cores flagged with `undo_restate` |
| `POST /long/{id}/purge`        | hippocampus, or the model in an emergency | execute a purge with the cascade; `GET /tombstones` |

**Reviewing.** Each operation gets its own verdict. A denial needs a
critique, and the hippocampus redrafts from it, up to its `max_attempts`.

- **The reviewer's view.** `get_draft` puts what has to be compared in front
  of the reviewer: `target_core` (the core an `attach` or `supersede` would
  change, in full), `restate_check` on an attach that carries a rewording, and
  on a redraft `earlier_attempts` - every previous version of the operation
  with the critique that sent it back.
- **A restate cannot wipe a core.** Approving an attach with
  `restated_content` *replaces* the core's wording. A rewording that is just
  the episode's own text, or that keeps under half of the core's words, is
  refused and nothing is applied. Add `"restate": false` to the decision to
  attach the episode and leave the core's wording alone (the usual right
  answer), or `"restate": true` once you have compared the two and want it.
  On 1 Oct 2026 two cores were overwritten with their own satellites this
  way; that is why the check exists.
- **The last attempt is where things land.** A draft marked `terminal: true`
  is the last one in its chain: an operation denied there is dropped, and its
  memory stays in short-term for a later sleep. So the reviewer takes the best
  version from `earlier_attempts`, fixes what is still wrong, and approves.
  Only on a terminal draft, an approval may carry `edited_content` (the
  text), `edited_kind` and `edited_target_core_id` (the wrong kind of
  operation, or aimed at the wrong core) and `edited_restated_content`. What
  was drafted is kept on the operation as `review_edits`. Deny there only
  what should not be in memory at all.
- **An approval consumes what it names, and only that.** Approving archives
  the short-terms in `source_short_ids`. The hippocampus names a fragment only
  when the operation's text carries every sentence of it; the ones it cited
  but left out ride along as `left_short_ids`. The reviewer's view says when
  an operation would leave fragments behind (`sources_check`) and shows the
  ones still in short-term in full (`left_in_short_term`, including what an
  earlier attempt cited). On any attempt, an approval may carry
  `edited_source_short_ids`, the reviewer saying "this carries those"; it
  replaces the drafted list, and a name not in short-term is refused. Nothing
  tidies short-term against long-term: a short-term ranks above long-term in
  recall and can hold detail the core lost, so it leaves by an approval that
  names it or by aging out. Before this (19 Oct 2026), long fragments were
  left out of every attempt and each sleep drafted them again.

```json
{"decisions": [
  {"op": 0, "verdict": "approve"},
  {"op": 1, "verdict": "approve", "restate": false},
  {"op": 2, "verdict": "approve", "edited_kind": "attach", "edited_target_core_id": "<core id>"},
  {"op": 3, "verdict": "deny", "critique": "a duplicate of core <id>"},
  {"op": 4, "verdict": "approve", "edited_source_short_ids": ["<short id>", "<short id>"]}
]}
```

`GET /health` lists `features` (`target_op`, `restate_guard`, `redraft_of`,
`terminal_edits`, `edited_sources`), so a hippocampus can tell what the Memory
it talks to understands.

Long-term is a core and its surroundings: recall returns cores; satellites
(`kind: satellite`, `core_id`) and superseded cores come back only when asked
(`include_satellites`, `include_superseded`).
Every core hit from `/search` (and the `recall` tool) carries `surroundings`:
how many satellites stand behind it, when the latest landed, what it
superseded and what superseded it; `with_surroundings: true` brings the most
recent satellites and the superseded core along in full. Having the
surroundings is one thing; a hit that does not say they exist is how they
stay unread.

Until 25 Sept 2026 these were called *dockets*. In Probe and the Corpus
Callosum a docket is the briefing packet a search hands back, so here the
word is draft. `/dockets/*` still answers as an unadvertised alias for one
release, so a hippocampus built before the rename keeps working until it is
upgraded; the store renames its `seren_dockets` collection to `seren_drafts`
in place on first boot.

**The in-process consolidator is retired** (25 Sept 2026). Memory used to run
its own one-draft-per-cluster loop in a thread; that loop, `/consolidate/run`,
`/consolidate/wake`, `/consolidator/status`, the old `/drafts/{id}/approve`
queue and the `consolidate_now` / `prepare_consolidation` family of MCP tools
are gone. Its collections (`seren_consolidator_drafts`,
`seren_consolidator_runs`) are left on disk untouched; the old drafts are
still scrubbed by a purge. A `consolidator:` block in an existing config still
loads: `enabled` and `mode` are ignored, `pruned_safety_days` is read by
`/tidy`.

---

## GitHub Copilot / MCP (agent mode)

SerenMemory speaks the MCP HTTP transport. Point any MCP-capable client at
`/mcp` and Copilot can read, write, and manage memory directly - no plugin
required for this path.

### VS Code (rip-it-and-win)

Put this in `.vscode/mcp.json` in any workspace (or `~/.vscode/mcp.json`
for global access), fill in your values, and reload VS Code:

```json
{
  "servers": {
    "seren-memory": {
      "type": "http",
      "url": "http://localhost:7420/mcp",
      "headers": {
        "Authorization": "Bearer YOUR_TOKEN_HERE"
      }
    }
  }
}
```

### Visual Studio (same deal, different path)

Put the same block in `.vs/mcp.json` at the solution root:

```json
{
  "servers": {
    "seren-memory": {
      "type": "http",
      "url": "http://localhost:7420/mcp",
      "headers": {
        "Authorization": "Bearer YOUR_TOKEN_HERE"
      }
    }
  }
}
```

- **No bearer token set?** Drop the `headers` block entirely.
- **Remote server?** Swap `localhost:7420` for your server's address.
- **Custom mount path?** Change the `SEREN_MCP_MOUNT` env var on the server
  and match it here.

Once connected, Copilot agent mode gets the full tool set: search memory,
write short/near term, submit briefs, review the hippocampus's drafts.

### VS Code extension (optional - adds Copilot tools without agent mode)

If you want the tools available in normal Copilot chat (not just agent mode),
install the `.vsix` from the latest GitHub Release:

```bash
code --install-extension seren-memory-<version>.vsix
```

Then set `serenMemory.endpoint` in VS Code settings and run
`Seren Memory: Set Bearer Token` from the command palette.

---

## Peering in (the viewer)

Mole-man approved. The running service serves its own viewer at
`http://localhost:7420/viewer` - dark-mode, single page, shipped inside the
package (`seren_memory/viewer/ui/`), so there is nothing to open from disk and
it can never disagree with the chroma version underneath it (it talks to
SerenMemory's HTTP API, never to chroma). `/viewer` is public; the API calls
it makes carry your bearer token if you set one.

Tabs for each tier, search, the hippocampus's drafts (every operation and
its verdict), and the migration modal when the embedder changes. It is
read-only: it can peer, query and show ranked recall, and never deletes or
reviews - the review is the main model's.

---

## Deployment options

**Dev / quick spin:** `python -m seren_memory`

**systemd:** edit and install `seren-memory.service.sample`

**The sleep:** install SerenHippocampus beside it (Starwright wires it to
this Memory's url and bearer).

---

## Config

See `seren-memory.yaml.sample` - every field is commented. The values you'll
most likely touch:

- `server.port` (default 7420)
- `lifetimes.short_term_seconds` - how long a short-term lives unpromoted
- `consolidator.pruned_safety_days` - how long an aged-out short-term waits in
  the pruned tier before `/tidy` sweeps it (0 = no safety net)

The model, the schedule and how eager a sleep is are the hippocampus's config.

Env vars (`SEREN_MEMORY_*`) override file values for Docker/systemd.

---

## Reference

Everything this service takes and answers, in one place. `tests/test_readme_names_everything.py` fails when a config field or a route is missing from this file or from `seren-memory.yaml.sample`, so the list cannot fall behind the code.

### Every config field

All optional: with no file at all the defaults below are what runs. `SEREN_MEMORY_*` env vars override the file.

| field | default | what it does |
| --- | --- | --- |
| `server.host` | `127.0.0.1` | The address it listens on. Beyond loopback it needs a token, or `allow_open_lan`. |
| `server.port` | `7420` | The port. |
| `server.bearer_token_env` | empty | The NAME of an env var holding the token callers must present. Empty across all three pointers means no auth. |
| `server.bearer_token_keyring` | empty | The same token, as `service/username` in the OS keychain. |
| `server.bearer_token` | empty | The same token written inline: the escape hatch. Precedence is inline, then keyring, then env. |
| `server.allow_open_lan` | `false` | Written consent to listen beyond loopback with no token. Without it that combination refuses to start. |
| `storage.persist_dir` | `~/.seren-memory/chroma` | Where the store lives. Each tier is a collection inside it. |
| `storage.short_collection` | `seren_short` | The short-term tier's collection name. The five names rarely need changing. |
| `storage.near_collection` | `seren_near` | The near-term tier's (open intents). |
| `storage.long_collection` | `seren_long` | The long-term tier's (cores and satellites). |
| `storage.brief_collection` | `seren_briefs` | Where briefs are kept. |
| `storage.draft_collection` | `seren_consolidator_drafts` | Where the hippocampus's drafts wait for review. |
| `storage.embedding_model` | none | None is chroma's default (all-MiniLM-L6-v2 as ONNX, about 80 MB, fine on a CPU, no torch). Naming a model needs the `[st]` extra. Changing it on a store that already holds memories starts safe mode, and a migration to accept or deny. |
| `storage.words_weight` | `0.0` | The word lane: how much a match on the words of a question counts beside a match on its meaning, 0 to 1. 0 is off, and recall is ranked on meaning alone. Worth turning on when the store is asked in names more than in sentences; 0.5 is a fair place to start. |
| `storage.words_mode` | `flat` | How a word match is scored. `flat` is the only one here: bm25 with no penalty for a long row. The key exists so this store and SerenLoci read alike. |
| `lifetimes.short_term_seconds` | `691200` (8 days) | A short-term entry older than this may age out at a sleep, unless it was promoted or is pinned. |
| `lifetimes.near_term_review_seconds` | `2592000` (30 days) | An intent with no expiry of its own that has gone this long unfulfilled is reviewed. Reviewed, not deleted. |
| `consolidator.pruned_safety_days` | `14` | Before `/tidy` deletes an aged-out short-term entry it is copied to a `pruned` collection for this many days. 0 is no safety net. |
| `consolidator.enabled`, `consolidator.mode` | `false`, `external` | Retired on 25 Sept 2026, when consolidation moved to SerenHippocampus. An old config's values still load and are ignored. |
| `orbit.enabled` | `true` | Low core orbit: when a short-term memory is written, it is marked as orbiting each core it sits near. A hint, not an attach; in recall a short that matches brings those cores up with it. |
| `orbit.max_distance` | `0.45` | How near a core must be (cosine distance, the measure recall uses) for a short to orbit it. Too loose and every short lifts something. |
| `orbit.max_cores` | `3` | The most cores one short may orbit. |
| `tls.trust_system_store` | `false` | Route outbound TLS through the OS trust store, for a box behind an intercepting proxy whose root CA is not in Python's bundle. Needs the `[corp]` extra. |
| `updates.enabled` | `true` | Ask the package index whether a newer release exists and report it on `GET /`. It never upgrades itself. |
| `updates.check_interval_hours` | `6` | How long an answer is cached. The lookup is never in the request path. |
| `updates.allow_prerelease` | `false` | Offer release candidates too. |
| `updates.index_url` | PyPI's JSON API | Where to ask. Change it for a private index. |
| `backup.enabled` | `true` | Take snapshots of the store. |
| `backup.dir` | `backups` beside the store | Where snapshots go. Point it at another disk: a copy on the same disk survives a bad migration, not a dead disk. |
| `backup.every_hours` | `24` | A snapshot whenever the newest is older than this. 0: never on its own, only when something asks. |
| `backup.keep_daily` | `14` | The newest this-many snapshots are kept... |
| `backup.keep_weekly` | `8` | ...then one a week for this many weeks. |
| `backup.compress` | `gz` | How an archive is compressed when one is handed over: `gz`, `xz` (smaller on the sqlite half, nothing on the vectors) or `none`. |
| `backup.restore_from` | empty | A snapshot folder (or its `.tar.gz`) to put back at startup. Only into an EMPTY store: one that holds anything is never overwritten, and the key is passed by with a line in the log. No route and no tool does this, on purpose: it is these two keys and a restart. |
| `backup.restore_reason` | empty | Why it is being restored, kept with the restore. |
| `eidetic.enabled` | `true` | Let entries keep pictures, clips, sounds and PDFs. |
| `eidetic.dir` | `eidetic` beside the store | Where the bytes go, each under its hash. |
| `eidetic.max_bytes` | 256 MB | The most one may weigh. |
| `eidetic.max_total` | 32 GB | The most the folder may hold. |
| `eidetic.sources` | none | Where one may be taken from: a folder on this box, a URL prefix, or `{url, bearer_token_env}` for a source that wants a token. Nothing listed means nothing can be kept, and the tool says so. |

### Every route

| route | what it does |
| --- | --- |
| `GET /` | What this is, its version, and whether a newer release exists. |
| `GET /health` | Liveness. |
| `GET /viewer` | The Halls viewer. |
| `POST /search` | Recall: all three tiers at once, merged by one score. `"count": false` leaves the recall ledger alone, for a caller that is looking something up and not remembering. |
| `POST /by_topic` | Association recall: entries TAGGED with any of `topics`, not vector similarity. Finds an entry that shares a topic with the question even when its wording put it far away. |
| `GET /memory/{entry_id}` | One memory in full by its id, whichever tier holds it: what a pointer from `/search` opens. |
| `POST /short` | Write a short-term memory. Real-time, no gate. |
| `GET /short` | List short-term entries, most recent first. |
| `GET /short/aging` | The short-terms that reach the end of their lifetime within `within_seconds`, oldest first: what a sleep decides about. Ones held for a fact are left out. |
| `GET /short/held` | The short-terms held back from aging out: a reviewed check found each saying something different from a fact and newer than it. Each says the fact it waits on. |
| `DELETE /short/{entry_id}/hold` | Let a held short-term age like any other again: the fact has been looked at. 404 when it was not held. |
| `POST /short/reorbit` | Mark every short-term's orbit again from the cores as they are now. |
| `DELETE /short/{entry_id}` | Remove a short-term entry. This tier is the scratchpad and is meant to be mutable. |
| `POST /short/{entry_id}/preserve` | Mark an entry to be promoted VERBATIM at the next sleep, and pin it until then. |
| `POST /short/{entry_id}/release` | Take the verbatim mark back off. |
| `POST /short/{entry_id}/promote` | Move an entry to long-term verbatim now, without waiting for a sleep. 409 while a draft holds it. |
| `POST /near` | Write an open intent. Real-time, no gate. |
| `GET /near` | List open intents. Completed ones are hidden by default. |
| `GET /near/due` | The intents read by their triggers: what is due now, the standing notes, what is still waiting, what has expired. |
| `POST /near/{entry_id}/complete` | Mark an intent as acted on. The next `/tidy` turns it into a long-term record. |
| `DELETE /near/{entry_id}` | Drop an intent. |
| `GET /long` | List long-term memories. Superseded ones and satellites are hidden unless asked for. |
| `GET /long/map` | Every core and satellite placed in three dimensions by what it means, with the links between them. What the Halls' Map draws. |
| `GET /long/hot-satellites` | The satellites that keep being the episode a core was found through, most recalled first. What the hippocampus reads to propose a promotion. |
| `GET /long/at-odds` | The live cores a reviewed check found saying something different from a fact, each with its marks: the fact, the sentence, which was the later word. |
| `DELETE /long/{entry_id}/at-odds` | Drop a core's at-odds marks (all, or with `fact` only those against one fact). The mark goes; the memory is not touched. |
| `GET /long/{entry_id}/satellites` | A core's surroundings: its supporting episodes, oldest first, and the core it superseded. |
| `POST /long/{entry_id}/forget` | Flag a long-term memory for purging at the next sleep. A reason is required. |
| `POST /long/{entry_id}/purge` | Purge now: the entry, its satellites, the short-terms it came from, and every migration backup beside the store, leaving a tombstone. The emergency door. |
| `GET /tombstones` | What has been purged: id, kind, reason, time, and what the cascade removed. Never the content. |
| `POST /brief` | Submit a brief. It is what a sleep drafts on. |
| `GET /brief` | The open briefs, newest first. |
| `POST /brief/{brief_id}/consume` | Retire a brief once the sleep it steered has landed. |
| `POST /drafts` | Submit a draft: a list of operations on long-term, each reviewed on its own. |
| `GET /drafts` | List drafts, by status. |
| `GET /drafts/{draft_id}` | One draft. `review=true` shows each operation beside the core it would change. |
| `GET /drafts/{draft_id}/chain` | A draft's whole chain: every attempt, with its verdicts. |
| `POST /drafts/{draft_id}/review` | Approve or deny operations, one verdict each. Approved ones are applied now. A `check` operation is answered with `"label"` (`same`, `different`, `neither`) and writes nothing to long-term. |
| `POST /drafts/{draft_id}/close` | Close a reviewed draft: its chain has landed. |
| `POST /tidy` | The mechanical steps of a sleep, each opt-in per call: age out short-terms, turn completed intents into records, sweep the pruned collection, execute the purge flags. |
| `GET /audit` | Every sleep's chain end to end, and how each drafting model did. |
| `POST /memory/{entry_id}/eidetic` | Keep a picture with an entry, from a path or URL under `eidetic.sources`. |
| `GET /eidetic` | Every picture kept, once each, newest first, with what it is attached to. |
| `GET /memory/{entry_id}/eidetic/{digest}` | One picture's bytes, only through an entry that keeps it. |
| `DELETE /memory/{entry_id}/eidetic/{digest}` | Take one picture off an entry. |
| `GET /migrate/status` | Safe mode and migration progress, when the configured embedding model is not the one the store was built under. |
| `POST /migrate/accept` | Re-embed the store into a new folder under the configured model. The old folder is left as the way back. |
| `POST /migrate/deny` | Put the config's embedding model back to the one the store was built under. |
| `POST /migrate/restart` | Restart the service so a migrated or reverted store loads. Only when something is there to bring it back up. |
| `POST /reconcile/distill` | Re-embed existing short and long entries onto the distilled retrieval key. Lossless: only the vector changes. |

## What this is part of

SerenMemory is a piece of [Seren](https://github.com/ChadRoesler) - a fully
self-hosted local AI companion stack - extracted to stand on its own. You
don't need the rest of Seren to use it. If you've got an LLM and you want it
to remember things in a way that doesn't degrade into noise, this is for you.

Rip it and win.
