"""Generated from poses/neutral.json. Do not hand edit.

Port 6 is the arm chain, gripper at the end; the owner set it by hand and it holds (1 deg drift in 5 s). Levers trimmed to the flattest attitude available, which is the stance this machine calls level.
"""

import time
from ugot import ugot

ADDR="127.0.0.1"
ARM={'61': -95.0, '62': -107.0, '63': 64.0, '64': 47.0, '65': 27.0}
LEVERS={'21': 24.0, '51': 5.0}

bot=ugot.UGOT()
bot.initialize(ADDR)
time.sleep(0.3)
for sid,angle in {**ARM,**LEVERS}.items():
    try:
        bot.turn_servo_angle(int(sid),int(angle),800,wait=True)
        print("servo",sid,"->",angle)
    except Exception as e:
        print("servo",sid,"failed:",e)
print("neutral applied")
