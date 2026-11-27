import ctypes
import sys
import time
import random
from collections import deque
from pathlib import Path
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass
import cv2
import mss
import numpy as np
import pyautogui
MONITOR_NUMBER = 1
AREA = None
HOLD_IS_RIGHT = None
BUTTON = 'mouse'
USE_DIRECTINPUT = False
PULSE_PERIOD = 0.14
PULSE_JITTER = 0.3
DUTY_NOISE = 0.06
MIN_CLICK = 0.035
GAIN = 0.8
LOOKAHEAD = 0.3
BALANCE_LEARNING = 0.5
AUTO_CAST = True
CAST_FILLS_TO_SKIP = 0
CAST_RELEASE_MIN = 0.85
CAST_RELEASE_MAX = 1.0
AFTER_CATCH_WAIT = 3.0
AFTER_CATCH_EXTRA = 0.7
BITE_CLICKS = (2, 4)
CATCH_CLICKS = (2, 4)
CATCH_MSG_MAX = 4.0
CAST_BAR_TIMEOUT = 3.0
CAST_MAX_HOLD = 12.0
BITE_TIMEOUT = 90.0
LOST_AFTER = 0.5
SEARCH_INTERVAL = 0.25
PROBE_TIME = 0.25
PROBE_WAIT = 0.06
TOGGLE_KEY = 116
STOP_KEY = 120
AREA_KEY = 118
ZONE_HSV_LOW = (0, 0, 80)
ZONE_HSV_HIGH = (179, 55, 135)
ICON_HSV_LOW = (0, 100, 90)
ICON_HSV_HIGH = (179, 255, 255)
GREEN_HSV_LOW = (45, 120, 60)
GREEN_HSV_HIGH = (75, 255, 170)
CHEST_HSV_LOW = (26, 150, 100)
CHEST_HSV_HIGH = (37, 255, 200)
CHEST_MIN_AREA = 0.25
EDGE_MAX_BRIGHTNESS = 28
CAST_BG_LOW = (95, 110, 35)
CAST_BG_HIGH = (108, 200, 90)
CAST_FILL_LOW = (12, 170, 140)
CAST_FILL_HIGH = (75, 255, 255)
CAST_FULL = 0.95
CAST_RAW_FULL = 0.96
BITE_MARK_MIN = 120
CATCH_DARK_V = 90
CATCH_DARK_SHARE = 0.6
if USE_DIRECTINPUT:
    try:
        import pydirectinput as controls
    except ImportError:
        raise SystemExit('pydirectinput is missing. Install it with:  pip install pydirectinput')
else:
    controls = pyautogui
for module in (pyautogui, controls):
    module.PAUSE = 0
    module.FAILSAFE = False

def key_down(vk):
    return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 32768)

def wait_for_key(vk):
    while not key_down(vk):
        time.sleep(0.02)
    while key_down(vk):
        time.sleep(0.02)

def press():
    if BUTTON == 'mouse':
        controls.mouseDown()
    else:
        controls.keyDown(BUTTON)

def release():
    if BUTTON == 'mouse':
        controls.mouseUp()
    else:
        controls.keyUp(BUTTON)

class Button:

    def __init__(self, real):
        self.real = real
        self.is_down = False

    def set(self, down):
        if down != self.is_down:
            self.is_down = down
            if self.real:
                (press if down else release)()

class SpeedMeter:
    WINDOW = 0.04

    def __init__(self):
        self.points = deque()

    def update(self, t, x):
        self.points.append((t, x))
        while len(self.points) > 2 and t - self.points[1][0] >= self.WINDOW:
            self.points.popleft()
        t0, x0 = self.points[0]
        return (x - x0) / (t - t0) if t - t0 > 0.02 else 0.0

    def clear(self):
        self.points.clear()

class Pulser:

    def __init__(self):
        self.start = 0.0
        self.period = PULSE_PERIOD
        self.noise = 0.0

    def down(self, now, share):
        if now - self.start >= self.period:
            self.start = now
            self.period = PULSE_PERIOD * random.uniform(1 - PULSE_JITTER, 1 + PULSE_JITTER)
            self.noise = random.uniform(-DUTY_NOISE, DUTY_NOISE)
        on_time = min(1.0, max(0.0, share + self.noise)) * self.period
        if on_time < MIN_CLICK:
            return False
        if self.period - on_time < MIN_CLICK:
            return True
        return now - self.start < on_time

