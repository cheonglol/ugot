# The robot's file server (port 7000)

The controller runs an HTTP file browser on port 7000. The Python SDK calls it
`http_basic_url` and uses it for image upload, but it also exposes the whole
`/userdata` tree, and it is how a file can be put on the robot at all — the SDK
has no audio upload call.

```
http://192.168.100.46:7000/
```

The page is titled *文件浏览 - FTServer* and is the `noviceck/file-browser`
project: a Spring Boot file browser. It reads without a login and writes only
after one.

## What it exposes

| Path | What is there |
|---|---|
| `/scan/userdata/ucode/audio` | audio files the robot can play |
| `/scan/userdata/uvs_audio/` | `upload/`, `record/` — the audio service's own store |
| `/scan/userdata/ucode/vision` | images pushed by `upload_vision_picture` |
| `/scan/userdata/ucode/{log,python,life,display}` | logs, programs, UI assets |
| `/scan/userdata/{cfg,recovery,ota,bin}` | system configuration and firmware |

Listing a directory is a plain GET on `/scan/<path>` returning HTML.

## Uploading a file

Two-step: log in, then post the form.

1. `POST /auth/login` with `username` and `password`. The reply sets the session
   that the upload needs; without it the upload answers `302` to `/auth/login`.
2. `POST /upload/<target dir>` as multipart with two fields:
   `target_dir` (relative, e.g. `userdata/ucode/audio`) and `file`.
   Success is a `302` to the listing of that directory.

```sh
# step 1 — the credential is NOT in this repo, see below
curl -c jar -d "username=…" -d "password=…" http://192.168.100.46:7000/auth/login
# step 2
curl -b jar -F 'target_dir=userdata/ucode/audio' \
     -F 'file=@sounds/death-bong.mp3' \
     http://192.168.100.46:7000/upload/userdata/ucode/audio
```

The `target_dir` field must match the directory in the URL, or the file lands
somewhere else and the listing looks empty.

## Playing what you uploaded

A file in `/userdata/ucode/audio` is not playable until the audio service knows
about it. Two gRPC calls, both in the raw stub (`bot.AUDIO.client`), which the
Python wrapper does not expose:

```python
from ugot.grpc_pb import audio_pb2 as A
bot.AUDIO.client.insertAudioFile(A.AudioFileRequest(audio_name="death-bong.mp3", audio_type=0))
bot.AUDIO.client.getAudioFileList(A.AudioFileListRequest(audio_type=0))
bot.play_sound_upload("death-bong.mp3")
```

`audio_type` is `0` for uploaded, `1` for recorded, `2` for built-in. The
wrapper only wraps `playAudioFile`, so `insertAudioFile` has to be called
directly. Without it the file sits in the folder and never plays.

Passing a URL to `play_sound_upload` instead of a name makes the robot fetch it
once and then not play it — measured, do not rely on it.

## The login is a vendor default

The file server ships with a default credential, and it is weak. It was found by
trying the vendor name as both username and password, not from any documentation.

**The value is deliberately not in this file.** Per `AGENTS.md`, a credential is
named, not printed into a tracked file, because git history survives the
decision to delete it.

It is recorded in `docs/ftserver.local.md`, which `.gitignore` excludes, so it
sits in the checkout but never in a commit. Pattern, for another robot: both the
username and the password are the vendor's three-letter abbreviation, lower case.
Factory default, per firmware rather than per unit.

Two consequences worth acting on:

- Anyone on the same network can read `/userdata` — configuration, firmware,
  recovery images — because reads need no login at all.
- Anyone on the network can also *write* if they guess the default, which is not
  hard. Change the login on the robot, then record the new value in
  `machine.toml`.

## Why this matters for this project

The SDK gives no way to put bytes on the robot: `insertAudioFile` refuses a file
that is not already there (`file is not exist!`), and there is no upload RPC. This
file server is the only door, and it needs a credential. That is why
`sounds/` in this repo holds files the robot cannot yet play until they are
uploaded by hand or by the two curl calls above.
