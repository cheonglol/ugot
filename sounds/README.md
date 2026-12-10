# sounds

Audio files meant for the robot's speaker. The robot can only play a file that
is **on** it, under `/userdata/ucode/audio`, and this SDK has no upload call.

To put one there you need the robot's file server on port 7000, which asks for a
login:

    curl -F 'file=@death-bong.mp3' \
      http://192.168.100.46:7000/upload/userdata/ucode/audio

Unauthenticated, that answers 302 to /auth/login. Once the file is in that
folder the soundboard in the webapp lists it and plays it with
`play_sound_upload`.

| file | length | source |
|---|---|---|
| death-bong.mp3 | 1.9 s | myinstants.com/media/sounds/death-bong.mp3 |