class Controller:

    def __init__(self):
        self.lookahead = LOOKAHEAD
        self.zone_meter = SpeedMeter()
        self.icon_meter = SpeedMeter()
        self.zone_v = 0.0
        self.icon_v = 0.0
        self.balance = 0.5
        self.previous = None
        self.width = None

    def clear(self):
        self.zone_meter.clear()
        self.icon_meter.clear()
        self.zone_v = self.icon_v = 0.0
        self.previous = None

    def zone_center(self, left, right, left_free, right_free):
        if left_free and right_free:
            width = right - left + 1
            self.width = width if self.width is None else 0.9 * self.width + 0.1 * width
            return (left + right) / 2
        if self.width is not None and left_free:
            return left + (self.width - 1) / 2
        if self.width is not None and right_free:
            return right - (self.width - 1) / 2
        return (left + right) / 2

    def measure(self, t, zone_x, icon_x):
        self.zone_v = self.zone_meter.update(t, zone_x)
        self.icon_v = self.icon_meter.update(t, icon_x)

    def decide(self, t, zone_x, icon_x, width):
        error = icon_x - zone_x + self.lookahead * (self.icon_v - self.zone_v)
        error /= width
        if self.previous is not None:
            dt = min(t - self.previous, 0.05)
            self.balance = min(0.85, max(0.15, self.balance + BALANCE_LEARNING * error * dt))
        self.previous = t
        return min(1.0, max(0.0, self.balance + GAIN * error))

def masks(hsv):
    green = cv2.inRange(hsv, GREEN_HSV_LOW, GREEN_HSV_HIGH)
    zone = cv2.bitwise_or(cv2.inRange(hsv, ZONE_HSV_LOW, ZONE_HSV_HIGH), green)
    icon = cv2.bitwise_and(cv2.inRange(hsv, ICON_HSV_LOW, ICON_HSV_HIGH), cv2.bitwise_not(green))
    return (zone, icon)

