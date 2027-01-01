"""The keys that type no character, the numpad's included: DOM `code` -> its fields, the same on every keyboard.

The keys that type a character are the Windows keyboard's own (`keylayouts_windows.py`). Each entry carries `keyCode`, `key` and, on the
numpad, `shiftKey`, what it types with Shift; `code` only where the DOM's is not the name Playwright gives the key.
"""
from __future__ import annotations

#: 63 keys.
LAYOUT = {
    "AltGraph": {
        "key": "AltGraph",
        "keyCode": 225
    },
    "AltLeft": {
        "key": "Alt",
        "keyCode": 164,
        "keyCodeWithoutLocation": 18,
        "location": 1
    },
    "AltRight": {
        "key": "Alt",
        "keyCode": 165,
        "keyCodeWithoutLocation": 18,
        "location": 2
    },
    "ArrowDown": {
        "key": "ArrowDown",
        "keyCode": 40
    },
    "ArrowLeft": {
        "key": "ArrowLeft",
        "keyCode": 37
    },
    "ArrowRight": {
        "key": "ArrowRight",
        "keyCode": 39
    },
    "ArrowUp": {
        "key": "ArrowUp",
        "keyCode": 38
    },
    "AudioVolumeDown": {
        "code": "VolumeDown",
        "key": "AudioVolumeDown",
        "keyCode": 182
    },
    "AudioVolumeMute": {
        "code": "VolumeMute",
        "key": "AudioVolumeMute",
        "keyCode": 181
    },
    "AudioVolumeUp": {
        "code": "VolumeUp",
        "key": "AudioVolumeUp",
        "keyCode": 183
    },
    "Backspace": {
        "key": "Backspace",
        "keyCode": 8
    },
    "CapsLock": {
        "key": "CapsLock",
        "keyCode": 20
    },
    "ContextMenu": {
        "key": "ContextMenu",
        "keyCode": 93
    },
    "ControlLeft": {
        "key": "Control",
        "keyCode": 162,
        "keyCodeWithoutLocation": 17,
        "location": 1
    },
    "ControlRight": {
        "key": "Control",
        "keyCode": 163,
        "keyCodeWithoutLocation": 17,
        "location": 2
    },
    "Delete": {
        "key": "Delete",
        "keyCode": 46
    },
    "End": {
        "key": "End",
        "keyCode": 35
    },
    "Enter": {
        "key": "Enter",
        "keyCode": 13,
        "text": "\r"
    },
    "Escape": {
        "key": "Escape",
        "keyCode": 27
    },
    "F1": {
        "key": "F1",
        "keyCode": 112
    },
    "F10": {
        "key": "F10",
        "keyCode": 121
    },
    "F11": {
        "key": "F11",
        "keyCode": 122
    },
    "F12": {
        "key": "F12",
        "keyCode": 123
    },
    "F2": {
        "key": "F2",
        "keyCode": 113
    },
    "F3": {
        "key": "F3",
        "keyCode": 114
    },
    "F4": {
        "key": "F4",
        "keyCode": 115
    },
    "F5": {
        "key": "F5",
        "keyCode": 116
    },
    "F6": {
        "key": "F6",
        "keyCode": 117
    },
    "F7": {
        "key": "F7",
        "keyCode": 118
    },
    "F8": {
        "key": "F8",
        "keyCode": 119
    },
    "F9": {
        "key": "F9",
        "keyCode": 120
    },
    "Home": {
        "key": "Home",
        "keyCode": 36
    },
    "Insert": {
        "key": "Insert",
        "keyCode": 45
    },
    "MediaPlayPause": {
        "key": "MediaPlayPause",
        "keyCode": 179
    },
    "MediaTrackNext": {
        "key": "MediaTrackNext",
        "keyCode": 176
    },
    "MediaTrackPrevious": {
        "key": "MediaTrackPrevious",
        "keyCode": 177
    },
    "MetaLeft": {
        "key": "Meta",
        "keyCode": 91,
        "location": 1
    },
    "MetaRight": {
        "key": "Meta",
        "keyCode": 92,
        "location": 2
    },
    "NumLock": {
        "key": "NumLock",
        "keyCode": 144
    },
    "Numpad0": {
        "key": "Insert",
        "keyCode": 45,
        "location": 3,
        "shiftKey": "0"
    },
    "Numpad1": {
        "key": "End",
        "keyCode": 35,
        "location": 3,
        "shiftKey": "1"
    },
    "Numpad2": {
        "key": "ArrowDown",
        "keyCode": 40,
        "location": 3,
        "shiftKey": "2"
    },
    "Numpad3": {
        "key": "PageDown",
        "keyCode": 34,
        "location": 3,
        "shiftKey": "3"
    },
    "Numpad4": {
        "key": "ArrowLeft",
        "keyCode": 37,
        "location": 3,
        "shiftKey": "4"
    },
    "Numpad5": {
        "key": "Clear",
        "keyCode": 12,
        "location": 3,
        "shiftKey": "5"
    },
    "Numpad6": {
        "key": "ArrowRight",
        "keyCode": 39,
        "location": 3,
        "shiftKey": "6"
    },
    "Numpad7": {
        "key": "Home",
        "keyCode": 36,
        "location": 3,
        "shiftKey": "7"
    },
    "Numpad8": {
        "key": "ArrowUp",
        "keyCode": 38,
        "location": 3,
        "shiftKey": "8"
    },
    "Numpad9": {
        "key": "PageUp",
        "keyCode": 33,
        "location": 3,
        "shiftKey": "9"
    },
    "NumpadAdd": {
        "key": "+",
        "keyCode": 107,
        "location": 3
    },
    "NumpadDecimal": {
        "key": "Delete",
        "keyCode": 46,
        "location": 3,
        "shiftKey": "."
    },
    "NumpadDivide": {
        "key": "/",
        "keyCode": 111,
        "location": 3
    },
    "NumpadEnter": {
        "key": "Enter",
        "keyCode": 13,
        "location": 3,
        "text": "\r"
    },
    "NumpadMultiply": {
        "key": "*",
        "keyCode": 106,
        "location": 3
    },
    "NumpadSubtract": {
        "key": "-",
        "keyCode": 109,
        "location": 3
    },
    "PageDown": {
        "key": "PageDown",
        "keyCode": 34
    },
    "PageUp": {
        "key": "PageUp",
        "keyCode": 33
    },
    "Pause": {
        "key": "Pause",
        "keyCode": 19
    },
    "PrintScreen": {
        "key": "PrintScreen",
        "keyCode": 44
    },
    "ScrollLock": {
        "key": "ScrollLock",
        "keyCode": 145
    },
    "ShiftLeft": {
        "key": "Shift",
        "keyCode": 160,
        "keyCodeWithoutLocation": 16,
        "location": 1
    },
    "ShiftRight": {
        "key": "Shift",
        "keyCode": 161,
        "keyCodeWithoutLocation": 16,
        "location": 2
    },
    "Tab": {
        "key": "Tab",
        "keyCode": 9
    }
}
