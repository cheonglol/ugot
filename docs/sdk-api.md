# UGOT Python SDK — API index

Extracted from the installed package with `inspect`, 161 public methods.
Signature and the first docstring line only; the full text is in `.venv/lib/python3.12/site-packages/ugot/ugot.py`.

## balance (9)

- `balance_move_speed(direction, speed)` — Move the self-balancing vehicle forward/backward.
- `balance_move_speed_times(direction, speed, times, unit)` — Control the self-balancing vehicle to move forward/backward for a specified duration or distance.
- `balance_move_turn(direction, speed, turn, turn_speed)` — Control the self-balancing vehicle to move in a specified direction while simultaneously rotating.
- `balance_reset_acceleration()` — Reset the acceleration of the self-balancing vehicle.
- `balance_set_acceleration(acceleration)` — Set the acceleration of the self-balancing vehicle.
- `balance_start_balancing()` — Start the vehicle and keep it self-balanced.
- `balance_stop_balancing()` — Stop the vehicle while maintaining self-balance.
- `balance_turn_speed(turn, speed)` — Turn the self-balancing vehicle left or right.
- `balance_turn_speed_times(turn, speed, times, unit)` — Control the self-balancing vehicle to turn left or right for a specified duration or angle.

## clear (1)

- `clear_gpio_serial()` — Release serial port resources

## create (1)

- `create_pid_controller()` — Create a PID controller

## disable (2)

- `disable_audio_direction()` — Disable audio direction localization
- `disable_broadcast()` — Disable local network broadcasting

## dog (10)

- `dog_adaption_control(option)` — Enable/disable adaptation; the quadrupedal dog can adjust its posture based on different terrains
- `dog_move_speed(direction, speed)` — Control the four-legged dog robot to move forward/backward.
- `dog_move_speed_times(direction, speed, times, unit)` — Control the four-legged dog robot to move linearly for x seconds/cm and then stop.
- `dog_move_turn(direction, speed, turn, turn_speed)` — Control the four-legged dog robot to move linearly while simultaneously performing a rotation.
- `dog_perform_action(actionId)` — Control the quadrupedal dog to perform a specific action
- `dog_restory()` — Restore the four-legged dog robot.
- `dog_set_decline_angle(pose, angle)` — Set the inclination angle of the four-legged dog robot.
- `dog_stop()` — Pause the quadrupedal dog's movement
- `dog_turn_speed(turn, speed)` — Control the four-legged dog robot to rotate in place.
- `dog_turn_speed_times(turn, speed, times, unit)` — Control the four-legged dog to rotate for x seconds/degrees and then stop.

## enable (2)

- `enable_audio_direction()` — Enable audio direction localization
- `enable_broadcast()` — Enable local network broadcasting

## face (3)

- `face_recognition_add_name(name)` — Register a face
- `face_recognition_delete_name(name)` — Delete a registered face
- `face_recognition_get_all_names()` — Get a list of all registered face names

## get (27)

- `get_apriltag_total_info()` — Get AprilTag information
- `get_attitude()` — Get the main control attitude
- `get_audio_direction()` — Get audio direction localization
- `get_bluetooth_status()` — Get current Bluetooth information
- `get_broadcast_message()` — Get the received local network broadcast message content
- `get_color_total_info()` — Get color recognition results
- `get_device_name()` — Get the main control name
- `get_double_track_total_info()` — Get double track recognition results
- `get_face_characteristic_total_info()` — Get face characteristic recognition results
- `get_face_recognition_total_info()` — Get face recognition results
- `get_gesture_result()` — Get gesture recognition results
- `get_joypad_coordinate()` — Get joystick roller coordinates
- `get_joypad_pressing_buttons()` — Get the currently pressed buttons
- `get_knn_result(model_name)` — Get local training recognition results
- `get_license_plate_total_info()` — Get license plate information
- `get_mac_address()` — Get the main control MAC address
- `get_peripheral_devices_list()` — Get a list of all connected peripheral devices
- `get_pose_total_info()` — Get the coordinates of recognized human keypoints
- `get_power_status()` — Get battery status
- `get_qrcode_apriltag_total_info()` — Get QR Code and AprilTag information.
- `get_qrcode_total_info()` — Get QR Code information
- `get_single_track_total_info()` — Get single track recognition results
- `get_toy_total_info()` — Get toy information
- `get_traffic_total_info()` — Get traffic sign recognition results
- `get_volume()` — Get volume
- `get_wifi_status()` — Get the current Wi-Fi connection information
- `get_words_result()` — Get text recognition results

## initialize (1)

- `initialize(device_ip=None)` — Initialize a device

## knn (4)