def find_lane(frame):
    screen_width = frame.shape[1]
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    zone, icon = masks(hsv)
    kernel = 3 if frame.shape[0] < 900 else 5
    combined = cv2.morphologyEx(cv2.bitwise_or(zone, icon), cv2.MORPH_CLOSE, np.ones((kernel, kernel), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(combined, connectivity=8)
    for i in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[i])
        if not (20 <= h <= 260 and 0.7 <= w / h <= 10 and (area >= 0.55 * w * h)):
            continue
        dark = (hsv[y:y + h, :, 2] < EDGE_MAX_BRIGHTNESS).mean(axis=0) >= 0.6
        left = np.flatnonzero(dark[:x])
        right = np.flatnonzero(dark[x + w:])
        if len(left) == 0 or len(right) == 0:
            continue
        x0, x1 = (int(left[-1]) + 1, int(right[0]) + x + w - 1)
        if not max(300, 2 * w) <= x1 - x0 + 1 <= screen_width:
            continue
        strip = frame[y + h + 4:y + h + 4 + max(10, int(0.6 * h)), x0:x1 + 1].astype(np.int16)
        if strip.size == 0:
            continue
        green = (strip[:, :, 1] > strip[:, :, 2] + 15) & (strip[:, :, 1] > strip[:, :, 0] + 15)
        if green.any(axis=0).mean() < 0.5:
            continue
        return (x0, y, x1, y + h - 1)
    return None

def analyze(frame):
    height = frame.shape[0]
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    zone_mask, icon_mask = masks(hsv)
    chest_mask = cv2.inRange(hsv, CHEST_HSV_LOW, CHEST_HSV_HIGH)
    chest_mask = cv2.morphologyEx(chest_mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    icon_count = (icon_mask > 0).sum(axis=0)
    chest_count = (chest_mask > 0).sum(axis=0)
    zone_count = (zone_mask > 0).sum(axis=0)
    chest = chest_count.sum() >= CHEST_MIN_AREA * height ** 2
    if chest:
        target_count = chest_count
        icon_count = np.maximum(icon_count, chest_count)
    else:
        target_count = icon_count
    if target_count.sum() < 0.05 * height ** 2:
        return None
    icon_x = (target_count * np.arange(len(target_count))).sum() / target_count.sum()
    columns = np.flatnonzero(zone_count >= max(3, 0.25 * height))
    if len(columns) < 0.5 * height:
        return None
    left, right = (int(columns[0]), int(columns[-1]))
    left_free = icon_count[max(0, left - 4):left].max(initial=0) < 0.4 * height
    right_free = icon_count[right + 1:right + 5].max(initial=0) < 0.4 * height
    return (icon_x, left, right, bool(left_free), bool(right_free), bool(chest))

def find_cast_bar(frame):
    height = frame.shape[0]
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    background = cv2.inRange(hsv, CAST_BG_LOW, CAST_BG_HIGH)
    fill = cv2.inRange(hsv, CAST_FILL_LOW, CAST_FILL_HIGH)
    both = cv2.bitwise_or(background, fill)
    both = cv2.morphologyEx(both, cv2.MORPH_OPEN, np.ones((5, 2), np.uint8))
    both = cv2.morphologyEx(both, cv2.MORPH_CLOSE, np.ones((9, 1), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(both, connectivity=4)
    best = None
    for i in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[i])
        if not (0.12 * height <= h <= 0.25 * height and 3 <= w <= 0.04 * height and (h / w >= 6) and (area >= 0.6 * w * h)):
            continue
        part = fill[y:y + h, x:x + w]
        if part.sum() and part[h // 2:].sum() < part[:h // 2].sum():
            continue
        if best is None or h > best[3]:
            best = (x, y, w, h)
    return best

def cast_fill(frame):
    h, w = frame.shape[:2]
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    fill = cv2.inRange(hsv, CAST_FILL_LOW, CAST_FILL_HIGH) > 0
    background = cv2.inRange(hsv, CAST_BG_LOW, CAST_BG_HIGH) > 0
    if (fill | background).mean() < 0.5:
        return None
    c0, c1 = (int(0.2 * w), max(int(0.2 * w) + 1, int(0.8 * w)))
    rows = fill[:, c0:c1].mean(axis=1) >= 0.5
    filled = 0
    for row in rows[::-1]:
        if not row:
            break
        filled += 1
    return min(1.0, filled / h / CAST_RAW_FULL)

def cast_search_region(monitor):
    return {'left': monitor['left'] + int(0.2 * monitor['width']), 'top': monitor['top'] + int(0.15 * monitor['height']), 'width': int(0.6 * monitor['width']), 'height': int(0.7 * monitor['height'])}

def catch_region(monitor):
    return {'left': monitor['left'] + int(0.25 * monitor['width']), 'top': monitor['top'] + int(0.835 * monitor['height']), 'width': int(0.45 * monitor['width']), 'height': max(4, int(0.05 * monitor['height']))}

def catch_message(frame):
    value = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)[..., 2]
    return float((value < CATCH_DARK_V).mean()) >= CATCH_DARK_SHARE

def bite_region(monitor):
    return {'left': monitor['left'] + int(0.3 * monitor['width']), 'top': monitor['top'] + int(0.1 * monitor['height']), 'width': int(0.4 * monitor['width']), 'height': int(0.52 * monitor['height'])}

def bite_mark(frame):
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    hue, sat, val = (hsv[..., 0], hsv[..., 1], hsv[..., 2])
    mask = (((hue < 10) | (hue > 168)) & (sat > 70) & (sat < 200) & (val > 200)).astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(cv2.dilate(mask, np.ones((5, 5), np.uint8)))
    side = frame.shape[0] / 720.0
    for i in range(1, count):
        x, y, w, h, _ = (int(v) for v in stats[i])
        if 30 * side <= w <= 110 * side and 30 * side <= h <= 110 * side and (int(mask[y:y + h, x:x + w].sum()) >= BITE_MARK_MIN * side * side):
            return True
    return False

def click_burst(clicks):
    for _ in range(random.randint(*clicks)):
        press()
        time.sleep(random.uniform(0.04, 0.09))
        release()
        time.sleep(random.uniform(0.08, 0.22))

def center_mouse(monitor):
    x = monitor['left'] + monitor['width'] // 2 + random.randint(-10, 10)
    y = monitor['top'] + monitor['height'] // 2 + random.randint(-10, 10)
    pyautogui.moveTo(x, y, duration=random.uniform(0.15, 0.35))

def grab(sct, region):
    return cv2.cvtColor(np.array(sct.grab(region)), cv2.COLOR_BGRA2BGR)

def mode_area():
    print('Make sure the minigame is on screen.')
    print('Put your mouse just INSIDE the dark lane, in the top-left corner (inside the black')
    print('edge, above the green progress bar) and press F7.')
    wait_for_key(AREA_KEY)
    x1, y1 = pyautogui.position()
    print(f'  top-left = {x1}, {y1}')
    print('Now put your mouse in the bottom-right corner of the dark lane and press F7.')
    wait_for_key(AREA_KEY)
    x2, y2 = pyautogui.position()
    print(f'  bottom-right = {x2}, {y2}')
    print('\nCopy this line into the settings at the top of fishingbot.py:\n')
    print(f'AREA = {{"left": {min(x1, x2)}, "top": {min(y1, y2)}, "width": {abs(x2 - x1) + 1}, "height": {abs(y2 - y1) + 1}}}')

def mode_photo():
    print('You have 5 seconds to switch to the game, with the minigame on screen...')
    time.sleep(5)
    with mss.mss() as sct:
        frame = grab(sct, sct.monitors[MONITOR_NUMBER])
    lane = find_lane(frame)
    if lane:
        x0, y0, x1, y1 = lane
        cv2.rectangle(frame, (x0, y0), (x1, y1), (0, 255, 0), 3)
        print(f'Lane found: {x1 - x0 + 1} x {y1 - y0 + 1} px, top-left at ({x0}, {y0}).')
    else:
        print('The lane was not found.')
    path = Path(__file__).with_name('debug.png')
    cv2.imencode('.png', frame)[1].tofile(str(path))
    print(f'Screenshot saved as {path}')

def mode_castbar():
    print('Hold the left mouse button yourself to start charging a cast. F9 = quit.')
    with mss.mss() as sct:
        monitor = sct.monitors[MONITOR_NUMBER]
        region = cast_search_region(monitor)
        bar = None
        while not key_down(STOP_KEY):
            if bar is None:
                found = find_cast_bar(grab(sct, region))
                if found:
                    x, y, w, h = found
                    bar = {'left': region['left'] + x, 'top': region['top'] + y, 'width': w, 'height': h}
                    print(f'\nCast bar found: {w} x {h} px at ({bar['left']}, {bar['top']}).')
                else:
                    print('\rNo cast bar seen...      ', end='', flush=True)
                    time.sleep(0.05)
                continue
            fraction = cast_fill(grab(sct, bar))
            if fraction is None:
                print('\nCast bar gone.')
                bar = None
                continue
            print(f'\rFill: {fraction * 100:5.1f}%   ', end='', flush=True)
            time.sleep(0.01)
    print('\nStopped.')

def run(real):
    button = Button(real)
    controller = Controller()
    pulser = Pulser()
    hold_is_right = HOLD_IS_RIGHT
    if hold_is_right is None and (not real):
        hold_is_right = True
    probe = None
    probe_attempts = 0
    lane = AREA
    active = False
    visible = False
    last_seen = last_search = last_print = 0.0
    toggle_was_down = False
    last_duty = 0.5
    auto = real and AUTO_CAST
    state = 'BITE'
    cast = None
    wait_until = 0.0
    wait_next = 'CAST'
    bite_since = 0.0
    catch = None
    bite_clicked = False
    last_bite_check = 0.0
    target_chest = False
    mode = 'REAL' if real else 'TEST (nothing is pressed)'
    print(f'Ready: {mode}. Press F5 to start, F5 again to pause. F9 = quit.')
    with mss.mss() as sct:
        monitor = sct.monitors[MONITOR_NUMBER]
        search_region = cast_search_region(monitor)
        message_region = catch_region(monitor)
        bite_area = bite_region(monitor)
        try:
            while True:
                if key_down(STOP_KEY) or tuple(pyautogui.position()) == (0, 0):
                    break
                toggle_down = key_down(TOGGLE_KEY)
                if toggle_down and (not toggle_was_down):
                    active = not active
                    print('\nStarted.' if active else '\nPaused.')
                    if active:
                        cast = None
                        bite_clicked = False
                        visible = False
                        lane = AREA
                        if auto:
                            center_mouse(monitor)
                            state = 'CAST'
                        else:
                            state = 'BITE'
                            bite_since = time.perf_counter()
                            if lane is None:
                                print('Searching for the fishing lane... cast your line and wait for a bite.')
                toggle_was_down = toggle_down
                if not active:
                    button.set(False)
                    controller.clear()
                    probe = None
                    time.sleep(0.05)
                    continue
                now = time.perf_counter()
                if state == 'CATCH':
                    button.set(False)
                    showing = catch_message(grab(sct, message_region))
                    if showing:
                        if not catch['seen']:
                            print('Catch message on screen - clicking.')
                            time.sleep(random.uniform(0.2, 0.5))
                            if real:
                                click_burst(CATCH_CLICKS)
                        catch['seen'], catch['last_shown'] = (True, now)
                    done = catch['seen'] and (not showing) and (now - catch['last_shown'] > 0.3)
                    gave_up = not catch['seen'] and now - catch['t0'] > CATCH_MSG_MAX
                    if done or gave_up:
                        wait = AFTER_CATCH_WAIT + random.uniform(0, AFTER_CATCH_EXTRA)
                        state, wait_until, wait_next = ('WAIT', now + wait, 'CAST')
                        print(f'{('Catch message gone' if done else 'No catch message seen')} - next cast in {wait:.1f} s.')
                    time.sleep(0.03)
                    continue
                if state == 'WAIT':
                    button.set(False)
                    if now >= wait_until:
                        state = wait_next
                        bite_since = now
                    time.sleep(0.02)
                    continue
                if state == 'CAST':
                    if cast is None:
                        cast = {'t0': now, 'bar': None, 'fills': 0, 'peaked': False, 'prev': 0.0, 'last_seen': now, 'last_search': 0.0, 'target': min(random.uniform(CAST_RELEASE_MIN, CAST_RELEASE_MAX), 0.985)}
                        bite_clicked = False
                        time.sleep(random.uniform(0.15, 0.45))
                        cast['t0'] = cast['last_seen'] = time.perf_counter()
                        button.set(True)
                        print(f'\nCasting... (release at {cast['target'] * 100:.0f}% of fill number {CAST_FILLS_TO_SKIP + 1})')
                    if now - cast['t0'] > CAST_MAX_HOLD:
                        button.set(False)
                        cast = None
                        state, bite_since = ('BITE', now)
                        print('\nHeld the cast too long, released.')
                        continue
                    if cast['bar'] is None:
                        if now - cast['last_search'] >= 0.03:
                            cast['last_search'] = now
                            found = find_cast_bar(grab(sct, search_region))
                            if found:
                                x, y, w, h = found
                                cast['bar'] = {'left': search_region['left'] + x, 'top': search_region['top'] + y, 'width': w, 'height': h}
                                cast['last_seen'] = now
                        if cast['bar'] is None and now - cast['t0'] > CAST_BAR_TIMEOUT:
                            button.set(False)
                            cast = None
                            state, wait_until, wait_next = ('WAIT', now + 3.0, 'CAST')
                            print('\nCast bar not found. Is the fishing rod in your hand? Trying again in 3 s.')
                        time.sleep(0.005)
                        continue
                    fraction = cast_fill(grab(sct, cast['bar']))
                    if fraction is None:
                        if now - cast['last_seen'] > 0.4:
                            button.set(False)
                            cast = None
                            state, bite_since = ('BITE', now)
                        time.sleep(0.005)
                        continue
                    cast['last_seen'] = now
                    if fraction >= CAST_FULL:
                        cast['peaked'] = True
                    elif cast['peaked'] and fraction < 0.6:
                        cast['fills'] += 1
                        cast['peaked'] = False
                    if cast['fills'] >= CAST_FILLS_TO_SKIP and fraction >= cast['target'] and (fraction >= cast['prev'] - 0.01):
                        button.set(False)
                        print(f'Released at {fraction * 100:.0f}%.')
                        cast = None
                        state, bite_since = ('BITE', now)
                        lane = AREA
                        continue
                    cast['prev'] = fraction
                    time.sleep(0.005)
                    continue
                if auto and (not visible) and (now - bite_since > BITE_TIMEOUT):
                    print('\nNo bite for a long time, casting again.')
                    state = 'CAST'
                    continue
                if real and (not bite_clicked) and (not visible) and (now - last_bite_check >= 0.05):
                    last_bite_check = now
                    if bite_mark(grab(sct, bite_area)):
                        bite_clicked = True
                        print('\nBite! Clicking.')
                        button.set(False)
                        time.sleep(random.uniform(0.15, 0.35))
                        click_burst(BITE_CLICKS)
                        continue
                if lane is None:
                    button.set(False)
                    if now - last_search >= SEARCH_INTERVAL:
                        last_search = now
                        found = find_lane(grab(sct, monitor))
                        if found:
                            x0, y0, x1, y1 = found
                            lane = {'left': monitor['left'] + x0, 'top': monitor['top'] + y0, 'width': x1 - x0 + 1, 'height': y1 - y0 + 1}
                            last_seen = now
                            print(f'\nLane found: {lane['width']} x {lane['height']} px at ({lane['left']}, {lane['top']}).')
                    time.sleep(0.02)
                    continue
                reading = analyze(grab(sct, lane))
                if reading is None:
                    if now - last_seen > LOST_AFTER:
                        button.set(False)
                        controller.clear()
                        probe = None
                        if visible:
                            visible = False
                            target_chest = False
                            print('\nMinigame over.')
                            if auto:
                                state = 'CATCH'
                                catch = {'t0': last_seen, 'seen': False, 'last_shown': 0.0}
                                print('Waiting for the catch message...')
                        elif not real and now - last_print > 0.5:
                            last_print = now
                            print('\rNo icon or zone seen...            ', end='', flush=True)
                        lane = AREA
                    elif hold_is_right is not None and visible:
                        button.set(pulser.down(now, last_duty))
                    time.sleep(0.01)
                    continue
                icon_x, zone_left, zone_right, left_free, right_free, chest = reading
                if chest != target_chest:
                    target_chest = chest
                    controller.icon_meter.clear()
                    print('\nChest!' if chest else '\nBack to the fish.')
                zone_x = controller.zone_center(zone_left, zone_right, left_free, right_free)
                zone_width = controller.width or zone_right - zone_left + 1
                last_seen = now
                if not visible:
                    visible = True
                    print('\nMinigame seen' + (' - working on it...' if real else '.'))
                controller.measure(now, zone_x, icon_x)
                if hold_is_right is None:
                    probe = probe or {'t0': now}
                    elapsed = now - probe['t0']
                    if elapsed < PROBE_WAIT:
                        button.set(False)
                        probe['v0'] = controller.zone_v
                    elif elapsed < PROBE_WAIT + PROBE_TIME:
                        button.set(True)
                    elif elapsed < PROBE_WAIT + 2 * PROBE_TIME:
                        probe.setdefault('v1', controller.zone_v)
                        button.set(False)
                    else:
                        v1 = probe.get('v1', controller.zone_v)
                        score = v1 - probe['v0'] - (controller.zone_v - v1)
                        probe = None
                        probe_attempts += 1
                        if abs(score) >= 0.5 * zone_width:
                            hold_is_right = score > 0
                        elif probe_attempts >= 3:
                            hold_is_right = True
                        if hold_is_right is not None:
                            print('Holding the button moves the zone ' + ('right.' if hold_is_right else 'left.'))
                    time.sleep(0.002)
                    continue
                to_right = controller.decide(now, zone_x, icon_x, zone_width)
                down_share = to_right if hold_is_right else 1.0 - to_right
                last_duty = down_share
                button.set(pulser.down(now, down_share))
                if not real and now - last_print > 0.15:
                    last_print = now
                    print(f'\ricon {icon_x:5.0f} | zone {zone_left:4d}-{zone_right:4d} | zone speed {controller.zone_v:+6.0f} px/s | push right {to_right * 100:3.0f}%   ', end='', flush=True)
                time.sleep(0.002)
        finally:
            if real:
                release()
            print('\nStopped.')
if __name__ == '__main__':
    command = sys.argv[1] if len(sys.argv) > 1 else 'start'
    try:
        if command == 'area':
            mode_area()
        elif command == 'photo':
            mode_photo()
        elif command == 'castbar':
            mode_castbar()
        elif command == 'test':
            run(real=False)
        elif command == 'start':
            run(real=True)
        else:
            print('Usage:  python fishingbot.py [test | castbar | area | photo]')
    except KeyboardInterrupt:
        pass
