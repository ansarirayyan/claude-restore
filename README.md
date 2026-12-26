# claude-restore

Reopens your Claude Code chats after a crash or dead battery, each in its own terminal window and folder. For Linux with GNOME Console (`kgx`).

## Install

Needs Python 3 and Claude Code. Tested on Arch with GNOME 51.

```
git clone https://github.com/ansarirayyan/claude-restore.git
cd claude-restore
./install.sh
```

Remove it with `./install.sh --uninstall`.

To see what would be reopened, without opening anything:

```
claude-restore --dry-run
```

## How it works

1. While a chat is open, Claude keeps a small file in `~/.claude/sessions` with its chat ID, folder and process number.
2. When you close the chat normally, Claude deletes that file. When the power dies, it never gets the chance, so the file is left behind.
3. When you log in, GNOME runs the script once. It looks for files whose process is no longer running, which means those chats were cut off.
4. For each one, it opens a terminal in the right folder and runs `claude --resume <chat ID>`. Claude then loads the conversation, which it had been saving to disk all along.
5. It notes which ones it has reopened, so the same crash doesn't open them twice.

Nothing runs in the background, and it never changes Claude's files.

## Tests

```
python3 test_claude_restore.py
```

## License

Copyright 2026 Rayyan Ansari. Licensed under Apache 2.0.
