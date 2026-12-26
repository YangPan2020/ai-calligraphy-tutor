"""Read and verify camera properties on the capture thread only."""
import math

import cv2

# Keys are stable identifiers. Units and valid steps depend on the device.
CONTROLS = {
    'exposure': ('曝光', cv2.CAP_PROP_EXPOSURE, cv2.CAP_PROP_AUTO_EXPOSURE),
    'focus': ('对焦', cv2.CAP_PROP_FOCUS, cv2.CAP_PROP_AUTOFOCUS),
    'white_balance': ('白平衡', cv2.CAP_PROP_WB_TEMPERATURE, cv2.CAP_PROP_AUTO_WB),
    'zoom': ('变焦', cv2.CAP_PROP_ZOOM, None),
    'gain': ('增益', cv2.CAP_PROP_GAIN, None),
    'brightness': ('亮度', cv2.CAP_PROP_BRIGHTNESS, None),
    'contrast': ('对比度', cv2.CAP_PROP_CONTRAST, None),
    'sharpness': ('清晰度', cv2.CAP_PROP_SHARPNESS, None),
    'saturation': ('饱和度', cv2.CAP_PROP_SATURATION, None),
}


def _get(device, prop):
    if prop is None:
        return None
    try:
        value = float(device.get(prop))
        return value if math.isfinite(value) else None
    except (cv2.error, KeyError, AttributeError, TypeError, ValueError):
        return None


def _set(device, prop, value):
    try:
        return bool(device.set(prop, value))
    except (cv2.error, KeyError, AttributeError, TypeError, ValueError, OverflowError):
        return False


def set_zoom_step(device, requested):
    """Return the device's actual step, which may differ from the request."""
    prop = cv2.CAP_PROP_ZOOM
    if _set(device, prop, requested):
        return _read_value(device, 'zoom', prop, None)
    return None


def _v4l2_exposure(device, prop):
    if prop != cv2.CAP_PROP_AUTO_EXPOSURE:
        return False
    try:
        return device.getBackendName() == 'V4L2'
    except (AttributeError, cv2.error):
        return False


def _auto_state(device, prop, raw):
    # Native V4L2 exposure menu: manual=1, auto=0, aperture priority=3.
    if _v4l2_exposure(device, prop):
        return {0: True, 1: False, 3: True}.get(raw)
    if raw in (0., .25):
        return False
    if raw in (1., .75):
        return True
    return None


def _read_value(device, key, prop, auto):
    value = _get(device, prop)
    if key == 'exposure' and value == -1 and _v4l2_exposure(device, cv2.CAP_PROP_AUTO_EXPOSURE):
        return None
    if key in ('focus', 'zoom', 'white_balance') and value == -1:
        return None
    if key == 'exposure' and value == -1 and auto is None:
        return None
    return value


def read_controls(device):
    controls = {}
    for key, (_, prop, auto) in CONTROLS.items():
        mode = _auto_state(device, auto, _get(device, auto))
        controls[key] = (_read_value(device, key, prop, mode), mode)
    return controls


def _switch(device, prop, enabled, previous):
    # Backends expose either boolean or fractional exposure mode codes.
    values = [float(enabled)]
    if _v4l2_exposure(device, prop):
        values = [3., 0.] if enabled else [1.]
    elif prop == cv2.CAP_PROP_AUTO_EXPOSURE:
        values.append(.75 if enabled else .25)
        if previous in (.25, .75):
            values.reverse()
    for value in values:
        if _set(device, prop, value) and _auto_state(device, prop, _get(device, prop)) is enabled:
            return True
    return False


def apply_control(device, key, action, value=None):
    """Return a verified result and avoid leaving a failed lock in manual mode."""
    label, prop, auto = CONTROLS[key]
    mode = _get(device, auto)
    old = _read_value(device, key, prop, _auto_state(device, auto, mode))
    if action == 'auto':
        if auto is not None and (_auto_state(device, auto, mode) is True
                                 or _switch(device, auto, True, mode)):
            return True, f'{label}已恢复自动'
        if auto is not None and mode is not None:
            _set(device, auto, mode)
        return False, f'{label}自动模式不支持或无法确认'
    if action == 'lock':
        value = old
    if action not in ('lock', 'set') or value is None or not math.isfinite(value):
        return False, f'{label}数值不可用'
    if key == 'white_balance' and value <= 0:
        return False, '无法读取有效色温，请输入正数'
    auto_state = _auto_state(device, auto, mode)
    if auto_state is True and not _switch(device, auto, False, mode) and key != 'exposure':
        _set(device, auto, mode)
        return False, f'{label}不支持手动控制或无法确认'
    accepted = _set(device, prop, value)
    actual = _get(device, prop)
    new_mode = _auto_state(device, auto, _get(device, auto))
    if accepted and new_mode is not True and actual is not None and math.isclose(actual, value, abs_tol=.001):
        verb = '锁定在' if auto is not None and new_mode is False else '设为'
        return True, f'{label}已{verb} {actual:g}'
    if accepted and old is not None:
        _set(device, prop, old)
    if auto is not None and mode is not None:
        _set(device, auto, mode)
    if accepted and actual is not None:
        return False, f'{label}未确认，设备回读 {actual:g}，请检查可用范围和步长'
    return False, f'设备拒绝设置{label}或不支持此参数'