- `knn_delete(model_name)` — Delete the trained KNN model
- `knn_query()` — Get the list of trained KNN models
- `knn_rename(src_name, dst_name)` — Rename the trained KNN model
- `knn_train(model_name, label_list)` — Train KNN model

## load (1)

- `load_models(models)` — Load models, multiple models can be selected.

## mecanum (10)

- `mecanum_motor_control(lf, rf, lb, rb)` — Control the four motors of the mecanum-wheeled vehicle
- `mecanum_move_speed(direction, speed)` — Move the mecanum-wheeled vehicle forward/backward
- `mecanum_move_speed_times(direction, speed, times, unit)` — Control the mecanum wheel vehicle to move forward/backward for x seconds/cm and then stop.
- `mecanum_move_turn(angle, speed, turn, turn_speed)` — Control the mecanum wheel vehicle to move in a specified direction while rotating.
- `mecanum_move_xyz(x_speed, y_speed, z_speed)` — Control the mecanum wheel vehicle to move continuously in the specified direction at the specified speed.
- `mecanum_stop()` — Stop the mecanum wheel vehicle.
- `mecanum_translate_speed(angle, speed)` — Translate the mecanum-wheeled vehicle in a specific direction
- `mecanum_translate_speed_times(angle, speed, times, unit)` — Translate the mecanum-wheeled vehicle in a specific direction for x seconds/cm and then stop
- `mecanum_turn_speed(turn, speed)` — Mecanum wheel vehicle left/right movement.
- `mecanum_turn_speed_times(turn, speed, times, unit)` — Control the mecanum wheel vehicle to rotate left/right for x seconds/degrees and then stop.

## mechanical (7)

- `mechanical_arms_restory()` — Reset the mechanical arm.
- `mechanical_clamp_close()` — Close the clamp.
- `mechanical_clamp_release()` — Open the clamp.
- `mechanical_get_clamp_status()` — Get the clamp status.
- `mechanical_joint_control(angle1, angle2, angle3, duration)` — Control the joint angles of the mechanical arm.
- `mechanical_move_axis(r, h, theta, duration)` — Move the mechanical arm to the specified position in a coordinate system relative to the vehicle.
- `mechanical_single_joint_control(joint, angle, duration)` — Control the angle of a single joint of the mechanical arm.

## model (1)

- `model_common_move(speed, turn_speed)` — Motion universal control interface

## open (1)

- `open_camera()` — Open camera

## perform (1)

- `perform_action(actionId)` — Perform a specific action

## play (5)

- `play_audio_tts(data, voice_type=0, wait=False)` — Play TTS audio
- `play_record(data, wait=False)` — Play a recorded audio
- `play_sound(data, wait=False)` — Play built-in sound effects
- `play_sound_upload(data, wait=False)` — Play uploaded audio
- `play_tone(tone, beat, wait=False)` — Play a tone

## read (10)

- `read_camera_data()` — Read the data of the current frame of the camera
- `read_distance_data(id)` — Read sensor data
- `read_gyro_data()` — Read gyroscope data
- `read_motor_angle(id)` — Read motor angle(s).
- `read_motor_speed(id)` — Read motor speed(s).
- `read_pin_level(pin)` — Read pin level
- `read_serial_byte()` — Read a byte from the serial port
- `read_serial_string()` — Read a string from the serial port
- `read_serial_string_until(char)` — Read a string from the serial port until a specific character
- `read_servo_angle(id)` — Read servo angle(s).

## release (1)

- `release_models(models=None)` — Unload models.

## scan (1)

- `scan_device()` — Scan for devices

## screen (5)

- `screen_clear()` — Clear the main control display screen
- `screen_display_background(color)` — Main control display screen shows the background color
- `screen_display_emotion(name, loop=False)` — Main control display emotion
- `screen_print_text(text, color)` — Main control display screen prints text
- `screen_print_text_newline(text, color)` — Main control display screen prints text and moves to the next line

## send (1)

- `send_broadcast_message(message)` — Send a local network broadcast message

## set (7)

- `set_broadcast_channel(channel)` — Set the local network broadcast channel
- `set_pin_level(pin, level)` — Set pin level
- `set_pin_pwm(pin, duty_cycle)` — Write an analog value to the pin
- `set_pin_pwm_duty_cycle(pin, frequency, duty_cycle)` — Write an analog value to the pin by frequency and duty cycle
- `set_serial_serbaud(baudrate)` — Set serial baud rate
- `set_track_recognition_line(line_type)` — Set the current recognized lane line type
- `set_volume(volume)` — Set volume

## show (4)

- `show_light_hsv(lights, hue_percent, saturation, value)` — Main control light strips display colors based on hue, saturation, and brightness
- `show_light_hsv_effect(hue_percent, saturation, value, effect)` — Display light bars on the main control light bars with effects (based on color, saturation, and brightness)
- `show_light_rgb(lights, red, green, blue)` — Main control light strips display RGB colors
- `show_light_rgb_effect(red, green, blue, effect)` — Display the main control LED strip effect (in RGB)

