# Fishing Bot

A simple bot that fishes for you in Blox Fruits.

> Use at your own risk. Bots can get your account banned.

## How it works

The bot looks at your screen and reacts to what it sees.

- It looks for the cast bar and releases the mouse at a random point between 85% and 100%.
- It looks for the pink `!` and clicks a few times.
- It looks for the fishing bar and moves the zone onto the fish.
- If a chest shows up, it follows the chest first. Then it goes back to the fish.
- It looks for the "fish caught" message and clicks a few times.
- It waits about 3 seconds and starts again.

## Hotkeys

| Key | What it does |
| --- | --- |
| F5 | Start / pause |
| F9 | Quit |

## Setup

1. Install Python.
2. Run `pip install mss opencv-python numpy pyautogui`
3. Equip your fishing rod and stand at the water.
4. Run `python fishingbot.py`
5. Press F5.
