"""A first demo: screen, light bars, tones, and a voice line.

No rolling. Motors stay at zero, so the robot will not drive off the table.
Servo 21 gets one small move at the end unless you comment it out; if it is
a joint under load, it will hum and stop rather than anything dramatic.

Run from the repo venv:

    .venv/bin/python scripts/demo.py 192.168.100.46
"""

import sys
import time

from ugot import ugot

ADDR = sys.argv[1] if len(sys.argv) > 1 else "192.168.100.46"

bot = ugot.UGOT()
bot.initialize(ADDR)
time.sleep(0.3)

# colours on the screen: 0 black 1 white 2 purple 3 red 4 orange 5 yellow 6 green 7 cyan 8 blue
bot.screen_display_background(0)
bot.screen_print_text_newline("UGOT_0638", 7)
bot.screen_print_text_newline("battery " + str(bot.get_power_status()[0]) + "%", 6)
bot.screen_print_text("hello lester", 5)

time.sleep(0.5)

# four light bars: 0 top, 1 left, 2 right, 3 bottom
for r, g, b in [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)]:
    bot.show_light_rgb([0, 1, 2, 3], r, g, b)
    time.sleep(0.35)

bot.show_light_rgb_effect(0, 160, 255, 2)   # breathing cyan

# a rising arpeggio, blocking so the beats do not overlap
for tone in ["C5", "E5", "G5", "C6"]:
    bot.play_tone(tone, 1, wait=True)

time.sleep(0.3)

# sound effect from the built-in library
try:
    bot.play_sound("happy", wait=True)
except Exception as e:
    print("play_sound failed:", e)

# voice line, needs the online TTS service; ignore if the robot is offline
try:
    bot.play_audio_tts("Hello. I am U G O T, and I am awake.", voice_type=0, wait=True)
except Exception as e:
    print("tts failed:", e)

bot.screen_display_emotion("Smile")
time.sleep(1.0)

# one small joint move so you can see which servo 21 is
try:
    before = bot.read_servo_angle(21)
    bot.turn_servo_angle(21, 15, 800, wait=True)
    time.sleep(0.6)
    after = bot.read_servo_angle(21)
    print("servo 21:", before, "->", after)
    bot.turn_servo_angle(21, -15, 800, wait=True)
except Exception as e:
    print("servo 21 failed:", e)

time.sleep(0.5)
bot.screen_clear()
bot.turn_off_lights()
print("done")