## spider (7)

- `spider_move_speed(direction, speed)` — Control the spider robot to move linearly (forward/backward/left translation/right translation).
- `spider_move_speed_times(direction, speed, times, unit)` — Control the spider robot to move linearly for x seconds/cm and then stop.
- `spider_move_turn(direction, speed, turn, turn_speed)` — Control the spider robot to move linearly while simultaneously performing a rotation.
- `spider_restory()` — Restore the spider robot.
- `spider_stop()` — Pause the spider robot's motion.
- `spider_turn_speed(turn, speed)` — Control the spider robot to rotate in place.
- `spider_turn_speed_times(turn, speed, times, unit)` — Control the spider robot to rotate for x seconds/degrees and then stop.

## start (3)

- `start_audio_asr()` — Start listening
- `start_audio_asr_doa(duration=60)` — Start listening asr and direction
- `start_audio_nlp(data, wait=False)` — Listen to speech and respond with NLP

## stop (5)

- `stop_all_servos()` — Stop all motors and servos.
- `stop_audio()` — Stop audio playback
- `stop_chassis()` — Stop the chassis motion.
- `stop_motor(id, lock=False)` — Stop a motor.
- `stop_servo(id, lock=False)` — Stop a servo.

## transform (11)

- `transform_adaption_control(option)` — Enable/disable adaptation; the transformable vehicle can adjust its posture based on different terrains
- `transform_arm_control(joint, position, time)` — Set the angles of the four arms of the transformable vehicle
- `transform_motor_control(lf, rf, lb, rb)` — Control the four motors of the transformable vehicle
- `transform_move_speed(direction, speed)` — Move the transformable vehicle forward or backward.
- `transform_move_speed_times(direction, speed, times, unit)` — Control the transformable vehicle to move forward/backward for x seconds/cm and then stop.
- `transform_move_turn(direction, speed, turn, turn_speed)` — Control the transformable vehicle to move in a specified direction and simultaneously perform a rotation.
- `transform_restory()` — Restore the transformable vehicle
- `transform_set_chassis_height(height: int)` — Set the chassis height of a transformable vehicle.
- `transform_stop()` — Stop the transformable vehicle's movement
- `transform_turn_speed(turn: int, speed: int)` — Turn the transformable vehicle left or right.
- `transform_turn_speed_times(turn, speed, times, unit)` — Control the transformable vehicle to rotate left/right for x seconds/degrees and then stop.

## turn (7)

- `turn_motor_angle(id, angle, duration_ms, wait=False)` — Control a motor to rotate by a specified angle over a duration.
- `turn_motor_speed(id, speed)` — Control a motor to rotate at a constant speed of 360 degrees.
- `turn_motor_speed_times(id, speed, times)` — Control a motor to rotate at a constant speed for a specified duration.
- `turn_off_lights()` — Turn off all lights
- `turn_servo_angle(id, angle, duration_ms, wait=False)` — Control a servo to rotate by a specified angle over a duration.
- `turn_servo_speed(id, speed)` — Control a servo to rotate at a constant speed of 360 degrees.
- `turn_servo_speed_times(id, speed, times)` — Control a servo to rotate at a constant speed for xx seconds.

## wheelleg (11)

- `wheelleg_adaption_control(option)` — Enable/disable adaptation; the wheel-legged robot can adjust its posture based on different terrains
- `wheelleg_move_speed(direction, speed)` — Move the wheel-legged robot forward/backward.
- `wheelleg_move_speed_times(direction, speed, times, unit)` — Control the wheel-legged robot to move forward/backward for x seconds/cm and then stop.
- `wheelleg_move_turn(direction, speed, turn, turn_speed)` — Control the wheel-legged robot to move in a specified direction and simultaneously rotate.
- `wheelleg_restory()` — Restore the wheel-legged robot to the initial posture at medium height.
- `wheelleg_set_chassis_height(height)` — Set the chassis height of the wheel-legged robot.
- `wheelleg_set_decline_angle(angle)` — Set the left and right inclination angle of the wheel-legged robot.
- `wheelleg_start_balancing()` — Start the robot and maintain self-balancing.
- `wheelleg_stop_balancing()` — Stop the robot and maintain self-balancing.
- `wheelleg_turn_speed(turn, speed)` — Turn the wheel-legged robot left/right.
- `wheelleg_turn_speed_times(turn, speed, times, unit)` — Control the wheel-legged robot to move left/right for x seconds/degrees and then stop.

## write (2)

- `write_serial_number(number)` — Write a number to the serial port
- `write_serial_string(newline, text)` — Write a string to the serial port
