# Use the learning skill on its own

The [deep-learning skill](../skills/deep-learning/SKILL.md) and its [structured output contract](../skills/deep-learning/contract.md) can be used without the weekly queue. From the repository root, copy the whole directory into one supported skill location.

Interactive use inside Claude Code or Codex runs under that tool's own login. KnowQuarry does not invoke the tool or manage its authentication. See [ADR 0005](adr/0005-runtime-authentication.md).

| Scope | Codex | Claude Code |
|---|---|---|
| This repository | .agents/skills/deep-learning | .claude/skills/deep-learning |
| Your account on this computer | ~/.agents/skills/deep-learning | ~/.claude/skills/deep-learning |

Choose a destination that does not contain an existing skill of that name. For example, on macOS or Linux you can install a user-level Codex copy with the commands below.

```sh
mkdir -p ~/.agents/skills
cp -R skills/deep-learning ~/.agents/skills/
```

Start a new session and explicitly request the deep-learning skill. Supply the archived source ID, segments.json, and the general or AI engineering profile. Ask for the JSON candidate described in contract.md. Review the provider and cost implications before giving any remote session a private transcript. The standalone host controls its own permissions and billing.

To check the exported result locally, activate the installed CLI and run `knowquarry analyze "$source_id" --profile general --candidate /path/to/candidate.json` in the same workspace as the source. The validation report gives structural coverage and citation checks. The archived passages remain available for independent review.

For troubleshooting, verify that SKILL.md and contract.md are siblings and that the host discovers that directory. Remove just the copied skill directory to uninstall it. Host-specific locations are documented by [Codex](https://developers.openai.com/codex/skills/) and [Claude Code](https://code.claude.com/docs/en/skills).
